"""Device registry and managed-project authorization tests.

Covers device registration/ownership/heartbeat/revocation,
metadata-only project registration, discovery-without-
authorization, explicit authorize/revoke with history, and
opaque remote-path handling. Uses synthetic users and paths
only — never real system directories.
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
    """Dispose the shared pool so each test reconnects on its loop.

    Same pattern as the existing suites, which call
    ``await engine.dispose()`` per test.
    """
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"devreg_{uuid.uuid4().hex[:8]}@test.com",
            username=f"devreg_{uuid.uuid4().hex[:6]}",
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


async def register_device(client, token, **overrides) -> dict:
    payload = {"platform": "linux", "hostname_label": "test-box"}
    payload.update(overrides)
    resp = await client.post(
        "/devices", json=payload, headers=auth_headers(token)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def register_project(client, token, device_uuid, **overrides) -> dict:
    payload = {
        "device_uuid": device_uuid,
        "name": "demo-app",
        "local_path": f"/home/tester/code/demo-{uuid.uuid4().hex[:6]}",
        "technologies": ["python"],
        "markers": ["pyproject.toml"],
    }
    payload.update(overrides)
    resp = await client.post(
        "/projects", json=payload, headers=auth_headers(token)
    )
    return resp


@pytest.mark.asyncio
async def test_device_register_list_heartbeat():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            body = await register_device(client, token)
            assert body["status"] == "active"
            assert body["device_uuid"]
            assert body["device_secret"]
            # Credential hash must never be exposed.
            assert "credential_hash" not in body
            assert body["device_secret"] not in str(
                await client.get("/devices", headers=auth_headers(token))
            )

            resp = await client.get(
                "/devices", headers=auth_headers(token)
            )
            assert resp.status_code == 200, resp.text
            assert len(resp.json()) == 1
            assert "device_secret" not in resp.json()[0]
            assert "credential_hash" not in resp.json()[0]

            resp = await client.post(
                f"/devices/{body['device_uuid']}/heartbeat",
                headers=auth_headers(token),
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["last_seen_at"] is not None
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_cross_user_access_rejected():
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            body = await register_device(client, owner_token)
            for method, url in [
                ("post", f"/devices/{body['device_uuid']}/heartbeat"),
                ("post", f"/devices/{body['device_uuid']}/revoke"),
            ]:
                resp = await client.request(
                    method, url, headers=auth_headers(stranger_token)
                )
                assert resp.status_code == 404, resp.text
            # Stranger's device list must not include it.
            resp = await client.get(
                "/devices", headers=auth_headers(stranger_token)
            )
            assert resp.json() == []
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_device_revocation_restricts_use():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            body = await register_device(client, token)
            resp = await client.post(
                f"/devices/{body['device_uuid']}/revoke",
                headers=auth_headers(token),
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "revoked"
            # Revoke is idempotent.
            resp = await client.post(
                f"/devices/{body['device_uuid']}/revoke",
                headers=auth_headers(token),
            )
            assert resp.status_code == 200, resp.text

            resp = await client.post(
                f"/devices/{body['device_uuid']}/heartbeat",
                headers=auth_headers(token),
            )
            assert resp.status_code == 403, resp.text

            resp = await register_project(
                client, token, body["device_uuid"]
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_project_discovery_does_not_authorize():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            device = await register_device(client, token)
            resp = await register_project(
                client, token, device["device_uuid"]
            )
            assert resp.status_code == 201, resp.text
            project = resp.json()
            assert project["status"] == "discovered"

            resp = await client.get(
                f"/projects/{project['id']}/authorizations",
                headers=auth_headers(token),
            )
            assert resp.status_code == 200, resp.text
            assert resp.json() == []
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_project_duplicate_registration_rejected():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            device = await register_device(client, token)
            first = await register_project(
                client,
                token,
                device["device_uuid"],
                local_path="/home/tester/code/same-app",
            )
            assert first.status_code == 201, first.text
            second = await register_project(
                client,
                token,
                device["device_uuid"],
                local_path="/home/tester/code/same-app",
            )
            assert second.status_code == 409, second.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_project_authorize_revoke_history_and_ownership():
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            device = await register_device(client, owner_token)
            created = await register_project(
                client, owner_token, device["device_uuid"]
            )
            project_id = created.json()["id"]

            # Stranger cannot see, authorize, or revoke it.
            resp = await client.get(
                f"/projects/{project_id}",
                headers=auth_headers(stranger_token),
            )
            assert resp.status_code == 404, resp.text
            resp = await client.post(
                f"/projects/{project_id}/authorize",
                json={},
                headers=auth_headers(stranger_token),
            )
            assert resp.status_code == 404, resp.text

            resp = await client.post(
                f"/projects/{project_id}/authorize",
                json={"reason": "my own laptop project"},
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "authorized"

            # Double authorize is rejected.
            resp = await client.post(
                f"/projects/{project_id}/authorize",
                json={},
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 400, resp.text

            resp = await client.post(
                f"/projects/{project_id}/revoke",
                json={"reason": "no longer needed"},
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "revoked"

            resp = await client.get(
                f"/projects/{project_id}/authorizations",
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 200, resp.text
            actions = [r["action"] for r in resp.json()]
            assert actions == ["granted", "revoked"]
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_remote_paths_are_opaque_labels():
    """Windows-style and nonexistent paths register verbatim.

    Proves the cloud never resolves or existence-checks the
    client-reported local path.
    """
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            device = await register_device(client, token)
            resp = await register_project(
                client,
                token,
                device["device_uuid"],
                name="win-app",
                local_path="C:\\Users\\alice\\code\\win-app",
            )
            assert resp.status_code == 201, resp.text
            assert (
                resp.json()["local_path"]
                == "C:\\Users\\alice\\code\\win-app"
            )

            resp = await register_project(
                client,
                token,
                device["device_uuid"],
                name="ghost-app",
                local_path="/no/such/dir/anywhere-xyz",
            )
            assert resp.status_code == 201, resp.text
            assert (
                resp.json()["local_path"]
                == "/no/such/dir/anywhere-xyz"
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_secret_is_hashed_at_rest():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            body = await register_device(client, token)
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    text(
                        "SELECT credential_hash FROM devices "
                        "WHERE device_uuid = :uuid"
                    ),
                    {"uuid": body["device_uuid"]},
                )
                stored = result.scalar_one()
            assert stored != body["device_secret"]
            assert len(stored) == 64
    finally:
        await delete_test_user(user.id)
