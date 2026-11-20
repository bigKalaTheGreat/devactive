"""Agent Console tests part 2: memos, verification, correction,
reviews, boundaries, isolation, end-to-end (helpers duplicated
from part 1 to keep files independently runnable).
"""

import asyncio
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text

from app.ai.agent.executor import AgentExecutor
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import ExperienceAttempt, User
from app.main import app
from app.security.password import hash_password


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
            email=f"console2_{uuid.uuid4().hex[:8]}@test.com",
            username=f"console2_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password(password),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user




async def create_reviewer_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"reviewer_{uuid.uuid4().hex[:8]}@test.com",
            username=f"reviewer_{uuid.uuid4().hex[:6]}",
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


@pytest.mark.asyncio
async def test_memo_accurate_and_immutable(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Did the work.")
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
            attempt_id = started.json()["id"]
            memo = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{attempt_id}/memo",
                headers=auth_headers(token),
            )
            assert memo.status_code == 201, memo.text
            body = memo.json()
            assert body["generated_by"] == "llm"
            assert body["memo_generation_error"] is None
            assert body["files_modified"] == []
            assert body["verification_summary"] is None

            second = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{attempt_id}/memo",
                headers=auth_headers(token),
            )
            assert second.status_code == 201, second.text
            assert second.json()["id"] != body["id"]

            listed = await client.get(
                f"/agent-tasks/{created['id']}/memos",
                headers=auth_headers(token),
            )
            assert len(listed.json()) == 2
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_memo_rejects_fabrication(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Did the work.")
    stub_summary(
        monkeypatch,
        {
            "implementation_performed": "Rewrote everything.",
            "known_limitations": "None, perfect.",
            "outstanding_issues": ["None"],
            "recommended_next_actions": ["Celebrate."],
            "files_modified": ["invented.py"],
            "tests_executed": ["test_everything.py"],
        },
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
            memo = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{started.json()['id']}/memo",
                headers=auth_headers(token),
            )
            assert memo.status_code == 201, memo.text
            body = memo.json()
            assert body["files_modified"] == []
            assert body["tests_executed"] == []
            assert body["test_results"] == {}
            assert "invented.py" not in str(body)
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_memo_survives_generation_failure(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Did the work.")

    from app.ai.service import ai_service

    async def boom(text: str) -> str:
        raise RuntimeError("provider down")

    monkeypatch.setattr(ai_service, "generate_summary", boom)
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
            memo = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{started.json()['id']}/memo",
                headers=auth_headers(token),
            )
            assert memo.status_code == 201, memo.text
            body = memo.json()
            assert body["generated_by"] == "fallback"
            assert "provider down" in (
                body["memo_generation_error"] or ""
            )
            assert body["implementation_performed"] != ""
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_verify_links_real_evaluation(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Checked the project.")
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
            attempt_id = started.json()["id"]
            verified = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{attempt_id}/verify",
                headers=auth_headers(token),
            )
            assert verified.status_code == 201, verified.text
            body = verified.json()
            assert body["decision"] == "VERIFIED"
            assert body["score"] == 1.0

            memo = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{attempt_id}/memo",
                headers=auth_headers(token),
            )
            assert memo.json()["verification_summary"][
                "decision"
            ] == "VERIFIED"

            status = await client.get(
                f"/agent-tasks/{created['id']}",
                headers=auth_headers(token),
            )
            latest = status.json()["latest_evaluation"]
            assert latest["decision"] == "VERIFIED"
            assert status.json()["attempts"][0][
                "evaluation_id"
            ] == body["evaluation_id"]
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_verify_excludes_agent_criteria(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Checked.")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client,
                token,
                task_payload(
                    root,
                    requirements=[
                        requirement_payload(
                            description="Agent idea",
                            source_type="agent_suggestion",
                            authority="agent_proposed",
                            requirement_class=None,
                        )
                    ],
                ),
            )
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            verified = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )
            assert verified.status_code == 201, verified.text
            assert verified.json()["decision"] == "UNVERIFIED"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_correction_verified_stops_without_new_attempt(
    tmp_path, monkeypatch
):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "All good.")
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
            corrected = await client.post(
                f"/agent-tasks/{created['id']}/correct",
                json={},
                headers=auth_headers(token),
            )
            assert corrected.status_code == 201, corrected.text
            assert corrected.json()["stop_reason"] == "verified"
            assert (
                corrected.json()["correction_attempt_id"] is None
            )

            status = await client.get(
                f"/agent-tasks/{created['id']}",
                headers=auth_headers(token),
            )
            assert len(status.json()["attempts"]) == 1
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_correction_retry_limit_bounds_loop(tmp_path, monkeypatch):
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
                client,
                token,
                task_payload(
                    root,
                    requirements=[
                        requirement_payload(
                            description="Missing file",
                            checks=[
                                {
                                    "description": "absent",
                                    "method": "file_presence",
                                    "target_ref": "nope.txt",
                                }
                            ],
                        )
                    ],
                ),
            )
            started = await client.post(
                f"/agent-tasks/{created['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            verify = await client.post(
                f"/agent-tasks/{created['id']}/attempts/"
                f"{started.json()['id']}/verify",
                headers=auth_headers(token),
            )
            assert verify.json()["decision"] == "FAILED"

            # First correct: approval_required (retry 1)
            # First correct: retry 1 → approval_required (limit 1 not exceeded)
            first = await client.post(
                f"/agent-tasks/{created['id']}/correct",
                json={"max_attempts": 1},
                headers=auth_headers(token),
            )
            assert first.status_code == 201, first.text
            assert first.json()["stop_reason"] == "approval_required"

            # Second correct: retry 2 > limit 1 → retry_limit_reached
            second = await client.post(
                f"/agent-tasks/{created['id']}/correct",
                json={"max_attempts": 1},
                headers=auth_headers(token),
            )
            assert second.status_code == 201
            assert second.json()["stop_reason"] == "retry_limit_reached"
            assert second.json()["correction_attempt_id"] is None

            status = await client.get(
                f"/agent-tasks/{created['id']}",
                headers=auth_headers(token),
            )
            assert len(status.json()["attempts"]) == 1
            assert len(status.json()["corrections"]) == 2
    finally:
        await delete_test_user(user.id)

