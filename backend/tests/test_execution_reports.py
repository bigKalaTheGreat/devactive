"""Execution-report API tests (Stage 3.6C). Synthetic users only."""

import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import User
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"xr_{uuid.uuid4().hex[:8]}@test.com",
            username=f"xr_{uuid.uuid4().hex[:6]}",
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
            text("DELETE FROM execution_reports WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(
            text("DELETE FROM task_deliveries WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(
            text(
                "DELETE FROM project_authorizations WHERE user_id = :uid"
            ),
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
            text(
                "DELETE FROM engineering_experiences "
                "WHERE user_id = :uid"
            ),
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


def device_headers(device_uuid: str, secret: str) -> dict:
    return {"X-Device-UUID": device_uuid, "X-Device-Secret": secret}


async def make_task(user_id: int, title: str = "T") -> int:
    from app.database.models import EngineeringExperience

    async with AsyncSessionLocal() as db:
        task = EngineeringExperience(
            user_id=user_id,
            task_type="agent_console",
            title=title,
            description="Do X.",
            status="proposed",
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        return task.id


async def setup_flow(client, token, user_id, title="T"):
    reg = (
        await client.post(
            "/devices",
            json={"platform": "linux"},
            headers={"Authorization": f"Bearer {token}"},
        )
    ).json()
    headers = device_headers(reg["device_uuid"], reg["device_secret"])
    project = (
        await client.post(
            "/projects/sync",
            json={
                "name": "app",
                "local_path": f"/tmp/{uuid.uuid4().hex}",
            },
            headers=headers,
        )
    ).json()
    auth = {"Authorization": f"Bearer {token}"}
    resp = await client.post(
        f"/projects/{project['id']}/authorize", json={}, headers=auth
    )
    assert resp.status_code == 200, resp.text
    task_id = await make_task(user_id, title)
    created = await client.post(
        f"/projects/{project['id']}/deliveries",
        json={"experience_id": task_id},
        headers=auth,
    )
    assert created.status_code == 201, created.text
    return reg, project, created.json()["id"]


def report_body(key="k1", status="completed", **over):
    body = {
        "status": status,
        "idempotency_key": key,
        "exit_code": 0,
        "duration_s": 1.5,
        "summary": "snapshot done",
        "changed_files": [],
        "output_excerpt": "ok",
        "failure_reason": None,
    }
    body.update(over)
    return body


@pytest.mark.asyncio
async def test_submit_and_owner_history():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(),
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            rid = resp.json()["id"]
            # Idempotent replay returns the same row.
            again = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(),
                headers=headers,
            )
            assert again.status_code == 200, again.text
            assert again.json()["id"] == rid
            assert again.json()["duplicate"] is True
            # Owner history (project and delivery scope).
            hist = await client.get(
                f"/projects/{project['id']}/executions",
                headers=auth,
            )
            assert hist.status_code == 200, hist.text
            assert len(hist.json()) == 1
            assert hist.json()[0]["id"] == rid
            one = await client.get(
                f"/projects/{project['id']}/deliveries/{did}/executions",
                headers=auth,
            )
            assert one.status_code == 200, one.text
            assert len(one.json()) == 1
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_rejections_and_conflicts():
    user = await create_test_user()
    other = await create_test_user()
    token = await get_auth_token(user.email)
    other_token = await get_auth_token(other.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Conflicting reuse of the key.
            assert (
                await client.post(
                    f"/devices/me/deliveries/{did}/executions",
                    json=report_body(key="dup"),
                    headers=headers,
                )
            ).status_code == 201
            conflict = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="dup", status="failed"),
                headers=headers,
            )
            assert conflict.status_code == 409, conflict.text
            # Invalid status and oversize payload.
            bad = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="bad", status="running"),
                headers=headers,
            )
            assert bad.status_code == 400, bad.text
            big = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="big", output_excerpt="x" * 7000),
                headers=headers,
            )
            assert big.status_code == 400, big.text
            # Wrong device cannot submit.
            reg_b = (
                await client.post(
                    "/devices",
                    json={},
                    headers={
                        "Authorization": f"Bearer {other_token}"
                    },
                )
            ).json()
            headers_b = device_headers(
                reg_b["device_uuid"], reg_b["device_secret"]
            )
            foreign = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="zz"),
                headers=headers_b,
            )
            assert foreign.status_code == 404, foreign.text
            # Foreign owner sees nothing.
            other_auth = {"Authorization": f"Bearer {other_token}"}
            hist = await client.get(
                f"/projects/{project['id']}/executions",
                headers=other_auth,
            )
            assert hist.status_code == 404, hist.text
            # Project revocation blocks new submissions.
            auth = {"Authorization": f"Bearer {token}"}
            revoke = await client.post(
                f"/projects/{project['id']}/revoke",
                json={},
                headers=auth,
            )
            assert revoke.status_code == 200, revoke.text
            blocked = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="after"),
                headers=headers,
            )
            assert blocked.status_code == 400, blocked.text
    finally:
        await delete_test_user(user.id)
        await delete_test_user(other.id)


