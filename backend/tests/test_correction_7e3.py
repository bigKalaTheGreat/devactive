"""Stage 7E.3 — Progressive Correction tests.

Covers:
- Fresh investigation after an executed correction left verification
  unresolved
- Investigation evidence materially affects the next correction plan
- Previously executed identical repair is blocked
- Materially changed plan produces a different fingerprint and requires
  fresh approval
- Rollback / empty files_changed does not erase execution history
- Investigation failure fails closed
- Investigation without actionable findings fails safely
- Duplicate, approval-required, and blocked outcomes do not trigger
  verification
- Attempt limit and budget enforcement remain intact

No real AI provider calls. AgentExecutor, investigation, memo
generation, execution and review are mocked.
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.ai.lifecycle import correction as correction_module
from app.ai.lifecycle.controller import lifecycle_controller
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import CorrectionRun, User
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


async def create_test_user(prefix: str = "e3") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"{prefix}_{uuid.uuid4().hex[:8]}@test.com",
            username=f"{prefix}_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password("TestPass123!"),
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
            text("DELETE FROM devices WHERE user_id = :uid"), {"uid": user_id}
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


def investigation_bundle(
    classification: str = "POTENTIAL_BUG",
    location: str = "entry.txt",
    successful: bool = True,
) -> dict:
    """A fresh investigation bundle with one evidence-backed finding."""
    return {
        "project_root": "/tmp/proj",
        "entries": ["entry.txt"],
        "markers": [],
        "engine_error": None,
        "engine_results": [
            {
                "finding": {
                    "type": "structure",
                    "file": location,
                    "path": location,
                    "message": "deficiency reproduced",
                },
                "classification": classification,
                "confidence": 0.8,
                "evidence": [
                    {
                        "tool": "project_read",
                        "success": successful,
                        "error": None if successful else "read failed",
                    }
                ],
            }
        ],
    }


def stub_investigation(
    monkeypatch,
    bundles=None,
    calls=None,
    fail_on_call: int | None = None,
):
    """Mock the lifecycle investigation used by the correction loop.

    ``bundles`` are consumed one per investigation call; the last entry
    is reused for further calls. ``fail_on_call`` makes every call from
    that index onwards raise, simulating an investigation failure.
    """
    queue = list(bundles or [investigation_bundle()])
    recorded = calls if calls is not None else []
    counter = {"n": 0}

    async def fake_investigate(db, *, experience):
        counter["n"] += 1
        recorded.append(counter["n"])
        if fail_on_call is not None and counter["n"] >= fail_on_call:
            raise RuntimeError("investigation exploded")
        bundle = queue[min(counter["n"] - 1, len(queue) - 1)]
        experience.investigation = bundle
        experience.investigation_summary = "stubbed investigation"
        return bundle

    monkeypatch.setattr(lifecycle_controller, "investigate", fake_investigate)
    return recorded


async def approve_pending_review(
    client: AsyncClient,
    task_id: int,
    owner_token: str,
    reviewer_token: str,
) -> dict:
    reviews = await client.get(
        f"/agent-tasks/{task_id}/reviews",
        headers=auth_headers(owner_token),
    )
    assert reviews.status_code == 200, reviews.text
    pending = [
        r for r in reviews.json() if r["status"] == "pending"
    ]
    assert len(pending) >= 1, f"No pending review for task {task_id}"
    review_id = pending[0]["id"]
    decided = await client.post(
        f"/reviews/{review_id}/decide",
        json={"decision": "approved"},
        headers=auth_headers(reviewer_token),
    )
    assert decided.status_code == 200, decided.text
    return decided.json()


async def submit_and_verify(client, token, root):
    """Submit a task, run an initial attempt, and verify it."""
    resp = await client.post(
        "/agent-tasks",
        json=task_payload(root),
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    task_id = resp.json()["id"]
    started = await client.post(
        f"/agent-tasks/{task_id}/attempts",
        json={"kind": "initial"},
        headers=auth_headers(token),
    )
    assert started.status_code == 201, started.text
    verified = await client.post(
        f"/agent-tasks/{task_id}/attempts/{started.json()['id']}/verify",
        headers=auth_headers(token),
    )
    assert verified.status_code in (200, 201), verified.text
    return task_id


async def correct(client, task_id, owner_token, max_attempts=5):
    resp = await client.post(
        f"/agent-tasks/{task_id}/correct",
        json={"max_attempts": max_attempts},
        headers=auth_headers(owner_token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def correction_runs(task_id: int) -> list[CorrectionRun]:
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(CorrectionRun)
            .where(CorrectionRun.experience_id == task_id)
            .order_by(CorrectionRun.id.asc())
        )
        return list(result.scalars().all())


async def execute_first_correction(
    client, task_id, owner_token, reviewer_token, max_attempts=5
):
    """Request approval for the first correction, approve, and execute."""
    first = await correct(client, task_id, owner_token, max_attempts)
    assert first["stop_reason"] == "approval_required", first
    await approve_pending_review(
        client, task_id, owner_token, reviewer_token
    )
    executed = await correct(client, task_id, owner_token, max_attempts)
    return executed


# -------------------------------------------------------------------
# Unit tests: investigation evidence extraction and repair identity
# -------------------------------------------------------------------


def test_investigation_evidence_requires_successful_evidence():
    """A finding without successful evidence is not actionable."""
    bundle = investigation_bundle(successful=False)
    evidence = correction_module.CorrectionController._investigation_evidence(
        bundle
    )
    assert evidence == []


def test_investigation_evidence_excludes_file_names_from_identity():
    """Identity uses evidence-backed classification, not file names."""
    plan = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ],
        "investigation_evidence": [
            {"classification": "POTENTIAL_BUG", "file": "a.py"},
        ],
    }
    other = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ],
        "investigation_evidence": [
            {"classification": "POTENTIAL_BUG", "file": "totally-other.py"},
        ],
    }
    controller = correction_module.CorrectionController()
    identity = controller._repair_identity(plan)
    other_identity = controller._repair_identity(other)
    assert identity == other_identity
    assert identity


def test_repair_identity_differs_on_root_cause_classification():
    """A different evidence-backed root cause yields a different identity."""
    plan_a = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ],
        "investigation_evidence": [
            {"classification": "POTENTIAL_BUG", "file": "a.py"},
        ],
    }
    plan_b = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True},
        ],
        "investigation_evidence": [
            {"classification": "ARCHITECTURAL_RISK", "file": "a.py"},
        ],
    }
    controller = correction_module.CorrectionController()
    assert controller._repair_identity(plan_a) != (
        controller._repair_identity(plan_b)
    )


def test_build_plan_includes_investigation_root_cause():
    """The plan carries the investigation root cause and repair targets."""

    class _Row:
        criterion_id = 7
        requirement_class_used = "existence"
        outcome = "fail"
        reason = "missing"
        mandatory = True
        evidence_refs = []
        snapshot_definition = {"description": "Entry point exists"}

    class _Evaluation:
        decision = "FAILED"
        decision_reason = "unresolved"

    plan = correction_module.CorrectionController._build_plan(
        [_Row()],
        _Evaluation(),
        investigation_bundle(location="entry.txt"),
    )
    assert plan["root_cause"]
    assert "entry.txt" in plan["root_cause"]
    assert plan["repair_targets"] == ["entry.txt"]
    assert plan["investigation_evidence"]
    assert plan["targets"][0]["criterion_id"] == 7


def test_build_plan_without_investigation_has_no_root_cause():
    """A plan without fresh investigation carries no root cause."""

    class _Row:
        criterion_id = 7
        requirement_class_used = "existence"
        outcome = "fail"
        reason = "missing"
        mandatory = True
        evidence_refs = []
        snapshot_definition = {"description": "Entry point exists"}

    class _Evaluation:
        decision = "FAILED"
        decision_reason = "unresolved"

    plan = correction_module.CorrectionController._build_plan(
        [_Row()], _Evaluation()
    )
    assert "root_cause" not in plan
    assert "investigation_evidence" not in plan
    assert "repair_targets" not in plan


def test_execution_instruction_carries_investigation_root_cause():
    """The executed instruction is grounded in the fresh evidence."""
    plan = {
        "evaluation_decision": "FAILED",
        "targets": [
            {
                "criterion_id": 7,
                "outcome": "fail",
                "criterion": "Entry point exists",
                "reason": "missing",
            }
        ],
        "root_cause": "POTENTIAL_BUG at entry.txt",
        "repair_targets": ["entry.txt"],
    }
    text = correction_module.CorrectionController._execution_instruction(
        None, plan
    )
    assert "POTENTIAL_BUG at entry.txt" in text
    assert "entry.txt" in text


# -------------------------------------------------------------------
# Integration tests through the HTTP endpoint
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fresh_investigation_after_unresolved_correction(
    tmp_path, monkeypatch
):
    """After an executed correction fails verification, the next cycle
    performs a fresh investigation before planning another repair."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    calls: list = []
    stub_investigation(monkeypatch, [investigation_bundle()], calls=calls)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # First correction: no prior executed correction, so no
            # fresh investigation is required.
            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            assert calls == []

            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            executed = await correct(client, task_id, owner_token)
            assert executed["correction_attempt_id"] is not None
            assert executed["stop_reason"] == "completed_unresolved"
            assert calls == []

            # Next cycle: a correction executed and did not resolve the
            # work, so a fresh investigation must run before another
            # repair is generated.
            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] in {
                "approval_required",
                "duplicate_repair",
            }
            assert len(calls) == 1, "fresh investigation did not run"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_investigation_evidence_changes_plan_and_fingerprint(
    tmp_path, monkeypatch
):
    """Fresh investigation evidence materially informs the next plan and
    changes its fingerprint, so fresh approval is required."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [
            investigation_bundle(
                classification="POTENTIAL_BUG", location="entry.txt"
            )
        ],
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            executed = await execute_first_correction(
                client, task_id, owner_token, reviewer_token
            )
            assert executed["correction_attempt_id"] is not None
            assert executed["stop_reason"] == "completed_unresolved"

            runs = await correction_runs(task_id)
            executed_run = [
                r for r in runs if r.correction_attempt_id is not None
            ][0]
            executed_plan = executed_run.correction_plan or {}
            assert "root_cause" not in executed_plan
            first_fp = executed_plan["plan_fingerprint"]

            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"
            assert nxt["correction_attempt_id"] is None

            runs = await correction_runs(task_id)
            new_run = runs[-1]
            plan = new_run.correction_plan or {}
            assert plan["root_cause"]
            assert "entry.txt" in plan["root_cause"]
            assert plan["repair_targets"] == ["entry.txt"]
            assert plan["investigation_evidence"]
            assert plan["plan_fingerprint"] != first_fp
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_previously_executed_identical_repair_is_blocked(
    tmp_path, monkeypatch
):
    """An identical repair is blocked after it has been executed."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    # The same evidence-backed root cause on every investigation.
    stub_investigation(monkeypatch, [investigation_bundle()])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # First correction executes (legacy plan, no prior executed
            # correction).
            executed = await execute_first_correction(
                client, task_id, owner_token, reviewer_token
            )
            assert executed["correction_attempt_id"] is not None

            # Second correction is investigation-informed and executes
            # after fresh approval.
            informed = await correct(client, task_id, owner_token)
            assert informed["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            informed_exec = await correct(client, task_id, owner_token)
            assert informed_exec["correction_attempt_id"] is not None
            assert informed_exec["stop_reason"] == "completed_unresolved"

            # Third cycle: the same investigation yields the same
            # evidence-backed repair identity, so it is a duplicate.
            duplicate = await correct(client, task_id, owner_token)
            assert duplicate["stop_reason"] == "duplicate_repair"
            assert duplicate["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_different_root_cause_requires_fresh_approval(
    tmp_path, monkeypatch
):
    """A materially changed plan (new evidence-backed root cause) is not
    a duplicate and requires a fresh human approval."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [
            investigation_bundle(classification="POTENTIAL_BUG"),
            investigation_bundle(classification="ARCHITECTURAL_RISK"),
            investigation_bundle(classification="ARCHITECTURAL_RISK"),
        ],
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            executed = await execute_first_correction(
                client, task_id, owner_token, reviewer_token
            )
            runs = await correction_runs(task_id)
            executed_run = [
                r for r in runs if r.correction_attempt_id is not None
            ][0]
            first_fp = (executed_run.correction_plan or {})[
                "plan_fingerprint"
            ]

            # The fresh investigation identifies a different root cause:
            # a materially changed plan, requiring fresh approval.
            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"
            assert nxt["correction_attempt_id"] is None
            runs = await correction_runs(task_id)
            new_fp = (runs[-1].correction_plan or {})["plan_fingerprint"]
            assert new_fp != first_fp

            # The stale approval must not authorise the changed plan.
            again = await correct(client, task_id, owner_token)
            assert again["stop_reason"] == "approval_required"
            assert again["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_rollback_empty_files_changed_keeps_execution_history(
    tmp_path, monkeypatch
):
    """A correction with a non-null correction_attempt_id counts as an
    executed attempt even when it changed no files."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    # Executor returns a success marker with no file changes: an empty
    # files_changed list, as after a rollback.
    stub_executor(monkeypatch, "Rolled back, no files changed.")
    stub_summary(monkeypatch)
    stub_investigation(monkeypatch, [investigation_bundle()])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            executed = await execute_first_correction(
                client, task_id, owner_token, reviewer_token
            )
            assert executed["correction_attempt_id"] is not None
            assert executed["stop_reason"] == "completed_unresolved"

            status = await client.get(
                f"/agent-tasks/{task_id}", headers=auth_headers(owner_token)
            )
            attempts = status.json()["attempts"]
            correction_attempts = [
                a for a in attempts if a["attempt_kind"] == "correction"
            ]
            assert len(correction_attempts) == 1
            assert correction_attempts[0]["files_changed"] in (None, [])

            runs = await correction_runs(task_id)
            executed_runs = [
                r for r in runs if r.correction_attempt_id is not None
            ]
            assert len(executed_runs) == 1

            # The investigation-informed correction also executes with no
            # file changes.
            informed = await correct(client, task_id, owner_token)
            assert informed["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            informed_exec = await correct(client, task_id, owner_token)
            assert informed_exec["correction_attempt_id"] is not None

            # The executed attempt (with no file changes) still counts as
            # history: an identical repair is blocked.
            duplicate = await correct(client, task_id, owner_token)
            assert duplicate["stop_reason"] == "duplicate_repair"
            assert duplicate["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_investigation_failure_fails_closed(tmp_path, monkeypatch):
    """A failing fresh investigation stops the cycle without executing."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    # The investigation works for the first correction and fails for the
    # fresh investigation that follows the unresolved correction.
    stub_investigation(
        monkeypatch,
        [investigation_bundle()],
        fail_on_call=1,
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            executed = await execute_first_correction(
                client, task_id, owner_token, reviewer_token
            )
            assert executed["correction_attempt_id"] is not None

            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "cannot_proceed"
            assert "investigation" in nxt["detail"].lower()
            assert nxt["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_investigation_without_actionable_findings_fails_safely(
    tmp_path, monkeypatch
):
    """A fresh investigation without evidence-backed findings cannot
    justify another repair."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    # A finding whose only evidence failed is not actionable.
    stub_investigation(
        monkeypatch, [investigation_bundle(successful=False)]
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            executed = await execute_first_correction(
                client, task_id, owner_token, reviewer_token
            )
            assert executed["correction_attempt_id"] is not None

            # The previous executed repair targeted other criteria, so
            # this plan is not a duplicate: the missing actionable
            # evidence must still stop the cycle safely.
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(CorrectionRun).where(
                        CorrectionRun.experience_id == task_id,
                        CorrectionRun.correction_attempt_id.is_not(None),
                    )
                )
                run = result.scalars().first()
                assert run is not None
                plan = dict(run.correction_plan or {})
                plan["targets"] = [
                    {
                        "criterion_id": 999,
                        "outcome": "fail",
                        "mandatory": True,
                    }
                ]
                run.correction_plan = plan
                await db.commit()

            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "cannot_proceed"
            assert "actionable" in nxt["detail"].lower()
            assert nxt["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_blocked_outcomes_do_not_trigger_verification(
    tmp_path, monkeypatch
):
    """Duplicate, approval-required and blocked outcomes never reach the
    independent verification step."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    stub_investigation(monkeypatch, [investigation_bundle()])

    verified_attempts: list = []
    original_verify = lifecycle_controller.verify_attempt

    async def counting_verify(db, *, experience, attempt):
        verified_attempts.append(attempt.id)
        return await original_verify(
            db, experience=experience, attempt=attempt
        )

    monkeypatch.setattr(
        lifecycle_controller, "verify_attempt", counting_verify
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            verified_attempts.clear()

            # approval_required: no execution, no verification.
            blocked = await correct(client, task_id, owner_token)
            assert blocked["stop_reason"] == "approval_required"
            assert verified_attempts == []

            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            executed = await correct(client, task_id, owner_token)
            assert executed["correction_attempt_id"] is not None
            assert len(verified_attempts) == 1

            # Investigation-informed correction: approval_required only.
            verified_attempts.clear()
            informed = await correct(client, task_id, owner_token)
            assert informed["stop_reason"] == "approval_required"
            assert verified_attempts == []
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            informed_exec = await correct(client, task_id, owner_token)
            assert informed_exec["correction_attempt_id"] is not None
            assert len(verified_attempts) == 1

            # duplicate_repair: no execution, no verification.
            verified_attempts.clear()
            duplicate = await correct(client, task_id, owner_token)
            assert duplicate["stop_reason"] == "duplicate_repair"
            assert verified_attempts == []
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_attempt_limit_and_budget_remain_enforced(
    tmp_path, monkeypatch
):
    """Stage 7E.1 attempt limits and budget enforcement are unchanged and
    are checked before any fresh investigation runs."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    calls: list = []
    stub_investigation(monkeypatch, [investigation_bundle()], calls=calls)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)
            # Attempt limit: with max_attempts=1 the second cycle is
            # rejected before any investigation or execution.
            resp = await correct(client, task_id, owner_token, 1)
            assert resp["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            limited = await correct(client, task_id, owner_token, 1)
            assert limited["stop_reason"] == "retry_limit_reached"
            assert limited["correction_attempt_id"] is None
            assert calls == []

            # Budget enforcement: zero remaining budget stops the cycle.
            resp = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5, "budget_s": 0},
                headers=auth_headers(owner_token),
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["stop_reason"] == "budget_exhausted"
            assert resp.json()["correction_attempt_id"] is None
            assert calls == []
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_controller_investigation_surfaces_evidence(
    tmp_path, monkeypatch
):
    """The lifecycle investigation exposes evidence-backed findings so the
    correction loop can ground a plan in them."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stub_executor(monkeypatch)
    stub_summary(monkeypatch)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            from app.database.models import EngineeringExperience

            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(EngineeringExperience).where(
                        EngineeringExperience.id == task_id
                    )
                )
                experience = result.scalar_one()
                bundle = await lifecycle_controller.investigate(
                    db, experience=experience
                )
            assert bundle["engine_error"] is None
            assert bundle["engine_results"]
            result = bundle["engine_results"][0]
            assert "classification" in result
            assert "evidence" in result
            assert "summary" not in result
    finally:
        await delete_test_user(owner.id)
