"""Stage 2 — Evidence-linked check runner tests.

Covers, against real temporary project directories:
- file presence pass / missing-file fail with linked evidence
- syntax validation pass / fail / unsupported-language blocked
- human-judgment methods -> needs_human_review
- execution methods (test/build/...) -> blocked, never executed
- unknown methods and missing/escaping targets -> blocked
- multiple checks per criterion, history intact across reruns
- ownership isolation, invalid project roots, empty checklists
- read-only guarantees (byte-identical project after runs)
- evidence persistence, retrieval, and secret redaction
- no task-level scores or decisions (Stage 3 exclusion)

The provider guard in tests/conftest.py proves no AI calls: any
unmocked provider.generate would raise instead of reaching Baseten.
"""

import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

import tempfile

from app.core.config import settings


@pytest.fixture(autouse=True)
def _allow_temp_projects(monkeypatch):
    """Register the OS temp dir so tmp_path projects are authorized."""
    monkeypatch.setattr(
        settings,
        "verification_project_roots",
        tempfile.gettempdir(),
    )

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password
from app.verification.models import AcceptanceCriterion, VerificationCheck
from app.verification.service import verification_service


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"stage2_{uuid.uuid4().hex[:8]}@test.com",
            username=f"stage2_{uuid.uuid4().hex[:6]}",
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
    root.mkdir()
    (root / "app.py").write_text(
        'API_KEY = "sk-live-abc123"\n'
        "\n"
        "\n"
        "def hello():\n"
        '    return "hello"\n',
        encoding="utf-8",
    )
    (root / "broken.py").write_text(
        "def broken(:\n    pass\n", encoding="utf-8"
    )
    (root / "notes.xyz").write_text("not a language\n", encoding="utf-8")
    return root


def snapshot(root: Path) -> dict:
    digest = {}
    for path in sorted(root.rglob("*")):
        if path.is_file():
            digest[str(path.relative_to(root))] = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
    return digest