@pytest.mark.asyncio
async def test_revoked_device_and_redaction():
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            leaked = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(
                    key="leak",
                    summary="api_key=SUPERSECRET1",
                    output_excerpt="Bearer ABCDEF123",
                ),
                headers=headers,
            )
            assert leaked.status_code == 201, leaked.text
            assert "SUPERSECRET1" not in leaked.text
            assert "ABCDEF123" not in leaked.text
            hist = await client.get(
                f"/projects/{project['id']}/executions",
                headers=auth,
            )
            assert "SUPERSECRET1" not in hist.text
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            denied = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="late"),
                headers=headers,
            )
            assert denied.status_code == 403, denied.text
    finally:
        await delete_test_user(user.id)


def findings_body(
    schema_version="1",
    findings=None,
    **over,
):
    findings_wrapper = None
    if findings is not None:
        findings_wrapper = {
            "schema_version": schema_version,
            "findings": findings,
        }
    body = {
        "status": "completed",
        "idempotency_key": "findings-key",
        "exit_code": 0,
        "duration_s": 1.5,
        "summary": "snapshot done",
        "changed_files": [],
        "output_excerpt": "ok",
        "failure_reason": None,
        "findings": findings_wrapper,
    }
    body.update(over)
    return body


def sample_findings():
    return [
        {
            "id": "finding-1",
            "category": "structure",
            "title": "Project root structure",
            "description": "Top-level project layout inspected on the device.",
            "method": "review_structure",
            "paths": ["src", "tests", "pyproject.toml"],
            "collected_at": "2026-11-17T12:00:00+00:00",
        },
        {
            "id": "finding-2",
            "category": "source",
            "title": "Entry point identified",
            "description": "Application entry point located at src/main.py.",
            "method": "inspect_source",
            "paths": ["src/main.py"],
            "excerpt": "def main():\n    pass\n",
            "line_start": 1,
            "line_end": 2,
            "collected_at": "2026-11-17T12:00:05+00:00",
        },
    ]


@pytest.mark.asyncio
async def test_findings_persisted_and_retrieved():
    """Valid findings are persisted with the report and returned by owner
    history endpoints."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            findings = sample_findings()
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=findings),
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            body = resp.json()
            rid = body["id"]
            # Coerced findings include None for optional fields.
            expected = [
                {
                    "id": f["id"],
                    "category": f["category"],
                    "title": f["title"],
                    "description": f["description"],
                    "method": f["method"],
                    "paths": f["paths"],
                    "excerpt": f.get("excerpt"),
                    "line_start": f.get("line_start"),
                    "line_end": f.get("line_end"),
                    "collected_at": f["collected_at"],
                }
                for f in findings
            ]
            assert body["findings"] == expected

            # Owner delivery history returns findings.
            one = await client.get(
                f"/projects/{project['id']}/deliveries/{did}/executions",
                headers=auth,
            )
            assert one.status_code == 200, one.text
            assert len(one.json()) == 1
            assert one.json()[0]["findings"] == expected

            # Owner project history returns findings.
            hist = await client.get(
                f"/projects/{project['id']}/executions",
                headers=auth,
            )
            assert hist.status_code == 200, hist.text
            assert len(hist.json()) == 1
            assert hist.json()[0]["findings"] == expected
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_report_without_findings_still_works():
    """Reports submitted without findings continue to work (backward
    compatibility)."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=report_body(key="no-findings"),
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            assert resp.json()["findings"] is None

            one = await client.get(
                f"/projects/{project['id']}/deliveries/{did}/executions",
                headers=auth,
            )
            assert one.status_code == 200, one.text
            assert one.json()[0]["findings"] is None
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_foreign_device_cannot_submit_findings():
    """A device not registered to the delivery's owner cannot submit
    findings (404, no information leakage)."""
    user = await create_test_user()
    other = await create_test_user()
    token = await get_auth_token(user.email)
    other_token = await get_auth_token(other.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Register a foreign device owned by another user.
            reg_b = (
                await client.post(
                    "/devices",
                    json={},
                    headers={
                        "Authorization": f"Bearer {other_token}"
                    },
                )
            ).json()
            headers_b = device_headers(
                reg_b["device_uuid"], reg_b["device_secret"]
            )
            foreign = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=sample_findings()),
                headers=headers_b,
            )
            assert foreign.status_code == 404, foreign.text
    finally:
        await delete_test_user(user.id)
        await delete_test_user(other.id)


