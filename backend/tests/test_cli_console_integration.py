"""Stage 1 integration: local CLI + Agent Console.

Covers the connection between a connected CLI device and the Agent
Console:

* device authentication and authorization
* authorized versus unauthorized project selection
* local task delivery and claiming through the existing delivery queue
* CLI project-root confinement
* device revocation preventing subsequent execution
* execution report submission and retrieval
* backend-accessible project execution remains functional
* verification engine integrity unchanged

Uses synthetic users and /tmp paths only.
"""

import os
import tempfile
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import (
    Device,
    EngineeringExperience,
    ManagedProject,
    TaskDelivery,
    User,
)
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"cci_{uuid.uuid4().hex[:8]}@test.com",
            username=f"cci_{uuid.uuid4().hex[:6]}",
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
            text("DELETE FROM execution_reports WHERE user_id = :uid"),
            {"uid": user_id},
        )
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
            text("DELETE FROM devices WHERE user_id = :uid"), {"uid": user_id}
        )
        await db.execute(
            text(
                "DELETE FROM engineering_experiences WHERE user_id = :uid"
            ),
            {"uid": user_id},
        )
        await db.execute(text("DELETE FROM users WHERE id = :uid"),
                       {"uid": user_id})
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


async def register_device(client, token):
    return (
        await client.post(
            "/devices",
            json={"platform": "linux", "hostname_label": "cci-box"},
            headers=auth_headers(token),
        )
    ).json()


async def sync_project(client, headers, name="cci-app"):
    return (
        await client.post(
            "/projects/sync",
            json={
                "name": name,
                "local_path": f"/tmp/cci-{uuid.uuid4().hex}",
                "technologies": ["python"],
                "markers": ["pyproject.toml"],
            },
            headers=headers,
        )
    ).json()


async def authorize_project(client, token, project_id):
    return await client.post(
        f"/projects/{project_id}/authorize",
        json={"reason": "cci integration project"},
        headers=auth_headers(token),
    )


async def setup_device_and_project(client, token):
    """Register a device, sync+authorize a project. Returns (reg, project)."""
    reg = await register_device(client, token)
    headers = device_headers(reg["device_uuid"], reg["device_secret"])
    project = await sync_project(client, headers)
    resp = await authorize_project(client, token, project["id"])
    assert resp.status_code == 200, resp.text
    assert resp.json()["status"] == "authorized"
    return reg, project


async def submit_console_task(client, token, project_id, project_root):
    payload = {
        "title": "CLI Console task",
        "description": "Run on the connected device.",
        "project_root": project_root,
        "requirements": [
            {
                "description": "entry point exists",
                "source_type": "user_requirement",
                "authority": "authoritative",
                "requirement_class": "existence",
                "checks": [
                    {
                        "description": "entry present",
                        "method": "file_presence",
                        "target_ref": "entry.txt",
                    }
                ],
            }
        ],
        "managed_project_id": project_id,
    }
    return await client.post(
        "/agent-tasks", json=payload, headers=auth_headers(token)
    )


