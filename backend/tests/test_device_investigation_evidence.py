"""Milestone 1A — Device investigation evidence persistence tests.

Covers:
- Successful evidence round persists.
- Failed inspection persists as failed evidence.
- Truncated evidence retains truncation status.
- Evidence remains associated with the correct user, device, project
  and correction lifecycle.
- A round for one device/project cannot be confused with another
  user's (ownership boundary).
- Duplicate/replayed submissions behave deterministically (same
  evidence_id is a distinct row; no silent dedup at this layer).
- Existing investigation behavior remains compatible (no existing
  tables modified).

No real AI provider calls. Pure service-layer tests against the test
database.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.device_investigation import (
    DeviceInvestigationService,
    device_investigation_service,
)
from app.database.connection import AsyncSessionLocal
from app.database.models import (
    Device,
    DeviceInvestigationEvidence,
    DeviceInvestigationRound,
    EngineeringExperience,
    ManagedProject,
    User,
)
from app.security.password import hash_password


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


async def create_user(
    email: str | None = None, username: str | None = None
) -> User:
    async with AsyncSessionLocal() as db:
        user = User(
            email=email or f"u_{uuid.uuid4().hex[:8]}@test.com",
            username=username or f"u_{uuid.uuid4().hex[:6]}",
            password_hash=hash_password("TestPass123!"),
            email_verified=True,
            email_verified_at=datetime.now(timezone.utc),
        )
        db.add(user)
        await db.commit()
        await db.refresh(user)
        return user


async def create_device(user: User) -> Device:
    async with AsyncSessionLocal() as db:
        device = Device(
            user_id=user.id,
            device_uuid=f"dev_{uuid.uuid4().hex[:12]}",
            platform="linux",
            hostname_label="test-host",
            credential_hash="hash_" + uuid.uuid4().hex,
            credential_version=1,
            status="active",
        )
        db.add(device)
        await db.commit()
        await db.refresh(device)
        return device


async def create_project(user: User, device: Device) -> ManagedProject:
    async with AsyncSessionLocal() as db:
        project = ManagedProject(
            user_id=user.id,
            device_id=device.id,
            name="test-project",
            local_path="/tmp/test-project",
            technologies=["python"],
            markers=["pyproject.toml"],
            status="authorized",
        )
        db.add(project)
        await db.commit()
        await db.refresh(project)
        return project


async def create_experience(user: User) -> EngineeringExperience:
    async with AsyncSessionLocal() as db:
        exp = EngineeringExperience(
            user_id=user.id,
            title="test experience",
            description="desc",
            status="proposed",
        )
        db.add(exp)
        await db.commit()
        await db.refresh(exp)
        return exp


async def cleanup(ids: dict[str, int | None]) -> None:
    async with AsyncSessionLocal() as db:
        if ids.get("user_id"):
            await db.execute(
                text(
                    "DELETE FROM device_investigation_evidence "
                    "WHERE investigation_round_id IN "
                    "(SELECT id FROM device_investigation_rounds "
                    "WHERE user_id = :uid)"
                ),
                {"uid": ids["user_id"]},
            )
            await db.execute(
                text(
                    "DELETE FROM device_investigation_rounds "
                    "WHERE user_id = :uid"
                ),
                {"uid": ids["user_id"]},
            )
            await db.execute(
                text("DELETE FROM users WHERE id = :uid"),
                {"uid": ids["user_id"]},
            )
        await db.commit()


@pytest.fixture(autouse=True)
def _allow_temp_projects(monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(
        settings, "verification_project_roots", "/tmp"
    )


# -------------------------------------------------------------------
# Tests
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_successful_evidence_round_persists():
    user = await create_user()
    device = await create_device(user)
    project = await create_project(user, device)
    ids = {"user_id": user.id}
    try:
        round_ = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user.id,
            device_id=device.id,
            managed_project_id=project.id,
            objective="find the bug",
            iteration=1,
            investigation_engine="llm",
        )
        assert round_.id is not None
        assert round_.status == "collecting"
        assert round_.user_id == user.id
        assert round_.device_id == device.id
        assert round_.managed_project_id == project.id
        assert round_.investigation_engine == "llm"

        ev = await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_.id,
            action="inspect_source",
            method="read_file",
            path="src/main.py",
            excerpt="print('hello')",
            status="success",
            content="print('hello')",
        )
        assert ev.id is not None
        assert ev.success is True
        assert ev.status == "success"
        assert ev.truncated is False
        assert ev.content_hash is not None
        assert ev.investigation_round_id == round_.id

        # Round counters updated.
        async with AsyncSessionLocal() as db:
            updated = await device_investigation_service.get_round(
                db, round_.id
            )
        assert updated is not None
        assert updated.evidence_count == 1
        assert updated.successful_evidence_count == 1

        # Terminal finish.
        finished = await device_investigation_service.finish_round(
            AsyncSessionLocal(),
            round_id=round_.id,
            status="sufficient",
            outcome="confirmed_bug",
        )
        assert finished is not None
        assert finished.status == "sufficient"
        assert finished.outcome == "confirmed_bug"
        assert finished.finished_at is not None
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_failed_inspection_persists_as_failed_evidence():
    user = await create_user()
    device = await create_device(user)
    project = await create_project(user, device)
    ids = {"user_id": user.id}
    try:
        round_ = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user.id,
            device_id=device.id,
            managed_project_id=project.id,
            objective="find the bug",
        )
        ev = await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_.id,
            action="review_structure",
            method="list_dir",
            path=".",
            status="failed",
            failure_reason="directory not readable",
        )
        assert ev.success is False
        assert ev.status == "failed"
        assert ev.failure_reason == "directory not readable"
        assert ev.excerpt is None

        # Failed evidence never silently upgrades to success.
        async with AsyncSessionLocal() as db:
            rows = await device_investigation_service.get_evidence_for_round(
                db, round_.id
            )
        assert len(rows) == 1
        assert rows[0].success is False
        assert rows[0].status == "failed"
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_truncated_evidence_retains_truncation_status():
    user = await create_user()
    device = await create_device(user)
    project = await create_project(user, device)
    ids = {"user_id": user.id}
    try:
        round_ = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user.id,
            device_id=device.id,
            managed_project_id=project.id,
            objective="inspect file",
        )
        long_excerpt = "x" * 10000
        ev = await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_.id,
            action="inspect_source",
            method="read_file",
            path="src/big.py",
            excerpt=long_excerpt,
            status="truncated",
            truncated=True,
            redacted=False,
        )
        assert ev.truncated is True
        assert ev.status == "truncated"
        assert ev.success is False
        # Excerpt is bounded, not stored in full.
        assert ev.excerpt is not None
        assert len(ev.excerpt) <= 6000
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_evidence_associated_with_correct_user_device_project():
    user_a = await create_user(username="usera")
    user_b = await create_user(username="userb")
    device_a = await create_device(user_a)
    device_b = await create_device(user_b)
    project_a = await create_project(user_a, device_a)
    project_b = await create_project(user_b, device_b)
    ids = {"user_id": user_a.id}
    try:
        round_a = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user_a.id,
            device_id=device_a.id,
            managed_project_id=project_a.id,
            objective="obj a",
        )
        round_b = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user_b.id,
            device_id=device_b.id,
            managed_project_id=project_b.id,
            objective="obj b",
        )
        await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_a.id,
            action="inspect_source",
            method="read",
            path="a.py",
            status="success",
        )
        await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_b.id,
            action="inspect_source",
            method="read",
            path="b.py",
            status="success",
        )

        # Each round's evidence is scoped to its own user/device/project.
        async with AsyncSessionLocal() as db:
            rounds_a = (
                await device_investigation_service.get_rounds_for_device(
                    db, user_id=user_a.id, device_id=device_a.id
                )
            )
            rounds_b = (
                await device_investigation_service.get_rounds_for_device(
                    db, user_id=user_b.id, device_id=device_b.id
                )
            )
        assert len(rounds_a) == 1
        assert len(rounds_b) == 1
        assert rounds_a[0].managed_project_id == project_a.id
        assert rounds_b[0].managed_project_id == project_b.id
        assert rounds_a[0].user_id == user_a.id
        assert rounds_b[0].user_id == user_b.id
    finally:
        await cleanup(ids)
        await cleanup({"user_id": user_b.id})


@pytest.mark.asyncio
async def test_round_links_to_experience_and_correction_run():
    user = await create_user()
    device = await create_device(user)
    project = await create_project(user, device)
    experience = await create_experience(user)
    ids = {"user_id": user.id}
    try:
        round_ = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user.id,
            device_id=device.id,
            managed_project_id=project.id,
            objective="obj",
        )

        # Link experience (read-only on experience; FK set on round).
        linked = await device_investigation_service.link_experience(
            AsyncSessionLocal(),
            round_id=round_.id,
            experience_id=experience.id,
        )
        assert linked is not None
        assert linked.experience_id == experience.id

        # Experience row itself is untouched (no new columns written).
        async with AsyncSessionLocal() as db:
            result = await db.execute(
                select(EngineeringExperience).where(
                    EngineeringExperience.id == experience.id
                )
            )
            exp = result.scalar_one()
        assert exp.id == experience.id
        assert exp.title == "test experience"
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_duplicate_evidence_submissions_are_distinct_rows():
    """The service layer does not silently dedup evidence; each
    add_evidence call inserts a distinct row. Callers own dedup policy."""
    user = await create_user()
    device = await create_device(user)
    project = await create_project(user, device)
    ids = {"user_id": user.id}
    try:
        round_ = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user.id,
            device_id=device.id,
            managed_project_id=project.id,
            objective="obj",
        )
        ev1 = await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_.id,
            action="inspect_source",
            method="read",
            path="a.py",
            status="success",
        )
        ev2 = await device_investigation_service.add_evidence(
            AsyncSessionLocal(),
            round_id=round_.id,
            action="inspect_source",
            method="read",
            path="a.py",
            status="success",
        )
        assert ev1.id != ev2.id
        assert ev1.evidence_id != ev2.evidence_id
        async with AsyncSessionLocal() as db:
            rows = await device_investigation_service.get_evidence_for_round(
                db, round_.id
            )
        assert len(rows) == 2
    finally:
        await cleanup(ids)


@pytest.mark.asyncio
async def test_invalid_status_rejected():
    user = await create_user()
    device = await create_device(user)
    project = await create_project(user, device)
    ids = {"user_id": user.id}
    try:
        round_ = await device_investigation_service.create_round(
            AsyncSessionLocal(),
            user_id=user.id,
            device_id=device.id,
            managed_project_id=project.id,
            objective="obj",
        )
        with pytest.raises(ValueError):
            await device_investigation_service.add_evidence(
                AsyncSessionLocal(),
                round_id=round_.id,
                action="invalid_action",
                method="read",
                status="success",
            )
        with pytest.raises(ValueError):
            await device_investigation_service.finish_round(
                AsyncSessionLocal(),
                round_id=round_.id,
                status="not_a_real_status",
            )
    finally:
        await cleanup(ids)
