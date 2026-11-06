"""Project-root authorization tests (Stage 2 hardening).

Directory existence is not authorization. Runs are allowed only
inside server-registered roots (settings.verification_project_roots).
Covers allowed/denied roots, cross-user behavior, arbitrary existing
directories, the default root, and missing/invalid associations.

Fixtures use synthetic temp directories only — never real system or
server directories, and response bodies are asserted without echoing
filesystem contents.
"""

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"roots_{uuid.uuid4().hex[:8]}@test.com",
            username=f"roots_{uuid.uuid4().hex[:6]}",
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
                "DELETE FROM check_results WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM verification_runs WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM verification_checks WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM acceptance_criteria WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM verification_tasks WHERE user_id = :uid"),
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


async def make_task(client, token) -> int:
    resp = await client.post(
        "/verification/tasks",
        json={
            "title": "Root auth task",
            "criteria": [
                {
                    "description": "entry exists",
                    "source_type": "user_requirement",
                    "authority": "authoritative",
                    "checks": [
                        {
                            "description": "entry present",
                            "method": "file_presence",
                            "target_ref": "entry.txt",
                        }
                    ],
                }
            ],
        },
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


@pytest.fixture()
def isolated_roots(monkeypatch, tmp_path):
    """Start each test with an empty allowlist; return a setter."""
    monkeypatch.setattr(
        settings, "verification_project_roots", ""
    )

    def _allow(*roots: Path) -> None:
        monkeypatch.setattr(
            settings,
            "verification_project_roots",
            ",".join(str(r) for r in roots),
        )

    return _allow


@pytest.mark.asyncio
async def test_authorized_root_allows_run(isolated_roots, tmp_path):
    await engine.dispose()
    project = tmp_path / "proj"
    project.mkdir()
    (project / "entry.txt").write_text("hello\n", encoding="utf-8")
    isolated_roots(project)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await make_task(client, token)
            resp = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(project)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["results"][0]["status"] == "pass"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_arbitrary_existing_directory_rejected(
    isolated_roots, tmp_path
):
    await engine.dispose()
    allowed = tmp_path / "allowed"
    allowed.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "entry.txt").write_text("hello\n", encoding="utf-8")
    isolated_roots(allowed)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await make_task(client, token)
            resp = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(outside)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 403, resp.text
            # No run row may be recorded for a rejected root.
            listed = await client.get(
                f"/verification/tasks/{task_id}/runs",
                headers=auth_headers(token),
            )
            assert listed.status_code == 200, listed.text
            assert listed.json() == []
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unconfigured_allowlist_rejects_everything(
    isolated_roots, tmp_path
):
    await engine.dispose()
    project = tmp_path / "proj"
    project.mkdir()
    (project / "entry.txt").write_text("hello\n", encoding="utf-8")
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await make_task(client, token)
            resp = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(project)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_default_root_follows_allowlist(
    isolated_roots, tmp_path, monkeypatch
):
    await engine.dispose()
    monkeypatch.chdir(tmp_path)
    (tmp_path / "entry.txt").write_text("hello\n", encoding="utf-8")
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await make_task(client, token)
            # Default root (server cwd) is not registered.
            denied = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={},
                headers=auth_headers(token),
            )
            assert denied.status_code == 403, denied.text
            # Registering the cwd authorizes the default root.
            isolated_roots(tmp_path)
            allowed = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={},
                headers=auth_headers(token),
            )
            assert allowed.status_code == 201, allowed.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_cross_user_project_access(isolated_roots, tmp_path):
    await engine.dispose()
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "entry.txt").write_text("hello\n", encoding="utf-8")
    isolated_roots(shared)
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await make_task(client, owner_token)
            # Another user cannot run the owner's task, even in a
            # shared authorized directory.
            denied = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(shared)},
                headers=auth_headers(stranger_token),
            )
            assert denied.status_code == 403, denied.text
            # The stranger's own task on the same directory works.
            own_task = await make_task(client, stranger_token)
            allowed = await client.post(
                f"/verification/tasks/{own_task}/runs",
                json={"project_root": str(shared)},
                headers=auth_headers(stranger_token),
            )
            assert allowed.status_code == 201, allowed.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_missing_or_invalid_project_association(
    isolated_roots, tmp_path
):
    await engine.dispose()
    project = tmp_path / "proj"
    project.mkdir()
    (project / "entry.txt").write_text("hello\n", encoding="utf-8")
    isolated_roots(project)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await make_task(client, token)
            missing = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(project / "nope")},
                headers=auth_headers(token),
            )
            assert missing.status_code == 400, missing.text
            not_a_dir = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(project / "entry.txt")},
                headers=auth_headers(token),
            )
            assert not_a_dir.status_code == 400, not_a_dir.text
    finally:
        await delete_test_user(user.id)
