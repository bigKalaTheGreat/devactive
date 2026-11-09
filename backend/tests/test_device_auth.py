"""Device-credential authentication tests (Stage 3.2).

Covers the dedicated device scheme: valid credentials, wrong
secret, unknown device, revoked device, self-revocation,
rotation, ownership isolation, and unchanged JWT auth. Uses
synthetic users only.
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
            email=f"devauth_{uuid.uuid4().hex[:8]}@test.com",
            username=f"devauth_{uuid.uuid4().hex[:6]}",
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


def auth_headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def device_headers(device_uuid: str, secret: str) -> dict:
    return {
        "X-Device-UUID": device_uuid,
        "X-Device-Secret": secret,
    }


async def register_device(client, token) -> dict:
    resp = await client.post(
        "/devices",
        json={"platform": "linux", "hostname_label": "t"},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_device_auth_self_and_last_seen():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, token)
            resp = await client.get(
                "/devices/me",
                headers=device_headers(
                    reg["device_uuid"], reg["device_secret"]
                ),
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["device_uuid"] == reg["device_uuid"]
            assert body["status"] == "active"
            assert body["last_seen_at"] is not None
            assert "device_secret" not in body
            assert "credential_hash" not in body
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_auth_rejects_bad_credentials():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, token)
            resp = await client.get(
                "/devices/me",
                headers=device_headers(reg["device_uuid"], "wrong"),
            )
            assert resp.status_code == 401, resp.text
            resp = await client.get(
                "/devices/me",
                headers=device_headers("no-such-uuid", "whatever"),
            )
            assert resp.status_code == 401, resp.text
            resp = await client.get("/devices/me")
            assert resp.status_code == 401, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_revoked_device_rejected_and_self_revoke():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post("/devices/me/revoke", headers=headers)
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "revoked"
            resp = await client.get("/devices/me", headers=headers)
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_rotation_and_ownership():
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, owner_token)
            # Stranger cannot rotate the owner's device.
            resp = await client.post(
                f"/devices/{reg['device_uuid']}/rotate",
                headers=auth_headers(stranger_token),
            )
            assert resp.status_code == 404, resp.text
            # Owner rotates: version bumps, old secret dies.
            resp = await client.post(
                f"/devices/{reg['device_uuid']}/rotate",
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 200, resp.text
            assert (
                resp.json()["credential_version"]
                == reg["credential_version"] + 1
            )
            new_secret = resp.json()["device_secret"]
            assert new_secret != reg["device_secret"]
            old = await client.get(
                "/devices/me",
                headers=device_headers(
                    reg["device_uuid"], reg["device_secret"]
                ),
            )
            assert old.status_code == 401, old.text
            new = await client.get(
                "/devices/me",
                headers=device_headers(reg["device_uuid"], new_secret),
            )
            assert new.status_code == 200, new.text
            # Device A credentials never resolve device B.
            reg_b = await register_device(client, stranger_token)
            cross = await client.get(
                "/devices/me",
                headers=device_headers(
                    reg["device_uuid"], new_secret
                ),
            )
            assert (
                cross.json()["device_uuid"] == reg["device_uuid"]
            )
            assert (
                cross.json()["device_uuid"]
                != reg_b["device_uuid"]
            )
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_jwt_auth_still_works():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.get(
                "/devices", headers=auth_headers(token)
            )
            assert resp.status_code == 200, resp.text
            resp = await client.get("/devices")
            assert resp.status_code == 401, resp.text
    finally:
        await delete_test_user(user.id)
