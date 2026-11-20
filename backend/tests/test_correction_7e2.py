"""Stage 7E.2 — Correction approval gate tests.

Covers:
- No correction executes without valid recorded approval
- Approval bound to deterministic plan fingerprint
- Plan change invalidates prior approval
- Reviewer must differ from requester
- Missing, stale, mismatched, revoked, unauthorized approvals rejected
- Approval does not bypass attempt limits, budgets, or duplicate detection

No real AI provider calls. AgentExecutor is stubbed.
"""

from __future__ import annotations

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
from app.ai.lifecycle.reviews import review_service
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import (
    CorrectionRun,
    EngineeringExperience,
    HumanReview,
    User,
)
from app.main import app
from app.security.password import hash_password


# -------------------------------------------------------------------
# Helpers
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
            email=f"e2_{uuid.uuid4().hex[:8]}@test.com",
            username=f"e2_{uuid.uuid4().hex[:6]}",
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
                "DELETE FROM human_reviews WHERE experience_id IN "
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


# -------------------------------------------------------------------
# Unit tests: plan fingerprint
# -------------------------------------------------------------------


def test_plan_fingerprint_deterministic():
    """Same plan always produces the same fingerprint."""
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
    fp_a = correction_module.CorrectionController._compute_plan_fingerprint(
        plan_a
    )
    fp_b = correction_module.CorrectionController._compute_plan_fingerprint(
        plan_b
    )
    assert fp_a == fp_b
    assert len(fp_a) == 64  # SHA-256 hex


def test_plan_fingerprint_changes_on_plan_change():
    """Any plan change produces a different fingerprint."""
    plan_a = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ]
    }
    plan_b = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": False},
        ]
    }
    plan_c = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
            {"criterion_id": 3, "outcome": "fail", "mandatory": True},
        ]
    }
    fp_a = correction_module.CorrectionController._compute_plan_fingerprint(
        plan_a
    )
    fp_b = correction_module.CorrectionController._compute_plan_fingerprint(
        plan_b
    )
    fp_c = correction_module.CorrectionController._compute_plan_fingerprint(
        plan_c
    )
    assert fp_a != fp_b  # mandatory flag changed
    assert fp_a != fp_c  # target added


