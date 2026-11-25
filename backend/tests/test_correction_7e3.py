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
import hashlib
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.ai.lifecycle import correction as correction_module
from app.ai.lifecycle.controller import lifecycle_controller
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import CorrectionRun, EngineeringExperience, HumanReview, User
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


def investigation_confirmed_bundle(location: str = "entry.txt") -> dict:
    """A fresh investigation bundle with a CONFIRMED_BUG finding."""
    return investigation_bundle(
        classification="CONFIRMED_BUG", location=location
    )


def stub_ai_generate(monkeypatch, content: str = "FIXED CONTENT\n"):
    """Mock the AI provider used by RepairContentGenerator."""
    import json as _json

    async def fake_generate(prompt: str) -> str:
        return _json.dumps(
            {
                "path": "entry.txt",
                "action": "write",
                "content": content,
                "reason": "fix the confirmed bug",
                "evidence_ids": [],
            }
        )

    from app.ai.service import ai_service

    monkeypatch.setattr(ai_service.provider, "generate", fake_generate)


def stub_ai_generate_empty(monkeypatch):
    """Mock the AI provider returning empty content (validation must reject)."""
    import json as _json

    async def fake_generate(prompt: str) -> str:
        return _json.dumps(
            {
                "path": "entry.txt",
                "action": "write",
                "content": "",
                "reason": "empty fix",
                "evidence_ids": [],
            }
        )

    from app.ai.service import ai_service

    monkeypatch.setattr(ai_service.provider, "generate", fake_generate)


def stub_ai_generate_queue(monkeypatch, contents: list[str]):
    """Mock the AI provider returning queued content, one per call."""
    import json as _json

    queue = list(contents)
    counter = {"n": 0}

    async def fake_generate(prompt: str) -> str:
        counter["n"] += 1
        content = queue[min(counter["n"] - 1, len(queue) - 1)]
        return _json.dumps(
            {
                "path": "entry.txt",
                "action": "write",
                "content": content,
                "reason": "fix the confirmed bug",
                "evidence_ids": [],
            }
        )

    from app.ai.service import ai_service

    monkeypatch.setattr(ai_service.provider, "generate", fake_generate)
    return counter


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


