"""Backend investigate-reason endpoint tests (Stage 1).

Covers device-authenticated evidence reasoning: authorization,
project binding, provider error handling, malformed responses,
and inspection-request validation.
"""

import json
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.database.connection import AsyncSessionLocal, engine
from app.database.models import (
    Device,
    ManagedProject,
    ProjectAuthorization,
    User,
)
from app.main import app
from app.security.password import hash_password


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"inv_{uuid.uuid4().hex[:8]}@test.com",
            username=f"inv_{uuid.uuid4().hex[:6]}",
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
            text("DELETE FROM project_authorizations WHERE user_id = :uid"),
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
            text("DELETE FROM engineering_experiences WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(text("DELETE FROM users WHERE id = :uid"),
                       {"uid": user_id})
        await db.commit()


async def register_device(
    user_id: int,
    device_uuid: str = "dev-uuid-1",
    device_secret: str = "dev-secret-1",
) -> Device:
    async with AsyncSessionLocal() as db:
        from app.devices.service import hash_device_secret
        device = Device(
            user_id=user_id,
            device_uuid=device_uuid,
            platform="linux",
            hostname_label="test-box",
            credential_hash=hash_device_secret(device_secret),
            credential_version=1,
            status="active",
        )
        db.add(device)
        await db.commit()
        await db.refresh(device)
        return device


async def create_authorized_project(
    user_id: int, device_id: int, project_id: int = 101
) -> ManagedProject:
    async with AsyncSessionLocal() as db:
        project = ManagedProject(
            user_id=user_id,
            device_id=device_id,
            name="test-proj",
            local_path="/tmp/test-proj",
            technologies=["python"],
            markers=["pyproject.toml"],
            status="authorized",
            id=project_id,
        )
        db.add(project)
        await db.commit()
        await db.refresh(project)
        return project


async def get_device_headers(device_uuid: str, secret: str = "dev-secret-1") -> dict:
    return {"X-Device-UUID": device_uuid, "X-Device-Secret": secret}


async def monkeypatch_provider(response_text: str):
    """Replace ai_service.provider.generate with a fake."""
    from app.ai.service import ai_service

    class FakeProvider:
        async def generate(self, prompt: str) -> str:
            return response_text

    ai_service.provider = FakeProvider()