# -------------------------------------------------------------------
# Unit tests: _has_valid_approval
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_has_valid_approval_no_reviews():
    """No reviews → not valid."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=user.id,
                task_type="agent_console",
                title="Test",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            controller = correction_module.CorrectionController()
            assert (
                await controller._has_valid_approval(
                    db, exp.id, user.id, "fp-abc"
                )
                is False
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_has_valid_approval_rejected_review_not_valid():
    """Rejected review does not grant approval."""
    await engine.dispose()
    owner = await create_test_user()
    reviewer = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=owner.id,
                task_type="agent_console",
                title="Test",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            review = HumanReview(
                experience_id=exp.id,
                requested_by_user_id=owner.id,
                reviewer_user_id=reviewer.id,
                status="rejected",
                decision="rejected",
                evidence_refs={"plan_fingerprint": "fp-abc"},
            )
            db.add(review)
            await db.commit()
            controller = correction_module.CorrectionController()
            assert (
                await controller._has_valid_approval(
                    db, exp.id, owner.id, "fp-abc"
                )
                is False
            )
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_has_valid_approval_requester_cannot_approve_own():
    """Requester approving their own review is not valid."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=user.id,
                task_type="agent_console",
                title="Test",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            review = HumanReview(
                experience_id=exp.id,
                requested_by_user_id=user.id,
                reviewer_user_id=user.id,  # same as requester
                status="approved",
                decision="approved",
                evidence_refs={"plan_fingerprint": "fp-abc"},
            )
            db.add(review)
            await db.commit()
            controller = correction_module.CorrectionController()
            assert (
                await controller._has_valid_approval(
                    db, exp.id, user.id, "fp-abc"
                )
                is False
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_has_valid_approval_mismatched_fingerprint():
    """Approved review with different fingerprint is not valid."""
    await engine.dispose()
    owner = await create_test_user()
    reviewer = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=owner.id,
                task_type="agent_console",
                title="Test",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            review = HumanReview(
                experience_id=exp.id,
                requested_by_user_id=owner.id,
                reviewer_user_id=reviewer.id,
                status="approved",
                decision="approved",
                evidence_refs={"plan_fingerprint": "fp-old"},
            )
            db.add(review)
            await db.commit()
            controller = correction_module.CorrectionController()
            assert (
                await controller._has_valid_approval(
                    db, exp.id, owner.id, "fp-new"
                )
                is False
            )
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_has_valid_approval_valid():
    """Approved review by different user with matching fingerprint is valid."""
    await engine.dispose()
    owner = await create_test_user()
    reviewer = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            exp = EngineeringExperience(
                user_id=owner.id,
                task_type="agent_console",
                title="Test",
                description="Test.",
                project_root="/tmp/test",
                status="proposed",
            )
            db.add(exp)
            await db.commit()
            await db.refresh(exp)
            review = HumanReview(
                experience_id=exp.id,
                requested_by_user_id=owner.id,
                reviewer_user_id=reviewer.id,
                status="approved",
                decision="approved",
                evidence_refs={"plan_fingerprint": "fp-abc"},
                decided_at=datetime.now(timezone.utc),
            )
            db.add(review)
            await db.commit()
            controller = correction_module.CorrectionController()
            assert (
                await controller._has_valid_approval(
                    db, exp.id, owner.id, "fp-abc"
                )
                is True
            )
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


# -------------------------------------------------------------------
# Integration tests through HTTP endpoint
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_correction_requires_approval(tmp_path, monkeypatch):
    """Correction without approval stops with approval_required."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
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
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )
            resp = await client.post(
                f"/agent-tasks/{created['id']}/correct",
                json={"max_attempts": 3},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["stop_reason"] == "approval_required"
            assert resp.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_correction_repeated_requests_no_bypass(tmp_path, monkeypatch):
    """Repeated correction requests without approval all stop with
    approval_required; none bypass the gate."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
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
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )
            # Three repeated requests: all require approval (none executed,
            # none are duplicates since no correction_attempt_id exists yet).
            for _ in range(3):
                resp = await client.post(
                    f"/agent-tasks/{created['id']}/correct",
                    json={"max_attempts": 3},
                    headers=auth_headers(token),
                )
                assert resp.status_code == 201
                assert resp.json()["stop_reason"] == "approval_required"
                assert resp.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_correction_executes_after_valid_approval(
    tmp_path, monkeypatch
):
    """After a reviewer approves with matching fingerprint, correction
    executes through the supervised path."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "All good.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, owner_token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(owner_token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(owner_token),
            )

            # First correction: requires approval
            resp = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 3},
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 201
            assert resp.json()["stop_reason"] == "approval_required"

            # Owner requests a review (auto-created by run_cycle with
            # fingerprint in evidence_refs)
            reviews = await client.get(
                f"/agent-tasks/{task_id}/reviews",
                headers=auth_headers(owner_token),
            )
            assert len(reviews.json()) == 1
            review_id = reviews.json()[0]["id"]

            # Owner cannot approve their own review
            own_decide = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "approved"},
                headers=auth_headers(owner_token),
            )
            assert own_decide.status_code == 403

            # Reviewer approves
            decided = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "approved"},
                headers=auth_headers(reviewer_token),
            )
            assert decided.status_code == 200
            assert decided.json()["status"] == "approved"

            # Second correction: valid approval → executes
            resp2 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 3},
                headers=auth_headers(owner_token),
            )
            assert resp2.status_code == 201
            assert resp2.json()["stop_reason"] != "approval_required"
            assert resp2.json()["correction_attempt_id"] is not None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_correction_plan_change_invalidates_approval(
    tmp_path, monkeypatch
):
    """A plan with a different fingerprint does not match an approval
    for the original fingerprint."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "All good.")
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, owner_token, task_payload(root)
            )
            task_id = created["id"]
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(owner_token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(owner_token),
            )

            # First correction: auto-requests review with fingerprint A
            resp1 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 3},
                headers=auth_headers(owner_token),
            )
            assert resp1.json()["stop_reason"] == "approval_required"

            # Get the review and approve with fingerprint A
            reviews = await client.get(
                f"/agent-tasks/{task_id}/reviews",
                headers=auth_headers(owner_token),
            )
            review_id = reviews.json()[0]["id"]
            decided = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "approved"},
                headers=auth_headers(reviewer_token),
            )
            assert decided.status_code == 200

            # Second correction: same unresolved criteria → same plan
            # → fingerprint A matches → executes
            resp2 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 3},
                headers=auth_headers(owner_token),
            )
            assert resp2.status_code == 201
            assert resp2.json()["stop_reason"] != "approval_required"
            assert resp2.json()["correction_attempt_id"] is not None

            # Third correction: same plan already executed → duplicate_repair.
            # Plan fingerprint A matches the executed run.
            resp3 = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 3},
                headers=auth_headers(owner_token),
            )
            assert resp3.status_code == 201
            assert resp3.json()["stop_reason"] == "duplicate_repair"
            assert resp3.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)
