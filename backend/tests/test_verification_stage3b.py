"""Stage 3B — criterion outcomes, mandatory gates, evidence integrity.

Covers: classification before approval; classification/weight
freezing; eligibility and exclusion reporting; capable-evidence
outcomes (pass/fail/blocked/needs_human_review/incomplete);
mandatory metadata from snapshots; evidence-integrity violations
with full rollback; duplicate-evaluation protection; unknown-policy
rejection; missing-result handling; legacy exclusion without
backfill; no scoring or overall decisions in Stage 3B.

All fixtures use synthetic data. The provider guard in
tests/conftest.py proves no AI calls: any unmocked
provider.generate would raise instead of reaching Baseten.
"""

import tempfile
import uuid
from types import SimpleNamespace
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select, text

from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password
from app.verification.evaluation import (
    DuplicateEvaluationError,
    EvidenceIntegrityError,
    _apply_source_of_truth_requirement,
    check_eligibility,
    evaluate_criterion,
)
from app.verification.models import (
    AcceptanceCriterion,
    CheckResult,
    CriterionEvaluation,
    Evaluation,
    RunChecklistSnapshot,
    VerificationTask,
)
from app.verification.policy import (
    EVALUATION_POLICY_VERSION,
    REQUIREMENT_TAXONOMY,
    get_evaluation_policy,
)
from app.verification.service import verification_service


@pytest.fixture(autouse=True)
def _allow_temp_projects(monkeypatch):
    """Register the OS temp dir so tmp_path projects are authorized."""
    monkeypatch.setattr(
        settings,
        "verification_project_roots",
        tempfile.gettempdir(),
    )


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"stage3b_{uuid.uuid4().hex[:8]}@test.com",
            username=f"stage3b_{uuid.uuid4().hex[:6]}",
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
                "DELETE FROM criterion_evaluations WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM evaluations WHERE task_id IN "
                "(SELECT id FROM verification_tasks WHERE user_id = :uid)"
            ),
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


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    (root / "entry.txt").write_text("hello\n", encoding="utf-8")
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    (root / "broken.py").write_text("def broken(:\n", encoding="utf-8")
    return root


def criterion_payload(**overrides):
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


