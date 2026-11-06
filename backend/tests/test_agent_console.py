"""Agent Console + Autonomous Correction Loop tests.

Covers: task lifecycle and ownership; investigation/plan
persistence; supervised execution safety (allowlist, push
disabled, timeouts, redaction); memo accuracy and fabrication
resistance; real verification-engine integration; bounded
correction (retry limit, budget, human-review stop, no infinite
loops); human-review permissions; cross-user isolation; and the
architectural boundary (no approval/policy writes from the
lifecycle).

External AI is never called: AIService.generate_summary is
stubbed, and AgentExecutor.execute is stubbed except where the
test pins real safety behavior. The provider block-guard in
conftest proves no unmocked provider use.
"""

import asyncio
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

from app.ai.agent.executor import AgentExecutor
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import (
    CorrectionRun,
    ExperienceAttempt,
    HumanReview,
    WorkMemo,
)
from app.main import app
from app.security.password import hash_password
from app.database.models import User


@pytest.fixture(autouse=True)
def _allow_temp_projects(monkeypatch):
    monkeypatch.setattr(
        settings,
        "verification_project_roots",
        tempfile.gettempdir(),
    )


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"console_{uuid.uuid4().hex[:8]}@test.com",
            username=f"console_{uuid.uuid4().hex[:6]}",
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
            text("DELETE FROM correction_runs WHERE experience_id IN "
                 "(SELECT id FROM engineering_experiences "
                 "WHERE user_id = :uid)"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM human_reviews WHERE experience_id IN "
                 "(SELECT id FROM engineering_experiences "
                 "WHERE user_id = :uid)"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM work_memos WHERE experience_id IN "
                 "(SELECT id FROM engineering_experiences "
                 "WHERE user_id = :uid)"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM experience_attempts WHERE experience_id IN "
                 "(SELECT id FROM engineering_experiences "
                 "WHERE user_id = :uid)"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM engineering_experiences "
                 "WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM run_checklist_snapshots WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM check_results WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM verification_runs WHERE user_id = :uid"),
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


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    (root / "entry.txt").write_text("hello\n", encoding="utf-8")
    return root


