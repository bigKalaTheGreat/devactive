"""Durable device investigation evidence (Milestone 1A).

Persistent, task-linked device investigation rounds and evidence
records. Extends the existing investigation contract without
replacing it:

* The LLM/GEDEM investigation selection contract remains authoritative
  (``app/devices/service.py:investigate_reason``).
* Evidence is bounded and redacted — never entire project directories.
* Failed and truncated observations are preserved, never silently
  upgraded to success.
* Observation evidence is distinguished from generated hypotheses.
* No fixed, predetermined investigation sequences.

All rows are append-only history. This service only reads and writes
the new ``device_investigation_rounds`` / ``device_investigation_evidence``
tables; it never modifies existing correction, experience, or
verification rows.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    DeviceInvestigationEvidence,
    DeviceInvestigationRound,
    EngineeringExperience,
    ManagedProject,
)

VALID_STATUSES = (
    "collecting",
    "continue",
    "sufficient",
    "insufficient",
    "blocked",
    "failed",
)

VALID_OUTCOMES = (
    "confirmed_bug",
    "no_confirmed_problem",
    "insufficient_evidence",
    "failed",
)

VALID_ACTIONS = (
    "inspect_source",
    "review_structure",
    "inspect_dependency",
    "inspect_migration",
)

MAX_EXCERPT_BYTES = 6000


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _evidence_id() -> str:
    """Cryptographically secure local evidence identity within a round."""
    return secrets.token_hex(16)


def _sha256_hex(text: str | None) -> str | None:
    if text is None:
        return None
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class DeviceInvestigationService:
    """Durable persistence for device investigation rounds and evidence."""

    # ------------------------------------------------------------------
    # Rounds
    # ------------------------------------------------------------------

    async def create_round(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        device_id: int,
        managed_project_id: int,
        objective: str,
        iteration: int = 1,
        investigation_engine: str = "llm",
        experience_id: int | None = None,
        correction_run_id: int | None = None,
    ) -> DeviceInvestigationRound:
        """Create a new durable investigation round.

        Authorization (device active, project authorized, ownership)
        is enforced by callers using the existing device/service layer
        before this function is invoked.
        """
        round_ = DeviceInvestigationRound(
            user_id=user_id,
            device_id=device_id,
            managed_project_id=managed_project_id,
            iteration=iteration,
            investigation_engine=investigation_engine,
            objective=objective,
            status="collecting",
            outcome=None,
            evidence_count=0,
            successful_evidence_count=0,
            experience_id=experience_id,
            correction_run_id=correction_run_id,
            created_at=_utcnow(),
        )
        db.add(round_)
        await db.flush()
        await db.refresh(round_)
        return round_

    async def get_round(
        self, db: AsyncSession, round_id: int
    ) -> DeviceInvestigationRound | None:
        result = await db.execute(
            select(DeviceInvestigationRound).where(
                DeviceInvestigationRound.id == round_id
            )
        )
        return result.scalar_one_or_none()

    async def get_rounds_for_device(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        device_id: int,
        limit: int = 50,
    ) -> list[DeviceInvestigationRound]:
        result = await db.execute(
            select(DeviceInvestigationRound)
            .where(
                DeviceInvestigationRound.user_id == user_id,
                DeviceInvestigationRound.device_id == device_id,
            )
            .order_by(DeviceInvestigationRound.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def get_rounds_for_project(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        managed_project_id: int,
        limit: int = 50,
    ) -> list[DeviceInvestigationRound]:
        result = await db.execute(
            select(DeviceInvestigationRound)
            .where(
                DeviceInvestigationRound.user_id == user_id,
                DeviceInvestigationRound.managed_project_id
                == managed_project_id,
            )
            .order_by(DeviceInvestigationRound.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())

    async def finish_round(
        self,
        db: AsyncSession,
        *,
        round_id: int,
        status: str,
        outcome: str | None = None,
    ) -> DeviceInvestigationRound | None:
        """Mark a round complete with a terminal status/outcome.

        Fail closed: unknown status/outcome values are rejected.
        """
        if status not in VALID_STATUSES:
            raise ValueError(f"Invalid investigation status: {status!r}")
        if outcome is not None and outcome not in VALID_OUTCOMES:
            raise ValueError(f"Invalid investigation outcome: {outcome!r}")

        round_ = await self.get_round(db, round_id)
        if round_ is None:
            return None
        round_.status = status
        round_.outcome = outcome
        round_.finished_at = _utcnow()
        await db.flush()
        await db.refresh(round_)
        return round_

    # ------------------------------------------------------------------
    # Evidence
    # ------------------------------------------------------------------

    async def add_evidence(
        self,
        db: AsyncSession,
        *,
        round_id: int,
        action: str,
        method: str,
        path: str | None = None,
        excerpt: str | None = None,
        status: str = "failed",
        truncated: bool = False,
        redacted: bool = False,
        content: str | None = None,
        failure_reason: str | None = None,
    ) -> DeviceInvestigationEvidence:
        """Append one evidence record to a round.

        ``status`` determines ``success``; there is no silent upgrade
        from failed/truncated to success. A missing path is preserved
        as NULL rather than invented.
        """
        if action not in VALID_ACTIONS:
            raise ValueError(f"Invalid inspection action: {action!r}")
        if status not in ("success", "failed", "truncated"):
            raise ValueError(f"Invalid evidence status: {status!r}")

        round_ = await self.get_round(db, round_id)
        if round_ is None:
            raise ValueError(f"Investigation round {round_id} not found.")

        success = status == "success"
        content_hash = _sha256_hex(content) if content is not None else None

        evidence = DeviceInvestigationEvidence(
            investigation_round_id=round_id,
            evidence_id=_evidence_id(),
            action=action,
            path=path,
            method=method,
            success=success,
            status=status,
            truncated=truncated,
            redacted=redacted,
            excerpt=excerpt[:MAX_EXCERPT_BYTES] if excerpt else None,
            content_hash=content_hash,
            collected_at=_utcnow(),
            failure_reason=failure_reason,
        )
        db.add(evidence)
        await db.flush()

        # Update round counters.
        round_.evidence_count = (round_.evidence_count or 0) + 1
        if success:
            round_.successful_evidence_count = (
                round_.successful_evidence_count or 0
            ) + 1
        await db.flush()
        await db.refresh(evidence)
        return evidence

    async def get_evidence_for_round(
        self, db: AsyncSession, round_id: int
    ) -> list[DeviceInvestigationEvidence]:
        result = await db.execute(
            select(DeviceInvestigationEvidence)
            .where(
                DeviceInvestigationEvidence.investigation_round_id == round_id
            )
            .order_by(DeviceInvestigationEvidence.collected_at.asc())
        )
        return list(result.scalars().all())

    async def get_successful_evidence_for_round(
        self, db: AsyncSession, round_id: int
    ) -> list[DeviceInvestigationEvidence]:
        result = await db.execute(
            select(DeviceInvestigationEvidence)
            .where(
                DeviceInvestigationEvidence.investigation_round_id == round_id,
                DeviceInvestigationEvidence.success.is_(True),
            )
            .order_by(DeviceInvestigationEvidence.collected_at.asc())
        )
        return list(result.scalars().all())

    # ------------------------------------------------------------------
    # Round-to-experience linkage (existing lifecycle, read + link only)
    # ------------------------------------------------------------------

    async def link_experience(
        self,
        db: AsyncSession,
        *,
        round_id: int,
        experience_id: int,
    ) -> DeviceInvestigationRound | None:
        """Associate a round with an existing engineering experience.

        Does not modify the experience row; only sets the FK on the
        round. Callers own experience authorization.
        """
        round_ = await self.get_round(db, round_id)
        if round_ is None:
            return None
        result = await db.execute(
            select(EngineeringExperience).where(
                EngineeringExperience.id == experience_id
            )
        )
        if result.scalar_one_or_none() is None:
            return None
        round_.experience_id = experience_id
        await db.flush()
        await db.refresh(round_)
        return round_

    async def link_correction_run(
        self,
        db: AsyncSession,
        *,
        round_id: int,
        correction_run_id: int,
    ) -> DeviceInvestigationRound | None:
        """Associate a round with an existing correction run.

        Does not modify the correction run; only sets the FK on the
        round. Callers own correction-run authorization.
        """
        round_ = await self.get_round(db, round_id)
        if round_ is None:
            return None
        result = await db.execute(
            select(DeviceInvestigationRound).where(
                DeviceInvestigationRound.id == round_id
            )
        )
        round_ = result.scalar_one_or_none()
        if round_ is None:
            return None
        round_.correction_run_id = correction_run_id
        await db.flush()
        await db.refresh(round_)
        return round_

    # ------------------------------------------------------------------
    # Read-only serialization helpers (no network, no AI)
    # ------------------------------------------------------------------

    @staticmethod
    def round_to_dict(
        round_: DeviceInvestigationRound,
    ) -> dict[str, Any]:
        return {
            "id": round_.id,
            "user_id": round_.user_id,
            "device_id": round_.device_id,
            "managed_project_id": round_.managed_project_id,
            "experience_id": round_.experience_id,
            "correction_run_id": round_.correction_run_id,
            "iteration": round_.iteration,
            "investigation_engine": round_.investigation_engine,
            "objective": round_.objective,
            "status": round_.status,
            "outcome": round_.outcome,
            "evidence_count": round_.evidence_count,
            "successful_evidence_count": round_.successful_evidence_count,
            "created_at": (
                round_.created_at.isoformat()
                if round_.created_at is not None
                else None
            ),
            "finished_at": (
                round_.finished_at.isoformat()
                if round_.finished_at is not None
                else None
            ),
        }

    @staticmethod
    def evidence_to_dict(
        evidence: DeviceInvestigationEvidence,
    ) -> dict[str, Any]:
        return {
            "id": evidence.id,
            "investigation_round_id": evidence.investigation_round_id,
            "evidence_id": evidence.evidence_id,
            "action": evidence.action,
            "path": evidence.path,
            "method": evidence.method,
            "success": evidence.success,
            "status": evidence.status,
            "truncated": evidence.truncated,
            "redacted": evidence.redacted,
            "excerpt": evidence.excerpt,
            "content_hash": evidence.content_hash,
            "collected_at": (
                evidence.collected_at.isoformat()
                if evidence.collected_at is not None
                else None
            ),
            "failure_reason": evidence.failure_reason,
        }


device_investigation_service = DeviceInvestigationService()
