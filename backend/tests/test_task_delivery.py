"""Task delivery lifecycle tests (Stage 3.5).

Eligibility, atomic claiming, isolation, cancellation, expiry.
Synthetic users and tasks only; no execution happens here.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import EngineeringExperience, User
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"deliv_{uuid.uuid4().hex[:8]}@test.com",
            username=f"deliv_{uuid.uuid4().hex[:6]}",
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
                "DELETE FROM task_deliveries WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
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
            text(
                "DELETE FROM engineering_experiences "
                "WHERE user_id = :uid"
            ),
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


async def make_task(user_id: int, title: str = "Fix bug") -> int:
    async with AsyncSessionLocal() as db:
        task = EngineeringExperience(
            user_id=user_id,
            task_type="agent_console",
            title=title,
            description="Do the thing.",
            status="proposed",
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        return task.id


async def setup_authorized_project(client, token, path=None):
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
                "local_path": path or f"/tmp/{uuid.uuid4().hex}",
                "technologies": ["python"],
                "markers": ["pyproject.toml"],
            },
            headers=headers,
        )
    ).json()
    auth = {"Authorization": f"Bearer {token}"}
    resp = await client.post(
        f"/projects/{project['id']}/authorize", json={}, headers=auth
    )
    assert resp.status_code == 200, resp.text
    return reg, project


@pytest.mark.asyncio
async def test_submit_claim_ack_lifecycle():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_authorized_project(client, token)
            task_id = await make_task(user.id)
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["status"] == "pending"
            delivery_id = resp.json()["id"]
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Duplicate live delivery refused.
            dup = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert dup.status_code == 409, dup.text
            # Claim, then repeated claim rejected (no duplicate).
            claim = await client.post(
                f"/devices/me/deliveries/{delivery_id}/claim",
                headers=headers,
            )
            assert claim.status_code == 200, claim.text
            assert claim.json()["status"] == "claimed"
            again = await client.post(
                f"/devices/me/deliveries/{delivery_id}/claim",
                headers=headers,
            )
            assert again.status_code in (400, 409), again.text
            # Polling the list is repeat-safe.
            for _ in range(2):
                listed = await client.get(
                    "/devices/me/deliveries", headers=headers
                )
                assert listed.status_code == 200, listed.text
                assert len(listed.json()) == 1
            ack = await client.post(
                f"/devices/me/deliveries/{delivery_id}/delivered",
                headers=headers,
            )
            assert ack.status_code == 200, ack.text
            assert ack.json()["status"] == "delivered"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unauthorized_and_foreign_rejected():
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    stranger_auth = {"Authorization": f"Bearer {stranger_token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = (
                await client.post(
                    "/devices",
                    json={},
                    headers={
                        "Authorization": f"Bearer {owner_token}"
                    },
                )
            ).json()
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            project = (
                await client.post(
                    "/projects/sync",
                    json={
                        "name": "app",
                        "local_path": f"/tmp/{uuid.uuid4().hex}",
                    },
                    headers=headers,
                )
            ).json()
            task_id = await make_task(owner.id)
            # Discovered (not authorized) project cannot receive tasks.
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers={"Authorization": f"Bearer {owner_token}"},
            )
            assert resp.status_code == 400, resp.text
            # Foreign owner cannot use the project or the task.
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=stranger_auth,
            )
            assert resp.status_code == 404, resp.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_revoked_device_and_isolation():
    owner = await create_test_user()
    other = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    other_token = await get_auth_token(other.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_authorized_project(
                client, owner_token
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            task_id = await make_task(owner.id)
            auth = {"Authorization": f"Bearer {owner_token}"}
            created = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            delivery_id = created.json()["id"]
            # Another device cannot see or claim it.
            reg_b = (
                await client.post(
                    "/devices",
                    json={},
                    headers={
                        "Authorization": f"Bearer {other_token}"
                    },
                )
            ).json()
            headers_b = device_headers(
                reg_b["device_uuid"], reg_b["device_secret"]
            )
            resp = await client.get(
                f"/devices/me/deliveries/{delivery_id}",
                headers=headers_b,
            )
            assert resp.status_code == 404, resp.text
            resp = await client.post(
                f"/devices/me/deliveries/{delivery_id}/claim",
                headers=headers_b,
            )
            assert resp.status_code in (400, 404), resp.text
            # Revoke the device: claims and new deliveries stop.
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            resp = await client.post(
                f"/devices/me/deliveries/{delivery_id}/claim",
                headers=headers,
            )
            assert resp.status_code == 403, resp.text
            task2 = await make_task(owner.id, title="Second")
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task2},
                headers=auth,
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(other.id)


@pytest.mark.asyncio
async def test_cancel_and_expiry():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_authorized_project(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            task_id = await make_task(user.id)
            created = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            delivery_id = created.json()["id"]
            resp = await client.post(
                f"/projects/{project['id']}/deliveries/"
                f"{delivery_id}/cancel",
                json={"reason": "no longer needed"},
                headers=auth,
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["status"] == "cancelled"
            # Cancelled deliveries cannot be claimed.
            resp = await client.post(
                f"/devices/me/deliveries/{delivery_id}/claim",
                headers=headers,
            )
            assert resp.status_code in (400, 409), resp.text
            # Cancelling a terminal delivery is refused.
            resp = await client.post(
                f"/projects/{project['id']}/deliveries/"
                f"{delivery_id}/cancel",
                json={},
                headers=auth,
            )
            assert resp.status_code == 400, resp.text
            # Expired deliveries cannot be claimed.
            task2 = await make_task(user.id, title="Expiring")
            created2 = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task2},
                headers=auth,
            )
            delivery2 = created2.json()["id"]
            async with AsyncSessionLocal() as db:
                await db.execute(
                    text(
                        "UPDATE task_deliveries SET expires_at = :past "
                        "WHERE id = :did"
                    ),
                    {
                        "past": datetime.now(timezone.utc)
                        - timedelta(seconds=1),
                        "did": delivery2,
                    },
                )
                await db.commit()
            resp = await client.post(
                f"/devices/me/deliveries/{delivery2}/claim",
                headers=headers,
            )
            assert resp.status_code in (400, 409), resp.text
    finally:
        await delete_test_user(user.id)
