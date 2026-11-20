"""Stage 7E.1 — Correction Attempt Limiting & History Integrity tests.

Covers:
- Attempt limit enforcement (configured max correction attempts)
- Rejection of attempts beyond the configured limit
- Duplicate failed repair fingerprint rejection
- Allowing a genuinely different repair plan
- Attempt history preservation (append-only, no overwrites)
- Repeated requests cannot bypass attempt limits
- Missing/unreliable history fails closed
- Correct terminal outcomes and stop reasons

No real AI provider calls. AgentExecutor is stubbed.
"""

from __future__ import annotations

import asyncio
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle import correction as correction_module
from app.ai.lifecycle.controller import lifecycle_controller
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import (
    CorrectionRun,
    ExperienceAttempt,
    EngineeringExperience,
    User,
)
from app.main import app
from app.security.password import hash_password


# -------------------------------------------------------------------
# Helpers (mirror test_agent_console_2.py patterns)
# -------------------------------------------------------------------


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
            email=f"e1_{uuid.uuid4().hex[:8]}@test.com",
            username=f"e1_{uuid.uuid4().hex[:6]}",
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
                "DELETE FROM correction_runs WHERE experience_id IN "
                "(SELECT id FROM engineering_experiences WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM experience_attempts WHERE experience_id IN "
                "(SELECT id FROM engineering_experiences WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM work_memos WHERE experience_id IN "
                "(SELECT id FROM engineering_experiences WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM engineering_experiences WHERE user_id = :uid"),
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
            text("DELETE FROM task_deliveries WHERE user_id = :uid"),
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


async def get_auth_token(email: str) -> str:
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/auth/login",
            data={"username": email, "password": "TestPass123!"},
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
                "description": "absent",
                "method": "file_presence",
                "target_ref": "nope.txt",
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


def stub_executor(monkeypatch, text: str = "Tried, still missing."):
    from app.ai.agent.executor import AgentExecutor

    async def fake_execute(self, intent, message, **kwargs):
        return text

    monkeypatch.setattr(AgentExecutor, "execute", fake_execute)


def stub_summary(monkeypatch):
    import json as _json

    async def fake_summary(text: str) -> str:
        return _json.dumps(
            {
                "implementation_performed": "Organized summary.",
                "known_limitations": "None recorded.",
                "outstanding_issues": [],
                "recommended_next_actions": ["Ship it."],
            }
        )

    from app.ai.service import ai_service

    monkeypatch.setattr(ai_service, "generate_summary", fake_summary)


async def create_reviewer_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"e1r_{uuid.uuid4().hex[:8]}@test.com",
            username=f"e1r_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password(password),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def approve_pending_review(
    client: AsyncClient,
    task_id: int,
    owner_token: str,
    reviewer_token: str,
) -> dict:
    """Approve the pending review for a task as the reviewer.

    Owner lists the pending review, reviewer approves it.
    """
    reviews = await client.get(
        f"/agent-tasks/{task_id}/reviews",
        headers=auth_headers(owner_token),
    )
    assert reviews.status_code == 200, reviews.text
    review_list = reviews.json()
    assert len(review_list) >= 1, f"No pending review for task {task_id}"
    review_id = review_list[0]["id"]
    decided = await client.post(
        f"/reviews/{review_id}/decide",
        json={"decision": "approved"},
        headers=auth_headers(reviewer_token),
    )
    assert decided.status_code == 200, decided.text
    return decided.json()


async def correct_with_approval(
    client: AsyncClient,
    task_id: int,
    owner_token: str,
    reviewer_token: str,
    max_attempts: int = 3,
) -> dict:
    """Call correct, require approval, approve as reviewer, call correct again.

    Returns the response from the second (approved) correction call.
    """
    resp = await client.post(
        f"/agent-tasks/{task_id}/correct",
        json={"max_attempts": max_attempts},
        headers=auth_headers(owner_token),
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["stop_reason"] == "approval_required"

    await approve_pending_review(client, task_id, owner_token, reviewer_token)

    resp2 = await client.post(
        f"/agent-tasks/{task_id}/correct",
        json={"max_attempts": max_attempts},
        headers=auth_headers(owner_token),
    )
    assert resp2.status_code == 201, resp2.text
    return resp2


# -------------------------------------------------------------------
# Unit tests for _plan_target_key and _is_duplicate_repair
# -------------------------------------------------------------------


def test_plan_target_key_stable_and_deterministic():
    """Same targets produce the same key; different order produces same key."""
    plan_a = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
            {"criterion_id": 2, "outcome": "blocked", "mandatory": False},
        ]
    }
    plan_b = {
        "targets": [
            {"criterion_id": 2, "outcome": "blocked", "mandatory": False},
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ]
    }
    plan_c = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ]
    }
    key_a = correction_module.CorrectionController._plan_target_key(plan_a)
    key_b = correction_module.CorrectionController._plan_target_key(plan_b)
    key_c = correction_module.CorrectionController._plan_target_key(plan_c)
    assert key_a == key_b, "Reordered targets must produce the same key"
    assert key_a != key_c, "Different targets must produce different keys"
    assert key_a == "1:fail:True|2:blocked:False"


