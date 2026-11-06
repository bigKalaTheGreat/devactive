"""Stage 3C (scoring, coverage, decisions) and Stage 3D (API).

Covers: weighted scoring and edge cases; coverage rules; overall
decision precedence (Rules 1-7); zero-weight mandatory gates;
policy registry behavior; ownership-scoped evaluation endpoints;
safe error mapping (404/409/422/500); duplicate and concurrent
creation safety; transaction rollback guarantees.

All fixtures use synthetic data. The provider guard in
tests/conftest.py proves no AI calls: any unmocked
provider.generate would raise instead of reaching Baseten.
"""

import asyncio
import tempfile
import uuid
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
from app.verification.evaluation import decide_overall
from app.verification.models import (
    CheckResult,
    CriterionEvaluation,
    Evaluation,
    RunChecklistSnapshot,
)
from app.verification.policy import (
    EVALUATION_POLICY_VERSION,
    EVALUATION_THRESHOLD,
    get_evaluation_policy,
)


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
            email=f"stage3cd_{uuid.uuid4().hex[:8]}@test.com",
            username=f"stage3cd_{uuid.uuid4().hex[:6]}",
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
        json={"title": "Stage 3CD task", "criteria": criteria},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def approve_all(client, token, task):
    for criterion in task["criteria"]:
        resp = await client.post(
            f"/verification/tasks/{task['id']}/criteria/"
            f"{criterion['id']}/approve",
            json={"basis": "Reviewed for 3CD."},
            headers=auth_headers(token),
        )
        assert resp.status_code == 200, resp.text