@pytest_asyncio.fixture()
async def async_client_device_auth():
    """Create a device with an authorized project and return auth headers."""
    user = await create_test_user()
    device = await register_device(user.id)
    await create_authorized_project(user.id, device.id)
    headers = await get_device_headers(device.device_uuid)
    yield headers
    await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_investigate_reason_success(
    monkeypatch, async_client_device_auth
):
    """Happy path: backend returns sufficient findings."""
    await monkeypatch_provider(
        json.dumps({
            "status": "sufficient",
            "iteration": 1,
            "findings": [
                {
                    "classification": "NO_CONFIRMED_PROBLEM",
                    "confidence": 0.9,
                    "path": None,
                    "message": "Project uses Python.",
                    "evidence_ids": ["1", "2"],
                    "status": "finding",
                }
            ],
            "next_inspections": [],
        }),
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify all programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "pyproject.toml\npackage.json\nsrc/",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                    {
                        "id": "2",
                        "action": "inspect_dependency",
                        "path": ".",
                        "method": "inspect_dependency_inspection",
                        "excerpt": "{ \"name\": \"test-proj\" }",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sufficient"
    assert len(body["findings"]) == 1
    assert body["findings"][0]["classification"] == "NO_CONFIRMED_PROBLEM"


@pytest.mark.asyncio
async def test_investigate_reason_continue_with_inspections(
    monkeypatch, async_client_device_auth
):
    """Backend requests additional inspections; CLI should execute them."""
    await monkeypatch_provider(
        json.dumps({
            "status": "continue",
            "iteration": 1,
            "findings": [],
            "next_inspections": [
                {
                    "kind": "inspect_source",
                    "path": "src/main.py",
                    "depends_on": ["1"],
                    "cost": {"time_s": 5, "max_bytes": 10000},
                    "reason": "Read main source file.",
                }
            ],
        }),
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "continue"
    assert len(body["next_inspections"]) == 1
    assert body["next_inspections"][0]["kind"] == "inspect_source"
    assert body["next_inspections"][0]["path"] == "src/main.py"


@pytest.mark.asyncio
async def test_investigate_reason_rejects_unsupported_kind(
    monkeypatch, async_client_device_auth
):
    """Backend requesting an unsupported kind is filtered out."""
    await monkeypatch_provider(
        json.dumps({
            "status": "continue",
            "iteration": 1,
            "findings": [],
            "next_inspections": [
                {
                    "kind": "run_shell",
                    "path": "/etc/passwd",
                    "depends_on": [],
                    "cost": {"time_s": 1, "max_bytes": 1000},
                    "reason": "Read system file.",
                },
                {
                    "kind": "inspect_source",
                    "path": "src/main.py",
                    "depends_on": [],
                    "cost": {"time_s": 5, "max_bytes": 10000},
                    "reason": "Valid inspection.",
                },
            ],
        }),
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify languages",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # The unsupported kind should be filtered out
    assert len(body["next_inspections"]) == 1
    assert body["next_inspections"][0]["kind"] == "inspect_source"


@pytest.mark.asyncio
async def test_investigate_reason_provider_error(
    monkeypatch, async_client_device_auth
):
    """Provider error returns failed status."""
    from app.ai.service import ai_service

    class ErrorProvider:
        async def generate(self, prompt: str) -> str:
            raise RuntimeError("Ollama unavailable")

    ai_service.provider = ErrorProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify languages",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"


@pytest.mark.asyncio
async def test_investigate_reason_malformed_json(
    monkeypatch, async_client_device_auth
):
    """Malformed provider JSON returns failed status."""
    from app.ai.service import ai_service

    class BadJsonProvider:
        async def generate(self, prompt: str) -> str:
            return "not json at all"

    ai_service.provider = BadJsonProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify languages",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "failed"


@pytest.mark.asyncio
async def test_investigate_reason_unauthorized_device(
    async_client_device_auth
):
    """Revoked device gets 403."""
    async with AsyncSessionLocal() as db:
        await db.execute(
            text("UPDATE devices SET status = 'revoked' WHERE device_uuid = 'dev-uuid-1'")
        )
        await db.commit()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify languages",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_investigate_reason_unauthorized_project(
    monkeypatch,
):
    """Project that is not authorized gets 400."""
    await monkeypatch_provider(
        json.dumps({"status": "sufficient", "iteration": 1, "findings": [], "next_inspections": []}),
    )

    user = await create_test_user()
    try:
        device = await register_device(user.id, device_uuid="dev-uuid-2", device_secret="dev-secret-2")
        async with AsyncSessionLocal() as db:
            project = ManagedProject(
                user_id=user.id,
                device_id=device.id,
                name="unauth-proj",
                local_path="/tmp/unauth",
                status="discovered",  # not authorized
            )
            db.add(project)
            await db.commit()
            await db.refresh(project)

        headers = await get_device_headers("dev-uuid-2", "dev-secret-2")
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            resp = await client.post(
                "/devices/me/investigate",
                json={
                    "managed_project_id": project.id,
                    "objective": "Identify languages",
                    "evidence": [],
                    "iteration": 1,
                },
                headers=headers,
            )
        assert resp.status_code == 400, resp.text
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_investigate_reason_secret_redaction(
    monkeypatch, async_client_device_auth
):
    """Secrets in evidence excerpts are redacted before reasoning."""
    captured_prompts = []

    from app.ai.service import ai_service

    class CaptureProvider:
        async def generate(self, prompt: str) -> str:
            captured_prompts.append(prompt)
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [],
                "next_inspections": [],
            })

    ai_service.provider = CaptureProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Check config",
                "evidence": [
                    {
                        "id": "1",
                        "action": "inspect_source",
                        "path": "config.py",
                        "method": "inspect_source_inspection",
                        "excerpt": 'API_KEY = "sk-live-1234567890"\n',
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    # Verify the secret was redacted in the prompt sent to the provider
    assert len(captured_prompts) == 1
    assert "sk-live-1234567890" not in captured_prompts[0]
    assert "***" in captured_prompts[0]


# -------------------------------------------------------------------
# Evidence reference integrity tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_confirmed_bug_rejected_without_evidence(
    monkeypatch, async_client_device_auth
):
    """CONFIRMED_BUG finding with empty evidence_ids is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "CONFIRMED_BUG",
                        "confidence": 0.99,
                        "path": "src/main.py",
                        "message": "Critical bug found.",
                        "evidence_ids": [],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sufficient"
    # The CONFIRMED_BUG with no evidence should have been filtered out
    assert body["findings"] == []


@pytest.mark.asyncio
async def test_finding_referencing_nonexistent_evidence_rejected(
    monkeypatch, async_client_device_auth
):
    """Finding referencing nonexistent evidence IDs is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "POTENTIAL_BUG",
                        "confidence": 0.8,
                        "path": "src/foo.py",
                        "message": "Potential issue.",
                        "evidence_ids": ["999"],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/foo.py",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sufficient"
    # Reference to nonexistent evidence "999" should be filtered
    assert body["findings"] == []


@pytest.mark.asyncio
async def test_finding_referencing_failed_evidence_rejected_for_confirmed(
    monkeypatch, async_client_device_auth
):
    """CONFIRMED_BUG referencing only failed evidence is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "CONFIRMED_BUG",
                        "confidence": 0.99,
                        "path": "src/main.py",
                        "message": "Critical bug.",
                        "evidence_ids": ["2"],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                    {
                        "id": "2",
                        "action": "inspect_source",
                        "path": "src/main.py",
                        "method": "inspect_source_inspection",
                        "excerpt": "",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "failed",
                        "failure_reason": "file not found",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sufficient"
    # CONFIRMED_BUG with only failed evidence should be filtered
    assert body["findings"] == []


@pytest.mark.asyncio
async def test_finding_supported_only_by_truncated_evidence_rejected(
    monkeypatch, async_client_device_auth
):
    """CONFIRMED_BUG supported only by truncated evidence is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "CONFIRMED_BUG",
                        "confidence": 0.99,
                        "path": "src/main.py",
                        "message": "Critical bug.",
                        "evidence_ids": ["1"],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "inspect_source",
                        "path": "src/main.py",
                        "method": "inspect_source_inspection",
                        "excerpt": "truncated content...",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": True,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sufficient"
    # Truncated evidence cannot support CONFIRMED_BUG
    assert body["findings"] == []


@pytest.mark.asyncio
async def test_valid_finding_with_valid_supporting_evidence_accepted(
    monkeypatch, async_client_device_auth
):
    """Valid finding with valid evidence references is accepted."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "POTENTIAL_BUG",
                        "confidence": 0.75,
                        "path": "src/main.py",
                        "message": "Potential issue in main.",
                        "evidence_ids": ["1"],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "inspect_source",
                        "path": "src/main.py",
                        "method": "inspect_source_inspection",
                        "excerpt": "print('hello')",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "sufficient"
    assert len(body["findings"]) == 1
    assert body["findings"][0]["classification"] == "POTENTIAL_BUG"
    assert body["findings"][0]["evidence_ids"] == ["1"]


@pytest.mark.asyncio
async def test_insufficient_evidence_finding_without_references_accepted(
    monkeypatch, async_client_device_auth
):
    """INSUFFICIENT_EVIDENCE finding with no evidence_ids is accepted."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "insufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "INSUFFICIENT_EVIDENCE",
                        "confidence": 0.0,
                        "path": None,
                        "message": "Not enough data.",
                        "evidence_ids": [],
                        "status": "hypothesis",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "insufficient"
    assert len(body["findings"]) == 1
    assert body["findings"][0]["classification"] == "INSUFFICIENT_EVIDENCE"


# -------------------------------------------------------------------
# Inspection cost validation tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_negative_time_s_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with negative time_s is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": {"time_s": -5, "max_bytes": 10000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "continue"
    # Negative time_s inspection should be filtered out
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_zero_time_s_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with zero time_s is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": {"time_s": 0, "max_bytes": 10000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_negative_max_bytes_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with negative max_bytes is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": {"time_s": 5, "max_bytes": -1000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_zero_max_bytes_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with zero max_bytes is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": {"time_s": 5, "max_bytes": 0},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_boolean_time_s_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with boolean time_s is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": {"time_s": True, "max_bytes": 10000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_excessive_max_bytes_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with max_bytes exceeding limit is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": {"time_s": 5, "max_bytes": 999999999},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


# -------------------------------------------------------------------
# Evidence dependency validation tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_unknown_dependency_id_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with unknown dependency ID is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": ["999"],
                        "cost": {"time_s": 5, "max_bytes": 10000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_duplicate_dependency_ids_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with duplicate dependency IDs is rejected entirely."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": ["1", "1"],
                        "cost": {"time_s": 5, "max_bytes": 10000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Duplicate dependency should cause the entire inspection to be rejected
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_malformed_cost_type_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with malformed cost type is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [],
                        "cost": "not-a-dict",
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


@pytest.mark.asyncio
async def test_malformed_depends_on_type_rejected(
    monkeypatch, async_client_device_auth
):
    """Inspection with malformed depends_on type is rejected."""
    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": "not-a-list",
                        "cost": {"time_s": 5, "max_bytes": 10000},
                        "reason": "Read file.",
                    }
                ],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Find bugs",
                "evidence": [],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["next_inspections"] == []


# -------------------------------------------------------------------
# AIService evidence reasoning method tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ai_service_generate_investigation_reasoning_uses_provider(
    monkeypatch,
):
    """AIService.generate_investigation_reasoning uses configured provider."""
    from app.ai.service import ai_service

    captured = {}

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            captured["prompt"] = prompt
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    result = await ai_service.generate_investigation_reasoning(
        objective="Test objective",
        evidence=[
            {
                "id": "1",
                "action": "review_structure",
                "path": ".",
                "method": "review_structure_inspection",
                "excerpt": "file1.py\nfile2.py",
                "collected_at": "2026-01-01T00:00:00Z",
                "truncated": False,
                "redacted": False,
                "status": "success",
            }
        ],
        markers=[{"type": "marker", "value": "pyproject.toml"}],
        iteration=1,
    )

    assert result is not None
    assert "Test objective" in captured["prompt"]
    assert "pyproject.toml" in captured["prompt"]
    assert "file1.py" in captured["prompt"]
    parsed = json.loads(result)
    assert parsed["status"] == "sufficient"


@pytest.mark.asyncio
async def test_ai_service_provider_error_handling(
    monkeypatch,
):
    """AIService.generate_investigation_reasoning propagates provider errors."""
    from app.ai.service import ai_service

    class ErrorProvider:
        async def generate(self, prompt: str) -> str:
            raise RuntimeError("Provider unavailable")

    ai_service.provider = ErrorProvider()

    try:
        await ai_service.generate_investigation_reasoning(
            objective="Test",
            evidence=[],
            markers=[],
            iteration=1,
        )
        assert False, "Expected RuntimeError"
    except RuntimeError as exc:
        assert "Provider unavailable" in str(exc)

# -------------------------------------------------------------------
# Investigation engine selection tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_default_engine_is_llm():
    """Default investigation_engine is 'llm'."""
    from app.core.config import settings
    assert settings.investigation_engine == "llm"


@pytest.mark.asyncio
async def test_invalid_investigation_engine_rejected():
    """Invalid investigation_engine value raises ValidationError."""
    from app.core.config import Settings
    try:
        Settings(investigation_engine="invalid")
        assert False, "Expected ValidationError"
    except Exception as exc:
        assert "Valid values: 'llm', 'gedem'" in str(exc)


@pytest.mark.asyncio
async def test_gedem_engine_selects_highest_scoring_inspection(
    monkeypatch, async_client_device_auth
):
    """GEDEM argmax selects the highest-scoring permitted inspection."""
    from app.core.config import settings
    settings.investigation_engine = "gedem"

    from app.ai.service import ai_service

    # Provider returns gain estimates per candidate; GEDEM code computes scores and selects argmax
    class StubProvider:
        async def generate(self, prompt: str) -> str:
            # Return different gain estimates based on which candidate
            # is in the prompt AND what evidence is present
            if "- Kind: inspect_source" in prompt:
                # If evidence already includes inspect_source for src/main.py,
                # reduce gain (already inspected)
                if "print('hello')" in prompt:
                    return json.dumps(0.2)  # Already inspected, lower gain
                return json.dumps(0.9)  # Not yet inspected, high gain
            elif "- Kind: review_structure" in prompt:
                return json.dumps(0.5)
            elif "- Kind: inspect_dependency" in prompt:
                return json.dumps(0.4)
            return json.dumps(0.1)

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\nsrc/utils.py\npackage.json\npyproject.toml",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["investigation_engine"] == "gedem"
    # GEDEM should have selected the highest-scoring inspection
    assert len(body["next_inspections"]) == 1
    selected = body["next_inspections"][0]
    assert selected["kind"] == "inspect_source"
    assert selected["path"] == "src/main.py"

    # Reset config
    settings.investigation_engine = "llm"


@pytest.mark.asyncio
async def test_gedem_cost_cannot_be_overridden_by_model(
    monkeypatch, async_client_device_auth
):
    """GEDEM uses measured costs, not model-supplied costs."""
    from app.core.config import settings
    settings.investigation_engine = "gedem"

    from app.ai.service import ai_service

    call_count = {"n": 0}

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            call_count["n"] += 1
            # Model tries to supply high gain and low cost, but GEDEM ignores
            if call_count["n"] == 1:
                return json.dumps(0.95)
            else:
                return json.dumps(0.5)

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["investigation_engine"] == "gedem"
    # Cost should be computed by GEDEM code, not from model
    candidate = body.get("gedem_selected_candidate")
    assert candidate is not None
    assert candidate["measured_cost"] > 0
    # Score should be gain/cost
    assert candidate["score"] > 0

    settings.investigation_engine = "llm"


@pytest.mark.asyncio
async def test_gedem_evidence_updates_change_decision(
    monkeypatch, async_client_device_auth
):
    """GEDEM decisions change as evidence accumulates."""
    from app.core.config import settings
    settings.investigation_engine = "gedem"

    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            # Return different gain estimates based on which candidate
            # is in the prompt
            if "src/main.py" in prompt:
                return json.dumps(0.9)  # src/main.py gets high gain
            elif "review_structure" in prompt:
                return json.dumps(0.5)
            elif "src/utils.py" in prompt:
                return json.dumps(0.4)
            return json.dumps(0.1)

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        # First investigation round
        resp1 = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
        assert resp1.status_code == 200
        body1 = resp1.json()
        assert body1["investigation_engine"] == "gedem"
        first_selection = body1["next_inspections"][0]

        # Second investigation round with new evidence
        resp2 = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                    {
                        "id": "2",
                        "action": "inspect_source",
                        "path": "src/main.py",
                        "method": "inspect_source_inspection",
                        "excerpt": "print('hello')",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 2,
            },
            headers=async_client_device_auth,
        )
        assert resp2.status_code == 200
        body2 = resp2.json()
        second_selection = body2["next_inspections"][0]

        # Decision should change based on accumulated evidence
        assert first_selection != second_selection

    settings.investigation_engine = "llm"


@pytest.mark.asyncio
async def test_gedem_stopping_condition_insufficient_gain(
    monkeypatch, async_client_device_auth
):
    """GEDEM stops when expected information gain is below threshold."""
    from app.core.config import settings
    settings.investigation_engine = "gedem"
    settings.gedem_min_info_gain_threshold = 0.5

    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "inspection_gain_estimates": {
                    "review_structure:.": 0.1,  # Below threshold
                }
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "insufficient"
    assert body["next_inspections"] == []

    settings.investigation_engine = "llm"
    settings.gedem_min_info_gain_threshold = 0.05


@pytest.mark.asyncio
async def test_gedem_iteration_budget_exhaustion_returns_insufficient(
    monkeypatch, async_client_device_auth
):
    """GEDEM iteration budget exhaustion returns insufficient, no findings."""
    from app.core.config import settings
    settings.investigation_engine = "gedem"
    settings.gedem_max_iterations = 0

    from app.ai.service import ai_service

    # No provider call should happen once the iteration budget is gone.
    provider_called = {"n": 0}

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            provider_called["n"] += 1
            return json.dumps({"status": "sufficient", "findings": [], "next_inspections": []})

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,  # exceeds gedem_max_iterations of 0
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "insufficient"
    assert body["next_inspections"] == []
    assert body["findings"] == []
    # No provider call was made; budget stopped selection before estimation.
    assert provider_called["n"] == 0
    # Budget exhaustion cannot yield CONFIRMED_BUG or NO_CONFIRMED_PROBLEM.
    for finding in body["findings"]:
        assert finding["classification"] not in {
            "CONFIRMED_BUG",
            "NO_CONFIRMED_PROBLEM",
        }

    settings.investigation_engine = "llm"
    settings.gedem_max_iterations = 10


@pytest.mark.asyncio
async def test_gedem_token_metrics_are_estimated(
    monkeypatch, async_client_device_auth
):
    """GEDEM token metrics are labeled as estimated, not actual."""
    from app.core.config import settings
    settings.investigation_engine = "gedem"

    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "inspection_gain_estimates": {
                    "review_structure:.": 0.8,
                }
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    metrics = body["metrics"]
    assert metrics["token_source"] == "estimated"
    assert metrics["tokens_are_actual"] is False
    assert metrics["provider_call_count"] >= 1

    settings.investigation_engine = "llm"


@pytest.mark.asyncio
async def test_llm_mode_unchanged(
    monkeypatch, async_client_device_auth
):
    """LLM mode still works correctly after GEDEM changes."""
    from app.core.config import settings
    settings.investigation_engine = "llm"

    from app.ai.service import ai_service

    class StubProvider:
        async def generate(self, prompt: str) -> str:
            return json.dumps({
                "status": "sufficient",
                "iteration": 1,
                "findings": [
                    {
                        "classification": "NO_CONFIRMED_PROBLEM",
                        "confidence": 0.9,
                        "path": None,
                        "message": "No issues found.",
                        "evidence_ids": [],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            })

    ai_service.provider = StubProvider()

    transport = ASGITransport(app=app)
    async with AsyncClient(
        transport=transport, base_url="http://test"
    ) as client:
        resp = await client.post(
            "/devices/me/investigate",
            json={
                "managed_project_id": 101,
                "objective": "Identify programming languages",
                "evidence": [
                    {
                        "id": "1",
                        "action": "review_structure",
                        "path": ".",
                        "method": "review_structure_inspection",
                        "excerpt": "src/main.py\npackage.json",
                        "collected_at": "2026-01-01T00:00:00Z",
                        "truncated": False,
                        "redacted": False,
                        "status": "success",
                    },
                ],
                "iteration": 1,
            },
            headers=async_client_device_auth,
        )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["investigation_engine"] == "llm"
    assert body["status"] == "sufficient"
    assert len(body["findings"]) == 1
    assert "metrics" in body
    assert body["metrics"]["token_source"] == "estimated"

    settings.investigation_engine = "llm"


@pytest.mark.asyncio
async def test_devactive_investigation_engine_selects_gedem(monkeypatch):
    """DEVACTIVE_INVESTIGATION_ENGINE=gedem selects GEDEM."""
    from app.core.config import Settings

    monkeypatch.delenv("DEVACTIVE_INVESTIGATION_ENGINE", raising=False)
    monkeypatch.delenv("INVESTIGATION_ENGINE", raising=False)
    monkeypatch.setenv("DEVACTIVE_INVESTIGATION_ENGINE", "gedem")

    assert Settings().investigation_engine == "gedem"


@pytest.mark.asyncio
async def test_devactive_investigation_engine_selects_llm(monkeypatch):
    """DEVACTIVE_INVESTIGATION_ENGINE=llm selects LLM."""
    from app.core.config import Settings

    monkeypatch.delenv("DEVACTIVE_INVESTIGATION_ENGINE", raising=False)
    monkeypatch.delenv("INVESTIGATION_ENGINE", raising=False)
    monkeypatch.setenv("DEVACTIVE_INVESTIGATION_ENGINE", "llm")

    assert Settings().investigation_engine == "llm"


@pytest.mark.asyncio
async def test_legacy_investigation_engine_alias(monkeypatch):
    """Legacy INVESTIGATION_ENGINE remains functional as an alias."""
    from app.core.config import Settings

    monkeypatch.delenv("DEVACTIVE_INVESTIGATION_ENGINE", raising=False)
    monkeypatch.delenv("INVESTIGATION_ENGINE", raising=False)
    monkeypatch.setenv("INVESTIGATION_ENGINE", "gedem")

    assert Settings().investigation_engine == "gedem"


@pytest.mark.asyncio
async def test_devactive_takes_precedence_over_legacy(monkeypatch):
    """When both are supplied, DEVACTIVE_INVESTIGATION_ENGINE wins."""
    from app.core.config import Settings

    monkeypatch.delenv("DEVACTIVE_INVESTIGATION_ENGINE", raising=False)
    monkeypatch.delenv("INVESTIGATION_ENGINE", raising=False)
    monkeypatch.setenv("DEVACTIVE_INVESTIGATION_ENGINE", "gedem")
    monkeypatch.setenv("INVESTIGATION_ENGINE", "llm")

    assert Settings().investigation_engine == "gedem"


@pytest.mark.asyncio
async def test_devactive_invalid_engine_value_rejected(monkeypatch):
    """Invalid DEVACTIVE_INVESTIGATION_ENGINE value is rejected."""
    from app.core.config import Settings

    monkeypatch.delenv("DEVACTIVE_INVESTIGATION_ENGINE", raising=False)
    monkeypatch.delenv("INVESTIGATION_ENGINE", raising=False)
    monkeypatch.setenv("DEVACTIVE_INVESTIGATION_ENGINE", "bogus")

    try:
        Settings()
        assert False, "Expected ValidationError"
    except Exception as exc:
        assert "Valid values: 'llm', 'gedem'." in str(exc)
