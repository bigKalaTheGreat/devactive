"""Device-authenticated project sync tests (Stage 3.3).

The sync endpoint derives device identity from verified
credentials; no client-supplied UUID is accepted. Uses synthetic
users and opaque paths only.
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
            email=f"sync_{uuid.uuid4().hex[:8]}@test.com",
            username=f"sync_{uuid.uuid4().hex[:6]}",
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


METADATA = {
    "name": "myapp",
    "local_path": "/home/tester/code/myapp",
    "technologies": ["python"],
    "markers": ["pyproject.toml"],
}


@pytest.mark.asyncio
async def test_sync_registers_discovered_without_authorizing():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = (
                await client.post(
                    "/devices",
                    json={"platform": "linux"},
                    headers={
                        "Authorization": f"Bearer {token}",
                    },
                )
            ).json()
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                "/projects/sync", json=METADATA, headers=headers
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["status"] == "discovered"
            project_id = resp.json()["id"]
            history = await client.get(
                f"/projects/{project_id}/authorizations",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert history.json() == []
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_sync_rejects_bad_and_revoked_devices():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = (
                await client.post(
                    "/devices",
                    json={},
                    headers={"Authorization": f"Bearer {token}"},
                )
            ).json()
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                "/projects/sync",
                json=METADATA,
                headers=device_headers(reg["device_uuid"], "bad"),
            )
            assert resp.status_code == 401, resp.text
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke",
                headers={"Authorization": f"Bearer {token}"},
            )
            resp = await client.post(
                "/projects/sync", json=METADATA, headers=headers
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repeated_sync_is_duplicate_safe():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = (
                await client.post(
                    "/devices",
                    json={},
                    headers={"Authorization": f"Bearer {token}"},
                )
            ).json()
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            first = await client.post(
                "/projects/sync", json=METADATA, headers=headers
            )
            assert first.status_code == 201, first.text
            second = await client.post(
                "/projects/sync", json=METADATA, headers=headers
            )
            assert second.status_code == 409, second.text
            listing = await client.get(
                "/projects",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert len(listing.json()) == 1
    finally:
        await delete_test_user(user.id)