async def create_task(client, token, criteria):
    resp = await client.post(
        "/verification/tasks",
        json={"title": "Runner task", "criteria": criteria},
        headers=auth_headers(token),
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


# -------------------------------------------------------------------
# Read-only evaluation: pass / fail / blocked
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_file_presence_pass_with_linked_evidence(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client,
                token,
                [
                    {
                        "description": "Entry point exists",
                        "source_type": "user_requirement",
                        "authority": "authoritative",
                        "checks": [
                            {
                                "description": "app.py present",
                                "method": "file_presence",
                                "target_ref": "app.py",
                            }
                        ],
                    }
                ],
            )
            task_id = task["id"]
            criterion_id = task["criteria"][0]["id"]
            check_id = task["criteria"][0]["checks"][0]["id"]

            resp = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert len(body["results"]) == 1
            result = body["results"][0]
            assert result["status"] == "pass"
            assert result["check_id"] == check_id

            evidence = result["evidence"]
            assert evidence["run_id"] == body["id"]
            assert evidence["task_id"] == task_id
            assert evidence["criterion_id"] == criterion_id
            assert evidence["check_id"] == check_id
            assert evidence["method"] == "file_presence"
            assert evidence["path"] == "app.py"
            assert "def hello" in evidence["excerpt"]
            # Secrets in project files must not land in evidence.
            assert "sk-live-abc123" not in evidence["excerpt"]
            assert "[REDACTED]" in evidence["excerpt"]
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_missing_file_fails_with_evidence(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client,
                token,
                [
                    {
                        "description": "Migration exists",
                        "source_type": "spec",
                        "authority": "authoritative",
                        "checks": [
                            {
                                "description": "migration present",
                                "method": "file_presence",
                                "target_ref": "missing.py",
                            }
                        ],
                    }
                ],
            )
            resp = await client.post(
                f"/verification/tasks/{task['id']}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            result = resp.json()["results"][0]
            assert result["status"] == "fail"
            assert result["evidence"]["evidence_type"] == "file_missing"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_syntax_valid_pass_and_invalid_fail(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client,
                token,
                [
                    {
                        "description": "Sources parse",
                        "source_type": "test",
                        "authority": "authoritative",
                        "checks": [
                            {
                                "description": "app.py parses",
                                "method": "static_analysis",
                                "target_ref": "app.py",
                            },
                            {
                                "description": "broken.py parses",
                                "method": "static_analysis",
                                "target_ref": "broken.py",
                            },
                        ],
                    }
                ],
            )
            resp = await client.post(
                f"/verification/tasks/{task['id']}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            results = {
                r["evidence"]["target_ref"]: r
                for r in resp.json()["results"]
            }
            assert results["app.py"]["status"] == "pass"
            assert (
                results["app.py"]["evidence"]["evidence_type"]
                == "syntax_valid"
            )
            assert results["broken.py"]["status"] == "fail"
            assert (
                results["broken.py"]["evidence"]["evidence_type"]
                == "syntax_errors"
            )
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unsupported_language_is_blocked(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client,
                token,
                [
                    {
                        "description": "Notes parse",
                        "source_type": "documentation",
                        "authority": "supporting",
                        "checks": [
                            {
                                "description": "notes parse",
                                "method": "static_analysis",
                                "target_ref": "notes.xyz",
                            }
                        ],
                    }
                ],
            )
            resp = await client.post(
                f"/verification/tasks/{task['id']}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            result = resp.json()["results"][0]
            assert result["status"] == "blocked"
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Methods that must not execute: human vs withheld execution
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_human_methods_need_review_and_exec_blocked(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client,
                token,
                [
                    {
                        "description": "Judgment and execution",
                        "source_type": "acceptance_criteria",
                        "authority": "authoritative",
                        "checks": [
                            {
                                "description": "looks good",
                                "method": "human_judgment",
                            },
                            {
                                "description": "readable docs",
                                "method": "documentation_check",
                            },
                            {
                                "description": "tests pass",
                                "method": "test",
                            },
                            {
                                "description": "build works",
                                "method": "build",
                            },
                        ],
                    }
                ],
            )
            before = snapshot(root)
            resp = await client.post(
                f"/verification/tasks/{task['id']}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            by_method = {
                r["evidence"]["method"]: r["status"]
                for r in resp.json()["results"]
            }
            assert by_method["human_judgment"] == "needs_human_review"
            assert (
                by_method["documentation_check"]
                == "needs_human_review"
            )
            assert by_method["test"] == "blocked"
            assert by_method["build"] == "blocked"
            # Nothing executed: project untouched.
            assert snapshot(root) == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_unknown_method_and_missing_target_blocked(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        async with AsyncSessionLocal() as db:
            # Direct insert: service validation would reject these,
            # the runner must still fail closed.
            from app.verification.models import VerificationTask

            task_row = VerificationTask(
                user_id=user.id,
                title="Runner edge task",
                task_type="general",
                status="draft",
            )
            db.add(task_row)
            await db.flush()
            crit = AcceptanceCriterion(
                task_id=task_row.id,
                description="edge",
                source_type="spec",
                authority="authoritative",
            )
            db.add(crit)
            await db.flush()
            db.add(
                VerificationCheck(
                    task_id=task_row.id,
                    criterion_id=crit.id,
                    description="mystery",
                    method="telepathy",
                    target_ref="app.py",
                )
            )
            db.add(
                VerificationCheck(
                    task_id=task_row.id,
                    criterion_id=crit.id,
                    description="no target",
                    method="file_presence",
                    target_ref=None,
                )
            )
            await db.commit()
            task_id = task_row.id

        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            statuses = sorted(
                r["status"] for r in resp.json()["results"]
            )
            assert statuses == ["blocked", "blocked"]
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_path_escape_targets_rejected(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            for bad_target in ("../evil.py", "/etc/passwd"):
                resp = await client.post(
                    "/verification/tasks",
                    json={
                        "title": "Escape task",
                        "criteria": [
                            {
                                "description": "edge",
                                "source_type": "spec",
                                "authority": "authoritative",
                                "checks": [
                                    {
                                        "description": "escape",
                                        "method": "file_presence",
                                        "target_ref": bad_target,
                                    }
                                ],
                            }
                        ],
                    },
                    headers=auth_headers(token),
                )
                assert resp.status_code == 400, resp.text
            # Project untouched by rejected writes.
            assert set(snapshot(root)) == {
                "app.py",
                "broken.py",
                "notes.xyz",
            }
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# History, ownership, retrieval, read-only project guarantee
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_history_intact_across_reruns(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    before = snapshot(root)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client,
                token,
                [
                    {
                        "description": "Two checks, one criterion",
                        "source_type": "user_requirement",
                        "authority": "authoritative",
                        "checks": [
                            {
                                "description": "app exists",
                                "method": "file_presence",
                                "target_ref": "app.py",
                            },
                            {
                                "description": "missing absent",
                                "method": "file_presence",
                                "target_ref": "gone.py",
                            },
                        ],
                    }
                ],
            )
            task_id = task["id"]
            first = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert first.status_code == 201, first.text
            second = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert second.status_code == 201, second.text
            assert first.json()["id"] != second.json()["id"]

            listed = await client.get(
                f"/verification/tasks/{task_id}/runs",
                headers=auth_headers(token),
            )
            assert listed.status_code == 200, listed.text
            assert len(listed.json()) == 2

            again = await client.get(
                f"/verification/tasks/{task_id}/runs/{first.json()['id']}",
                headers=auth_headers(token),
            )
            assert again.status_code == 200, again.text
            first_again = again.json()
            assert len(first_again["results"]) == 2
            assert {
                r["status"] for r in first_again["results"]
            } == {"pass", "fail"}
            # First-run evidence identical on re-read: not overwritten.
            assert first_again["results"] == first.json()["results"]

            # No task-level verdict is produced (Stage 3 exclusion).
            assert "score" not in first_again
            assert "decision" not in first_again

            # Read-only: project byte-identical, no new files.
            assert snapshot(root) == before
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_run_ownership_isolation(tmp_path):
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
            task = await create_task(
                client,
                owner_token,
                [
                    {
                        "description": "private",
                        "source_type": "spec",
                        "authority": "authoritative",
                        "checks": [
                            {
                                "description": "app exists",
                                "method": "file_presence",
                                "target_ref": "app.py",
                            }
                        ],
                    }
                ],
            )
            task_id = task["id"]

            denied = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(stranger_token),
            )
            assert denied.status_code == 403, denied.text

            denied_list = await client.get(
                f"/verification/tasks/{task_id}/runs",
                headers=auth_headers(stranger_token),
            )
            assert denied_list.status_code == 403, denied_list.text

            anon = await client.get(
                f"/verification/tasks/{task_id}/runs",
            )
            assert anon.status_code in (401, 403), anon.text

            missing = await client.get(
                f"/verification/tasks/{task_id}/runs/999999",
                headers=auth_headers(owner_token),
            )
            assert missing.status_code == 404, missing.text
    finally:
        await delete_test_user(owner.id)
        await delete_test_user(stranger.id)


@pytest.mark.asyncio
async def test_invalid_project_root_and_empty_checklist(tmp_path):
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            task = await create_task(
                client, token, []
            )
            for bad_root in (
                str(root / "does-not-exist"),
                str(root / "app.py"),
            ):
                resp = await client.post(
                    f"/verification/tasks/{task['id']}/runs",
                    json={"project_root": bad_root},
                    headers=auth_headers(token),
                )
                assert resp.status_code == 400, resp.text

            empty = await client.post(
                f"/verification/tasks/{task['id']}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert empty.status_code == 201, empty.text
            assert empty.json()["total_checks"] == 0
            assert empty.json()["results"] == []
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_deprecated_file_diff_alias_still_evaluates(tmp_path):
    """Pre-rename file_diff rows keep evaluating (transitional alias)."""
    await engine.dispose()
    root = make_project(tmp_path)
    user = await create_test_user()
    token = await get_auth_token(user.email)
    try:
        async with AsyncSessionLocal() as db:
            from app.verification.models import VerificationTask

            task_row = VerificationTask(
                user_id=user.id,
                title="Alias task",
                task_type="general",
                status="draft",
            )
            db.add(task_row)
            await db.flush()
            crit = AcceptanceCriterion(
                task_id=task_row.id,
                description="legacy",
                source_type="spec",
                authority="authoritative",
            )
            db.add(crit)
            await db.flush()
            db.add(
                VerificationCheck(
                    task_id=task_row.id,
                    criterion_id=crit.id,
                    description="legacy presence",
                    method="file_diff",
                    target_ref="app.py",
                )
            )
            await db.commit()
            task_id = task_row.id
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                f"/verification/tasks/{task_id}/runs",
                json={"project_root": str(root)},
                headers=auth_headers(token),
            )
            assert resp.status_code == 201, resp.text
            result = resp.json()["results"][0]
            assert result["status"] == "pass"
            # Reported under the canonical name.
            assert result["evidence"]["method"] == "file_presence"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_save_result_rejects_invalid_status(tmp_path):
    """Result integrity: arbitrary statuses are never persisted."""
    await engine.dispose()
    user = await create_test_user()
    try:
        async with AsyncSessionLocal() as db:
            with pytest.raises(ValueError, match="Invalid check result"):
                await verification_service.save_result(
                    db,
                    run_id=1,
                    task_id=1,
                    criterion_id=1,
                    check_id=1,
                    status="almost_pass",
                    message="nope",
                    evidence={},
                )
            await db.rollback()
    finally:
        await delete_test_user(user.id)
