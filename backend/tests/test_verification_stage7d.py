"""Stage 7D — CLI-to-Verification-Engine integration tests.

Covers device-scoped verification run creation, result submission
with fail-closed validation, and evaluation triggering for authorized
deliveries. All AI providers are mocked; no external calls are made.
"""

from __future__ import annotations

import tempfile
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import EngineeringExperience, User
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


@pytest_asyncio.fixture(autouse=True)
async def _allow_temp_projects(monkeypatch):
    """Register the OS temp dir so tmp_path projects are authorized."""
    monkeypatch.setattr(
        settings,
        "verification_project_roots",
        tempfile.gettempdir(),
    )


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"stage7d_{uuid.uuid4().hex[:8]}@test.com",
            username=f"stage7d_{uuid.uuid4().hex[:6]}",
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
            text("DELETE FROM engineering_experiences WHERE user_id = :uid"),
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


def device_headers(device_uuid: str, secret: str) -> dict:
    return {"X-Device-UUID": device_uuid, "X-Device-Secret": secret}


async def setup_delivery_flow(client, token, user_id, tmp_path):
    """Create user device, authorized project, experience with
    verification task, and delivery."""
    # Register device
    reg = (
        await client.post(
            "/devices",
            json={"platform": "linux"},
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    headers = device_headers(reg["device_uuid"], reg["device_secret"])

    # Sync and authorize project
    project = (
        await client.post(
            "/projects/sync",
            json={
                "name": "app",
                "local_path": str(tmp_path),
                "technologies": [],
                "markers": [],
            },
            headers=headers,
        )
    ).json()
    auth = {"Authorization": f"Bearer {token}"}
    resp = await client.post(
        f"/projects/{project['id']}/authorize", json={}, headers=auth
    )
    assert resp.status_code == 200, resp.text

    # Create verification task with approved criteria + checks
    task_payload = {
        "title": "Repair verification",
        "objective": "Verify repaired project",
        "criteria": [
            {
                "description": "Entry point exists",
                "source_type": "user_requirement",
                "authority": "authoritative",
                "requirement_class": "existence",
                "is_mandatory": True,
                "checks": [
                    {
                        "description": "entry present",
                        "method": "file_presence",
                        "target_ref": "src/main.py",
                        "is_mandatory": True,
                    }
                ],
            },
            {
                "description": "Syntax is valid",
                "source_type": "user_requirement",
                "authority": "authoritative",
                "requirement_class": "syntax",
                "is_mandatory": True,
                "checks": [
                    {
                        "description": "main.py parses",
                        "method": "static_analysis",
                        "target_ref": "src/main.py",
                        "is_mandatory": True,
                    }
                ],
            },
        ],
    }
    vtask = (
        await client.post(
            "/verification/tasks",
            json=task_payload,
            headers=auth,
        )
    ).json()
    assert vtask["id"] is not None

    # Approve both criteria
    for criterion in vtask["criteria"]:
        resp = await client.post(
            f"/verification/tasks/{vtask['id']}/criteria/"
            f"{criterion['id']}/approve",
            json={"basis": "Approved for repair verification."},
            headers=auth,
        )
        assert resp.status_code == 200, resp.text

    # Create engineering experience linked to verification task
    async with AsyncSessionLocal() as db:
        experience = EngineeringExperience(
            user_id=user_id,
            task_type="agent_console",
            title="Fix it",
            description="Fix the thing.",
            status="proposed",
            verification_task_id=vtask["id"],
        )
        db.add(experience)
        await db.commit()
        await db.refresh(experience)
        experience_id = experience.id

    # Create delivery
    created = await client.post(
        f"/projects/{project['id']}/deliveries",
        json={"experience_id": experience_id},
        headers=auth,
    )
    assert created.status_code == 201, created.text
    return reg, project, created.json()["id"], vtask["id"]


# -------------------------------------------------------------------
# Run creation
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_create_verification_run_returns_criteria(
    tmp_path, monkeypatch
):
    """Authorized device can create a verification run and retrieve
    approved criteria and checks."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            assert body["delivery_id"] == did
            assert body["verification_task_id"] == vtask_id
            assert body["run_id"] is not None
            assert body["project_root"] == str(tmp_path)
            assert len(body["criteria"]) == 2
            # Criteria have checks
            check_ids = set()
            for c in body["criteria"]:
                for ch in c["checks"]:
                    check_ids.add(ch["id"])
                    assert ch["method"] in ("file_presence", "static_analysis")
                    assert ch["target_ref"] == "src/main.py"
            assert len(check_ids) == 2
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_create_verification_run_revoked_device(tmp_path, monkeypatch):
    """Revoked device is rejected with 403."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_create_verification_run_unauthorized_project(
    tmp_path, monkeypatch
):
    """Unauthorized project is rejected with 400."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Revoke project authorization
            await client.post(
                f"/projects/{project['id']}/revoke", json={}, headers=auth
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_create_verification_run_missing_delivery(
    tmp_path, monkeypatch
):
    """Missing delivery returns 404."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                "/devices/me/deliveries/99999/verify",
                json={},
                headers=headers,
            )
            assert resp.status_code == 404, resp.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Result submission
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_submit_valid_results(tmp_path, monkeypatch):
    """Valid check results are accepted and stored."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Create run
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            run_id = resp.json()["run_id"]

            # Get check ids from the run response
            criteria = resp.json()["criteria"]
            check_ids = []
            for c in criteria:
                for ch in c["checks"]:
                    check_ids.append(
                        (ch["id"], ch["criterion_id"], ch["method"])
                    )

            # Build valid results
            results = []
            for check_id, criterion_id, method in check_ids:
                results.append({
                    "check_id": check_id,
                    "status": "pass",
                    "message": "Check passed.",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": vtask_id,
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": method,
                        "evidence_type": "file_excerpt",
                        "target_ref": "src/main.py",
                        "path": "src/main.py",
                        "excerpt": "print('hello')",
                        "evaluated_at": "2026-01-01T00:00:00Z",
                    },
                })

            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["run_id"] == run_id
            assert body["results_saved"] == 2
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_submit_duplicate_result_rejected(tmp_path, monkeypatch):
    """Duplicate result for same check is rejected."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            run_id = resp.json()["run_id"]
            criteria = resp.json()["criteria"]
            check_id = criteria[0]["checks"][0]["id"]
            criterion_id = criteria[0]["id"]

            # Submit same check twice
            results = [
                {
                    "check_id": check_id,
                    "status": "pass",
                    "message": "First.",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": vtask_id,
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": "file_presence",
                        "target_ref": "src/main.py",
                        "evaluated_at": "2026-01-01T00:00:00Z",
                    },
                },
                {
                    "check_id": check_id,
                    "status": "pass",
                    "message": "Second.",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": vtask_id,
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": "file_presence",
                        "target_ref": "src/main.py",
                        "evaluated_at": "2026-01-01T00:00:00Z",
                    },
                },
            ]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_submit_unknown_check_rejected(tmp_path, monkeypatch):
    """Result for a check not in the snapshot is rejected."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            run_id = resp.json()["run_id"]

            results = [
                {
                    "check_id": 99999,
                    "status": "pass",
                    "message": "Unknown check.",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": vtask_id,
                        "criterion_id": 1,
                        "check_id": 99999,
                        "method": "file_presence",
                        "target_ref": "src/main.py",
                        "evaluated_at": "2026-01-01T00:00:00Z",
                    },
                },
            ]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_submit_mismatched_evidence_rejected(tmp_path, monkeypatch):
    """Evidence run_id/task_id mismatch with snapshot is rejected."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            run_id = resp.json()["run_id"]
            criteria = resp.json()["criteria"]
            check_id = criteria[0]["checks"][0]["id"]
            criterion_id = criteria[0]["id"]

            # Wrong run_id in evidence
            results = [
                {
                    "check_id": check_id,
                    "status": "pass",
                    "message": "Check.",
                    "evidence": {
                        "run_id": 99999,  # mismatched
                        "task_id": vtask_id,
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": "file_presence",
                        "target_ref": "src/main.py",
                        "evaluated_at": "2026-01-01T00:00:00Z",
                    },
                },
            ]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_submit_invalid_status_rejected(tmp_path, monkeypatch):
    """Invalid status value is rejected."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            run_id = resp.json()["run_id"]
            criteria = resp.json()["criteria"]
            check_id = criteria[0]["checks"][0]["id"]
            criterion_id = criteria[0]["id"]

            results = [
                {
                    "check_id": check_id,
                    "status": "not_a_status",
                    "message": "Bad status.",
                    "evidence": {
                        "run_id": run_id,
                        "task_id": vtask_id,
                        "criterion_id": criterion_id,
                        "check_id": check_id,
                        "method": "file_presence",
                        "target_ref": "src/main.py",
                        "evaluated_at": "2026-01-01T00:00:00Z",
                    },
                },
            ]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Evaluation
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_evaluate_run_returns_decision(tmp_path, monkeypatch):
    """Device-submitted passing claims alone cannot establish VERIFIED:
    only independent (backend_observed) evidence establishes PASS, so an
    evaluation based solely on device claims resolves to UNVERIFIED
    (mandatory criteria unresolved), demonstrating fail-closed evidence
    integrity."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Create run
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            run_id = resp.json()["run_id"]
            criteria = resp.json()["criteria"]

            # Submit passing results for all checks (device-submitted claims)
            results = []
            for c in criteria:
                for ch in c["checks"]:
                    results.append({
                        "check_id": ch["id"],
                        "status": "pass",
                        "message": "Pass.",
                        "evidence": {
                            "run_id": run_id,
                            "task_id": vtask_id,
                            "criterion_id": ch["criterion_id"],
                            "check_id": ch["id"],
                            "method": ch["method"],
                            "target_ref": ch["target_ref"],
                            "evaluated_at": "2026-01-01T00:00:00Z",
                            "evidence_type": "file_excerpt",
                        },
                    })
            await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )

            # Evaluate
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/evaluate",
                json={"run_id": run_id},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["run_id"] == run_id
            assert body["evaluation_id"] is not None
            # Device-submitted claims cannot establish PASS: mandatory
            # criteria remain unresolved -> UNVERIFIED (fail-closed).
            assert body["decision"] == "UNVERIFIED"
            assert body["score"] is None or body["score"] == 0.0
            assert body["coverage"] == 0.0
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_evaluate_run_blocked_check_unverified(tmp_path, monkeypatch):
    """A mandatory blocked check results in UNVERIFIED."""
    import os

    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "main.py").write_text("print('hello')\n")

    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did, vtask_id = await setup_delivery_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify",
                json={},
                headers=headers,
            )
            run_id = resp.json()["run_id"]
            criteria = resp.json()["criteria"]

            # Submit blocked result for one check
            results = []
            for c in criteria:
                for ch in c["checks"]:
                    results.append({
                        "check_id": ch["id"],
                        "status": "blocked",
                        "message": "Blocked.",
                        "evidence": {
                            "run_id": run_id,
                            "task_id": vtask_id,
                            "criterion_id": ch["criterion_id"],
                            "check_id": ch["id"],
                            "method": ch["method"],
                            "target_ref": ch["target_ref"],
                            "evaluated_at": "2026-01-01T00:00:00Z",
                            "evidence_type": "execution_withheld",
                        },
                    })
            await client.post(
                f"/devices/me/deliveries/{did}/verify/results",
                json={"run_id": run_id, "results": results},
                headers=headers,
            )

            resp = await client.post(
                f"/devices/me/deliveries/{did}/verify/evaluate",
                json={"run_id": run_id},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["decision"] == "UNVERIFIED"
    finally:
        await delete_test_user(user.id)