async def make_task(client, token, criteria):
    resp = await client.post(
        "/verification/tasks",
        json={"title": "Stage 3B task", "criteria": criteria},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def classify(client, token, task_id, criterion_id, cls):
    resp = await client.post(
        f"/verification/tasks/{task_id}/checklist",
        json={
            "criteria": [
                {"id": criterion_id, "requirement_class": cls}
            ]
        },
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def approve(client, token, task_id, criterion_id, basis="Reviewed."):
    resp = await client.post(
        f"/verification/tasks/{task_id}/criteria/"
        f"{criterion_id}/approve",
        json={"basis": basis},
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def make_run(client, token, task_id, root):
    resp = await client.post(
        f"/verification/tasks/{task_id}/runs",
        json={"project_root": str(root)},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def evaluate_via_service(
    task_id: int, run_id: int, policy_version: str = "eval-1"
) -> dict:
    """Run the evaluator and return plain data (no live objects)."""
    async with AsyncSessionLocal() as db:
        task = (
            await db.execute(
                select(VerificationTask).where(
                    VerificationTask.id == task_id
                )
            )
        ).scalar_one()
        report = await verification_service.evaluate_run(
            db, task=task, run_id=run_id, policy_version=policy_version
        )
        evaluation = report["evaluation"]
        out = {
            "evaluation_id": evaluation.id,
            "decision": evaluation.decision,
            "decision_reason": evaluation.decision_reason,
            "score": evaluation.score,
            "coverage": evaluation.coverage,
            "coverage_counts": dict(
                report["evaluation"].coverage_counts or {}
            ),
            "policy_version": evaluation.policy_version,
            "policy_snapshot": dict(evaluation.policy_snapshot),
            "excluded": list(report["excluded"]),
            "mandatory_summary": dict(
                report["evaluation"].mandatory_summary or {}
            ),
            "criteria": [
                {
                    "criterion_id": row.criterion_id,
                    "outcome": row.outcome,
                    "reason": row.reason,
                    "mandatory": row.mandatory,
                    "weight_used": row.weight_used,
                    "requirement_class_used": (
                        row.requirement_class_used
                    ),
                    "independent_review": row.independent_review,
                    "supporting": list(
                        row.supporting_check_ids or []
                    ),
                    "contradictory": list(
                        row.contradictory_check_ids or []
                    ),
                    "evidence_refs": list(row.evidence_refs or []),
                }
                for row in report["criterion_evaluations"]
            ],
        }
        return out


async def count_rows() -> dict:
    async with AsyncSessionLocal() as db:
        evaluations = (
            await db.execute(select(func.count(Evaluation.id)))
        ).scalar()
        criterion_evals = (
            await db.execute(
                select(func.count(CriterionEvaluation.id))
            )
        ).scalar()
        return {
            "evaluations": evaluations,
            "criterion_evaluations": criterion_evals,
        }


# -------------------------------------------------------------------
# Classification and approval
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_approve_rejects_missing_classification(tmp_path):
    await engine.dispose()
    make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            payload = criterion_payload()
            del payload["requirement_class"]
            task = await make_task(client, token, [payload])
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            resp = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "No classification given."},
                headers=auth_headers(token),
            )
            assert resp.status_code == 400, resp.text
            # The criterion stays proposed: nothing was mutated.
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert detail.json()["criteria"][0]["status"] == "proposed"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_invalid_classification_rejected_on_create_and_update(
    tmp_path,
):
    await engine.dispose()
    make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            bad = await client.post(
                "/verification/tasks",
                json={
                    "title": "Bad class",
                    "criteria": [
                        criterion_payload(requirement_class="banana")
                    ],
                },
                headers=auth_headers(token),
            )
            assert bad.status_code == 400, bad.text
            assert "requirement_class" in bad.text

            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            edit = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "requirement_class": "not-a-class",
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert edit.status_code == 400, edit.text
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert (
                detail.json()["criteria"][0]["requirement_class"]
                == "existence"
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_negative_weight_rejected_zero_accepted(tmp_path):
    await engine.dispose()
    make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            neg = await client.post(
                "/verification/tasks",
                json={
                    "title": "Negative weight",
                    "criteria": [
                        criterion_payload(weight=-1.0)
                    ],
                },
                headers=auth_headers(token),
            )
            assert neg.status_code in (400, 422), neg.text

            task = await make_task(
                client, token, [criterion_payload(weight=0.0)]
            )
            assert task["criteria"][0]["weight"] == 0.0
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            neg_edit = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {"id": criterion_id, "weight": -2.0}
                    ]
                },
                headers=auth_headers(token),
            )
            assert neg_edit.status_code in (400, 422), neg_edit.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_classification_and_weight_frozen_after_approval(
    tmp_path,
):
    await engine.dispose()
    make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [criterion_payload(weight=1.5)],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            for patch in (
                {"requirement_class": "syntax"},
                {"weight": 9.0},
            ):
                edit = await client.post(
                    f"/verification/tasks/{task_id}/checklist",
                    json={
                        "criteria": [
                            {"id": criterion_id, **patch}
                        ]
                    },
                    headers=auth_headers(token),
                )
                assert edit.status_code == 409, edit.text
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            frozen = detail.json()["criteria"][0]
            assert frozen["requirement_class"] == "existence"
            assert frozen["weight"] == 1.5
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_ordinary_paths_cannot_set_classification_to_approved():
    """WRITABLE_CRITERION_STATUSES still admits proposed only."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            for payload in (
                criterion_payload(status="approved"),
                criterion_payload(status="superseded"),
            ):
                resp = await client.post(
                    "/verification/tasks",
                    json={
                        "title": "Bypass attempt",
                        "criteria": [payload],
                    },
                    headers=auth_headers(token),
                )
                assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Eligibility and exclusion
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_exclusion_reasons_are_distinct(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    # Eligible: approved, classified, authoritative.
                    criterion_payload(description="Eligible one"),
                    # Proposed (unapproved).
                    criterion_payload(
                        description="Proposed one",
                        requirement_class="syntax",
                    ),
                    # Supporting authority (non-authoritative).
                    criterion_payload(
                        description="Supporting one",
                        authority="supporting",
                    ),
                    # Agent-sourced.
                    criterion_payload(
                        description="Agent one",
                        source_type="agent_suggestion",
                        authority="agent_proposed",
                    ),
                ],
            )
            task_id = task["id"]
            by_desc = {
                c["description"]: c for c in task["criteria"]
            }
            await classify(
                client,
                token,
                task_id,
                by_desc["Supporting one"]["id"],
                "existence",
            )
            await approve(
                client, token, task_id, by_desc["Eligible one"]["id"]
            )
            approved_supporting = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{by_desc['Supporting one']['id']}/approve",
                json={"basis": "Supporting review."},
                headers=auth_headers(token),
            )
            assert approved_supporting.status_code == 200

            # Superseded: approve then replace the eligible criterion.
            supersede = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{by_desc['Eligible one']['id']}/supersede",
                json={
                    "replacement": criterion_payload(
                        description="Replacement one"
                    ),
                    "reason": "Requirement refined.",
                },
                headers=auth_headers(token),
            )
            assert supersede.status_code == 200, supersede.text

            # Legacy approved (no provenance) + approved-but-
            # unclassified with complete provenance, both inserted
            # directly through the model layer.
            async with AsyncSessionLocal() as db:
                legacy = AcceptanceCriterion(
                    task_id=task_id,
                    description="Legacy one",
                    source_type="user_requirement",
                    authority="authoritative",
                    is_mandatory=True,
                    status="approved",
                )
                db.add(legacy)
                await db.flush()
                legacy_check_payload = {
                    "description": "legacy check",
                    "method": "file_presence",
                    "target_ref": "entry.txt",
                }
                from app.verification.models import (
                    VerificationCheck,
                )

                db.add(
                    VerificationCheck(
                        task_id=task_id,
                        criterion_id=legacy.id,
                        is_mandatory=True,
                        **legacy_check_payload,
                    )
                )
                eligible_direct = AcceptanceCriterion(
                    task_id=task_id,
                    description="Eligible direct one",
                    source_type="user_requirement",
                    authority="authoritative",
                    is_mandatory=True,
                    requirement_class="existence",
                    status="approved",
                    approved_by_user_id=user.id,
                    approved_by_username=user.username,
                    approved_at=datetime.now(timezone.utc),
                    approval_basis="Direct setup.",
                )
                db.add(eligible_direct)
                await db.flush()
                db.add(
                    VerificationCheck(
                        task_id=task_id,
                        criterion_id=eligible_direct.id,
                        is_mandatory=True,
                        **legacy_check_payload,
                    )
                )
                # Approved agent-sourced row with provenance: excluded
                # as agent_sourced (the API can never approve these,
                # so this shape only arises from direct setup).
                agent_direct = AcceptanceCriterion(
                    task_id=task_id,
                    description="Agent direct one",
                    source_type="agent_suggestion",
                    authority="agent_proposed",
                    is_mandatory=False,
                    requirement_class="existence",
                    status="approved",
                    approved_by_user_id=user.id,
                    approved_by_username=user.username,
                    approved_at=datetime.now(timezone.utc),
                    approval_basis="Direct setup.",
                )
                db.add(agent_direct)
                await db.flush()
                agent_direct_id = agent_direct.id
                db.add(
                    VerificationCheck(
                        task_id=task_id,
                        criterion_id=agent_direct.id,
                        is_mandatory=False,
                        **legacy_check_payload,
                    )
                )
                # Complete provenance but no classification: excluded
                # as unclassified, never backfilled.
                unclassified_direct = AcceptanceCriterion(
                    task_id=task_id,
                    description="Unclassified one",
                    source_type="user_requirement",
                    authority="authoritative",
                    is_mandatory=True,
                    requirement_class=None,
                    status="approved",
                    approved_by_user_id=user.id,
                    approved_by_username=user.username,
                    approved_at=datetime.now(timezone.utc),
                    approval_basis="Direct setup.",
                )
                db.add(unclassified_direct)
                await db.flush()
                db.add(
                    VerificationCheck(
                        task_id=task_id,
                        criterion_id=unclassified_direct.id,
                        is_mandatory=True,
                        **legacy_check_payload,
                    )
                )
                await db.commit()

            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            excluded_by_reason: dict[str, list[int]] = {}
            for entry in report["excluded"]:
                excluded_by_reason.setdefault(
                    entry["reason"], []
                ).append(entry["criterion_id"])
            # The never-approved criterion, the unapproved agent
            # criterion (status reports before source), and the
            # supersede replacement are all proposed.
            replacement_id = next(
                c["id"]
                for c in supersede.json()["criteria"]
                if c["description"] == "Replacement one"
            )
            assert sorted(excluded_by_reason["proposed"]) == sorted(
                [
                    by_desc["Proposed one"]["id"],
                    by_desc["Agent one"]["id"],
                    replacement_id,
                ]
            )
            # Superseded criteria are filtered from new run
            # snapshots by the existing Stage 2 run-creation path, so
            # the superseded original appears in neither the
            # evaluated rows nor the exclusions. (The evaluator's
            # "superseded" branch stays as fail-closed handling for
            # snapshots that do contain such rows; unit-covered.)
            assert "superseded" not in excluded_by_reason
            seen_ids = {e["criterion_id"] for e in report["excluded"]}
            seen_ids |= {
                c["criterion_id"] for c in report["criteria"]
            }
            assert by_desc["Eligible one"]["id"] not in seen_ids
            # agent_sourced fires for the directly inserted approved
            # agent row (the API can never approve those itself).
            assert excluded_by_reason["agent_sourced"] == [
                agent_direct_id
            ]
            assert excluded_by_reason["non_authoritative"] == [
                by_desc["Supporting one"]["id"]
            ]
            assert "legacy_unprovenanced" in excluded_by_reason
            assert "unclassified" in excluded_by_reason
            # Only the directly inserted eligible criterion is
            # evaluated; everything else is excluded, never scored
            # or passed. The replacement is proposed.
            assert len(report["criteria"]) == 1
            only = report["criteria"][0]
            assert only["outcome"] == "pass", only["reason"]
            assert only["requirement_class_used"] == "existence"
            assert only["independent_review"] is False
            # One eligible criterion, decided, mandatory, passing:
            # full coverage, perfect score, threshold satisfied.
            assert report["decision"] == "VERIFIED"
            assert report["decision_reason"] == "threshold_satisfied"
            assert report["score"] == 1.0
            assert report["coverage"] == 1.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_legacy_rows_keep_null_classification(tmp_path):
    """Legacy inserts are unchanged: no backfill, still readable."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(client, token, [])
            task_id = task["id"]
            async with AsyncSessionLocal() as db:
                row = AcceptanceCriterion(
                    task_id=task_id,
                    description="Legacy approved",
                    source_type="user_requirement",
                    authority="authoritative",
                    is_mandatory=True,
                    status="approved",
                )
                db.add(row)
                await db.commit()
                row_id = row.id
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            legacy = detail.json()["criteria"][0]
            assert legacy["id"] == row_id
            assert legacy["status"] == "approved"
            assert legacy["requirement_class"] is None
            assert legacy["provenance_complete"] is False
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            assert report["excluded"] == [
                {
                    "criterion_id": row_id,
                    "reason": "legacy_unprovenanced",
                    "mandatory": True,
                }
            ]
            # No eligible criteria: nothing decided, no score, no
            # coverage — and never a passing decision.
            assert report["criteria"] == []
            assert report["decision"] == "UNVERIFIED"
            assert report["decision_reason"] == "no_eligible_criteria"
            assert report["score"] is None
            assert report["coverage"] is None
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Outcomes from capable evidence
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_pass_fail_from_capable_existence_evidence(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(description="Present file"),
                    criterion_payload(
                        description="Absent file",
                        checks=[
                            {
                                "description": "missing present",
                                "method": "file_presence",
                                "target_ref": "nope.txt",
                            }
                        ],
                    ),
                ],
            )
            task_id = task["id"]
            for criterion in task["criteria"]:
                await approve(
                    client, token, task_id, criterion["id"]
                )
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            by_desc = {
                entry["criterion_id"]: entry
                for entry in report["criteria"]
            }
            ids = {
                c["description"]: c["id"]
                for c in task["criteria"]
            }
            passed = by_desc[ids["Present file"]]
            assert passed["outcome"] == "pass", passed["reason"]
            assert passed["supporting"] != []
            assert passed["independent_review"] is False
            failed = by_desc[ids["Absent file"]]
            assert failed["outcome"] == "fail", failed["reason"]
            assert failed["supporting"] != []
            # A mandatory failure takes precedence over the score.
            assert report["decision"] == "FAILED"
            assert report["decision_reason"] == (
                "mandatory_criterion_failed"
            )
            assert report["score"] == 0.5
            assert report["coverage"] == 1.0
            assert report["mandatory_summary"]["total_mandatory"] == 2
            assert report["mandatory_summary"]["pass"] == 1
            assert report["mandatory_summary"]["fail"] == 1
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_supplementary_blocked_does_not_veto_pass(tmp_path):
    """A blocked supplementary check is recorded, not decisive."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(
                        checks=[
                            {
                                "description": "entry present",
                                "method": "file_presence",
                                "target_ref": "entry.txt",
                            },
                            {
                                "description": "withheld execution",
                                "method": "test",
                                "target_ref": "entry.txt",
                            },
                        ]
                    )
                ],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            assert len(report["criteria"]) == 1
            decided = report["criteria"][0]
            assert decided["outcome"] == "pass", decided["reason"]
            assert "supplementary" in decided["reason"]
            assert len(decided["evidence_refs"]) == 2
            assert report["decision"] == "VERIFIED"
            assert report["score"] == 1.0
            assert report["coverage"] == 1.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_blocked_when_required_evidence_withheld(tmp_path):
    """Behavior needs functional evidence: test is withheld."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(
                        description="Behaves correctly",
                        requirement_class="behavior",
                        checks=[
                            {
                                "description": "run suite",
                                "method": "test",
                            }
                        ],
                    )
                ],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            decided = report["criteria"][0]
            assert decided["outcome"] == "blocked", decided["reason"]
            assert decided["supporting"] == []
            # Mandatory but unresolved: no passing verdict, no
            # score from zero decided criteria.
            assert report["decision"] == "UNVERIFIED"
            assert report["decision_reason"] == (
                "mandatory_criterion_unresolved"
            )
            assert report["score"] is None
            assert report["coverage"] == 0.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_presence_cannot_prove_behavior_or_syntax(tmp_path):
    """Supplementary passes never establish a stronger requirement."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(
                        description="Behavioral requirement",
                        requirement_class="behavior",
                        checks=[
                            {
                                "description": "file is there",
                                "method": "file_presence",
                                "target_ref": "entry.txt",
                            }
                        ],
                    ),
                    criterion_payload(
                        description="Functional requirement",
                        requirement_class="behavior",
                        checks=[
                            {
                                "description": "syntax is fine",
                                "method": "static_analysis",
                                "target_ref": "app.py",
                            }
                        ],
                    ),
                ],
            )
            task_id = task["id"]
            for criterion in task["criteria"]:
                await approve(
                    client, token, task_id, criterion["id"]
                )
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            assert len(report["criteria"]) == 2
            for decided in report["criteria"]:
                assert decided["outcome"] == "blocked", (
                    decided["reason"]
                )
            assert report["decision"] == "UNVERIFIED"
            assert report["decision_reason"] == (
                "mandatory_criterion_unresolved"
            )
            assert report["coverage"] == 0.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_syntax_pass_from_static_analysis(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(
                        description="Valid syntax",
                        requirement_class="syntax",
                        checks=[
                            {
                                "description": "lint app",
                                "method": "static_analysis",
                                "target_ref": "app.py",
                            }
                        ],
                    ),
                    criterion_payload(
                        description="Broken syntax",
                        requirement_class="syntax",
                        checks=[
                            {
                                "description": "lint broken",
                                "method": "static_analysis",
                                "target_ref": "broken.py",
                            }
                        ],
                    ),
                ],
            )
            task_id = task["id"]
            for criterion in task["criteria"]:
                await approve(
                    client, token, task_id, criterion["id"]
                )
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            outcomes = {
                entry["criterion_id"]: entry["outcome"]
                for entry in report["criteria"]
            }
            ids = {
                c["description"]: c["id"]
                for c in task["criteria"]
            }
            assert outcomes[ids["Valid syntax"]] == "pass"
            assert outcomes[ids["Broken syntax"]] == "fail"
            assert report["decision"] == "FAILED"
            assert report["score"] == 0.5
            assert report["coverage"] == 1.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_documentation_and_judgment_need_human_review(
    tmp_path,
):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(
                        description="Docs explain setup",
                        requirement_class="documentation",
                    ),
                    criterion_payload(
                        description="Design call",
                        requirement_class="judgment",
                    ),
                ],
            )
            task_id = task["id"]
            for criterion in task["criteria"]:
                await approve(
                    client, token, task_id, criterion["id"]
                )
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            assert len(report["criteria"]) == 2
            for decided in report["criteria"]:
                assert decided["outcome"] == (
                    "needs_human_review"
                ), decided["reason"]
            assert report["decision"] == "UNVERIFIED"
            assert report["decision_reason"] == (
                "mandatory_criterion_unresolved"
            )
            assert report["score"] is None
            assert report["coverage"] == 0.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_no_checks_configured_is_incomplete(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [criterion_payload(checks=[])],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            assert len(report["criteria"]) == 1
            decided = report["criteria"][0]
            assert decided["outcome"] == "incomplete"
            assert decided["reason"] == "no_checks_configured"
            assert report["decision"] == "UNVERIFIED"
            assert report["decision_reason"] == (
                "mandatory_criterion_unresolved"
            )
            assert report["score"] is None
            assert report["coverage"] == 0.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_weight_used_preserved_without_scoring(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [criterion_payload(weight=2.5)],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            decided = report["criteria"][0]
            assert decided["outcome"] == "pass"
            assert decided["weight_used"] == 2.5
            assert report["decision"] == "VERIFIED"
            assert report["score"] == 1.0
            assert report["coverage"] == 1.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_mandatory_summary_reads_snapshot_not_live_rows(
    tmp_path,
):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(description="Mandatory one"),
                    criterion_payload(
                        description="Optional one",
                        is_mandatory=False,
                    ),
                ],
            )
            task_id = task["id"]
            for criterion in task["criteria"]:
                await approve(
                    client, token, task_id, criterion["id"]
                )
            run = await make_run(client, token, task_id, root)
            report = await evaluate_via_service(
                task_id, run["id"]
            )
            assert report["mandatory_summary"]["total_mandatory"] == 1
            assert report["mandatory_summary"]["pass"] == 1
            assert report["decision"] == "VERIFIED"
            assert report["score"] == 1.0
            assert report["coverage"] == 1.0
            assert report["coverage_counts"]["total_eligible"] == 2
            assert report["coverage_counts"]["decided"] == 2
            assert report["coverage_counts"]["excluded"] == 0
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Evidence integrity
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_missing_result_is_integrity_violation(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            run = await make_run(client, token, task_id, root)
            before = await count_rows()
            async with AsyncSessionLocal() as db:
                result = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().all()
                assert len(result) == 1
                await db.delete(result[0])
                await db.commit()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(EvidenceIntegrityError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_duplicate_and_foreign_results_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(description="First"),
                    criterion_payload(description="Second"),
                ],
            )
            task_id = task["id"]
            for criterion in task["criteria"]:
                await approve(
                    client, token, task_id, criterion["id"]
                )
            run = await make_run(client, token, task_id, root)
            before = await count_rows()

            # Duplicate: a second result for an evaluated check.
            async with AsyncSessionLocal() as db:
                existing = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().all()
                assert len(existing) == 2
                db.add(
                    CheckResult(
                        run_id=existing[0].run_id,
                        task_id=existing[0].task_id,
                        criterion_id=existing[0].criterion_id,
                        check_id=existing[0].check_id,
                        status="pass",
                        message="duplicate",
                        evidence={"method": "file_presence"},
                    )
                )
                await db.commit()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(EvidenceIntegrityError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            # Remove the duplicate, then break the task link instead.
            async with AsyncSessionLocal() as db:
                dups = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().all()
                assert len(dups) == 3
                await db.delete(
                    [r for r in dups if r.message == "duplicate"][
                        0
                    ]
                )
                await db.commit()
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_wrong_task_result_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            await approve(
                client,
                token,
                task_id,
                task["criteria"][0]["id"],
            )
            run = await make_run(client, token, task_id, root)
            other_task = await make_task(
                client, token, [criterion_payload()]
            )
            before = await count_rows()
            async with AsyncSessionLocal() as db:
                result = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().one()
                # Valid FK row, but the wrong task for this run.
                result.task_id = other_task["id"]
                await db.commit()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(EvidenceIntegrityError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_method_mismatch_in_evidence_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            await approve(
                client,
                token,
                task_id,
                task["criteria"][0]["id"],
            )
            run = await make_run(client, token, task_id, root)
            before = await count_rows()
            async with AsyncSessionLocal() as db:
                result = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().one()
                evidence = dict(result.evidence or {})
                evidence["method"] = "test"
                result.evidence = evidence
                await db.commit()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(EvidenceIntegrityError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_machine_verdict_from_withheld_method_rejected(
    tmp_path,
):
    """A pass from a non-executable method is an integrity violation."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client,
                token,
                [
                    criterion_payload(
                        requirement_class="behavior",
                        checks=[
                            {
                                "description": "run suite",
                                "method": "test",
                            }
                        ],
                    )
                ],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            await approve(client, token, task_id, criterion_id)
            run = await make_run(client, token, task_id, root)
            before = await count_rows()
            async with AsyncSessionLocal() as db:
                result = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().one()
                result.status = "pass"
                evidence = dict(result.evidence or {})
                evidence["method"] = "test"
                result.evidence = evidence
                await db.commit()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(EvidenceIntegrityError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_malformed_snapshot_fails_closed(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            await approve(
                client,
                token,
                task_id,
                task["criteria"][0]["id"],
            )
            run = await make_run(client, token, task_id, root)
            before = await count_rows()
            async with AsyncSessionLocal() as db:
                row = (
                    await db.execute(
                        select(RunChecklistSnapshot).where(
                            RunChecklistSnapshot.run_id == run["id"]
                        )
                    )
                ).scalar_one()
                snapshot = dict(row.snapshot)
                del snapshot["checks"]
                row.snapshot = snapshot
                await db.commit()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(EvidenceIntegrityError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Evaluation transactions and policy
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_duplicate_evaluation_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            await approve(
                client,
                token,
                task_id,
                task["criteria"][0]["id"],
            )
            run = await make_run(client, token, task_id, root)
            first = await evaluate_via_service(task_id, run["id"])
            assert first["policy_version"] == EVALUATION_POLICY_VERSION
            assert (
                first["policy_snapshot"]["policy_version"]
                == EVALUATION_POLICY_VERSION
            )
            assert "existence" in (
                first["policy_snapshot"]["requirement_taxonomy"]
            )
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(DuplicateEvaluationError):
                    await verification_service.evaluate_run(
                        db, task=task_row, run_id=run["id"]
                    )
            after = await count_rows()
            assert after["evaluations"] == 1
            assert after["criterion_evaluations"] == 1
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unknown_policy_version_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await make_task(
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            await approve(
                client,
                token,
                task_id,
                task["criteria"][0]["id"],
            )
            run = await make_run(client, token, task_id, root)
            before = await count_rows()
            async with AsyncSessionLocal() as db:
                task_row = (
                    await db.execute(
                        select(VerificationTask).where(
                            VerificationTask.id == task_id
                        )
                    )
                ).scalar_one()
                with pytest.raises(ValueError):
                    await verification_service.evaluate_run(
                        db,
                        task=task_row,
                        run_id=run["id"],
                        policy_version="eval-99",
                    )
            after = await count_rows()
            assert after == before
    finally:
        await delete_test_user(user.id)


def test_policy_registry_is_versioned_and_complete():
    policy = get_evaluation_policy(EVALUATION_POLICY_VERSION)
    assert policy["policy_version"] == EVALUATION_POLICY_VERSION
    assert set(policy["requirement_taxonomy"]) == set(
        REQUIREMENT_TAXONOMY
    )
    assert policy["method_capabilities"]["file_presence"] == [
        "existence"
    ]
    assert policy["method_capabilities"]["static_analysis"] == [
        "syntax"
    ]
    assert "test" not in policy["executable_methods"]
    assert policy["rules"][
        "missing_result_is_integrity_violation"
    ] is True
    with pytest.raises(ValueError):
        get_evaluation_policy("eval-0")


def test_eligibility_unit_cases():
    base = {
        "id": 1,
        "status": "approved",
        "source_type": "user_requirement",
        "authority": "authoritative",
        "approved_by_user_id": 7,
        "approved_at": "2026-01-01T00:00:00+00:00",
        "approval_basis": "Reviewed.",
        "requirement_class": "existence",
    }
    assert check_eligibility(dict(base)) == (True, "eligible")
    proposed = dict(base, status="proposed")
    assert check_eligibility(proposed) == (False, "proposed")
    superseded = dict(base, status="superseded")
    assert check_eligibility(superseded) == (False, "superseded")
    agent = dict(
        base, source_type="agent_suggestion",
        authority="agent_proposed",
    )
    assert check_eligibility(agent) == (False, "agent_sourced")
    supporting = dict(base, authority="supporting")
    assert check_eligibility(supporting) == (
        False, "non_authoritative"
    )
    legacy = dict(
        base, approved_by_user_id=None, approved_at=None,
        approval_basis=None,
    )
    assert check_eligibility(legacy) == (
        False, "legacy_unprovenanced"
    )
    unclassified = dict(base, requirement_class=None)
    assert check_eligibility(unclassified) == (
        False, "unclassified"
    )


def test_evaluate_criterion_pure_outcomes():
    criterion = {
        "id": 10,
        "requirement_class": "existence",
        "is_mandatory": True,
    }

    class _Result:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    checks = [{"id": 1, "method": "file_presence"}]
    results = [
        _Result(
            id=100, run_id=5, task_id=6, criterion_id=10,
            check_id=1, status="pass", source="backend_observed",
            evidence={"method": "file_presence"},
        )
    ]
    decided = evaluate_criterion(
        criterion, checks, results, run_id=5, task_id=6
    )
    assert decided["outcome"] == "pass"
    assert decided["supporting_check_ids"] == [1]

    failing = [
        _Result(
            id=101, run_id=5, task_id=6, criterion_id=10,
            check_id=1, status="fail",
            evidence={"method": "file_presence"},
        )
    ]
    decided = evaluate_criterion(
        criterion, checks, failing, run_id=5, task_id=6
    )
    assert decided["outcome"] == "fail"

    empty = evaluate_criterion(
        criterion, [], [], run_id=5, task_id=6
    )
    assert empty["outcome"] == "incomplete"
    assert empty["reason"] == "no_checks_configured"

    with pytest.raises(EvidenceIntegrityError):
        evaluate_criterion(criterion, checks, [], run_id=5, task_id=6)


def _sot_entry(review_required: bool, status: str = "approved") -> SimpleNamespace:
    return SimpleNamespace(
        id=9,
        project_id=1,
        normalized_path="REQUIREMENTS.md",
        content_hash="deadbeef" * 8,
        content_snapshot=None,
        status=status,
        version=1,
        review_required=review_required,
        changed_at=None,
        approved_by_user_id=7,
        approved_by_username="owner",
        approved_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        approval_basis="Owner reviewed and approved.",
        scope="requirements",
        superseded_by_id=None,
    )


def test_sot_entry_not_reported_escalated_to_human_review():
    # A Source of Truth entry omitted from synchronization is marked
    # review_required (currency unconfirmed). The Evaluation Engine must
    # not silently treat it as confirmed current authority.
    criterion = {
        "id": 10,
        "source_of_truth_entry_id": 9,
        "source_of_truth_content_hash": "deadbeef" * 8,
        "requirement_class": "existence",
        "is_mandatory": True,
    }
    decided = {
        "outcome": "pass",
        "supporting_check_ids": [1],
        "contradictory_check_ids": [],
        "evidence_refs": [],
        "reason": "pass",
    }

    # Not reported -> review_required=True -> escalated to human review,
    # not treated as current authority.
    entry_not_reported = _sot_entry(review_required=True)
    out = _apply_source_of_truth_requirement(
        criterion, dict(decided), {9: entry_not_reported}, {}
    )
    assert out is not None
    assert out["outcome"] == "needs_human_review"
    assert out["reason"] == "source_of_truth_entry_not_current"

    # Current -> review_required=False, status=approved -> authority satisfied,
    # decision passed through unchanged.
    entry_current = _sot_entry(review_required=False)
    out = _apply_source_of_truth_requirement(
        criterion, dict(decided), {9: entry_current}, {}
    )
    assert out is not None
    assert out["outcome"] == "pass"
    assert out["source_of_truth_entry_id"] == 9
    assert out["source_of_truth_version"] == 1

