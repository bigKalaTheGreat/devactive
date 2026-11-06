"""Stage 1 service — tasks, ground-truth criteria, checklist persistence.

Business rules live here, never in route handlers:

* Provenance: ``source_type``/``authority`` combinations are validated.
  Agent suggestions (``source_type == "agent_suggestion"``) can only
  carry ``authority == "agent_proposed"`` and can never be created or
  updated as ``authoritative``.
* Frozen criteria: ``status == "approved"`` rows (and their checks)
  are immutable. Any write attempt raises ``FrozenCriterionError``.
* Ownership is enforced by callers scoping through the parent task.

No check execution, scoring, retries, memos, or reviews in Stage 1.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.verification.models import (
    AcceptanceCriterion,
    VerificationCheck,
    VerificationTask,
)


# -------------------------------------------------------------------
# Vocabularies
# -------------------------------------------------------------------

# Sources strong enough to back an authoritative criterion.
AUTHORITATIVE_SOURCES = frozenset(
    {
        "user_requirement",
        "acceptance_criteria",
        "contract",
        "spec",
        "test",
        "documentation",
        "implementation_behavior",
    }
)

# Sources that only ever support a criterion, never author it.
AGENT_SOURCES = frozenset({"agent_suggestion"})

VALID_SOURCE_TYPES = AUTHORITATIVE_SOURCES | AGENT_SOURCES

VALID_AUTHORITIES = frozenset(
    {"authoritative", "supporting", "agent_proposed"}
)

VALID_CRITERION_STATUSES = frozenset({"proposed", "approved"})

VALID_CHECK_METHODS = frozenset(
    {
        "test",
        "build",
        "static_analysis",
        "runtime_check",
        "api_check",
        "db_check",
        "file_diff",
        "human_judgment",
        "manual",
        "documentation_check",
    }
)

FROZEN_STATUS = "approved"


class FrozenCriterionError(ValueError):
    """Raised when a write targets a frozen (approved) criterion."""


# -------------------------------------------------------------------
# Pure validation helpers (unit-testable without a database)
# -------------------------------------------------------------------


def validate_criterion_provenance(
    source_type: str, authority: str
) -> None:
    """Enforce the authority principle for ground-truth criteria."""
    if source_type not in VALID_SOURCE_TYPES:
        raise ValueError(
            f"Invalid source_type '{source_type}'. "
            f"Valid: {sorted(VALID_SOURCE_TYPES)}"
        )
    if authority not in VALID_AUTHORITIES:
        raise ValueError(
            f"Invalid authority '{authority}'. "
            f"Valid: {sorted(VALID_AUTHORITIES)}"
        )
    if source_type in AGENT_SOURCES and authority != "agent_proposed":
        raise ValueError(
            "Agent-generated suggestions (source_type='agent_suggestion') "
            "must carry authority='agent_proposed'; they cannot be "
            "authoritative ground truth."
        )
    if authority == "authoritative" and source_type not in (
        AUTHORITATIVE_SOURCES
    ):
        raise ValueError(
            f"Authority 'authoritative' requires a source in "
            f"{sorted(AUTHORITATIVE_SOURCES)}; "
            f"got source_type='{source_type}'."
        )


def validate_criterion_status(status: str) -> None:
    if status not in VALID_CRITERION_STATUSES:
        raise ValueError(
            f"Invalid criterion status '{status}'. "
            f"Valid: {sorted(VALID_CRITERION_STATUSES)}"
        )


def validate_check_method(method: str) -> None:
    if method not in VALID_CHECK_METHODS:
        raise ValueError(
            f"Invalid check method '{method}'. "
            f"Valid: {sorted(VALID_CHECK_METHODS)}"
        )


def ensure_not_frozen(criterion: AcceptanceCriterion) -> None:
    if criterion.status == FROZEN_STATUS:
        raise FrozenCriterionError(
            f"Criterion {criterion.id} is frozen "
            f"(status='approved') and cannot be modified."
        )


# -------------------------------------------------------------------
# Service
# -------------------------------------------------------------------


class VerificationService:
    async def create_task(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        data: dict[str, Any],
    ) -> VerificationTask:
        task = VerificationTask(
            user_id=user_id,
            conversation_id=data.get("conversation_id"),
            title=data["title"],
            objective=data.get("objective"),
            constraints=data.get("constraints"),
            original_request=data.get("original_request"),
            task_type=data.get("task_type") or "general",
            status="draft",
        )
        db.add(task)
        await db.flush()  # assign task.id for nested rows

        for item in data.get("criteria") or []:
            await self._create_criterion(db, task.id, item)

        await db.commit()
        await db.refresh(task)
        return task

    async def get_task(
        self, db: AsyncSession, task_id: int
    ) -> VerificationTask | None:
        result = await db.execute(
            select(VerificationTask).where(
                VerificationTask.id == task_id
            )
        )
        return result.scalar_one_or_none()

    async def list_tasks(
        self,
        db: AsyncSession,
        *,
        user_id: int,
        limit: int = 50,
        offset: int = 0,
    ) -> list[VerificationTask]:
        result = await db.execute(
            select(VerificationTask)
            .where(VerificationTask.user_id == user_id)
            .order_by(VerificationTask.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return list(result.scalars().all())

    async def get_criteria(
        self, db: AsyncSession, task_id: int
    ) -> list[AcceptanceCriterion]:
        result = await db.execute(
            select(AcceptanceCriterion)
            .where(AcceptanceCriterion.task_id == task_id)
            .order_by(AcceptanceCriterion.id.asc())
        )
        return list(result.scalars().all())

    async def get_checks(
        self, db: AsyncSession, task_id: int
    ) -> list[VerificationCheck]:
        result = await db.execute(
            select(VerificationCheck)
            .where(VerificationCheck.task_id == task_id)
            .order_by(VerificationCheck.id.asc())
        )
        return list(result.scalars().all())

    async def upsert_checklist(
        self,
        db: AsyncSession,
        task: VerificationTask,
        items: list[dict[str, Any]],
    ) -> list[AcceptanceCriterion]:
        """Persist or update the task checklist.

        Items with ``id`` update existing rows; items without create
        new ones. Frozen (approved) criteria and their checks reject
        all writes. Rows are never deleted by omission in Stage 1.
        """
        updated: list[AcceptanceCriterion] = []
        for item in items:
            criterion_id = item.get("id")
            if criterion_id is None:
                criterion = await self._create_criterion(
                    db, task.id, item
                )
            else:
                criterion = await self._update_criterion(
                    db, task.id, criterion_id, item
                )
            updated.append(criterion)
        await db.commit()
        for criterion in updated:
            await db.refresh(criterion)
        return updated

    # ----------------------------------------------------------
    # Internals
    # ----------------------------------------------------------

    async def _create_criterion(
        self,
        db: AsyncSession,
        task_id: int,
        item: dict[str, Any],
    ) -> AcceptanceCriterion:
        source_type = item.get("source_type")
        authority = item.get("authority") or "supporting"
        validate_criterion_provenance(source_type, authority)
        status = item.get("status") or "proposed"
        validate_criterion_status(status)
        if status == FROZEN_STATUS and authority == "agent_proposed":
            raise ValueError(
                "Agent-proposed criteria cannot be created as "
                "'approved'. Approve them explicitly with a "
                "non-agent source first."
            )
        criterion = AcceptanceCriterion(
            task_id=task_id,
            description=item["description"],
            source_type=source_type,
            source_ref=item.get("source_ref"),
            authority=authority,
            is_mandatory=item.get("is_mandatory", True),
            status=status,
        )
        db.add(criterion)
        await db.flush()  # assign criterion.id for nested checks

        for check_item in item.get("checks") or []:
            await self._create_check(
                db, task_id, criterion.id, check_item
            )
        return criterion

    async def _update_criterion(
        self,
        db: AsyncSession,
        task_id: int,
        criterion_id: int,
        item: dict[str, Any],
    ) -> AcceptanceCriterion:
        result = await db.execute(
            select(AcceptanceCriterion).where(
                AcceptanceCriterion.id == criterion_id,
                AcceptanceCriterion.task_id == task_id,
            )
        )
        criterion = result.scalar_one_or_none()
        if criterion is None:
            raise ValueError(
                f"Criterion {criterion_id} not found for this task."
            )
        ensure_not_frozen(criterion)

        # Provenance of the merged row must stay valid.
        new_source = item.get("source_type", criterion.source_type)
        new_authority = item.get("authority", criterion.authority)
        validate_criterion_provenance(new_source, new_authority)
        new_status = item.get("status", criterion.status)
        validate_criterion_status(new_status)
        if new_status == FROZEN_STATUS and (
            new_authority == "agent_proposed"
            or new_source in AGENT_SOURCES
        ):
            raise ValueError(
                "Agent-proposed criteria cannot be approved. "
                "Re-source them to an authoritative source first."
            )

        if "description" in item and item["description"] is not None:
            criterion.description = item["description"]
        criterion.source_type = new_source
        criterion.authority = new_authority
        if "source_ref" in item:
            criterion.source_ref = item["source_ref"]
        if "is_mandatory" in item:
            criterion.is_mandatory = item["is_mandatory"]
        criterion.status = new_status

        for check_item in item.get("checks") or []:
            check_id = check_item.get("id")
            if check_id is None:
                await self._create_check(
                    db, task_id, criterion.id, check_item
                )
            else:
                await self._update_check(
                    db, task_id, criterion, check_id, check_item
                )
        return criterion

    async def _create_check(
        self,
        db: AsyncSession,
        task_id: int,
        criterion_id: int,
        item: dict[str, Any],
    ) -> VerificationCheck:
        method = item.get("method")
        validate_check_method(method)
        weight = item.get("weight")
        if weight is not None and weight < 0:
            raise ValueError("Check weight must be >= 0.")
        check = VerificationCheck(
            task_id=task_id,
            criterion_id=criterion_id,
            description=item["description"],
            method=method,
            is_mandatory=item.get("is_mandatory", True),
            weight=weight,
            expected_result=item.get("expected_result"),
            evidence_required=item.get("evidence_required"),
        )
        db.add(check)
        await db.flush()
        return check

    async def _update_check(
        self,
        db: AsyncSession,
        task_id: int,
        criterion: AcceptanceCriterion,
        check_id: int,
        item: dict[str, Any],
    ) -> VerificationCheck:
        ensure_not_frozen(criterion)
        result = await db.execute(
            select(VerificationCheck).where(
                VerificationCheck.id == check_id,
                VerificationCheck.task_id == task_id,
                VerificationCheck.criterion_id == criterion.id,
            )
        )
        check = result.scalar_one_or_none()
        if check is None:
            raise ValueError(
                f"Check {check_id} not found for criterion "
                f"{criterion.id}."
            )
        if "description" in item and item["description"] is not None:
            check.description = item["description"]
        if "method" in item and item["method"] is not None:
            validate_check_method(item["method"])
            check.method = item["method"]
        if "is_mandatory" in item:
            check.is_mandatory = item["is_mandatory"]
        if "weight" in item:
            weight = item["weight"]
            if weight is not None and weight < 0:
                raise ValueError("Check weight must be >= 0.")
            check.weight = weight
        if "expected_result" in item:
            check.expected_result = item["expected_result"]
        if "evidence_required" in item:
            check.evidence_required = item["evidence_required"]
        return check


verification_service = VerificationService()