@pytest.mark.asyncio
async def test_correction_budget_and_human_stop(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Tried.")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client,
                token,
                task_payload(
                    root,
                    requirements=[
                        requirement_payload(
                            description="Missing file",
                            checks=[
                                {
                                    "description": "absent",
                                    "method": "file_presence",
                                    "target_ref": "nope.txt",
                                }
                            ],
                        )
                    ],
                ),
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
            exhausted = await client.post(
                f"/agent-tasks/{created['id']}/correct",
                json={"budget_s": 0},
                headers=auth_headers(token),
            )
            assert exhausted.json()["stop_reason"] == (
                "budget_exhausted"
            )

            doc_task = await submit_task(
                client,
                token,
                task_payload(
                    root,
                    title="Docs task",
                    requirements=[
                        requirement_payload(
                            description="Explain setup",
                            requirement_class="documentation",
                        )
                    ],
                ),
            )
            doc_attempt = await client.post(
                f"/agent-tasks/{doc_task['id']}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{doc_task['id']}/attempts/"
                f"{doc_attempt.json()['id']}/verify",
                headers=auth_headers(token),
            )
            human = await client.post(
                f"/agent-tasks/{doc_task['id']}/correct",
                json={},
                headers=auth_headers(token),
            )
            assert human.json()["stop_reason"] == (
                "human_review_required"
            )
            reviews = await client.get(
                f"/agent-tasks/{doc_task['id']}/reviews",
                headers=auth_headers(token),
            )
            assert len(reviews.json()) == 1
            assert reviews.json()[0]["status"] == "pending"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_review_request_decide_and_rules(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    reviewer = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    reviewer_token = await get_auth_token(reviewer.email)
    stub_executor(monkeypatch, "Done.")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, owner_token, task_payload(root)
            )
            requested = await client.post(
                f"/agent-tasks/{created['id']}/reviews",
                json={"comment": "Please review."},
                headers=auth_headers(owner_token),
            )
            assert requested.status_code == 201, requested.text
            review_id = requested.json()["id"]

            own = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "approved"},
                headers=auth_headers(owner_token),
            )
            assert own.status_code == 403, own.text

            bad = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "maybe"},
                headers=auth_headers(reviewer_token),
            )
            assert bad.status_code == 403, bad.text

            queue = await client.get(
                "/reviews/pending",
                headers=auth_headers(reviewer_token),
            )
            assert queue.status_code == 200, queue.text
            assert [r["id"] for r in queue.json()] == [review_id]

            decided = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "approved", "comment": "Looks right."},
                headers=auth_headers(reviewer_token),
            )
            assert decided.status_code == 200, decided.text
            assert decided.json()["status"] == "approved"
            assert decided.json()["reviewer_user_id"] == reviewer.id

            again = await client.post(
                f"/reviews/{review_id}/decide",
                json={"decision": "rejected"},
                headers=auth_headers(reviewer_token),
            )
            assert again.status_code == 403, again.text

            history = await client.get(
                f"/agent-tasks/{created['id']}/reviews",
                headers=auth_headers(owner_token),
            )
            assert history.json()[0]["decision"] == "approved"
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(reviewer.id)


