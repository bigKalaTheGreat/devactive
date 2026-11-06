"""Stage 2.5B — approval provenance, superseding, snapshots.

Covers: explicit approval records (actor/timestamp/basis);
rejection of invalid, unauthorized, and agent-proposed approvals;
self-approval recorded as owner (never independent review); legacy
approved rows without provenance; supersede flow with history
preservation; snapshot capture, fidelity, and immutability;
task-scoped snapshot/result retrieval; ownership isolation.

All fixtures use synthetic data. The provider guard in
tests/conftest.py proves no AI calls: any unmocked
provider.generate would raise instead of reaching Baseten.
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
from app.verification.policy import VERIFICATION_POLICY_VERSION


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
            email=f"stage25b_{uuid.uuid4().hex[:8]}@test.com",
            username=f"stage25b_{uuid.uuid4().hex[:6]}",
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


async def make_task(client, token, criteria):
    resp = await client.post(
        "/verification/tasks",
        json={"title": "Provenance task", "criteria": criteria},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def criterion_payload(**overrides):
    payload = {
        "description": "Entry point exists",
        "source_type": "user_requirement",
        "authority": "authoritative",
        # Classified while proposed: approval requires a
        # policy-taxonomy requirement_class (Stage 3B).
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


def make_project(tmp_path: Path) -> Path:
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    (root / "entry.txt").write_text("hello\n", encoding="utf-8")
    return root


# -------------------------------------------------------------------
# Approval provenance
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_approve_records_actor_timestamp_basis(tmp_path):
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
                client, token, [criterion_payload()]
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            check_id = task["criteria"][0]["checks"][0]["id"]

            resp = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Reviewed against release checklist."},
                headers=auth_headers(token),
            )
            assert resp.status_code == 200, resp.text
            approved = resp.json()["criteria"][0]
            assert approved["status"] == "approved"
            assert approved["approved_by_user_id"] == user.id
            assert approved["approved_by_username"] == user.username
            assert approved["approved_at"] is not None
            assert (
                approved["approval_basis"]
                == "Reviewed against release checklist."
            )
            assert approved["provenance_complete"] is True
            # Owner self-approval is recorded, not independent review.
            assert approved["independent_review"] is False

            check = approved["checks"][0]
            assert check["id"] == check_id
            assert check["approved_by_user_id"] == user.id
            assert check["approved_by_username"] == user.username
            assert check["approved_at"] is not None
            assert check["provenance_complete"] is True
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_approve_rejects_invalid_and_foreign():
    await engine.dispose()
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
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]

            # Agent-proposed content can never be approved.
            agent_task = await make_task(
                client,
                owner_token,
                [
                    criterion_payload(
                        source_type="agent_suggestion",
                        authority="agent_proposed",
                    )
                ],
            )
            agent_criterion = agent_task["criteria"][0]["id"]
            denied_agent = await client.post(
                f"/verification/tasks/{agent_task['id']}/criteria/"
                f"{agent_criterion}/approve",
                json={"basis": "Looks fine."},
                headers=auth_headers(owner_token),
            )
            assert denied_agent.status_code == 400, denied_agent.text

            # Missing basis is rejected by request validation.
            denied_basis = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={},
                headers=auth_headers(owner_token),
            )
            assert denied_basis.status_code == 422, denied_basis.text

            # Foreign task criterion is not found for this user.
            denied_foreign = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Sneaky."},
                headers=auth_headers(stranger_token),
            )
            assert denied_foreign.status_code in (403, 404)
            assert denied_foreign.text

            # Unauthenticated approval is rejected.
            anon = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Anonymous."},
            )
            assert anon.status_code in (401, 403), anon.text

            # Approving twice is a conflict, not a silent no-op.
            first = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "First review."},
                headers=auth_headers(owner_token),
            )
            assert first.status_code == 200, first.text
            again = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Second review."},
                headers=auth_headers(owner_token),
            )
            assert again.status_code == 409, again.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_legacy_approved_rows_lack_provenance():
    """Pre-provenance approved rows stay identifiable as such.

    Genuine legacy rows are inserted directly through the model
    layer: the public API can no longer create approved criteria,
    so nothing it produces can be mistaken for legacy history.
    """
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        from app.verification.models import (
            AcceptanceCriterion,
            VerificationTask,
        )

        async with AsyncSessionLocal() as db:
            task_row = VerificationTask(
                user_id=user.id,
                title="Legacy task",
                task_type="general",
                status="draft",
            )
            db.add(task_row)
            await db.flush()
            legacy = AcceptanceCriterion(
                task_id=task_row.id,
                description="Legacy approved requirement",
                source_type="user_requirement",
                authority="authoritative",
                status="approved",
            )
            db.add(legacy)
            await db.commit()
            task_id = task_row.id

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            criterion = detail.json()["criteria"][0]
            assert criterion["status"] == "approved"
            assert criterion["approved_by_user_id"] is None
            assert criterion["approved_at"] is None
            assert criterion["approval_basis"] is None
            assert criterion["provenance_complete"] is False
            assert criterion["independent_review"] is False
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Superseding
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_supersede_preserves_original_and_links(tmp_path):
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
            original_text = task["criteria"][0]["description"]

            await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Initial review."},
                headers=auth_headers(token),
            )

            replaced = criterion_payload(
                description="Entry point exists (v2)",
                source_ref="specs/entry-v2.md",
            )
            resp = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/supersede",
                json={
                    "replacement": replaced,
                    "reason": "Requirement clarified in v2 spec.",
                },
                headers=auth_headers(token),
            )
            assert resp.status_code == 200, resp.text
            criteria = {
                c["id"]: c for c in resp.json()["criteria"]
            }

            original = criteria[criterion_id]
            assert original["status"] == "superseded"
            # Original content and provenance are preserved.
            assert original["description"] == original_text
            assert original["approved_by_user_id"] == user.id
            assert original["approval_basis"] == "Initial review."
            assert original["supersede_reason"] == (
                "Requirement clarified in v2 spec."
            )
            assert original["superseded_by_username"] == (
                user.username
            )
            assert original["superseded_at"] is not None

            new_id = original["superseded_by_criterion_id"]
            assert new_id is not None and new_id != criterion_id
            replacement = criteria[new_id]
            assert replacement["status"] == "proposed"
            assert (
                replacement["description"] == "Entry point exists (v2)"
            )
            # Replacement carries no inherited provenance.
            assert replacement["approved_by_user_id"] is None
            assert replacement["provenance_complete"] is False

            # Superseded checks are excluded from future runs.
            run = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert run.status_code == 201, run.text
            evaluated = {
                r["criterion_id"] for r in run.json()["results"]
            }
            assert criterion_id not in evaluated
            assert new_id in evaluated
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_supersede_rejects_invalid_transitions():
    await engine.dispose()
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

            # Proposed rows are edited directly, not superseded.
            denied = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/supersede",
                json={
                    "replacement": criterion_payload(),
                    "reason": "Too early.",
                },
                headers=auth_headers(token),
            )
            assert denied.status_code == 400, denied.text

            # Missing reason is rejected.
            await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/approve",
                json={"basis": "Review."},
                headers=auth_headers(token),
            )
            denied_reason = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/supersede",
                json={
                    "replacement": criterion_payload(),
                    "reason": "  ",
                },
                headers=auth_headers(token),
            )
            assert denied_reason.status_code in (400, 422)
            assert denied_reason.text

            # Superseding twice is rejected: the row is terminal.
            await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/supersede",
                json={
                    "replacement": criterion_payload(
                        description="v2"
                    ),
                    "reason": "First supersede.",
                },
                headers=auth_headers(token),
            )
            again = await client.post(
                f"/verification/tasks/{task_id}/criteria/"
                f"{criterion_id}/supersede",
                json={
                    "replacement": criterion_payload(
                        description="v3"
                    ),
                    "reason": "Second supersede.",
                },
                headers=auth_headers(token),
            )
            assert again.status_code == 400, again.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Snapshots
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_run_snapshot_matches_evaluated_checklist(tmp_path):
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
                    criterion_payload(),
                    criterion_payload(
                        description="Second requirement",
                        source_type="spec",
                    ),
                ],
            )
            task_id = task["id"]
            run = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert run.status_code == 201, run.text
            body = run.json()
            assert body["snapshot_available"] is True
            snapshot = body["snapshot"]
            assert snapshot["run_id"] == body["id"]
            assert snapshot["task_id"] == task_id
            assert snapshot["policy_version"]
            contents = snapshot["snapshot"]
            assert contents["policy_version"] == (
                snapshot["policy_version"]
            )
            assert len(contents["criteria"]) == 2
            assert {
                c["description"] for c in contents["criteria"]
            } == {"Entry point exists", "Second requirement"}
            check_methods = {
                c["method"] for c in contents["checks"]
            }
            assert check_methods == {"file_presence"}
            assert contents["criteria"][0]["authority"] == (
                "authoritative"
            )
            evaluated_ids = {
                r["check_id"] for r in body["results"]
            }
            snapshotted_ids = {
                c["id"] for c in contents["checks"]
            }
            assert evaluated_ids == snapshotted_ids
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_later_changes_do_not_rewrite_snapshots(tmp_path):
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

            first = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert first.status_code == 201, first.text
            first_snapshot = first.json()["snapshot"]["snapshot"]

            # Edit the live checklist after the run.
            await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {
                            "id": criterion_id,
                            "description": "Entry point exists (edited)",
                            "checks": [
                                {
                                    "description": "extra check",
                                    "method": "file_presence",
                                    "target_ref": "entry.txt",
                                }
                            ],
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            second = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert second.status_code == 201, second.text

            reread = await client.get(
                f"/verification/tasks/{task_id}/runs/"
                f"{first.json()['id']}",
                headers=auth_headers(token),
            )
            assert reread.status_code == 200, reread.text
            reread_snapshot = reread.json()["snapshot"]["snapshot"]
            assert reread_snapshot == first_snapshot
            assert reread_snapshot["criteria"][0]["description"] == (
                "Entry point exists"
            )
            assert len(reread_snapshot["checks"]) == 1
            assert (
                second.json()["snapshot"]["snapshot"]["criteria"][0][
                    "description"
                ]
                == "Entry point exists (edited)"
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_snapshot_rows_are_not_mutable(tmp_path):
    """No API surface updates or deletes snapshots or runs."""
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
            run = await client.post(
                f"/verification/tasks/{task['id']}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            run_id = run.json()["id"]
            for method, url, payload in [
                ("PUT", f"/verification/tasks/{task['id']}/runs/{run_id}", {}),
                (
                    "PATCH",
                    f"/verification/tasks/{task['id']}/runs/{run_id}",
                    {},
                ),
                (
                    "DELETE",
                    f"/verification/tasks/{task['id']}/runs/{run_id}",
                    None,
                ),
            ]:
                resp = await client.request(
                    method, url, json=payload,
                    headers=auth_headers(token),
                )
                assert resp.status_code in (404, 405), (
                    method,
                    resp.status_code,
                )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_legacy_runs_report_no_snapshot(tmp_path):
    """Runs created before snapshots existed are not misrepresented."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        from app.verification.models import VerificationRun

        async with AsyncSessionLocal() as db:
            legacy = VerificationRun(
                task_id=0,
                user_id=user.id,
                project_root=str(root),
                status="completed",
            )
            # Point at a real task so ownership scoping holds.
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test"
            ) as client:
                task = await make_task(
                    client, token, [criterion_payload()]
                )
                legacy.task_id = task["id"]
                db.add(legacy)
                await db.commit()
                await db.refresh(legacy)
                legacy_id = legacy.id

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task_id = task["id"]
            detail = await client.get(
                f"/verification/tasks/{task_id}/runs/{legacy_id}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            assert detail.json()["snapshot"] is None
            assert detail.json()["snapshot_available"] is False
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Approval-boundary enforcement (bypass regression tests)
# -------------------------------------------------------------------


async def _count_rows(*tables: str) -> dict:
    async with AsyncSessionLocal() as db:
        counts = {}
        for table in tables:
            counts[table] = (
                await db.execute(text(f"SELECT COUNT(*) FROM {table}"))
            ).scalar()
        return counts


@pytest.mark.asyncio
async def test_task_create_with_approved_is_rejected_cleanly():
    """Bypass 1: nested approved criteria on task creation -> 400."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        before = await _count_rows(
            "verification_tasks", "acceptance_criteria"
        )
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/verification/tasks",
                json={
                    "title": "Bypass task",
                    "criteria": [criterion_payload(status="approved")],
                },
                headers=auth_headers(token),
            )
            assert resp.status_code == 400, resp.text
            # No partial task or criterion may persist.
            listed = await client.get(
                "/verification/tasks", headers=auth_headers(token)
            )
            assert listed.status_code == 200, listed.text
            assert listed.json() == []
            after = await _count_rows(
                "verification_tasks", "acceptance_criteria"
            )
            assert after == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_upsert_cannot_introduce_or_set_approved():
    """Bypass 2/3: checklist create and update to approved -> 400."""
    await engine.dispose()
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

            created = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        criterion_payload(status="approved")
                    ]
                },
                headers=auth_headers(token),
            )
            assert created.status_code == 400, created.text

            updated = await client.post(
                f"/verification/tasks/{task_id}/checklist",
                json={
                    "criteria": [
                        {"id": criterion_id, "status": "approved"}
                    ]
                },
                headers=auth_headers(token),
            )
            assert updated.status_code == 400, updated.text

            # The existing criterion is untouched and still proposed.
            detail = await client.get(
                f"/verification/tasks/{task_id}",
                headers=auth_headers(token),
            )
            assert detail.status_code == 200, detail.text
            criteria = detail.json()["criteria"]
            assert len(criteria) == 1
            assert criteria[0]["id"] == criterion_id
            assert criteria[0]["status"] == "proposed"
            assert criteria[0]["provenance_complete"] is False
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_superseded_status_rejected_on_ordinary_paths():
    """Bypass 4: 'superseded' is never settable via create/upsert."""
    await engine.dispose()
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            denied_create = await client.post(
                "/verification/tasks",
                json={
                    "title": "Bypass task",
                    "criteria": [
                        criterion_payload(status="superseded")
                    ],
                },
                headers=auth_headers(token),
            )
            assert denied_create.status_code == 400, (
                denied_create.text
            )

            task = await make_task(
                client, token, [criterion_payload()]
            )
            denied_update = await client.post(
                f"/verification/tasks/{task['id']}/checklist",
                json={
                    "criteria": [
                        {
                            "id": task["criteria"][0]["id"],
                            "status": "superseded",
                        }
                    ]
                },
                headers=auth_headers(token),
            )
            assert denied_update.status_code == 400, (
                denied_update.text
            )
    finally:
        await delete_test_user(user.id)