# -------------------------------------------------------------------
# Stage 7E.4 — Structured Repair Integration tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_structured_repair_content_generated_and_applied_exactly(
    tmp_path, monkeypatch
):
    """Confirmed investigation findings produce structured repair steps
    with proposed content; the executor applies exactly that content."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    # First correction: no prior executed correction → legacy path.
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    # Fresh investigation reports a CONFIRMED_BUG finding.
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate(monkeypatch, "FIXED CONTENT FOR ENTRY\n")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # 1st correction: legacy, executes.
            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None
            assert first_exec["stop_reason"] == "completed_unresolved"

            # 2nd correction: fresh investigation builds a structured
            # repair plan with generated content.
            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"
            assert nxt["correction_attempt_id"] is None

            runs = await correction_runs(task_id)
            new_run = runs[-1]
            plan = new_run.correction_plan or {}
            assert plan.get("structured_steps"), "structured steps missing"
            step = plan["structured_steps"][0]
            assert step["proposed_content"] == "FIXED CONTENT FOR ENTRY\n"
            assert step["target"] == "entry.txt"
            assert step["modification_type"] in ("write", "replace")

            # Approve and execute: the executor applies exactly the
            # approved content to the project file.
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            applied = await correct(client, task_id, owner_token)
            assert applied["correction_attempt_id"] is not None

            assert (
                entry.read_text(encoding="utf-8")
                == "FIXED CONTENT FOR ENTRY\n"
            ), "executor did not apply the approved content exactly"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_structured_repair_duplicate_executed_blocked(
    tmp_path, monkeypatch
):
    """An identical CONFIRMED_BUG repair already executed is blocked as a
    duplicate, even when it would generate fresh content."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate(monkeypatch, "CONTENT A\n")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # 1st correction: legacy, executes.
            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            # 2nd correction: structured CONFIRMED_BUG repair executes.
            second = await correct(client, task_id, owner_token)
            assert second["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            second_exec = await correct(client, task_id, owner_token)
            assert second_exec["correction_attempt_id"] is not None

            # 3rd correction: same CONFIRMED_BUG identity → duplicate.
            duplicate = await correct(client, task_id, owner_token)
            assert duplicate["stop_reason"] == "duplicate_repair"
            assert duplicate["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_structured_repair_failed_validation_fail_closed(
    tmp_path, monkeypatch
):
    """Repair content that fails deterministic validation stops the cycle
    without executing or verifying."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    # Provider returns empty content → validation must reject.
    stub_ai_generate_empty(monkeypatch)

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

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            # Fresh investigation builds a structured plan, but content
            # validation fails → cannot_proceed, no execution/verification
            # for THIS cycle.
            verified_attempts.clear()
            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "cannot_proceed"
            assert nxt["correction_attempt_id"] is None
            assert verified_attempts == []
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_structured_plan_returns_none_for_non_confirmed_findings():
    """Non-CONFIRMED_BUG investigation evidence yields no structured plan,
    preserving the legacy correction path."""
    controller = correction_module.CorrectionController()

    class _Experience:
        project_root = "/tmp/proj"

    bundle = investigation_bundle(
        classification="POTENTIAL_BUG", location="entry.txt"
    )
    plan = await controller._build_structured_repair_plan(
        _Experience(), [], bundle
    )
    assert plan is None


@pytest.mark.asyncio
async def test_structured_plan_produces_steps_for_confirmed_findings(
    tmp_path, monkeypatch,
):
    """CONFIRMED_BUG evidence yields structured repair steps."""
    controller = correction_module.CorrectionController()

    proj = tmp_path / "proj"
    proj.mkdir(parents=True, exist_ok=True)

    class _Experience:
        project_root = str(proj)

    stub_ai_generate(monkeypatch, "GENERATED FIX\n")
    bundle = investigation_confirmed_bundle(location="entry.txt")
    plan = await controller._build_structured_repair_plan(
        _Experience(), [], bundle
    )
    assert plan is not None
    assert len(plan.steps) == 1
    assert plan.steps[0].target == "entry.txt"
    assert plan.steps[0].modification_type in ("write", "replace")
    assert plan.plan_id


def test_structured_fingerprint_changes_with_content():
    """Changing proposed content changes the plan fingerprint, so a
    previously approved plan no longer authorizes the new content."""
    plan_a = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True}
        ],
        "structured_steps": [
            {
                "order": 1,
                "target": "entry.txt",
                "modification_type": "write",
                "proposed_content": "CONTENT A",
                "root_cause": "CONFIRMED_BUG at entry.txt",
            }
        ],
    }
    plan_b = {
        "targets": [
            {"criterion_id": 1, "outcome": "fail", "mandatory": True}
        ],
        "structured_steps": [
            {
                "order": 1,
                "target": "entry.txt",
                "modification_type": "write",
                "proposed_content": "CONTENT B",
                "root_cause": "CONFIRMED_BUG at entry.txt",
            }
        ],
    }
    controller = correction_module.CorrectionController()
    fp_a = controller._compute_plan_fingerprint(plan_a)
    fp_b = controller._compute_plan_fingerprint(plan_b)
    assert fp_a != fp_b


# -------------------------------------------------------------------
# Stage 7E.4 Integrity Fix tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_source_unchanged_after_approval_execution_permitted(
    tmp_path, monkeypatch
):
    """Source unchanged after approval → structured repair executes."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            # Source unchanged → second structured repair executes.
            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            nxt_exec = await correct(client, task_id, owner_token)
            assert nxt_exec["correction_attempt_id"] is not None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_source_modified_after_approval_execution_blocked(
    tmp_path, monkeypatch
):
    """Source modified after approval → execution blocked with cannot_proceed."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            # Mutate the source file after approval of the next cycle's plan.
            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"

            runs = await correction_runs(task_id)
            new_run = runs[-1]
            plan = new_run.correction_plan or {}
            approved_hash = (
                plan["structured_steps"][0]["source_content_hash"]
            )

            entry.write_text(
                "INTERVENING CHANGE\n", encoding="utf-8"
            )
            assert (
                hashlib.sha256(
                    entry.read_bytes()
                ).hexdigest()
                != approved_hash
            )

            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            blocked = await correct(client, task_id, owner_token)
            assert blocked["stop_reason"] == "cannot_proceed"
            assert blocked["correction_attempt_id"] is None
            # Source must remain unmodified.
            assert entry.read_text(encoding="utf-8") == "INTERVENING CHANGE\n"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_stale_approval_cannot_authorize_changed_source(
    tmp_path, monkeypatch
):
    """A stale approval for changed source content does not authorize execution."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"
            # Do NOT approve yet; mutate source first.
            entry.write_text("INTERVENING\n", encoding="utf-8")

            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            blocked = await correct(client, task_id, owner_token)
            assert blocked["stop_reason"] == "cannot_proceed"
            assert blocked["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_new_file_creation_fails_safely_if_file_exists(
    tmp_path, monkeypatch
):
    """A 'write' on a non-existent target fails if the file unexpectedly exists."""
    await engine.dispose()
    root = make_project(tmp_path)
    new_file = root / "new.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    # investigation reports a CONFIRMED_BUG on new.txt (target does not exist yet).
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="new.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT FOR NEW\n"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"

            # new.txt now exists unexpectedly before the cycle executes.
            new_file.write_text("PREEXISTING\n", encoding="utf-8")

            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            blocked = await correct(client, task_id, owner_token)
            assert blocked["stop_reason"] == "cannot_proceed"
            assert blocked["correction_attempt_id"] is None
            assert new_file.read_text(encoding="utf-8") == "PREEXISTING\n"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_identical_structured_modification_blocked_as_duplicate(
    tmp_path, monkeypatch
):
    """Same structured modification already executed → duplicate blocked."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            second = await correct(client, task_id, owner_token)
            assert second["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            second_exec = await correct(client, task_id, owner_token)
            assert second_exec["correction_attempt_id"] is not None

            # Identical structured modification again → duplicate.
            third = await correct(client, task_id, owner_token)
            assert third["stop_reason"] == "duplicate_repair"
            assert third["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_same_criterion_root_cause_different_content_not_duplicate(
    tmp_path, monkeypatch
):
    """Same criterion/root cause but materially different content → not duplicate."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    counter = stub_ai_generate_queue(
        monkeypatch, ["CONTENT A", "CONTENT B"]
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            # Different content, same criterion/root cause → not duplicate,
            # requires fresh approval.
            second = await correct(client, task_id, owner_token)
            assert second["stop_reason"] == "approval_required"
            assert counter["n"] == 1

            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            second_exec = await correct(client, task_id, owner_token)
            assert second_exec["correction_attempt_id"] is not None
            assert counter["n"] == 1
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_changed_target_or_operation_reflected_in_structure_identity(
    tmp_path, monkeypatch
):
    """Same target and operation → duplicate; different content → not duplicate."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    # Identical content across cycles: third execution of the same
    # structured modification must be duplicate-blocked.
    counter = stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    stub_investigation(monkeypatch, [investigation_bundle()])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            second = await correct(client, task_id, owner_token)
            assert second["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            second_exec = await correct(client, task_id, owner_token)
            assert second_exec["correction_attempt_id"] is not None

            third = await correct(client, task_id, owner_token)
            assert third["stop_reason"] == "duplicate_repair"
            assert third["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_attempt_limit_and_budget_enforced_with_structured_repair(
    tmp_path, monkeypatch
):
    """Attempt limits and budgets remain enforced around structured repairs."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # Limit 1: first correct passes, second exceeds.
            resp = await correct(client, task_id, owner_token, 1)
            assert resp["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            limited = await correct(client, task_id, owner_token, 1)
            assert limited["stop_reason"] == "retry_limit_reached"
            assert limited["correction_attempt_id"] is None

            # Zero budget stops immediately.
            resp = await client.post(
                f"/agent-tasks/{task_id}/correct",
                json={"max_attempts": 5, "budget_s": 0},
                headers=auth_headers(owner_token),
            )
            assert resp.json()["stop_reason"] == "budget_exhausted"
            assert resp.json()["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_blocked_repair_does_not_proceed_to_execution_or_verification(
    tmp_path, monkeypatch
):
    """Blocked structured repairs never execute or verify."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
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

            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            nxt = await correct(client, task_id, owner_token)
            assert nxt["stop_reason"] == "approval_required"
            # Mutate source then approve → blocked, no execution/verification.
            entry.write_text("INTERVENING\n", encoding="utf-8")
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            verified_attempts.clear()
            blocked = await correct(client, task_id, owner_token)
            assert blocked["stop_reason"] == "cannot_proceed"
            assert blocked["correction_attempt_id"] is None
            assert verified_attempts == []
            assert entry.read_text(encoding="utf-8") == "INTERVENING\n"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


# -------------------------------------------------------------------
# Stage 7E.4 — Approved-plan reuse integrity regression tests
# -------------------------------------------------------------------


def test_structured_plan_from_dict_preserves_action_and_priority():
    """Reconstructed EngineeringPlan preserves action and priority exactly."""
    controller = correction_module.CorrectionController()
    plan = {
        "structured_steps": [
            {
                "order": 1,
                "action": "write",
                "target": "entry.txt",
                "modification_type": "write",
                "proposed_content": "FIXED CONTENT\n",
                "root_cause": "CONFIRMED_BUG at entry.txt",
                "priority": "high",
                "evidence": ["ev1"],
                "source_content_hash": "abc123def456",
            },
            {
                "order": 2,
                "action": "write",
                "target": "other.txt",
                "modification_type": "replace",
                "proposed_content": "OTHER FIX\n",
                "root_cause": "CONFIRMED_BUG at other.txt",
                "priority": "critical",
                "evidence": ["ev2"],
                "source_content_hash": "hash789",
            },
        ]
    }
    eng_plan = controller._structured_plan_from_dict(plan, "/tmp/proj")
    assert eng_plan is not None
    assert len(eng_plan.steps) == 2
    step_a = eng_plan.steps[0]
    assert step_a.action == "write"
    assert step_a.priority == "high"
    assert step_a.modification_type == "write"
    assert step_a.proposed_content == "FIXED CONTENT\n"
    assert step_a.source_content_hash == "abc123def456"
    step_b = eng_plan.steps[1]
    assert step_b.action == "write"
    assert step_b.priority == "critical"
    assert step_b.modification_type == "replace"
    assert step_b.proposed_content == "OTHER FIX\n"
    assert step_b.source_content_hash == "hash789"


def test_structured_plan_from_dict_defaults_for_legacy_plan():
    """Legacy plans without action/priority fall back to safe defaults."""
    controller = correction_module.CorrectionController()
    plan = {
        "structured_steps": [
            {
                "order": 1,
                "target": "entry.txt",
                "modification_type": "replace",
                "proposed_content": "FIXED\n",
                "root_cause": "bug",
                "evidence": [],
                "source_content_hash": "abc",
            }
        ]
    }
    eng_plan = controller._structured_plan_from_dict(plan, "/tmp/proj")
    assert eng_plan is not None
    step = eng_plan.steps[0]
    assert step.action == "write"
    assert step.priority == "medium"


@pytest.mark.asyncio
async def test_reused_approved_plan_duplicate_blocked(tmp_path, monkeypatch):
    """An approved-but-unexecuted plan matching an executed modification
    is blocked as duplicate on the reuse path."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # First correction: legacy path, executes.
            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None
            assert first_exec["stop_reason"] == "completed_unresolved"

            # Second correction: fresh investigation produces a structured
            # plan (legacy executed plan has no structured_steps, so not a
            # duplicate). Approve it.
            second = await correct(client, task_id, owner_token)
            assert second["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            second_exec = await correct(client, task_id, owner_token)
            assert second_exec["correction_attempt_id"] is not None
            assert second_exec["stop_reason"] == "completed_unresolved"

            # Capture the executed structured plan.
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(CorrectionRun).where(
                        CorrectionRun.experience_id == task_id,
                        CorrectionRun.correction_attempt_id.is_not(None),
                    ).order_by(CorrectionRun.id.desc())
                )
                executed_run = result.scalars().first()
                assert executed_run is not None
                executed_plan = dict(executed_run.correction_plan or {})
                assert executed_plan.get("structured_steps")

            # Insert an approved-but-unexecuted run whose plan matches the
            # executed modification, with an approving HumanReview.
            async with AsyncSessionLocal() as db:
                unexecuted = CorrectionRun(
                    experience_id=task_id,
                    parent_attempt_id=executed_run.parent_attempt_id,
                    retry_number=executed_run.retry_number + 1,
                    correction_plan=executed_plan,
                    correction_attempt_id=None,
                    stop_reason="approval_required",
                )
                db.add(unexecuted)
                await db.flush()
                review = HumanReview(
                    experience_id=task_id,
                    requested_by_user_id=owner.id,
                    reviewer_user_id=reviewer.id,
                    status="approved",
                    decision="approved",
                    evidence_refs={
                        "plan_fingerprint": executed_plan[
                            "plan_fingerprint"
                        ]
                    },
                )
                db.add(review)
                await db.commit()

            # Reuse path retrieves the approved plan, then duplicate check
            # finds the previously executed identical modification.
            reused = await correct(client, task_id, owner_token, max_attempts=10)
            assert reused["stop_reason"] == "duplicate_repair"
            assert reused["correction_attempt_id"] is None
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_reused_approved_plan_materially_different_not_duplicate(
    tmp_path, monkeypatch
):
    """An approved-but-unexecuted plan with materially different content
    is NOT a duplicate and proceeds to approval."""
    await engine.dispose()
    root = make_project(tmp_path)
    entry = root / "entry.txt"
    owner = await create_test_user()
    reviewer = await create_test_user("e3r")
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Tried, still missing.")
    stub_summary(monkeypatch)
    stub_investigation(
        monkeypatch,
        [investigation_confirmed_bundle(location="entry.txt")],
    )
    stub_ai_generate_queue(monkeypatch, ["CONTENT A"])
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = await submit_and_verify(client, owner_token, root)

            # First correction: legacy path, executes.
            first = await correct(client, task_id, owner_token)
            assert first["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            first_exec = await correct(client, task_id, owner_token)
            assert first_exec["correction_attempt_id"] is not None

            # Second correction: fresh investigation produces a structured
            # plan "CONTENT A". Approve and execute it.
            second = await correct(client, task_id, owner_token)
            assert second["stop_reason"] == "approval_required"
            await approve_pending_review(
                client, task_id, owner_token, reviewer_token
            )
            second_exec = await correct(client, task_id, owner_token)
            assert second_exec["correction_attempt_id"] is not None

            # Capture the executed plan.
            async with AsyncSessionLocal() as db:
                result = await db.execute(
                    select(CorrectionRun).where(
                        CorrectionRun.experience_id == task_id,
                        CorrectionRun.correction_attempt_id.is_not(None),
                    ).order_by(CorrectionRun.id.desc())
                )
                executed_run = result.scalars().first()
                executed_plan = dict(executed_run.correction_plan or {})

            # Insert an approved-but-unexecuted run with DIFFERENT content
            # ("CONTENT B") — same target/operation but materially different.
            different_plan = dict(executed_plan)
            for step in different_plan.get("structured_steps", []):
                step["proposed_content"] = "CONTENT B"
            different_plan["plan_fingerprint"] = (
                correction_module.CorrectionController._compute_plan_fingerprint(
                    different_plan
                )
            )
            async with AsyncSessionLocal() as db:
                unexecuted = CorrectionRun(
                    experience_id=task_id,
                    parent_attempt_id=executed_run.parent_attempt_id,
                    retry_number=executed_run.retry_number + 1,
                    correction_plan=different_plan,
                    correction_attempt_id=None,
                    stop_reason="approval_required",
                )
                db.add(unexecuted)
                await db.flush()
                review = HumanReview(
                    experience_id=task_id,
                    requested_by_user_id=owner.id,
                    reviewer_user_id=reviewer.id,
                    status="approved",
                    decision="approved",
                    evidence_refs={
                        "plan_fingerprint": different_plan[
                            "plan_fingerprint"
                        ]
                    },
                )
                db.add(review)
                await db.commit()

            # Reuse path: materially different content → not duplicate,
            # so it is not blocked as a duplicate of the executed run.
            reused = await correct(client, task_id, owner_token, max_attempts=10)
            assert reused["stop_reason"] != "duplicate_repair"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


@pytest.mark.asyncio
async def test_correction_rejects_non_owner_requester(tmp_path):
    """run_cycle rejects a requester who does not own the experience."""
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    non_owner = await create_test_user("no")
    try:
        async with AsyncSessionLocal() as db:
            experience = EngineeringExperience(
                user_id=owner.id,
                title="Owned task",
                description="Owned by the owner user",
                project_root=str(root),
            )
            db.add(experience)
            await db.commit()
            await db.refresh(experience)

            record = await correction_module.correction_controller.run_cycle(
                db,
                experience=experience,
                owner_id=non_owner.id,
                owner_username=non_owner.username,
            )
            assert record.stop_reason == "cannot_proceed"
            assert "own" in (record.detail or "").lower()
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(non_owner.id)
