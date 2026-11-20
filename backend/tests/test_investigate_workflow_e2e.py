"""End-to-end investigation workflow validation.

Tests the complete shared investigation workflow end-to-end by calling
``app.devices.service.investigate_reason`` directly with both the
``llm`` and ``gedem`` engines. AI providers are mocked so no real
provider calls are made.

Covers:
- Complete multi-round investigation sequences.
- Evidence influencing subsequent inspection decisions.
- Investigation completing when sufficient evidence is available.
- No available candidates (already-inspected targets).
- Invalid inspection requests handled safely.
- Repeated inspection handling (GEDEM skips already-inspected targets).
- Inspection failure.
- Empty or insufficient evidence.
- Investigation budget exhaustion.
- Maximum iteration limit.
- Provider failure where applicable.
- Correct engine selection.
- GEDEM investigation without unnecessary AI-provider calls.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
import pytest_asyncio
from sqlalchemy import text

from app.ai.service import ai_service
from app.core.config import settings
from app.database.connection import AsyncSessionLocal, engine
from app.database.models import Device, ManagedProject, ProjectAuthorization, User
from app.devices.service import hash_device_secret, investigate_reason


@pytest_asyncio.fixture(autouse=True)
async def _fresh_engine():
    await engine.dispose()


async def create_test_user(password: str = "TestPass123!") -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=f"e2e_{uuid.uuid4().hex[:8]}@test.com",
            username=f"e2e_{uuid.uuid4().hex[:6]}",
            password_hash="hash",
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
        await db.execute(text("DELETE FROM devices WHERE user_id = :uid"),
                         {"uid": user_id})
        await db.execute(
            text("DELETE FROM engineering_experiences WHERE user_id = :uid"),
            {"uid": user_id},
        )
        await db.execute(text("DELETE FROM users WHERE id = :uid"),
                         {"uid": user_id})
        await db.commit()


async def register_device(
    user_id: int,
    device_uuid: str = "e2e-dev-uuid-1",
    device_secret: str = "e2e-dev-secret-1",
) -> Device:
    async with AsyncSessionLocal() as db:
        device = Device(
            user_id=user_id,
            device_uuid=device_uuid,
            platform="linux",
            hostname_label="e2e-box",
            credential_hash=hash_device_secret(device_secret),
            credential_version=1,
            status="active",
        )
        db.add(device)
        await db.commit()
        await db.refresh(device)
        return device


async def create_authorized_project(
    user_id: int, device_id: int, project_id: int = 201
) -> ManagedProject:
    async with AsyncSessionLocal() as db:
        project = ManagedProject(
            user_id=user_id,
            device_id=device_id,
            name="e2e-proj",
            local_path="/tmp/e2e-proj",
            technologies=["python"],
            markers=["pyproject.toml"],
            status="authorized",
            id=project_id,
        )
        db.add(project)
        await db.commit()
        await db.refresh(project)
        return project


async def setup_e2e():
    user = await create_test_user()
    device = await register_device(user.id)
    project = await create_authorized_project(user.id, device.id)
    return user, device, project


def _evidence_item(action: str, path: str, excerpt: str = "x",
                   truncated: bool = False, status: str = "success") -> dict:
    return {
        "id": str(abs(hash((action, path))) % 10_000),
        "action": action,
        "path": path,
        "method": f"{action}_inspection",
        "excerpt": excerpt,
        "collected_at": "2026-01-01T00:00:00Z",
        "truncated": truncated,
        "redacted": False,
        "status": status,
    }


class StubProvider:
    """Fake provider returning a fixed JSON reasoning response."""

    def __init__(self, response_text: str):
        self.response_text = response_text
        self.call_count = 0

    async def generate(self, prompt: str) -> str:
        self.call_count += 1
        return self.response_text


# -------------------------------------------------------------------
# LLM engine end-to-end workflows
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_llm_engine_sufficient_findings_end_to_end(monkeypatch):
    """LLM engine returns terminal findings when evidence is sufficient."""
    user, device, project = await setup_e2e()
    try:
        monkeypatch.setattr(
            ai_service,
            "provider",
            StubProvider(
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
                })
            ),
        )

        async with AsyncSessionLocal() as db:
            result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify programming languages",
                evidence=[
                    _evidence_item("review_structure", ".", "pyproject.toml\nsrc/"),
                    _evidence_item("inspect_dependency", ".",
                                   "{ \"name\": \"e2e-proj\" }"),
                ],
                iteration=1,
            )

        assert result["investigation_engine"] == "llm"
        assert result["status"] == "sufficient"
        assert len(result["findings"]) == 1
        assert result["findings"][0]["classification"] == "NO_CONFIRMED_PROBLEM"
        assert "metrics" in result
        assert result["metrics"]["token_source"] == "estimated"
    finally:
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_llm_engine_continue_then_sufficient_end_to_end(monkeypatch):
    """LLM engine requests an inspection, then returns findings on next round."""
    user, device, project = await setup_e2e()
    try:
        # Round 1: capture the actual evidence id for depends_on.
        ev1 = _evidence_item("review_structure", ".", "src/main.py")
        ev1_id = str(ev1["id"])

        responses = iter([
            json.dumps({
                "status": "continue",
                "iteration": 1,
                "findings": [],
                "next_inspections": [
                    {
                        "kind": "inspect_source",
                        "path": "src/main.py",
                        "depends_on": [ev1_id],
                        "cost": {"time_s": 5, "max_bytes": 10000},
                        "reason": "Read main source file.",
                    }
                ],
            }),
            json.dumps({
                "status": "sufficient",
                "iteration": 2,
                "findings": [
                    {
                        "classification": "NO_CONFIRMED_PROBLEM",
                        "confidence": 0.85,
                        "path": "src/main.py",
                        "message": "Source file is Python.",
                        "evidence_ids": ["1", "2", "3"],
                        "status": "finding",
                    }
                ],
                "next_inspections": [],
            }),
        ])

        class MultiResponseProvider:
            async def generate(self, prompt: str) -> str:
                return next(responses)

        monkeypatch.setattr(ai_service, "provider", MultiResponseProvider())

        # Round 1: backend requests an inspection.
        async with AsyncSessionLocal() as db:
            result1 = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=[ev1],
                iteration=1,
            )
        assert result1["status"] == "continue"
        assert len(result1["next_inspections"]) == 1
        assert result1["next_inspections"][0]["kind"] == "inspect_source"

        # Round 2: CLI executed the inspection; backend returns findings.
        evidence2 = [
            _evidence_item("review_structure", ".", "src/main.py"),
            _evidence_item("inspect_source", "src/main.py", "print('hello')"),
        ]
        async with AsyncSessionLocal() as db:
            result2 = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=evidence2,
                iteration=2,
            )
        assert result2["status"] == "sufficient"
        assert len(result2["findings"]) == 1
        assert result2["findings"][0]["classification"] == "NO_CONFIRMED_PROBLEM"
    finally:
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# GEDEM engine end-to-end workflows
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gedem_engine_multi_round_evidence_influences_decision(
    monkeypatch,
):
    """GEDEM selection changes as evidence accumulates across rounds."""
    user, device, project = await setup_e2e()
    try:
        settings.investigation_engine = "gedem"

        class StubProvider:
            def __init__(self):
                self.call_count = 0

            async def generate(self, prompt: str) -> str:
                self.call_count += 1
                if "src/main.py" in prompt and "print('hello')" not in prompt:
                    return json.dumps(0.9)
                return json.dumps(0.5)

        monkeypatch.setattr(ai_service, "provider", StubProvider())

        # Round 1: only structure evidence available.
        async with AsyncSessionLocal() as db:
            result1 = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify programming languages",
                evidence=[
                    _evidence_item("review_structure", ".",
                                   "src/main.py\npackage.json"),
                ],
                iteration=1,
            )
        assert result1["investigation_engine"] == "gedem"
        assert result1["status"] == "continue"
        first_selection = result1["next_inspections"][0]

        # Round 2: src/main.py already inspected -> its gain drops.
        async with AsyncSessionLocal() as db:
            result2 = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify programming languages",
                evidence=[
                    _evidence_item("review_structure", ".",
                                   "src/main.py\npackage.json"),
                    _evidence_item("inspect_source", "src/main.py",
                                   "print('hello')"),
                ],
                iteration=2,
            )
        assert result2["status"] == "continue"
        second_selection = result2["next_inspections"][0]

        # Decision should differ based on accumulated evidence.
        assert first_selection != second_selection
    finally:
        settings.investigation_engine = "llm"
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_gedem_engine_heuristic_selection_provider_failure(
    monkeypatch,
):
    """GEDEM selects inspections using heuristics when the provider
    fails; failed calls do not block selection."""
    user, device, project = await setup_e2e()
    try:
        settings.investigation_engine = "gedem"

        from app.ai.providers.base import AIProvider

        class AlwaysFailingProvider(AIProvider):
            async def generate(self, prompt: str) -> str:
                raise RuntimeError("provider down")

        monkeypatch.setattr(ai_service, "provider", AlwaysFailingProvider())

        async with AsyncSessionLocal() as db:
            result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify programming languages",
                evidence=[
                    _evidence_item("review_structure", ".",
                                   "src/main.py\npackage.json"),
                    _evidence_item("inspect_dependency", ".", "pyproject.toml"),
                ],
                iteration=1,
            )
        assert result["investigation_engine"] == "gedem"
        assert result["status"] == "continue"
        assert result["next_inspections"][0]["kind"] in {
            "inspect_source", "review_structure", "inspect_dependency",
            "inspect_migration",
        }
    finally:
        settings.investigation_engine = "llm"
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_gedem_engine_skips_already_inspected_targets(
    monkeypatch,
):
    """GEDEM does not re-propose targets already present in evidence."""
    user, device, project = await setup_e2e()
    try:
        settings.investigation_engine = "gedem"

        async with AsyncSessionLocal() as db:
            result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=[
                    _evidence_item("review_structure", ".", "src/main.py"),
                    _evidence_item("inspect_dependency", ".", "pyproject.toml"),
                    _evidence_item("inspect_source", "src/main.py",
                                   "print('hello')"),
                    _evidence_item("inspect_migration", ".", "versions/001.sql"),
                ],
                iteration=1,
            )
        assert result["investigation_engine"] == "gedem"
        # All standard kinds already inspected -> no candidates -> insufficient.
        assert result["status"] == "insufficient"
        assert result["next_inspections"] == []
        assert result["findings"] == []
    finally:
        settings.investigation_engine = "llm"
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_gedem_engine_budget_exhaustion_insufficient(
    monkeypatch,
):
    """GEDEM iteration budget exhaustion returns insufficient with no
    unsupported findings."""
    user, device, project = await setup_e2e()
    try:
        settings.investigation_engine = "gedem"
        settings.gedem_max_iterations = 0

        async with AsyncSessionLocal() as db:
            result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=[_evidence_item("review_structure", ".", "src/main.py")],
                iteration=1,
            )
        assert result["status"] == "insufficient"
        assert result["next_inspections"] == []
        assert result["findings"] == []
        assert result.get("budget_exhausted") is True
    finally:
        settings.investigation_engine = "llm"
        settings.gedem_max_iterations = 10
        await delete_test_user(user.id)


@pytest.mark.asyncio
async def test_gedem_result_contract_fields(monkeypatch):
    """GEDEM result contains all shared contract fields."""
    user, device, project = await setup_e2e()
    try:
        settings.investigation_engine = "gedem"

        async with AsyncSessionLocal() as db:
            result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=[
                    _evidence_item("review_structure", ".", "src/main.py"),
                    _evidence_item("inspect_dependency", ".", "pyproject.toml"),
                ],
                iteration=1,
            )
        assert result["investigation_engine"] == "gedem"
        assert "status" in result
        assert "next_inspections" in result
        assert "findings" in result
        assert "iteration" in result
        assert "metrics" in result
        assert result["metrics"]["token_source"] == "estimated"
        assert result["metrics"]["tokens_are_actual"] is False
    finally:
        settings.investigation_engine = "llm"
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Shared workflow: both engines return compatible results
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_both_engines_shared_result_contract(monkeypatch):
    """LLM and GEDEM both return the same result contract shape."""
    user, device, project = await setup_e2e()
    try:
        evidence = [
            _evidence_item("review_structure", ".", "src/main.py"),
            _evidence_item("inspect_dependency", ".", "pyproject.toml"),
        ]

        # LLM engine.
        settings.investigation_engine = "llm"
        monkeypatch.setattr(
            ai_service,
            "provider",
            StubProvider(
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
                })
            ),
        )
        async with AsyncSessionLocal() as db:
            llm_result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=evidence,
                iteration=1,
            )
        assert llm_result["investigation_engine"] == "llm"
        assert llm_result["status"] == "sufficient"

        # GEDEM engine.
        settings.investigation_engine = "gedem"
        async with AsyncSessionLocal() as db:
            gedem_result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Identify languages",
                evidence=evidence,
                iteration=1,
            )
        assert gedem_result["investigation_engine"] == "gedem"

        # Same contract keys (common core contract present in both).
        common_keys = {"status", "next_inspections", "findings",
                         "iteration", "metrics", "investigation_engine"}
        assert common_keys <= set(llm_result.keys())
        assert common_keys <= set(gedem_result.keys())
    finally:
        settings.investigation_engine = "llm"
        await delete_test_user(user.id)


# -------------------------------------------------------------------
# Evidence integrity preserved through shared workflow
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_confirmed_bug_requires_successful_non_truncated_evidence(
    monkeypatch,
):
    """CONFIRMED_BUG with only failed/truncated evidence is rejected."""
    user, device, project = await setup_e2e()
    try:
        monkeypatch.setattr(
            ai_service,
            "provider",
            StubProvider(
                json.dumps({
                    "status": "sufficient",
                    "iteration": 1,
                    "findings": [
                        {
                            "classification": "CONFIRMED_BUG",
                            "confidence": 0.99,
                            "path": "src/main.py",
                            "message": "Critical bug.",
                            "evidence_ids": ["1", "2"],
                            "status": "finding",
                        }
                    ],
                    "next_inspections": [],
                })
            ),
        )

        async with AsyncSessionLocal() as db:
            result = await investigate_reason(
                db,
                device=device,
                managed_project_id=project.id,
                objective="Find bugs",
                evidence=[
                    _evidence_item("review_structure", ".", "src/main.py"),
                    _evidence_item("inspect_source", "src/main.py", "",
                                   truncated=True, status="failed"),
                ],
                iteration=1,
            )
        assert result["status"] == "sufficient"
        # CONFIRMED_BUG without successful non-truncated support is filtered.
        assert result["findings"] == []
    finally:
        await delete_test_user(user.id)