async def make_run(client, token, task_id, root):
    resp = await client.post(
        f"/verification/tasks/{task_id}/runs",
        json={"project_root": str(root)},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


async def post_evaluation(client, token, task_id, run_id, body=None):
    return await client.post(
        f"/verification/tasks/{task_id}/runs/{run_id}/evaluations",
        json={} if body is None else body,
        headers=auth_headers(token),
    )


async def count_evaluations() -> tuple[int, int]:
    async with AsyncSessionLocal() as db:
        evaluations = (
            await db.execute(select(func.count(Evaluation.id)))
        ).scalar()
        criterion_evals = (
            await db.execute(
                select(func.count(CriterionEvaluation.id))
            )
        ).scalar()
        return evaluations, criterion_evals


def row(criterion_id, outcome, mandatory=True, weight=None):
    return {
        "criterion": {
            "id": criterion_id,
            "is_mandatory": mandatory,
            "weight": weight,
        },
        "decided": {
            "outcome": outcome,
            "supporting_check_ids": [],
            "contradictory_check_ids": [],
            "evidence_refs": [],
            "reason": "unit",
        },
        "independent_review": False,
    }


POLICY = get_evaluation_policy(EVALUATION_POLICY_VERSION)


# -------------------------------------------------------------------
# decide_overall unit rules (Rules 1-7)
# -------------------------------------------------------------------


def test_rule1_mandatory_fail_beats_score():
    overall = decide_overall(
        [
            row(1, "pass", mandatory=True, weight=100.0),
            row(2, "fail", mandatory=True, weight=0.0),
        ],
        [],
        POLICY,
    )
    assert overall["decision"] == "FAILED"
    assert overall["decision_reason"] == "mandatory_criterion_failed"


def test_rule2_mandatory_unresolved_beats_score():
    for outcome in ("blocked", "needs_human_review", "incomplete"):
        overall = decide_overall(
            [
                row(1, "pass", mandatory=True, weight=100.0),
                row(2, outcome, mandatory=True, weight=100.0),
            ],
            [],
            POLICY,
        )
        assert overall["decision"] == "UNVERIFIED", outcome
        assert overall["decision_reason"] == (
            "mandatory_criterion_unresolved"
        ), outcome


def test_rule3_no_eligible_criteria():
    overall = decide_overall([], [{"criterion_id": 9}], POLICY)
    assert overall["decision"] == "UNVERIFIED"
    assert overall["decision_reason"] == "no_eligible_criteria"
    assert overall["score"] is None
    assert overall["coverage"] is None


def test_rule4_incomplete_coverage():
    overall = decide_overall(
        [
            row(1, "pass", mandatory=True, weight=1.0),
            row(2, "blocked", mandatory=False, weight=1.0),
        ],
        [],
        POLICY,
    )
    assert overall["decision"] == "UNVERIFIED"
    assert overall["decision_reason"] == "incomplete_coverage"
    assert overall["coverage"] == 0.5


def test_rule5_zero_total_weight():
    overall = decide_overall(
        [
            row(1, "pass", mandatory=True, weight=0.0),
            row(2, "pass", mandatory=False, weight=0.0),
        ],
        [],
        POLICY,
    )
    assert overall["decision"] == "UNVERIFIED"
    assert overall["decision_reason"] == (
        "score_unavailable_zero_total_weight"
    )
    assert overall["score"] is None
    assert overall["coverage"] == 1.0


def test_rule5_no_decided_criteria():
    overall = decide_overall(
        [row(1, "blocked", mandatory=False, weight=1.0)],
        [],
        POLICY,
    )
    assert overall["decision"] == "UNVERIFIED"
    assert overall["score"] is None
    assert overall["coverage"] == 0.0


def test_rule6_below_threshold():
    overall = decide_overall(
        [
            row(1, "pass", mandatory=True, weight=3.0),
            row(2, "fail", mandatory=False, weight=1.0),
        ],
        [],
        POLICY,
    )
    assert overall["score"] == 0.75
    assert overall["decision"] == "PARTIALLY VERIFIED"
    assert overall["decision_reason"] == "below_threshold"


def test_rule7_threshold_satisfied():
    overall = decide_overall(
        [
            row(1, "pass", mandatory=True, weight=19.0),
            row(2, "fail", mandatory=False, weight=1.0),
        ],
        [],
        POLICY,
    )
    assert overall["score"] == 0.95
    assert overall["decision"] == "VERIFIED"
    assert overall["decision_reason"] == "threshold_satisfied"


def test_null_weight_defaults_to_one():
    overall = decide_overall(
        [
            row(1, "pass", mandatory=True, weight=None),
            row(2, "fail", mandatory=False, weight=3.0),
        ],
        [],
        POLICY,
    )
    assert overall["score"] == pytest.approx(0.25)


def test_zero_weight_mandatory_still_gates():
    failing = decide_overall(
        [row(1, "fail", mandatory=True, weight=0.0)], [], POLICY
    )
    assert failing["decision"] == "FAILED"
    blocked = decide_overall(
        [row(1, "blocked", mandatory=True, weight=0.0)], [], POLICY
    )
    assert blocked["decision"] == "UNVERIFIED"
    assert blocked["decision_reason"] == (
        "mandatory_criterion_unresolved"
    )


def test_excluded_never_participate():
    overall = decide_overall(
        [row(1, "pass", mandatory=True, weight=1.0)],
        [
            {"criterion_id": 2, "reason": "proposed",
             "mandatory": True},
            {"criterion_id": 3, "reason": "agent_sourced",
             "mandatory": False},
        ],
        POLICY,
    )
    assert overall["coverage_counts"]["excluded"] == 2
    assert overall["coverage_counts"]["total_eligible"] == 1
    assert overall["coverage"] == 1.0
    assert overall["mandatory_summary"]["excluded_mandatory"] == 1
    assert overall["decision"] == "VERIFIED"


def test_negative_snapshot_weight_is_integrity_violation():
    from app.verification.evaluation import EvidenceIntegrityError

    with pytest.raises(EvidenceIntegrityError):
        decide_overall(
            [row(1, "pass", mandatory=True, weight=-1.0)], [], POLICY
        )


# -------------------------------------------------------------------
# Scoring and coverage through the API
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_weighted_score_partially_verified_via_api(tmp_path):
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
                        description="Heavy present",
                        weight=3.0,
                        is_mandatory=False,
                    ),
                    criterion_payload(
                        description="Light absent",
                        weight=1.0,
                        is_mandatory=False,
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            resp = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["decision"] == "PARTIALLY VERIFIED"
            assert body["decision_reason"] == "below_threshold"
            assert body["score"] == pytest.approx(0.75)
            assert body["coverage"] == 1.0
            assert body["policy_version"] == EVALUATION_POLICY_VERSION
            assert body["policy_snapshot"]["verification_threshold"] == (
                EVALUATION_THRESHOLD
            )
            assert len(body["criterion_evaluations"]) == 2
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_zero_total_weight_via_api(tmp_path):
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
                        description="Weightless one", weight=0.0
                    ),
                    criterion_payload(
                        description="Weightless two", weight=0.0
                    ),
                ],
            )
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            resp = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["decision"] == "UNVERIFIED"
            assert body["decision_reason"] == (
                "score_unavailable_zero_total_weight"
            )
            assert body["score"] is None
            assert body["coverage"] == 1.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_multiple_checks_contribute_once_via_api(tmp_path):
    """Two passing checks under one criterion cast one vote."""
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
                        description="Double-checked",
                        weight=2.0,
                        is_mandatory=False,
                        checks=[
                            {
                                "description": "first sighting",
                                "method": "file_presence",
                                "target_ref": "entry.txt",
                            },
                            {
                                "description": "second sighting",
                                "method": "file_presence",
                                "target_ref": "entry.txt",
                            },
                        ],
                    ),
                    criterion_payload(
                        description="Single failure",
                        weight=2.0,
                        is_mandatory=False,
                        checks=[
                            {
                                "description": "missing",
                                "method": "file_presence",
                                "target_ref": "nope.txt",
                            }
                        ],
                    ),
                ],
            )
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            resp = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            # One criterion-level vote each: (2*1 + 2*0) / 4.
            assert body["score"] == pytest.approx(0.5)
            assert body["decision"] == "PARTIALLY VERIFIED"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_client_cannot_override_threshold(tmp_path):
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
                        description="Heavy present",
                        weight=3.0,
                        is_mandatory=False,
                    ),
                    criterion_payload(
                        description="Light absent",
                        weight=1.0,
                        is_mandatory=False,
                        checks=[
                            {
                                "description": "missing",
                                "method": "file_presence",
                                "target_ref": "nope.txt",
                            }
                        ],
                    ),
                ],
            )
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            # A supplied threshold must be ignored: extra fields are
            # not part of the request schema and policy stays eval-1.
            resp = await post_evaluation(
                client,
                token,
                task["id"],
                run["id"],
                {"policy_version": "eval-1", "threshold": 0.1},
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["policy_snapshot"][
                "verification_threshold"
            ] == 0.95
            assert body["decision"] == "PARTIALLY VERIFIED"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unknown_policy_rejected_via_api(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            before = await count_evaluations()
            resp = await post_evaluation(
                client,
                token,
                task["id"],
                run["id"],
                {"policy_version": "eval-99"},
            )
            assert resp.status_code == 422, resp.text
            assert await count_evaluations() == before
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Evaluation endpoints: access control and retrieval
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_api_create_list_detail_flow(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)

            created = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert created.status_code == 201, created.text
            body = created.json()
            assert body["decision"] == "VERIFIED"
            assert body["score"] == 1.0
            assert body["coverage"] == 1.0
            assert body["run_id"] == run["id"]
            assert body["task_id"] == task["id"]
            assert len(body["criterion_evaluations"]) == 1
            first = body["criterion_evaluations"][0]
            assert first["outcome"] == "pass"
            assert first["snapshot_definition"]["description"] == (
                "Entry point exists"
            )

            listed = await client.get(
                f"/verification/tasks/{task['id']}/runs/"
                f"{run['id']}/evaluations",
                headers=auth_headers(token),
            )
            assert listed.status_code == 200, listed.text
            assert [row["id"] for row in listed.json()] == [
                body["id"]
            ]

            detail = await client.get(
                f"/verification/tasks/{task['id']}/runs/"
                f"{run['id']}/evaluations/{body['id']}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["decision"] == "VERIFIED"
            assert len(detail.json()["criterion_evaluations"]) == 1
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_api_ownership_isolation(tmp_path):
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
            task = await make_task(
                client, owner_token, [criterion_payload()]
            )
            await approve_all(client, owner_token, task)
            run = await make_run(
                client, owner_token, task["id"], root
            )
            created = await post_evaluation(
                client, owner_token, task["id"], run["id"]
            )
            assert created.status_code == 201, created.text
            evaluation_id = created.json()["id"]

            stranger_task = await make_task(
                client, stranger_token, [criterion_payload()]
            )

            denied_create = await post_evaluation(
                client, stranger_token, task["id"], run["id"]
            )
            assert denied_create.status_code in (403, 404)

            denied_list = await client.get(
                f"/verification/tasks/{task['id']}/runs/"
                f"{run['id']}/evaluations",
                headers=auth_headers(stranger_token),
            )
            assert denied_list.status_code in (403, 404)

            denied_detail = await client.get(
                f"/verification/tasks/{task['id']}/runs/"
                f"{run['id']}/evaluations/{evaluation_id}",
                headers=auth_headers(stranger_token),
            )
            assert denied_detail.status_code in (403, 404)

            # A valid evaluation id under the stranger's own task
            # is a different scope: still not found.
            scoped_miss = await client.get(
                f"/verification/tasks/{stranger_task['id']}/runs/"
                f"{run['id']}/evaluations/{evaluation_id}",
                headers=auth_headers(stranger_token),
            )
            assert scoped_miss.status_code == 404

            # The owner's records are untouched and still readable.
            detail = await client.get(
                f"/verification/tasks/{task['id']}/runs/"
                f"{run['id']}/evaluations/{evaluation_id}",
                headers=auth_headers(owner_token),
            )
            assert detail.status_code == 200, detail.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_api_cross_task_run_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            first = await make_task(
                client, token, [criterion_payload()]
            )
            second = await make_task(
                client, token, [criterion_payload()]
            )
            await approve_all(client, token, first)
            await approve_all(client, token, second)
            run = await make_run(
                client, token, second["id"], root
            )
            resp = await post_evaluation(
                client, token, first["id"], run["id"]
            )
            assert resp.status_code == 404, resp.text

            listed = await client.get(
                f"/verification/tasks/{first['id']}/runs/"
                f"{run['id']}/evaluations",
                headers=auth_headers(token),
            )
            assert listed.status_code == 404, listed.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_api_unauthenticated_rejected(tmp_path):
    await engine.dispose()
    user = await create_test_user()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/verification/tasks/1/runs/1/evaluations", json={}
            )
            assert resp.status_code in (401, 403), resp.text
            listed = await client.get(
                "/verification/tasks/1/runs/1/evaluations"
            )
            assert listed.status_code in (401, 403), listed.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_api_no_update_or_delete(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            created = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert created.status_code == 201, created.text
            evaluation_id = created.json()["id"]
            base = (
                f"/verification/tasks/{task['id']}/runs/"
                f"{run['id']}/evaluations"
            )
            for method in ("put", "patch", "delete"):
                collection = await client.request(
                    method, base, headers=auth_headers(token)
                )
                assert collection.status_code == 405, method
                detail = await client.request(
                    method,
                    f"{base}/{evaluation_id}",
                    headers=auth_headers(token),
                )
                assert detail.status_code == 405, method
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Error mapping and transaction safety through the API
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_api_missing_snapshot_returns_422(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            async with AsyncSessionLocal() as db:
                await db.execute(
                    text(
                        "DELETE FROM run_checklist_snapshots "
                        "WHERE run_id = :rid"
                    ),
                    {"rid": run["id"]},
                )
                await db.commit()
            before = await count_evaluations()
            resp = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert resp.status_code == 422, resp.text
            assert await count_evaluations() == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_api_integrity_violation_returns_safe_500(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            async with AsyncSessionLocal() as db:
                result = (
                    await db.execute(
                        select(CheckResult).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalars().one()
                await db.delete(result)
                await db.commit()
            before = await count_evaluations()
            resp = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert resp.status_code == 500, resp.text
            assert "inconsistent verification data" in resp.text
            assert "Traceback" not in resp.text
            # Nothing persisted and the run's results are intact.
            assert await count_evaluations() == before
            async with AsyncSessionLocal() as db:
                remaining = (
                    await db.execute(
                        select(func.count(CheckResult.id)).where(
                            CheckResult.run_id == run["id"]
                        )
                    )
                ).scalar()
                assert remaining == 0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_api_duplicate_returns_409_with_reference(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            first = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert first.status_code == 201, first.text
            evaluation_id = first.json()["id"]
            before = await count_evaluations()
            again = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert again.status_code == 409, again.text
            assert again.json()["detail"]["evaluation_id"] == (
                evaluation_id
            )
            assert await count_evaluations() == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_api_concurrent_duplicates_create_single_row(tmp_path):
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            first, second = await asyncio.gather(
                post_evaluation(client, token, task["id"], run["id"]),
                post_evaluation(client, token, task["id"], run["id"]),
            )
            assert sorted(
                [first.status_code, second.status_code]
            ) == [201, 409]
            evaluations, criterion_evals = await count_evaluations()
            # Exactly the one row from this run: no duplicates.
            async with AsyncSessionLocal() as db:
                run_evals = (
                    await db.execute(
                        select(func.count(Evaluation.id)).where(
                            Evaluation.run_id == run["id"]
                        )
                    )
                ).scalar()
                assert run_evals == 1
            assert evaluations >= 1
            assert criterion_evals >= 1
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_criterion_rows_cannot_orphan(tmp_path):
    """Every criterion row references a persisted evaluation."""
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
            await approve_all(client, token, task)
            run = await make_run(client, token, task["id"], root)
            created = await post_evaluation(
                client, token, task["id"], run["id"]
            )
            assert created.status_code == 201, created.text
            async with AsyncSessionLocal() as db:
                orphans = (
                    await db.execute(
                        select(func.count(CriterionEvaluation.id)).where(
                            CriterionEvaluation.evaluation_id.notin_(
                                select(Evaluation.id)
                            )
                        )
                    )
                ).scalar()
                assert orphans == 0
    finally:
        await delete_test_user(user.id)