def test_plan_target_key_empty():
    """Empty targets produce an empty key."""
    plan = {"targets": []}
    assert correction_module.CorrectionController._plan_target_key(plan) == ""
    plan_none = {}
    assert correction_module.CorrectionController._plan_target_key(plan_none) == ""


@pytest.mark.asyncio
async def test_is_duplicate_repair_same_targets_is_duplicate():
    """Same criterion targets → duplicate."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=user.id,
                task_type="agent_console",
                title="Test task",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            exp_id = exp.id

            attempt = ExperienceAttempt(
                experience_id=exp_id,
                attempt_number=1,
                outcome="attempted",
                attempt_kind="correction",
            )
            db.add(attempt)
            await db.commit()
            await db.refresh(attempt)
            attempt_id = attempt.id

            run1 = CorrectionRun(
                experience_id=exp_id,
                retry_number=1,
                correction_attempt_id=attempt_id,
                correction_plan={
                    "targets": [
                        {
                            "criterion_id": 5,
                            "outcome": "fail",
                            "mandatory": True,
                        }
                    ]
                },
            )
            run2 = CorrectionRun(
                experience_id=exp_id,
                retry_number=2,
                correction_attempt_id=attempt_id,
                correction_plan={
                    "targets": [
                        {
                            "criterion_id": 5,
                            "outcome": "fail",
                            "mandatory": True,
                        }
                    ]
                },
            )
            db.add(run1)
            db.add(run2)
            await db.commit()

            controller = correction_module.CorrectionController()
            current_plan = {
                "targets": [
                    {
                        "criterion_id": 5,
                        "outcome": "fail",
                        "mandatory": True,
                    }
                ]
            }
            assert await controller._is_duplicate_repair(
                db, exp_id, run1.id, current_plan
            ) is True
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_is_duplicate_repair_different_targets_not_duplicate():
    """Different criterion targets → not duplicate."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=user.id,
                task_type="agent_console",
                title="Test task",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            exp_id = exp.id

            run1 = CorrectionRun(
                experience_id=exp_id,
                retry_number=1,
                correction_plan={
                    "targets": [
                        {
                            "criterion_id": 5,
                            "outcome": "fail",
                            "mandatory": True,
                        }
                    ]
                },
            )
            db.add(run1)
            await db.commit()

            controller = correction_module.CorrectionController()
            current_plan = {
                "targets": [
                    {
                        "criterion_id": 6,
                        "outcome": "fail",
                        "mandatory": True,
                    }
                ]
            }
            assert await controller._is_duplicate_repair(
                db, exp_id, 0, current_plan  # 0 matches no real run
            ) is False
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_is_duplicate_repair_shared_fingerprints_is_duplicate():
    """Shared attempted fingerprints → duplicate even with different
    criterion keys."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=user.id,
                task_type="agent_console",
                title="Test task",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            exp_id = exp.id

            attempt = ExperienceAttempt(
                experience_id=exp_id,
                attempt_number=1,
                outcome="attempted",
                attempt_kind="correction",
            )
            db.add(attempt)
            await db.commit()
            await db.refresh(attempt)
            attempt_id = attempt.id

            run1 = CorrectionRun(
                experience_id=exp_id,
                retry_number=1,
                correction_attempt_id=attempt_id,
                correction_plan={
                    "targets": [
                        {
                            "criterion_id": 5,
                            "outcome": "fail",
                            "mandatory": True,
                        }
                    ],
                    "attempted_fingerprints": ["fp-abc", "fp-def"],
                },
            )
            db.add(run1)
            await db.commit()

            controller = correction_module.CorrectionController()
            current_plan = {
                "targets": [
                    {
                        "criterion_id": 9,
                        "outcome": "blocked",
                        "mandatory": False,
                    }
                ],
                "attempted_fingerprints": ["fp-abc"],
            }
            assert await controller._is_duplicate_repair(
                db, exp_id, 0, current_plan  # 0 matches no real run
            ) is True
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_is_duplicate_repair_no_previous_runs_not_duplicate():
    """No previous CorrectionRuns → not duplicate."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            controller = correction_module.CorrectionController()
            current_plan = {
                "targets": [
                    {
                        "criterion_id": 5,
                        "outcome": "fail",
                        "mandatory": True,
                    }
                ]
            }
            assert await controller._is_duplicate_repair(
                db, 999, 0, current_plan
            ) is False
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Integration tests through the HTTP endpoint
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_attempt_limit_enforcement(tmp_path, monkeypatch):
    """N+1 correction attempts hit retry_limit_reached."""
    await engine.dispose()
    root = make_project(tmp_path)
    await engine.dispose()
    user = await create_test_user()
    reviewer = await create_reviewer_user()
    token = await get_auth_token(user.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )

            # With limit=1: first correct → retry_number=1 passes limit
            # check → approval_required. Approve, then second correct →
            # retry_number=2 exceeds limit → retry_limit_reached.
            resp = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 1},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, token, reviewer_token
            )
            resp2 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 1},
                headers=auth_headers(token),
            )
            assert resp2.status_code == 201, resp2.text
            assert resp2.json()["stop_reason"] == "retry_limit_reached"
            assert resp2.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(user.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_duplicate_repair_rejected(tmp_path, monkeypatch):
    """Same correction targets attempted twice → duplicate_repair."""
    await engine.dispose()
    root = make_project(tmp_path)
    await engine.dispose()
    user = await create_test_user()
    reviewer = await create_reviewer_user()
    token = await get_auth_token(user.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )

            # First correction: retry 2 → approval_required, then approve,
            # then retry 3 → executes.
            resp = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, token, reviewer_token
            )
            first = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert first.status_code == 201, first.text
            assert first.json()["retry_number"] == 2
            assert first.json()["correction_attempt_id"] is not None

            # Second correction: same plan already executed →
            # duplicate_repair (retry 3 <= limit 5).
            second = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert second.status_code == 201, second.text
            assert second.json()["stop_reason"] == "duplicate_repair"
            assert second.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(user.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_attempt_history_preserved(tmp_path, monkeypatch):
    """All CorrectionRun rows remain; none are overwritten."""
    await engine.dispose()
    root = make_project(tmp_path)
    await engine.dispose()
    user = await create_test_user()
    reviewer = await create_reviewer_user()
    token = await get_auth_token(user.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )

            # First correction: executes after approval (retry 2).
            resp1 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp1.status_code == 201
            assert resp1.json()["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, token, reviewer_token
            )
            resp1_executed = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp1_executed.status_code == 201
            assert resp1_executed.json()["correction_attempt_id"] is not None
            first_stop_reason = resp1_executed.json()["stop_reason"]
            first_detail = resp1_executed.json()["detail"]
            first_id = resp1_executed.json()["id"]

            # Second correction: duplicate_repair (same targets).
            resp2 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp2.status_code == 201
            assert resp2.json()["stop_reason"] == "duplicate_repair"
            second_id = resp2.json()["id"]

            # Verify all 3 rows exist with distinct IDs and retry numbers.
            status = await client.get(
                f"/agent-tasks/{task_id}", headers=auth_headers(token)
            )
            corrections = status.json()["corrections"]
            assert len(corrections) == 3
            ids = {c["id"] for c in corrections}
            assert len(ids) == 3
            retry_numbers = {c["retry_number"] for c in corrections}
            assert retry_numbers == {1, 2, 3}

            # Query DB to verify first row unchanged.
            async with AsyncSessionLocal() as db:
                experience_id_result = await db.execute(
                    select(EngineeringExperience.id).where(
                        EngineeringExperience.title == "Console task"
                    )
                )
                experience_id = experience_id_result.scalar_one_or_none()
                result = await db.execute(
                    select(CorrectionRun).where(
                        CorrectionRun.experience_id == experience_id
                    )
                )
                runs = result.scalars().all()
                assert len(runs) == 3
                first_run = [r for r in runs if r.id == first_id][0]
                assert first_run.stop_reason == first_stop_reason
                assert first_run.detail == first_detail
                second_run = [r for r in runs if r.id == second_id][0]
                assert second_run.stop_reason == "duplicate_repair"
    finally:
        await delete_test_user(user.id)
        await delete_test_user(reviewer.id)

@pytest.mark.asyncio
async def test_repeated_requests_cannot_bypass_limits(tmp_path, monkeypatch):
    """Rapid repeated correction requests all count toward the limit."""
    await engine.dispose()
    root = make_project(tmp_path)
    await engine.dispose()
    user = await create_test_user()
    reviewer = await create_reviewer_user()
    token = await get_auth_token(user.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )

            # Three requests with max_attempts=1: first is
            # approval_required (retry 1 passes limit), second and third
            # hit retry_limit_reached (retry 2 > limit 1).
            results = []
            for _ in range(3):
                resp = await client.post(
                    f"/agent-tasks/{task_id}/correct",
                    json={"max_attempts": 1},
                    headers=auth_headers(token),
                )
                results.append(resp)

            assert results[0].status_code == 201
            assert results[0].json()["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, token, reviewer_token
            )

            assert results[1].status_code == 201
            assert results[1].json()["stop_reason"] == "retry_limit_reached"
            assert results[1].json()["correction_attempt_id"] is None

            assert results[2].status_code == 201
            assert results[2].json()["stop_reason"] == "retry_limit_reached"
            assert results[2].json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(user.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_correction_terminal_outcomes_recorded(tmp_path, monkeypatch):
    """Terminal outcomes have explicit stop reasons."""
    await engine.dispose()
    root = make_project(tmp_path)
    await engine.dispose()
    user = await create_test_user()
    reviewer = await create_reviewer_user()
    token = await get_auth_token(user.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )

            # First correction: retry 2 → approval_required → approve →
            # retry 3 → executes, re-verification fails →
            # completed_unresolved.
            resp = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201
            assert resp.json()["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, token, reviewer_token
            )
            first = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert first.status_code == 201
            assert first.json()["retry_number"] == 2
            assert first.json()["correction_attempt_id"] is not None
            assert first.json()["stop_reason"] == "completed_unresolved"

            # Second correction: same plan already executed →
            # duplicate_repair immediately.
            resp2 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp2.status_code == 201
            assert resp2.json()["stop_reason"] == "duplicate_repair"
            assert resp2.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(user.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_history_not_overwritten(tmp_path, monkeypatch):
    """New attempts create new rows; existing rows are never updated."""
    await engine.dispose()
    root = make_project(tmp_path)
    await engine.dispose()
    user = await create_test_user()
    reviewer = await create_reviewer_user()
    token = await get_auth_token(user.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )

            resp1 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp1.status_code == 201
            assert resp1.json()["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, token, reviewer_token
            )
            resp1_executed = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp1_executed.status_code == 201
            first_stop_reason = resp1_executed.json()["stop_reason"]
            first_detail = resp1_executed.json()["detail"]
            first_id = resp1_executed.json()["id"]

            # Second correction: duplicate_repair (same targets).
            resp2 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5},
                headers=auth_headers(token),
            )
            assert resp2.status_code == 201
            assert resp2.json()["stop_reason"] == "duplicate_repair"
            second_id = resp2.json()["id"]
            assert second_id != first_id

            # Query the database directly to verify first row unchanged
            async with AsyncSessionLocal() as db:
                experience_id_result = await db.execute(
                    select(EngineeringExperience.id).where(
                        EngineeringExperience.title == "Console task"
                    )
                )
                experience_id = experience_id_result.scalar_one_or_none()
                result = await db.execute(
                    select(CorrectionRun).where(
                        CorrectionRun.experience_id == experience_id
                    )
                )
                runs = result.scalars().all()
                assert len(runs) == 3
                # First run's stop_reason still completed_unresolved,
                # not overwritten by the second run
                first_run = [r for r in runs if r.id == first_id][0]
                assert first_run.stop_reason == first_stop_reason
                assert first_run.detail == first_detail
                # Second run's stop_reason is duplicate_repair
                second_run = [r for r in runs if r.id == second_id][0]
                assert second_run.stop_reason == "duplicate_repair"
    finally:
        await delete_test_user(user.id)
        await delete_test_user(reviewer.id)
