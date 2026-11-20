"""Preview-only proposal tests (Stage 3.6G, mocked provider)."""

import hashlib
import json
import os
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.agent import executor as executor_module
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import EngineeringExperience, User
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user() -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"pp_{uuid.uuid4().hex[:8]}@test.com",
            username=f"pp_{uuid.uuid4().hex[:6]}",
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


async def setup_flow(client, token, user_id, tmp_path):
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
    async with AsyncSessionLocal() as db:
        task = EngineeringExperience(
            user_id=user_id,
            task_type="agent_console",
            title="Fix it",
            description="Fix the thing.",
            status="proposed",
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id
    created = await client.post(
        f"/projects/{project['id']}/deliveries",
        json={"experience_id": task_id},
        headers=auth,
    )
    assert created.status_code == 201, created.text
    return reg, project, created.json()["id"]


def fake_provider(monkeypatch, payload: dict):
    async def fake_generate(prompt):
        assert "PROJECT CONTEXT" in prompt
        return json.dumps(payload)

    monkeypatch.setattr(
        executor_module.ai_service.provider, "generate", fake_generate
    )


ORIGINAL = "print('hello')\n"


def change_for(content: str):
    return {
        "summary": "Greet loudly",
        "changes": [
            {"path": "a.py", "action": "write", "content": content}
        ],
    }


@pytest.mark.asyncio
async def test_proposal_success_and_hash_binding(tmp_path, monkeypatch):
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    sentinel = tmp_path / "sentinel.txt"
    sentinel.write_text(ORIGINAL)
    before = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    fake_provider(
        monkeypatch, change_for("print('HELLO')\n")
    )
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(
                client, token, user.id, tmp_path
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json={"files": [{"path": "a.py", "content": ORIGINAL}]},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["delivery_id"] == did
            assert len(body["files"]) == 1
            entry = body["files"][0]
            assert entry["path"] == "a.py"
            assert entry["original_sha256"] == hashlib.sha256(
                ORIGINAL.encode()
            ).hexdigest()
            assert entry["proposed_sha256"] == hashlib.sha256(
                b"print('HELLO')\n"
            ).hexdigest()
            assert entry["proposed_content"] == "print('HELLO')\n"
            assert hashlib.sha256(
                entry["proposed_content"].encode()
            ).hexdigest() == entry["proposed_sha256"]
            assert "-print('hello')" in entry["diff"]
            assert "+print('HELLO')" in entry["diff"]
            # Nothing was written anywhere near the request.
            after = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
            assert before == after
            # Unbound AI paths become creations bound to empty content.
            fake_provider(
                monkeypatch,
                {
                    "summary": "Add helper",
                    "changes": [
                        {
                            "path": "new_helper.py",
                            "action": "write",
                            "content": "HELPER=1\n",
                        }
                    ],
                },
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json={"files": [{"path": "a.py", "content": ORIGINAL}]},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            entry = resp.json()["files"][0]
            assert entry["create"] is True
            assert entry["path"] == "new_helper.py"
            assert entry["original_sha256"] == hashlib.sha256(b"").hexdigest()
            assert entry["proposed_sha256"] == hashlib.sha256(
                b"HELPER=1\n"
            ).hexdigest()
            assert "+HELPER=1" in entry["diff"]
            # Empty proposal is a clean no-op, not an error.
            fake_provider(monkeypatch, {"summary": "None", "changes": []})
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json={"files": [{"path": "a.py", "content": ORIGINAL}]},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["files"] == []
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_proposal_rejections(monkeypatch):
    user = await create_test_user()
    other = await create_test_user()
    token = await get_auth_token(user.email)
    other_token = await get_auth_token(other.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            good = {"files": [{"path": "a.py", "content": "x"}]}
            fake_provider(monkeypatch, change_for("y"))
            # Malformed AI output.
            async def bad_json(prompt):
                return "not json"

            monkeypatch.setattr(
                executor_module.ai_service.provider,
                "generate",
                bad_json,
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json=good,
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
            # Unsupported action.
            fake_provider(
                monkeypatch,
                {
                    "summary": "s",
                    "changes": [
                        {
                            "path": "a.py",
                            "action": "delete",
                            "content": "x",
                        }
                    ],
                },
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json=good,
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
            # Unbound AI path becomes a creation, not an error.
            fake_provider(
                monkeypatch, change_for("y")
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json={"files": [{"path": "b.py", "content": "x"}]},
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            assert resp.json()["files"][0]["create"] is True
            # Traversal in an AI-proposed path is still rejected.
            fake_provider(
                monkeypatch,
                {
                    "summary": "s",
                    "changes": [
                        {
                            "path": "../evil.py",
                            "action": "write",
                            "content": "x",
                        }
                    ],
                },
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json={"files": [{"path": "b.py", "content": "x"}]},
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
            # Size limits.
            many = {
                "files": [
                    {"path": f"{i}.py", "content": "x"}
                    for i in range(31)
                ]
            }
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json=many,
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
            big = {"files": [{"path": "a.py", "content": "x" * 10_001}]}
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json=big,
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
            # Wrong device.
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
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json=good,
                headers=headers_b,
            )
            assert resp.status_code == 404, resp.text
            # Revoked project.
            await client.post(
                f"/projects/{project['id']}/revoke",
                json={},
                headers=auth,
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json=good,
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)
        await delete_test_user(other.id)


@pytest.mark.asyncio
async def test_revoked_device_rejected(monkeypatch):
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            resp = await client.post(
                f"/devices/me/deliveries/{did}/proposal",
                json={"files": [{"path": "a.py", "content": "x"}]},
                headers=headers,
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Repair proposal endpoint tests (Stage 7C.3)
# -------------------------------------------------------------------


def _rp_fingerprint_step(plan_id: str, step: PlanStep) -> str:
    """Compute the expected step fingerprint for test assertions."""
    return hashlib.sha256(
        "||".join(
            [
                plan_id,
                str(step.order),
                step.target or "",
                step.modification_type,
                "|".join(sorted(step.evidence)),
                step.root_cause or "",
                step.source_content_hash or "",
                step.proposed_content or "",
            ]
        ).encode("utf-8")
    ).hexdigest()


def _rp_plan_dict(
    plan_id: str = "plan-abc",
    project_root: str = "/tmp/project",
) -> dict:
    """Build a serialized EngineeringPlan dict for endpoint tests."""
    original = "print('hello')\n"
    proposed = "print('HELLO')\n"
    source_hash = hashlib.sha256(original.encode("utf-8")).hexdigest()

    step = PlanStep(
        order=1,
        action="write",
        target="src/main.py",
        reason="Fix confirmed bug.",
        priority="high",
        evidence=["ev-1"],
        modification_type="write",
        proposed_content=proposed,
        root_cause="Null pointer dereference.",
        verification_requirements=["Test src/main.py."],
        risks=["Regression risk."],
        dependencies=[],
        plan_id=plan_id,
        step_fingerprint="",
        source_content=original,
        source_content_hash=source_hash,
    )
    step.step_fingerprint = _rp_fingerprint_step(plan_id, step)

    plan = EngineeringPlan(
        project_root=project_root,
        objective="Fix the bug",
        priority="high",
        steps=[step],
        warnings=[],
        confirmed_problem="Confirmed bug in src/main.py.",
        root_cause="Null pointer dereference.",
        verification_requirements=["All tests pass."],
        requires_human_approval=True,
        plan_id=plan_id,
    )
    data = plan.to_dict()
    data.pop("step_count", None)  # property, not an init field
    return data


async def setup_repair_flow(client, token, user_id, tmp_path):
    """Create user, device, authorized project, and delivery."""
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
    async with AsyncSessionLocal() as db:
        task = EngineeringExperience(
            user_id=user_id,
            task_type="agent_console",
            title="Fix it",
            description="Fix the thing.",
            status="proposed",
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
        task_id = task.id
    created = await client.post(
        f"/projects/{project['id']}/deliveries",
        json={"experience_id": task_id},
        headers=auth,
    )
    assert created.status_code == 201, created.text
    return reg, project, created.json()["id"]


@pytest.mark.asyncio
async def test_repair_proposal_success(monkeypatch):
    """Valid serialized plan produces a CLI-compatible proposal."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            plan_dict = _rp_plan_dict()
            resp = await client.post(
                f"/devices/me/deliveries/{did}/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [
                        {
                            "id": "f-1",
                            "classification": "CONFIRMED_BUG",
                            "confidence": 0.95,
                            "path": "src/main.py",
                            "message": "Null pointer dereference.",
                            "evidence_ids": ["ev-1"],
                            "status": "finding",
                        }
                    ],
                    "evidence_items": [
                        {
                            "id": "ev-1",
                            "action": "inspect_source",
                            "path": "src/main.py",
                            "method": "inspect_source_inspection",
                            "excerpt": "print('hello')\n",
                            "collected_at": "2026-01-01T00:00:00Z",
                            "truncated": False,
                            "redacted": False,
                            "status": "success",
                        }
                    ],
                },
                headers=headers,
            )
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["delivery_id"] == did
            assert len(body["files"]) == 1
            entry = body["files"][0]
            assert entry["path"] == "src/main.py"
            assert entry["op"] == "write"
            assert entry["create"] is False
            assert entry["original_content"] == "print('hello')\n"
            assert entry["original_sha256"] == hashlib.sha256(
                b"print('hello')\n"
            ).hexdigest()
            assert entry["proposed_content"] == "print('HELLO')\n"
            assert entry["proposed_sha256"] == hashlib.sha256(
                b"print('HELLO')\n"
            ).hexdigest()
            # Integrity binding preserved
            assert entry["plan_id"] == "plan-abc"
            assert entry["step_fingerprint"] is not None
            assert entry["step_order"] == 1
            assert entry["evidence"] == ["ev-1"]
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repair_proposal_tampered_fingerprint(monkeypatch):
    """Tampered step fingerprint is rejected."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            plan_dict = _rp_plan_dict()
            # Tamper with the fingerprint
            plan_dict["steps"][0]["step_fingerprint"] = "tampered"
            resp = await client.post(
                f"/devices/me/deliveries/{did}/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [],
                    "evidence_items": [],
                },
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repair_proposal_unsafe_path(monkeypatch):
    """Path traversal target is rejected."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            plan_dict = _rp_plan_dict()
            plan_dict["steps"][0]["target"] = "../etc/passwd"
            resp = await client.post(
                f"/devices/me/deliveries/{did}/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [],
                    "evidence_items": [],
                },
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repair_proposal_unsupported_modification_type(monkeypatch):
    """Unsupported modification type is rejected."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            plan_dict = _rp_plan_dict()
            plan_dict["steps"][0]["modification_type"] = "delete"
            resp = await client.post(
                f"/devices/me/deliveries/{did}/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [],
                    "evidence_items": [],
                },
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repair_proposal_revoked_device(monkeypatch):
    """Revoked device is rejected."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            await client.post(
                f"/devices/{reg['device_uuid']}/revoke", headers=auth
            )
            plan_dict = _rp_plan_dict()
            resp = await client.post(
                f"/devices/me/deliveries/{did}/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [],
                    "evidence_items": [],
                },
                headers=headers,
            )
            assert resp.status_code == 403, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repair_proposal_unauthorized_project(monkeypatch):
    """Unauthorized project is rejected."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            # Revoke project authorization
            await client.post(
                f"/projects/{project['id']}/revoke", json={}, headers=auth
            )
            plan_dict = _rp_plan_dict()
            resp = await client.post(
                f"/devices/me/deliveries/{did}/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [],
                    "evidence_items": [],
                },
                headers=headers,
            )
            assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_repair_proposal_missing_delivery(monkeypatch):
    """Missing delivery returns 404."""
    user = await create_test_user()
    token = await get_auth_token(user.email)
    auth = {"Authorization": f"Bearer {token}"}
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            reg, project, did = await setup_repair_flow(
                client, token, user.id, "/tmp"
            )
            headers = device_headers(
                reg["device_uuid"], reg["device_secret"]
            )
            plan_dict = _rp_plan_dict()
            resp = await client.post(
                "/devices/me/deliveries/99999/repair-proposal",
                json={
                    "plan": plan_dict,
                    "investigation_findings": [],
                    "evidence_items": [],
                },
                headers=headers,
            )
            assert resp.status_code == 404, resp.text
    finally:
        await delete_test_user(user.id)
