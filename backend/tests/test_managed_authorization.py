"""Managed-project authorization rules (Stage 3.4).

Verifies owner-only grant/revoke, active-device gating, device
credential isolation from owner actions, and the
device-authenticated project listing. Synthetic users only.
"""

import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"authz_{uuid.uuid4().hex[:8]}@test.com",
            username=f"authz_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password(password),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def delete_test_user(user_id: int) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            text(
                "DELETE FROM project_authorizations WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM managed_projects WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM devices WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM users WHERE id = :uid"), {"uid": user_id}
        )
        await db.commit()


async def get_auth_token(email: str, password: str = "TestPass123!") -> str:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/auth/login", data={"username": email, "password": password}
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["access_token"]


def device_headers(device_uuid: str, secret: str) -> dict:
    return {
        "X-Device-UUID": device_uuid,
        "X-Device-Secret": secret,
    }


async def setup_device_project(client, token):
    reg = (
        await client.post(
            "/devices",
            json={"platform": "linux"},
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    headers = device_headers(reg["device_uuid"], reg["device_secret"])
    project = (
        await client.post(
            "/projects/sync",
            json={
                "name": "app",
                "local_path": f"/tmp/{uuid.uuid4().hex}",
                "technologies": ["python"],
                "markers": ["pyproject.toml"],
            },
            headers=headers,
        )
    ).json()
    return reg, project


@pytest.mark.asyncio
async def test_authorize_requires_active_device():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_project(client, token)
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            resp = await client.post(
                f"/projects/{project['id']}/authorize",
                json={},
                headers=auth,
            )
            assert resp.status_code == 403, resp.text
            # Revoking the never-authorized project still fails cleanly.
            resp = await client.post(
                f"/projects/{project['id']}/revoke",
                json={},
                headers=auth,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_credentials_cannot_authorize_or_revoke():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_project(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            for action in ("authorize", "revoke"):
                resp = await client.post(
                    f"/projects/{project['id']}/{action}",
                    json={},
                    headers=headers,
                )
                assert resp.status_code in (401, 403), resp.text
            # Project is still undiscovered-status: no grant happened.
            listed = await client.get(
                "/projects", headers={"Authorization": f"Bearer {token}"}
            )
            assert listed.json()[0]["status"] == "discovered"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_project_listing_is_device_scoped():
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_project(
                client, owner_token
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.get(
                "/devices/me/projects", headers=headers
            )
            assert resp.status_code == 200, resp.text
            assert [p["id"] for p in resp.json()] == [project["id"]]
            assert resp.json()[0]["status"] == "discovered"
            # Another user's device sees only its own (empty) list.
            reg_b = (
                await client.post(
                    "/devices",
                    json={},
                    headers={
                        "Authorization": f"Bearer {stranger_token}"
                    },
                )
            ).json()
            headers_b = device_headers(
                reg_b["device_uuid"], reg_b["device_secret"]
            )
            resp = await client.get(
                "/devices/me/projects", headers=headers_b
            )
            assert resp.json() == []
            # No credential at all is rejected.
            resp = await client.get("/devices/me/projects")
            assert resp.status_code == 401, resp.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)