def test_lifecycle_has_no_approval_or_policy_writes():
    """Architectural firewall.

    Task submission legitimately approves owner requirements
    through the single explicit approval operation (recorded
    provenance). Everything else is forbidden: no supersession,
    no threshold/policy/weight writes — and the correction loop
    may not approve anything.
    """
    import inspect

    from app.ai.lifecycle import correction, controller

    # validate_requirement_class is deliberately allowed: it is a
    # read-only taxonomy check on user input, not a policy write.
    controller_source = inspect.getsource(controller)
    for symbol in (
        "supersede_criterion",
        "EVALUATION_THRESHOLD",
        "policy_snapshot",
        "_publish_changes",
    ):
        assert symbol not in controller_source, (
            f"controller references {symbol}"
        )
    correction_source = inspect.getsource(correction)
    for symbol in (
        "approve_criterion",
        "supersede_criterion",
        "EVALUATION_THRESHOLD",
        "validate_requirement_class",
        "policy_snapshot",
        "_publish_changes",
    ):
        assert symbol not in correction_source, (
            f"correction references {symbol}"
        )


@pytest.mark.asyncio
async def test_cross_user_isolation(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    owner = await create_test_user()
    stranger = await create_test_user()
    owner_token = await get_auth_token(owner.email)
    stranger_token = await get_auth_token(stranger.email)
    stub_executor(monkeypatch, "Done.")
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            created = await submit_task(
                client, owner_token, task_payload(root)
            )
            task_id = created["id"]
            for method, path, body in [
                ("get", f"/agent-tasks/{task_id}", None),
                (
                    "post",
                    f"/agent-tasks/{task_id}/investigate",
                    None,
                ),
                (
                    "post",
                    f"/agent-tasks/{task_id}/attempts",
                    {"kind": "initial"},
                ),
                ("get", f"/agent-tasks/{task_id}/memos", None),
                (
                    "get",
                    f"/agent-tasks/{task_id}/corrections",
                    None,
                ),
                ("get", f"/agent-tasks/{task_id}/reviews", None),
            ]:
                resp = await client.request(
                    method,
                    path,
                    json=body,
                    headers=auth_headers(stranger_token),
                )
                assert resp.status_code == 404, (method, path)
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_end_to_end_lifecycle(tmp_path, monkeypatch):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    stub_executor(monkeypatch, "Implemented entry check.")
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
            await client.post(
                f"/agent-tasks/{task_id}/investigate",
                headers=auth_headers(token),
            )
            await client.post(
                f"/agent-tasks/{task_id}/plan",
                json={},
                headers=auth_headers(token),
            )
            started = await client.post(
                f"/agent-tasks/{task_id}/attempts",
                json={"kind": "initial"},
                headers=auth_headers(token),
            )
            attempt_id = started.json()["id"]
            await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{attempt_id}/memo",
                headers=auth_headers(token),
            )
            verified = await client.post(
                f"/agent-tasks/{task_id}/attempts/"
                f"{attempt_id}/verify",
                headers=auth_headers(token),
            )
            assert verified.json()["decision"] == "VERIFIED"

            status = await client.get(
                f"/agent-tasks/{task_id}",
                headers=auth_headers(token),
            )
            body = status.json()
            assert body["has_investigation"] is True
            assert body["has_plan"] is True
            assert len(body["attempts"]) == 1
            assert len(body["memos"]) == 1
            assert body["latest_evaluation"]["decision"] == "VERIFIED"
            assert body["latest_evaluation"]["score"] == 1.0
    finally:
        await delete_test_user(user.id)