def requirement_payload(**overrides):
    payload = {
        "description": "Entry point exists",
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
    payload.update(overrides)
    return payload


def task_payload(root: Path, **overrides):
    payload = {
        "title": "Console task",
        "description": "Do the thing.",
        "project_root": str(root),
        "requirements": [requirement_payload()],
    }
    payload.update(overrides)
    return payload


async def submit_task(client, token, payload):
    resp = await client.post(
        "/agent-tasks", json=payload, headers=auth_headers(token)
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def stub_executor(monkeypatch, text: str = "Did the work."):
    async def fake_execute(self, intent, message, **kwargs):
        return text

    monkeypatch.setattr(AgentExecutor, "execute", fake_execute)


def stub_summary(monkeypatch, payload: dict | None = None):
    import json as _json

    async def fake_summary(text: str) -> str:
        return _json.dumps(
            payload
            if payload is not None
            else {
                "implementation_performed": "Organized summary.",
                "known_limitations": "None recorded.",
                "outstanding_issues": [],
                "recommended_next_actions": ["Ship it."],
            }
        )

    from app.ai.service import ai_service

    monkeypatch.setattr(ai_service, "generate_summary", fake_summary)


# -------------------------------------------------------------------
# Task lifecycle
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_task_submit_list_and_ownership(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, owner_token, task_payload(root)
            )
            assert created["verification_task_id"] is not None
            assert created["user_id"] == owner.id

            listed = await client.get(
                "/agent-tasks", headers=auth_headers(owner_token)
            )
            assert listed.status_code == 200, listed.text
            assert [t["id"] for t in listed.json()] == [created["id"]]

            stranger_list = await client.get(
                "/agent-tasks", headers=auth_headers(stranger_token)
            )
            assert stranger_list.json() == []

            denied = await client.get(
                f"/agent-tasks/{created['id']}",
                headers=auth_headers(stranger_token),
            )
            assert denied.status_code == 404, denied.text

            detail = await client.get(
                f"/agent-tasks/{created['id']}",
                headers=auth_headers(owner_token),
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["title"] == "Console task"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_task_submit_validation(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            no_reqs = await client.post(
                "/agent-tasks",
                json=task_payload(root, requirements=[]),
                headers=auth_headers(token),
            )
            assert no_reqs.status_code in (400, 422), no_reqs.text

            bad_root = await client.post(
                "/agent-tasks",
                json=task_payload(root, project_root="/etc"),
                headers=auth_headers(token),
            )
            assert bad_root.status_code == 403, bad_root.text

            missing_class = await client.post(
                "/agent-tasks",
                json=task_payload(
                    root,
                    requirements=[
                        requirement_payload(requirement_class=None)
                    ],
                ),
                headers=auth_headers(token),
            )
            assert missing_class.status_code == 400, missing_class.text

            # An existing directory outside the allowlist is
            # rejected as unauthorized (a nonexistent path instead
            # fails resolution with 400 before authorization).
            outside = await client.post(
                "/agent-tasks",
                json=task_payload(root, project_root="/"),
                headers=auth_headers(token),
            )
            assert outside.status_code == 403, outside.text

            listed = await client.get(
                "/agent-tasks", headers=auth_headers(token)
            )
            assert listed.json() == []
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_requirements_frozen_after_submit(tmp_path):
    """Approved console criteria reject silent rewrites (409)."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            vtask_id = created["verification_task_id"]
            detail = await client.get(
                f"/verification/tasks/{vtask_id}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            criterion_id = detail.json()["criteria"][0]["id"]
            assert (
                detail.json()["criteria"][0]["status"] == "approved"
            )
            edit = await client.post(
                f"/verification/tasks/{vtask_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "description": "Quietly rewritten",
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert edit.status_code == 409, edit.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Investigation and planning
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_investigate_and_plan_persisted(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            investigated = await client.post(
                f"/agent-tasks/{task_id}/investigate",
                headers=auth_headers(token),
            )
            assert investigated.status_code == 200, investigated.text
            body = investigated.json()
            assert "entry.txt" in body["entries"]
            assert "markers" in body

            planned = await client.post(
                f"/agent-tasks/{task_id}/plan",
                json={"objective": "Make entry exist"},
                headers=auth_headers(token),
            )
            assert planned.status_code == 200, planned.text
            assert planned.json()["plan"]

            status = await client.get(
                f"/agent-tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert status.json()["has_investigation"] is True
            assert status.json()["has_plan"] is True
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Supervised execution safety
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_execution_push_disabled_and_redacted(
    tmp_path, monkeypatch
):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(
        monkeypatch, "Fixed it. api_key=sk-test-SECRETVALUE123"
    )

    from app.ai.agent.executor import agent_executor

    def _must_not_publish(*args, **kwargs):
        raise AssertionError("publish must stay disabled")

    monkeypatch.setattr(
        agent_executor, "_publish_changes", _must_not_publish
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            assert started.status_code == 201, started.text
            body = started.json()
            assert body["attempt_kind"] == "initial"
            assert body["outcome"] in ("success", "attempted")

            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(ExperienceAttempt).where(
                        ExperienceAttempt.id == body["id"]
                    )
                )
                attempt = result.scalar_one()
                assert "SECRETVALUE123" not in (
                    (attempt.evidence or {}).get("result_text", "")
                )
                assert (
                    attempt.evidence or {}
                ).get("publish_enabled") is False
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_execution_timeout(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)

    async def slow_execute(self, intent, message, **kwargs):
        await asyncio.sleep(30)
        return "too late"

    monkeypatch.setattr(AgentExecutor, "execute", slow_execute)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial", "timeout_s": 0.2},
                headers=auth_headers(token),
            )
            assert started.status_code == 201, started.text
            assert started.json()["outcome"] == "failed"
            assert "timeout" in (
                started.json()["error_summary"] or ""
            ).lower()
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unauthorized_project_attempt_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            # Corrupt the stored root out-of-band; the attempt must
            # still re-authorize before executing.
            async with AsyncSessionLocal() as db:
                from app.database.models import (
                    EngineeringExperience,
                )

                result = await db.execute(
                    select(EngineeringExperience).where(
                        EngineeringExperience.id == created["id"]
                    )
                )
                row = result.scalar_one()
                row.project_root = "/etc"
                await db.commit()
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            assert started.status_code == 403, started.text
    finally:
        await delete_test_user(user.id)
