"""Task delivery integrity regressions (Stage 3.5.1).

Claim -> ack, crash recovery, ack retry, expiry, revocation
races, wrong-project cancel, duplicate protection, cancellation
visibility, device isolation. Synthetic users/tasks only.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import EngineeringExperience, TaskDelivery, User
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"s351_{uuid.uuid4().hex[:8]}@test.com",
            username=f"s351_{uuid.uuid4().hex[:6]}",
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
            text("DELETE FROM task_deliveries WHERE user_id = :uid"),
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


async def backdate_expiry(delivery_id: int) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(
            text(
                "UPDATE task_deliveries SET expires_at = :past "
                "WHERE id = :did"
            ),
            {
                "past": datetime.now(timezone.utc) - timedelta(seconds=1),
                "did": delivery_id,
            },
        )
        await db.commit()


@pytest.mark.asyncio
async def test_claim_then_ack_and_retry_is_safe():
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
            assert created.status_code == 201, created.text
            did = created.json()["id"]
            claim = await client.post(
                f"/devices/me/deliveries/{did}/claim",
                headers=headers,
            )
            assert claim.status_code == 200, claim.text
            # Crash recovery: still visible as claimed before ack.
            listed = await client.get(
                "/devices/me/deliveries", headers=headers
            )
            assert listed.status_code == 200, listed.text
            assert listed.json()[0]["status"] == "claimed"
            ack = await client.post(
                f"/devices/me/deliveries/{did}/delivered",
                headers=headers,
            )
            assert ack.status_code == 200, ack.text
            assert ack.json()["status"] == "delivered"
            # Retry is safe: no state change, conflict reported.
            again = await client.post(
                f"/devices/me/deliveries/{did}/delivered",
                headers=headers,
            )
            assert again.status_code == 409, again.text
            assert again.json()["detail"].lower().startswith(
                "delivery was already delivered"
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_expired_claim_and_ack_rejected():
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
            did = created.json()["id"]
            await backdate_expiry(did)
            claim = await client.post(
                f"/devices/me/deliveries/{did}/claim",
                headers=headers,
            )
            assert claim.status_code == 400, claim.text
            assert "expired" in claim.json()["detail"].lower()

            task2 = await make_task(user.id, title="Second")
            created2 = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task2},
                headers=auth,
            )
            did2 = created2.json()["id"]
            claim2 = await client.post(
                f"/devices/me/deliveries/{did2}/claim",
                headers=headers,
            )
            assert claim2.status_code == 200, claim2.text
            await backdate_expiry(did2)
            ack = await client.post(
                f"/devices/me/deliveries/{did2}/delivered",
                headers=headers,
            )
            assert ack.status_code == 400, ack.text
            assert "expired" in ack.json()["detail"].lower()
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_revoked_device_cannot_claim_or_ack():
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
            did = created.json()["id"]
            claim = await client.post(
                f"/devices/me/deliveries/{did}/claim",
                headers=headers,
            )
            assert claim.status_code == 200, claim.text
            # Revoke after claiming: the unacked row strands as
            # claimed (never reassigned); ack is now forbidden.
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            ack = await client.post(
                f"/devices/me/deliveries/{did}/delivered",
                headers=headers,
            )
            assert ack.status_code == 403, ack.text
            async with AsyncSessionLocal() as db:
                row = await db.get(TaskDelivery, did)
                assert row is not None and row.status == "claimed"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_project_revoke_blocks_claim_and_ack():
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
            did = created.json()["id"]
            claim = await client.post(
                f"/devices/me/deliveries/{did}/claim",
                headers=headers,
            )
            assert claim.status_code == 200, claim.text
            revoke = await client.post(
                f"/projects/{project['id']}/revoke",
                json={},
                headers=auth,
            )
            assert revoke.status_code == 200, revoke.text
            ack = await client.post(
                f"/devices/me/deliveries/{did}/delivered",
                headers=headers,
            )
            assert ack.status_code == 400, ack.text
            assert "authorized" in ack.json()["detail"].lower()

            task2 = await make_task(user.id, title="Blocked")
            created2 = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task2},
                headers=auth,
            )
            # Project revoked: new claims refused at create time.
            assert created2.status_code == 400, created2.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_wrong_project_cancel_leaves_row_untouched():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg_a, project_a = await setup_authorized_project(
                client, token
            )
            _, project_b = await setup_authorized_project(
                client, token
            )
            task_id = await make_task(user.id)
            created = await client.post(
                f"/projects/{project_a['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            did = created.json()["id"]
            wrong = await client.post(
                f"/projects/{project_b['id']}/deliveries/{did}/cancel",
                json={"reason": "oops"},
                headers=auth,
            )
            assert wrong.status_code == 404, wrong.text
            listed = await client.get(
                f"/projects/{project_a['id']}/deliveries",
                headers=auth,
            )
            assert listed.status_code == 200, listed.text
            row = next(
                d for d in listed.json() if d["id"] == did
            )
            assert row["status"] == "pending"
            # Correct cancel carries the reason to device reads.
            ok = await client.post(
                f"/projects/{project_a['id']}/deliveries/{did}/cancel",
                json={"reason": "no longer needed"},
                headers=auth,
            )
            assert ok.status_code == 200, ok.text
            assert ok.json()["cancel_reason"] == "no longer needed"
            headers = device_headers(
                reg_a["device_uuid"], reg_a["device_secret"]
            )
            seen = await client.get(
                f"/devices/me/deliveries/{did}", headers=headers
            )
            assert seen.status_code == 200, seen.text
            assert seen.json()["status"] == "cancelled"
            assert (
                seen.json()["cancel_reason"] == "no longer needed"
            )
            blocked = await client.post(
                f"/devices/me/deliveries/{did}/claim",
                headers=headers,
            )
            assert blocked.status_code == 409, blocked.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_duplicate_live_delivery_refused_and_index_defined():
    from app.database.models import TaskDelivery as TDModel

    index_names = {
        idx.name for idx in TDModel.__table__.indexes
    }
    assert "uq_task_deliveries_live_pair" in index_names

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            _, project = await setup_authorized_project(client, token)
            task_id = await make_task(user.id)
            first = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert first.status_code == 201, first.text
            dup = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert dup.status_code == 409, dup.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_ack_isolation_between_devices():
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
            did = created.json()["id"]
            claim = await client.post(
                f"/devices/me/deliveries/{did}/claim",
                headers=headers,
            )
            assert claim.status_code == 200, claim.text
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
            ack = await client.post(
                f"/devices/me/deliveries/{did}/delivered",
                headers=headers_b,
            )
            assert ack.status_code == 404, ack.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(other.id)