@pytest.mark.asyncio
async def test_foreign_user_cannot_retrieve_findings():
    """An authenticated user who does not own the project cannot
    retrieve findings (404)."""
    user = await create_test_user()
    other = await create_test_user()
    token = await get_auth_token(user.email)
    other_token = await get_auth_token(other.email)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=sample_findings()),
                headers=headers,
            )
            other_auth = {"Authorization": f"Bearer {other_token}"}
            hist = await client.get(
                f"/projects/{project['id']}/executions",
                headers=other_auth,
            )
            assert hist.status_code == 404, hist.text
    finally:
        await delete_test_user(user.id)
        await delete_test_user(other.id)


@pytest.mark.asyncio
async def test_findings_reject_absolute_and_traversal_paths():
    """Findings with absolute paths or parent-directory traversal are
    rejected with 400."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            bad = sample_findings()
            bad[0]["paths"] = ["/etc/passwd"]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=bad),
                headers=headers,
            )
            assert resp.status_code == 400, resp.text

            bad = sample_findings()
            bad[0]["paths"] = ["../secret.txt"]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=bad),
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_findings_reject_oversized_and_malformed():
    """Oversized findings, unknown fields, bad schema version, and
    missing required fields are rejected with 400."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )

            # Bad schema version.
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(schema_version="2", findings=sample_findings()),
                headers=headers,
            )
            assert resp.status_code == 400, resp.text

            # Unknown field.
            bad = sample_findings()
            bad[0]["extra_field"] = "nope"
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=bad),
                headers=headers,
            )
            assert resp.status_code == 400, resp.text

            # Missing required field.
            bad = sample_findings()
            del bad[0]["id"]
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=bad),
                headers=headers,
            )
            assert resp.status_code == 400, resp.text

            # Too many findings.
            too_many = [sample_findings()[0]] * 51
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=too_many),
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_findings_secret_redaction():
    """Secret-like values in finding text fields are redacted before
    persistence and retrieval."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            findings = sample_findings()
            findings[0]["description"] = (
                "api_key=SUPERSECRET1 and Bearer ABCDEF123"
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=findings),
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            assert "SUPERSECRET1" not in resp.text
            assert "ABCDEF123" not in resp.text

            one = await client.get(
                f"/projects/{project['id']}/deliveries/{did}/executions",
                headers=auth,
            )
            assert one.status_code == 200, one.text
            assert "SUPERSECRET1" not in one.text
            assert "ABCDEF123" not in one.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_findings_idempotent_replay_preserves_existing():
    """Idempotent replay with the same key returns the original row
    without duplicating or overwriting findings. Conflicting reuse of
    the key with different findings raises 409."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(client, token, user.id)
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            findings = sample_findings()
            resp = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=findings, key="idem"),
                headers=headers,
            )
            assert resp.status_code == 201, resp.text
            rid = resp.json()["id"]

            # Same key, same findings -> same row, duplicate=True.
            again = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(findings=findings, key="idem"),
                headers=headers,
            )
            assert again.status_code == 200, again.text
            assert again.json()["id"] == rid
            assert again.json()["duplicate"] is True

            # Same key, different findings -> conflict.
            other_findings = sample_findings()
            other_findings[0]["title"] = "changed"
            conflict = await client.post(
                f"/devices/me/deliveries/{did}/executions",
                json=findings_body(
                    findings=other_findings, key="idem"
                ),
                headers=headers,
            )
            assert conflict.status_code == 409, conflict.text

            # Original row unchanged.
            one = await client.get(
                f"/projects/{project['id']}/deliveries/{did}/executions",
                headers=auth,
            )
            assert one.status_code == 200, one.text
            expected = [
                {
                    "id": f["id"],
                    "category": f["category"],
                    "title": f["title"],
                    "description": f["description"],
                    "method": f["method"],
                    "paths": f["paths"],
                    "excerpt": f.get("excerpt"),
                    "line_start": f.get("line_start"),
                    "line_end": f.get("line_end"),
                    "collected_at": f["collected_at"],
                }
                for f in findings
            ]
            assert one.json()[0]["findings"] == expected
            assert one.json()[0]["findings"][0]["title"] == "Project root structure"
    finally:
        await delete_test_user(user.id)