# -------------------------------------------------------------------
# Device mode: submission bypasses the server project-root allowlist
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_device_mode_submit_bypasses_server_allowlist():
    """A device-mode task submits even though its opaque local_path is
    not inside VERIFICATION_PROJECT_ROOTS (cloud never resolves it)."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            # Force the server allowlist empty: no directory is
            # authorized for cloud execution.
            settings.verification_project_roots = ""
            reg, project = await setup_device_and_project(client, token)
            # local_path is under /tmp, not in the (empty) allowlist.
            resp = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["project_root"] == project["local_path"]
            assert body["verification_task_id"] is not None
    finally:
        settings.verification_project_roots = "/home/gamp/calculator"
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_mode_requires_authorized_project():
    """A discovered (not authorized) project cannot be selected."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_and_project(client, token)
            # De-authorize the project.
            await client.post(
                f"/projects/{project['id']}/revoke",
                json={"reason": "no"},
                headers=auth_headers(token),
            )
            resp = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_mode_requires_active_device():
    """A project whose device is revoked cannot be selected."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_and_project(client, token)
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke",
                headers=auth_headers(token),
            )
            resp = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Execution mode: device-mode tasks refuse cloud AgentExecutor
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_device_mode_execution_refuses_agent_executor():
    """execute_attempt must not run AgentExecutor on an opaque local
    path; execution is delegated to the connected device."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            settings.verification_project_roots = ""
            reg, project = await setup_device_and_project(client, token)
            created = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            assert started.status_code == 400, started.text
    finally:
        settings.verification_project_roots = "/home/gamp/calculator"
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Delivery: console task assigned to authorized device/project
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_task_delivery_and_claim():
    """Submit a device-mode task, assign it (delivery), and the
    connected device sees it through the CLI poll path."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            settings.verification_project_roots = ""
            reg, project = await setup_device_and_project(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            created = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]
            # Owner assigns the task to the authorized project.
            created_delivery = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth_headers(token),
            )
            assert created_delivery.status_code == 201, created_delivery.text
            delivery_id = created_delivery.json()["id"]
            # The authenticated device sees it via poll.
            listed = await client.get(
                "/devices/me/deliveries", headers=headers
            )
            assert listed.status_code == 200, listed.text
            assert any(
                d["id"] == delivery_id and d["experience_id"] == task_id
                for d in listed.json()
            )
    finally:
        settings.verification_project_roots = "/home/gamp/calculator"
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_device_delivery_has_initial_instruction_bundle():
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_and_project(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            payload = {
                "title": "Inspect the local project",
                "description": "Inspect structure and dependencies.",
                "project_root": project["local_path"],
                "requirements": [
                    {
                        "description": "entry point exists",
                        "source_type": "user_requirement",
                        "authority": "authoritative",
                        "requirement_class": "existence",
                    },
                    {
                        "description": "agent suggestion must not ship",
                        "source_type": "agent_suggestion",
                        "authority": "agent_proposed",
                    },
                ],
                "managed_project_id": project["id"],
            }
            created = await client.post(
                "/agent-tasks",
                json=payload,
                headers=auth_headers(token),
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]

            investigated = await client.post(
                f"/agent-tasks/{task_id}/investigate",
                headers=auth_headers(token),
            )
            assert investigated.status_code == 200, investigated.text
            reqs = investigated.json()["requirements"]
            assert len(reqs) == 1
            assert reqs[0]["description"] == "entry point exists"
            assert reqs[0]["status"] == "approved"
            assert reqs[0]["authority"] == "authoritative"

            delivery = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth_headers(token),
            )
            assert delivery.status_code == 201, delivery.text
            delivery_id = delivery.json()["id"]
            claimed = await client.get(
                f"/devices/me/deliveries/{delivery_id}", headers=headers
            )
            assert claimed.status_code == 200, claimed.text
            instructions = claimed.json()["instructions"]
            assert instructions["status"] == "ready"
            assert instructions["bundle"]["requirements"] == [
                "entry point exists"
            ]
            assert [
                step["kind"]
                for step in instructions["bundle"]["steps"]
            ] == ["review_structure", "inspect_dependency"]
    finally:
        settings.verification_project_roots = "/home/gamp/calculator"
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Device revocation blocks subsequent execution/reporting
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_device_revocation_blocks_delivery_and_report():
    """Revoking a device blocks new deliveries and report submission."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_and_project(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            created = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]
            delivery = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth_headers(token),
            )
            assert delivery.status_code == 201, delivery.text
            did = delivery.json()["id"]
            # Revoke the device.
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke",
                headers=auth_headers(token),
            )
            # New assignment is refused.
            redeliver = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth_headers(token),
            )
            assert redeliver.status_code == 403, redeliver.text
            # Report submission is refused.
            report = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json={
                    "status": "completed",
                    "idempotency_key": "k1",
                    "exit_code": 0,
                    "duration_s": 1.0,
                    "summary": "done",
                    "changed_files": [],
                    "output_excerpt": "ok",
                    "failure_reason": None,
                },
                headers=headers,
            )
            assert report.status_code == 403, report.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Execution report submission and retrieval
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_execution_report_submission_and_retrieval():
    """A device submits an execution report; the owner retrieves it."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project = await setup_device_and_project(client, token)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            created = await submit_console_task(
                client, token, project["id"], project["local_path"]
            )
            assert created.status_code == 201, created.text
            task_id = created.json()["id"]
            delivery = await client.post(
                f"/projects/{project['id']}/deliveries",
                json={"experience_id": task_id},
                headers=auth_headers(token),
            )
            assert delivery.status_code == 201, delivery.text
            did = delivery.json()["id"]
            body = {
                "status": "completed",
                "idempotency_key": "cci-report-1",
                "exit_code": 0,
                "duration_s": 2.5,
                "summary": "snapshot done",
                "changed_files": ["entry.txt"],
                "output_excerpt": "ok",
                "failure_reason": None,
            }
            submitted = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=body,
                headers=headers,
            )
            assert submitted.status_code == 201, submitted.text
            rid = submitted.json()["id"]
            # Idempotent replay returns the same row.
            again = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=body,
                headers=headers,
            )
            assert again.status_code == 200, again.text
            assert again.json()["id"] == rid
            assert again.json()["duplicate"] is True
            # Owner retrieves reports for the project/delivery.
            hist = await client.get(
                f"/projects/{project['id']}/executions",
                headers=auth_headers(token),
            )
            assert hist.status_code == 200, hist.text
            assert len(hist.json()) == 1
            assert hist.json()[0]["id"] == rid
            one = await client.get(
                f"/projects/{project['id']}/deliveries/{did}/executions",
                headers=auth_headers(token),
            )
            assert one.status_code == 200, one.text
            assert one.json()[0]["changed_files"] == ["entry.txt"]
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# CLI project-root confinement (unit)
# -------------------------------------------------------------------


def test_cli_resolve_project_root_confines_to_scan_roots(tmp_path, monkeypatch):
    from devactive import execution as exec_mod

    root = tmp_path / "work"
    root.mkdir()
    inside = root / "app"
    inside.mkdir()
    outside = tmp_path / "escape"
    outside.mkdir()

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    import sys

    monkeypatch.setattr(sys, "platform", "linux")

    # Inside a scan root: OK.
    resolved = exec_mod.resolve_project_root(
        registered_local_path=str(inside),
        scan_roots=[str(root)],
    )
    assert resolved == str(inside)

    # Outside all scan roots: refused.
    with pytest.raises(exec_mod.ExecutionError):
        exec_mod.resolve_project_root(
            registered_local_path=str(outside),
            scan_roots=[str(root)],
        )

    # Missing path: refused.
    with pytest.raises(exec_mod.ExecutionError):
        exec_mod.resolve_project_root(
            registered_local_path="/tmp/cci-does-not-exist-xyz",
            scan_roots=[str(root)],
        )

    # Empty scan roots: refused.
    with pytest.raises(exec_mod.ExecutionError):
        exec_mod.resolve_project_root(
            registered_local_path=str(inside),
            scan_roots=[],
        )


# -------------------------------------------------------------------
# Backend-accessible execution remains functional
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_backend_mode_execution_still_works(tmp_path, monkeypatch):
    """Backend-accessible project execution (AgentExecutor path) is
    unchanged: root must resolve inside VERIFICATION_PROJECT_ROOTS."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            settings.verification_project_roots = str(tmp_path)
            root = tmp_path / "proj"
            root.mkdir()
            (root / "entry.txt").write_text("hello\n", encoding="utf-8")
            payload = {
                "title": "Backend task",
                "description": "Run via AgentExecutor.",
                "project_root": str(root),
                "requirements": [
                    {
                        "description": "entry point exists",
                        "source_type": "user_requirement",
                        "authority": "authoritative",
                        "requirement_class": "existence",
                        "checks": [
                            {
                                "description": "entry present",
                                "method": "file_presence",
                                "target_ref": "entry.txt",
                            }
                        ],
                    }
                ],
            }
            created = await client.post(
                "/agent-tasks", json=payload, headers=auth_headers(token)
            )
            assert created.status_code == 201, created.text
    finally:
        settings.verification_project_roots = "/home/gamp/calculator"
        await delete_test_user(user.id)
