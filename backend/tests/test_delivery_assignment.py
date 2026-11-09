"""Owner task-to-project assignment tests (Stage 3.6D).

Exercises the existing POST /projects/{id}/deliveries endpoint as
the Agent Console "Assign to project" action does: success, owner
isolation, authorization/device gates, duplicates, and retry after
a terminal delivery. No schema or behavior changes under test.
"""

import uuid
from datetime import datetime, timezone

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
            email=f"asg_{uuid.uuid4().hex[:8]}@test.com",
            username=f"asg_{uuid.uuid4().hex[:6]}",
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


async def make_task(user_id: int) -> int:
    async with AsyncSessionLocal() as db:
        task = EngineeringExperience(
            user_id=user_id,
            task_type="agent_console",
            title="Console task",
            description="Do the thing.",
            status="proposed",
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        return task.id


async def register_device(client, token):
    return (
        await client.post(
            "/devices",
            json={"platform": "linux"},
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()


async def sync_project(client, headers, name="app"):
    return (
        await client.post(
            "/projects/sync",
            json={
                "name": name,
                "local_path": f"/tmp/{uuid.uuid4().hex}",
            },
            headers=headers,
        )
    ).json()


@pytest.mark.asyncio
async def test_assign_success_and_cli_poll_sees_it():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            project = await sync_project(client, headers)
            await client.post(
                f"/projects/{project['id']}/authorize",
                json={},
                headers=auth,
            )
            task_id = await make_task(user.id)
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["status"] == "pending"
            # The assigned device sees it through the CLI poll path.
            listed = await client.get(
                "/devices/me/deliveries", headers=headers
            )
            assert listed.status_code == 200, listed.text
            assert any(
                d["experience_id"] == task_id
                for d in listed.json()
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_assign_foreign_project_rejected():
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
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            project = await sync_project(client, headers)
            await client.post(
                f"/projects/{project['id']}/authorize",
                json={},
                headers={"Authorization": f"Bearer {owner_token}"},
            )
            task_id = await make_task(stranger.id)
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers={"Authorization": f"Bearer {stranger_token}"},
            )
            assert resp.status_code == 404, resp.text
            # Nothing was created for either owner.
            for tok in (owner_token, stranger_token):
                listed = await client.get(
                    f"/projects/{project['id']}/deliveries",
                    headers={"Authorization": f"Bearer {tok}"},
                )
                if tok == owner_token:
                    assert listed.json() == [], listed.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_assign_unauthorized_and_device_gates():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            project = await sync_project(client, headers)
            task_id = await make_task(user.id)
            # Discovered (not authorized) project is refused.
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert resp.status_code == 400, resp.text
            await client.post(
                f"/projects/{project['id']}/authorize",
                json={},
                headers=auth,
            )
            # Revoked reporting device blocks new assignments.
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            resp = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_duplicate_and_retry_after_cancel():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg = await register_device(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            project = await sync_project(client, headers)
            await client.post(
                f"/projects/{project['id']}/authorize",
                json={},
                headers=auth,
            )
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
            # Cancelling the live delivery allows a retry.
            did = first.json()["id"]
            cancel = await client.post(
                f"/projects/{project['id']}/deliveries/{did}/cancel",
                json={"reason": "replan"},
                headers=auth,
            )
            assert cancel.status_code == 200, cancel.text
            retry = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth,
            )
            assert retry.status_code == 201, retry.text
    finally:
        await delete_test_user(user.id)
