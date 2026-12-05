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

import hashlib
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.verification.models import (
    AcceptanceCriterion,
    CheckResult,
    CriterionEvaluation,
    Evaluation,
    RunChecklistSnapshot,
    VerificationCheck,
    VerificationRun,
    VerificationTask,
)
from app.database.models import (
    EngineeringExperience,
    ProjectSourceOfTruth,
    SourceOfTruthCandidate,
    TaskDelivery,
)
from app.verification.policy import (
    EVALUATION_POLICY_VERSION,
    VERIFICATION_POLICY_VERSION,
    validate_requirement_class,
)
from app.verification.evaluation import _validate_snapshot_shape
from app.verification.runner import VALID_STATUSES as VALID_RESULT_STATUSES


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

VALID_CRITERION_STATUSES = frozenset(
    {"proposed", "approved", "superseded"}
)

# Only the dedicated approve/supersede operations may set "approved"
# or "superseded". Ordinary creation and checklist upsert accept
# "proposed" only; explicit protected statuses are rejected, never
# silently converted.
WRITABLE_CRITERION_STATUSES = frozenset({"proposed"})

VALID_CHECK_METHODS = frozenset(
    {
        "test",
        "build",
        "static_analysis",
        "runtime_check",
        "api_check",
        "db_check",
        "file_presence",
        "human_judgment",
        "manual",
        "documentation_check",
    }
)

# Transitional alias: checks persisted as "file_diff" before the
# Stage 2 rename keep evaluating. New writes are normalized to the
# canonical "file_presence" name (see _create_check/_update_check).
DEPRECATED_METHOD_ALIASES = {"file_diff": "file_presence"}


def canonical_method(method: str) -> str:
    """Map a deprecated method alias to its canonical name."""
    return DEPRECATED_METHOD_ALIASES.get(method, method)

FROZEN_STATUS = "approved"

# Maximum content bytes accepted for a Source of Truth submission.
SOURCE_OF_TRUTH_MAX_CONTENT_BYTES = 10_000_000

# Sensitive file basenames/patterns that must not be submitted as
# Source of Truth authority without explicit, safe handling.
SENSITIVE_FILE_PATTERNS = frozenset(
    {
        ".env",
        ".env.local",
        ".env.development",
        ".env.production",
        ".env.test",
        ".env.example",
        "id_rsa",
        "id_dsa",
        "id_ecdsa",
        "id_ed25519",
        "id_rsa.pub",
        "id_dsa.pub",
        "id_ecdsa.pub",
        "id_ed25519.pub",
        "private.key",
        "private.pem",
        "secret.key",
        "service-account.json",
        ".aws/credentials",
        ".netrc",
        ".pgpass",
        ".my.cnf",
    }
)


def _is_sensitive_path(path: str) -> bool:
    """Return True if ``path`` refers to a sensitive file that should
    not be automatically submitted as Source of Truth authority."""
    basename = os.path.basename(path).lower()
    if basename in SENSITIVE_FILE_PATTERNS:
        return True
    lower = path.lower()
    sensitive_dirs = (".aws/", ".ssh/", "/credentials", "/secrets/")
    return any(d in lower for d in sensitive_dirs)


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
    if (
        method not in VALID_CHECK_METHODS
        and method not in DEPRECATED_METHOD_ALIASES
    ):
        raise ValueError(
            f"Invalid check method '{method}'. "
            f"Valid: {sorted(VALID_CHECK_METHODS)}"
        )


def ensure_not_frozen(criterion: AcceptanceCriterion) -> None:
    if criterion.status in (FROZEN_STATUS, "superseded"):
        raise FrozenCriterionError(
            f"Criterion {criterion.id} is immutable "
            f"(status='{criterion.status}') and cannot be modified."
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
    # Runs (Stage 2) — each run inserts new rows; history is kept.
    # ----------------------------------------------------------

    async def create_run(
        self,
        db: AsyncSession,
        *,
        task: VerificationTask,
        project_root: str,
    ) -> VerificationRun:
        run = VerificationRun(
            task_id=task.id,
            user_id=task.user_id,
            project_root=project_root,
            status="completed",
        )
        db.add(run)
        await db.flush()  # assign run.id for check results
        return run

    async def finish_run(
        self, db: AsyncSession, run: VerificationRun
    ) -> VerificationRun:
        from datetime import datetime, timezone

        run.finished_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(run)
        return run

    async def save_result(
        self,
        db: AsyncSession,
        *,
        run_id: int,
        task_id: int,
        criterion_id: int,
        check_id: int,
        status: str,
        message: str | None,
        evidence: dict[str, Any] | None,
        source: str | None = None,
    ) -> CheckResult:
        if status not in VALID_RESULT_STATUSES:
            raise ValueError(
                f"Invalid check result status '{status}'. "
                f"Valid: {sorted(VALID_RESULT_STATUSES)}"
            )
        result = CheckResult(
            run_id=run_id,
            task_id=task_id,
            criterion_id=criterion_id,
            check_id=check_id,
            status=status,
            message=message,
            evidence=evidence,
            source=source,
        )
        db.add(result)
        await db.flush()
        return result

    async def create_run_with_snapshot(
        self,
        db: AsyncSession,
        *,
        task: VerificationTask,
        project_root: str,
        criteria: list[AcceptanceCriterion],
        checks: list[VerificationCheck],
    ) -> VerificationRun:
        """Create a verification run and immutable snapshot without
        auto-evaluating checks.

        Used by the device-local verification flow: the CLI collects
        read-only evidence from the actual project and submits check
        results separately, then triggers evaluation. The backend never
        inspects the local filesystem for device-mode runs.
        """
        run = await self.create_run(
            db, task=task, project_root=project_root
        )
        await self.save_snapshot(
            db, run=run, criteria=criteria, checks=checks
        )
        await db.commit()
        await db.refresh(run)
        return run

    async def save_validated_results(
        self,
        db: AsyncSession,
        *,
        run: VerificationRun,
        task: VerificationTask,
        snapshot: dict[str, Any],
        results: list[dict[str, Any]],
    ) -> list[CheckResult]:
        """Validate and persist CLI-submitted check results.

        Fail closed: every submitted result must match an existing
        snapshot check (check_id, criterion_id, method), statuses must
        be valid, duplicates are rejected, and evidence associations
        (run_id, task_id, criterion_id, check_id, method) must agree
        with the immutable snapshot. Any violation raises
        ValueError and nothing is committed.
        """
        criteria, checks = _validate_snapshot_shape(snapshot)

        check_index: dict[int, dict[str, Any]] = {}
        for check in checks:
            if check["id"] in check_index:
                raise EvidenceIntegrityError(
                    f"Duplicate snapshot check id {check['id']!r}."
                )
            check_index[check["id"]] = check

        seen_check_ids: set[int] = set()
        saved: list[CheckResult] = []

        for result_data in results:
            if not isinstance(result_data, dict):
                raise ValueError("Each result must be a JSON object.")
            check_id = result_data.get("check_id")
            if check_id not in check_index:
                raise ValueError(
                    f"Check {check_id!r} is not in the run snapshot."
                )
            if check_id in seen_check_ids:
                raise ValueError(
                    f"Duplicate result for check {check_id!r}."
                )
            seen_check_ids.add(check_id)

            check = check_index[check_id]
            status = result_data.get("status")
            if status not in VALID_RESULT_STATUSES:
                raise ValueError(
                    f"Invalid check result status '{status}'. "
                    f"Valid: {sorted(VALID_RESULT_STATUSES)}"
                )

            evidence = result_data.get("evidence") or {}
            if not isinstance(evidence, dict):
                raise ValueError(
                    f"Evidence for check {check_id!r} must be an object."
                )
            expected = {
                "run_id": run.id,
                "task_id": task.id,
                "criterion_id": check["criterion_id"],
                "check_id": check_id,
                "method": check["method"],
            }
            for key, want in expected.items():
                if key in evidence and evidence[key] != want:
                    raise ValueError(
                        f"Evidence {key} {evidence[key]!r} disagrees "
                        f"with snapshot value {want!r} for check "
                        f"{check_id!r}."
                    )

            result = await self.save_result(
                db,
                run_id=run.id,
                task_id=task.id,
                criterion_id=check["criterion_id"],
                check_id=check_id,
                status=status,
                message=result_data.get("message"),
                evidence=evidence,
                source="device_submitted",
            )
            saved.append(result)

        await db.commit()
        return saved

    async def list_runs(
        self, db: AsyncSession, task_id: int
    ) -> list[VerificationRun]:
        result = await db.execute(
            select(VerificationRun)
            .where(VerificationRun.task_id == task_id)
            .order_by(VerificationRun.id.asc())
        )
        return list(result.scalars().all())

    async def get_run(
        self, db: AsyncSession, task_id: int, run_id: int
    ) -> VerificationRun | None:
        result = await db.execute(
            select(VerificationRun).where(
                VerificationRun.id == run_id,
                VerificationRun.task_id == task_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_run_results(
        self, db: AsyncSession, task_id: int, run_id: int
    ) -> list[CheckResult]:
        """Return results for one run, explicitly scoped to its task.

        Both keys are enforced so the function cannot be reused to
        read another task's results by run id alone.
        """
        result = await db.execute(
            select(CheckResult)
            .where(
                CheckResult.run_id == run_id,
                CheckResult.task_id == task_id,
            )
            .order_by(CheckResult.id.asc())
        )
        return list(result.scalars().all())

    async def get_checks_for_run(
        self, db: AsyncSession, task_id: int
    ) -> list[VerificationCheck]:
        """Checks a new run evaluates: all except superseded ones.

        Superseded criteria were replaced; their checks belong to
        history, not to the currently applicable checklist. Proposed
        (never approved) rows are still evaluated, preserving
        existing Stage 2 behavior.
        """
        result = await db.execute(
            select(VerificationCheck)
            .join(
                AcceptanceCriterion,
                VerificationCheck.criterion_id
                == AcceptanceCriterion.id,
            )
            .where(
                VerificationCheck.task_id == task_id,
                AcceptanceCriterion.status != "superseded",
            )
            .order_by(VerificationCheck.id.asc())
        )
        return list(result.scalars().all())

    async def get_snapshot(
        self, db: AsyncSession, task_id: int, run_id: int
    ) -> RunChecklistSnapshot | None:
        result = await db.execute(
            select(RunChecklistSnapshot).where(
                RunChecklistSnapshot.run_id == run_id,
                RunChecklistSnapshot.task_id == task_id,
            )
        )
        return result.scalar_one_or_none()

    async def save_snapshot(
        self,
        db: AsyncSession,
        *,
        run: VerificationRun,
        criteria: list[AcceptanceCriterion],
        checks: list[VerificationCheck],
    ) -> RunChecklistSnapshot:
        """Persist the exact checklist a run evaluates, atomically.

        Called between run creation and check evaluation inside the
        same transaction flow; the caller commits once at the end,
        so a run can never exist without its snapshot.
        """
        snapshot = {
            "policy_version": VERIFICATION_POLICY_VERSION,
            "task_id": run.task_id,
            "run_id": run.id,
            "criteria": [
                {
                    "id": criterion.id,
                    "description": criterion.description,
                    "source_type": criterion.source_type,
                    "source_ref": criterion.source_ref,
                    "authority": criterion.authority,
                    "is_mandatory": criterion.is_mandatory,
                    "requirement_class": criterion.requirement_class,
                    "weight": criterion.weight,
                    "status": criterion.status,
                    "approved_by_user_id": (
                        criterion.approved_by_user_id
                    ),
                    "approved_by_username": (
                        criterion.approved_by_username
                    ),
                    "approved_at": (
                        criterion.approved_at.isoformat()
                        if criterion.approved_at is not None
                        else None
                    ),
                    "approval_basis": criterion.approval_basis,
                    "superseded_by_criterion_id": (
                        criterion.superseded_by_criterion_id
                    ),
                    "updated_at": criterion.updated_at.isoformat(),
                }
                for criterion in criteria
            ],
            "checks": [
                {
                    "id": check.id,
                    "criterion_id": check.criterion_id,
                    "description": check.description,
                    "method": check.method,
                    "target_ref": check.target_ref,
                    "is_mandatory": check.is_mandatory,
                    "weight": check.weight,
                    "expected_result": check.expected_result,
                    "evidence_required": check.evidence_required,
                    "approved_by_user_id": check.approved_by_user_id,
                    "approved_by_username": (
                        check.approved_by_username
                    ),
                    "approved_at": (
                        check.approved_at.isoformat()
                        if check.approved_at is not None
                        else None
                    ),
                    "approval_basis": check.approval_basis,
                    "updated_at": check.updated_at.isoformat(),
                }
                for check in checks
            ],
        }
        row = RunChecklistSnapshot(
            run_id=run.id,
            task_id=run.task_id,
            policy_version=VERIFICATION_POLICY_VERSION,
            snapshot=snapshot,
        )
        db.add(row)
        await db.flush()
        return row

    async def approve_criterion(
        self,
        db: AsyncSession,
        *,
        task: VerificationTask,
        criterion_id: int,
        approver_user_id: int,
        approver_username: str,
        basis: str,
    ) -> AcceptanceCriterion:
        """Explicitly approve a proposed criterion and its checks.

        Records actor, timestamp, and basis on the criterion and on
        every check it currently holds. Only ``proposed`` rows can be
        approved; approved rows are immutable and superseded rows are
        terminal. The actor is recorded accurately — typically the
        task owner (self-approval), never misrepresented as an
        independent review.
        """
        from datetime import datetime, timezone

        result = await db.execute(
            select(AcceptanceCriterion).where(
                AcceptanceCriterion.id == criterion_id,
                AcceptanceCriterion.task_id == task.id,
            )
        )
        criterion = result.scalar_one_or_none()
        if criterion is None:
            raise ValueError(
                f"Criterion {criterion_id} not found for this task."
            )
        if criterion.status == "superseded":
            raise FrozenCriterionError(
                f"Criterion {criterion.id} was superseded and cannot "
                "be approved. Approve its replacement instead."
            )
        if criterion.status == FROZEN_STATUS:
            raise FrozenCriterionError(
                f"Criterion {criterion.id} is already approved."
            )
        if (
            criterion.authority == "agent_proposed"
            or criterion.source_type in AGENT_SOURCES
        ):
            raise ValueError(
                "Agent-proposed criteria cannot be approved. "
                "Re-source them to an authoritative source first."
            )
        if criterion.requirement_class is None:
            raise ValueError(
                "Approval requires a requirement_class. Assign one "
                "of the policy taxonomy values while the criterion "
                "is proposed, then approve."
            )
        validate_requirement_class(criterion.requirement_class)
        if not basis or not basis.strip():
            raise ValueError(
                "Approval requires a basis or rationale."
            )
        approved_at = datetime.now(timezone.utc)
        criterion.status = FROZEN_STATUS
        criterion.approved_by_user_id = approver_user_id
        criterion.approved_by_username = approver_username
        criterion.approved_at = approved_at
        criterion.approval_basis = basis.strip()
        checks_result = await db.execute(
            select(VerificationCheck).where(
                VerificationCheck.criterion_id == criterion.id,
                VerificationCheck.task_id == task.id,
            )
        )
        for check in checks_result.scalars().all():
            check.approved_by_user_id = approver_user_id
            check.approved_by_username = approver_username
            check.approved_at = approved_at
            check.approval_basis = basis.strip()
        await db.commit()
        await db.refresh(criterion)
        return criterion

    async def supersede_criterion(
        self,
        db: AsyncSession,
        *,
        task: VerificationTask,
        criterion_id: int,
        replacement: dict[str, Any],
        reason: str,
        actor_user_id: int,
        actor_username: str,
    ) -> AcceptanceCriterion:
        """Replace an approved criterion while preserving history.

        The original row keeps its content, provenance, and history
        and is marked ``superseded`` with a link to the replacement;
        the replacement is a new ``proposed`` row with no inherited
        provenance. Only ``approved`` rows can be superseded —
        proposed rows are edited directly.
        """
        from datetime import datetime, timezone

        result = await db.execute(
            select(AcceptanceCriterion).where(
                AcceptanceCriterion.id == criterion_id,
                AcceptanceCriterion.task_id == task.id,
            )
        )
        original = result.scalar_one_or_none()
        if original is None:
            raise ValueError(
                f"Criterion {criterion_id} not found for this task."
            )
        if original.status != FROZEN_STATUS:
            raise ValueError(
                "Only approved criteria can be superseded; proposed "
                "criteria are edited directly."
            )
        if not reason or not reason.strip():
            raise ValueError(
                "Superseding requires a reason."
            )
        if replacement.get("id") is not None:
            raise ValueError(
                "The replacement must be a new criterion, not an "
                "existing id."
            )
        replacement = dict(replacement)
        replacement["status"] = "proposed"
        new_criterion = await self._create_criterion(
            db, task.id, replacement
        )
        superseded_at = datetime.now(timezone.utc)
        original.status = "superseded"
        original.superseded_by_criterion_id = new_criterion.id
        original.superseded_by_user_id = actor_user_id
        original.superseded_by_username = actor_username
        original.superseded_at = superseded_at
        original.supersede_reason = reason.strip()
        await db.commit()
        await db.refresh(original)
        await db.refresh(new_criterion)
        return new_criterion

    async def evaluate_run(
        self,
        db: AsyncSession,
        *,
        task: VerificationTask,
        run_id: int,
        policy_version: str = EVALUATION_POLICY_VERSION,
    ) -> dict[str, Any]:
        """Evaluate one run's eligible criteria (Stage 3C).

        Thin wrapper over
        :func:`app.verification.evaluation.evaluate_run`: persists
        one Evaluation row (decision, score, coverage) plus one
        CriterionEvaluation row per eligible snapshot criterion in a
        single transaction. Any integrity violation rolls back and
        persists nothing.
        """
        from app.verification.evaluation import (
            evaluate_run as _evaluate_run,
        )

        return await _evaluate_run(
            db,
            task=task,
            run_id=run_id,
            policy_version=policy_version,
        )

    # ----------------------------------------------------------
    # Evaluations (Stage 3C/3D) — scoped reads; creation flows
    # through evaluate_run above and stays atomic there.
    # ----------------------------------------------------------

    async def list_evaluations(
        self,
        db: AsyncSession,
        *,
        task_id: int,
        run_id: int,
    ) -> list[Evaluation]:
        """Evaluations of one owner-scoped run, newest last."""
        result = await db.execute(
            select(Evaluation)
            .where(
                Evaluation.task_id == task_id,
                Evaluation.run_id == run_id,
            )
            .order_by(Evaluation.id.asc())
        )
        return list(result.scalars().all())

    async def get_evaluation(
        self,
        db: AsyncSession,
        *,
        task_id: int,
        run_id: int,
        evaluation_id: int,
    ) -> Evaluation | None:
        """One evaluation, only when it belongs to the scoped run."""
        result = await db.execute(
            select(Evaluation).where(
                Evaluation.id == evaluation_id,
                Evaluation.task_id == task_id,
                Evaluation.run_id == run_id,
            )
        )
        return result.scalar_one_or_none()

    async def get_evaluation_by_run_policy(
        self,
        db: AsyncSession,
        *,
        task_id: int,
        run_id: int,
        policy_version: str,
    ) -> Evaluation | None:
        """Existing evaluation for a (run, policy) pair, if any."""
        result = await db.execute(
            select(Evaluation).where(
                Evaluation.task_id == task_id,
                Evaluation.run_id == run_id,
                Evaluation.policy_version == policy_version,
            )
        )
        return result.scalar_one_or_none()

    async def get_criterion_evaluations(
        self,
        db: AsyncSession,
        *,
        task_id: int,
        evaluation_id: int,
    ) -> list[CriterionEvaluation]:
        """Criterion rows of one owner-scoped evaluation."""
        result = await db.execute(
            select(CriterionEvaluation)
            .where(
                CriterionEvaluation.task_id == task_id,
                CriterionEvaluation.evaluation_id == evaluation_id,
            )
            .order_by(CriterionEvaluation.id.asc())
        )
        return list(result.scalars().all())

    # ----------------------------------------------------------
    # Project Source of Truth
    # ----------------------------------------------------------

    async def list_source_of_truth(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
    ) -> list[ProjectSourceOfTruth]:
        """List Source of Truth entries for a project (owner-scoped)."""
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            return []
        result = await db.execute(
            select(ProjectSourceOfTruth)
            .where(ProjectSourceOfTruth.project_id == project_id)
            .order_by(
                ProjectSourceOfTruth.normalized_path.asc(),
                ProjectSourceOfTruth.version.desc(),
            )
        )
        return list(result.scalars().all())

    async def get_source_of_truth_entry(
        self,
        db: AsyncSession,
        *,
        entry_id: int,
        user_id: int,
    ) -> ProjectSourceOfTruth | None:
        """Get one Source of Truth entry (owner-scoped)."""
        result = await db.execute(
            select(ProjectSourceOfTruth).where(
                ProjectSourceOfTruth.id == entry_id
            )
        )
        entry = result.scalar_one_or_none()
        if entry is None:
            return None
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=entry.project_id
        )
        if project is None:
            return None
        return entry

    async def create_source_of_truth_entry(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
        file_path: str,
        normalized_path: str,
        scope: str,
        content_hash: str,
        content_snapshot: str | None,
    ) -> ProjectSourceOfTruth:
        """Create a pending Source of Truth entry for owner approval.

        The entry is not authoritative until explicitly approved via
        ``approve_source_of_truth_entry``.
        """
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")
        entry = ProjectSourceOfTruth(
            project_id=project_id,
            user_id=user_id,
            file_path=file_path,
            normalized_path=normalized_path,
            scope=scope,
            content_hash=content_hash,
            content_snapshot=content_snapshot,
            status="pending",
            version=1,
        )
        db.add(entry)
        await db.flush()
        await db.commit()
        return entry

    async def approve_source_of_truth_entry(
        self,
        db: AsyncSession,
        *,
        entry_id: int,
        user_id: int,
        approver_user_id: int,
        approver_username: str,
        approval_basis: str,
    ) -> ProjectSourceOfTruth:
        """Approve a pending Source of Truth entry.

        Revokes the previously approved version for the same
        (project, path) and links it to this one. Only one approved
        version may exist per path at a time.
        """
        from app.devices.service import get_owned_project

        entry = await self.get_source_of_truth_entry(
            db, entry_id=entry_id, user_id=user_id
        )
        if entry is None:
            raise ValueError("Source of Truth entry not found.")
        if entry.status != "pending":
            raise ValueError(
                f"Entry is {entry.status}; only pending entries can be "
                "approved."
            )
        project = await get_owned_project(
            db, user_id=user_id, project_id=entry.project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")

        # Revoke the previously approved version for this path.
        prev = await db.execute(
            select(ProjectSourceOfTruth).where(
                ProjectSourceOfTruth.project_id == entry.project_id,
                ProjectSourceOfTruth.normalized_path
                == entry.normalized_path,
                ProjectSourceOfTruth.status == "approved",
            )
        )
        previous = prev.scalar_one_or_none()
        if previous is not None and previous.id != entry.id:
            previous.status = "revoked"
            previous.superseded_by_id = entry.id

        entry.status = "approved"
        entry.version = (
            previous.version + 1 if previous is not None else 1
        )
        entry.approved_by_user_id = approver_user_id
        entry.approved_by_username = approver_username
        entry.approved_at = datetime.now(timezone.utc)
        entry.approval_basis = approval_basis
        entry.review_required = False
        entry.changed_at = None
        await db.flush()
        await db.commit()
        return entry

    async def revoke_source_of_truth_entry(
        self,
        db: AsyncSession,
        *,
        entry_id: int,
        user_id: int,
    ) -> ProjectSourceOfTruth:
        """Revoke an approved Source of Truth entry (owner only)."""
        entry = await self.get_source_of_truth_entry(
            db, entry_id=entry_id, user_id=user_id
        )
        if entry is None:
            raise ValueError("Source of Truth entry not found.")
        if entry.status != "approved":
            raise ValueError(
                f"Entry is {entry.status}; only approved entries can be "
                "revoked."
            )
        entry.status = "revoked"
        entry.review_required = False
        await db.flush()
        await db.commit()
        return entry

    async def mark_source_of_truth_review_required(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
    ) -> int:
        """Mark all approved entries whose live content no longer matches
        the approved hash as review_required. Returns the count marked.

        The actual hash comparison is performed by the caller (CLI or
        verification flow) which has filesystem access; this method
        persists the outcome.
        """
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")
        result = await db.execute(
            select(ProjectSourceOfTruth).where(
                ProjectSourceOfTruth.project_id == project_id,
                ProjectSourceOfTruth.status == "approved",
                ProjectSourceOfTruth.review_required == False,  # noqa: E712
            )
        )
        entries = list(result.scalars().all())
        count = 0
        for entry in entries:
            entry.review_required = True
            entry.changed_at = datetime.now(timezone.utc)
            count += 1
        await db.flush()
        await db.commit()
        return count

    async def get_approved_source_of_truth(
        self,
        db: AsyncSession,
        *,
        project_id: int,
    ) -> list[ProjectSourceOfTruth]:
        """Return all currently approved Source of Truth entries for a
        project (used by the Verification Engine as ground truth)."""
        result = await db.execute(
            select(ProjectSourceOfTruth).where(
                ProjectSourceOfTruth.project_id == project_id,
                ProjectSourceOfTruth.status == "approved",
            )
        )
        return list(result.scalars().all())

    async def get_source_of_truth_basis_for_task(
        self,
        db: AsyncSession,
        *,
        task_id: int,
    ) -> tuple[list[ProjectSourceOfTruth], int | None]:
        """Resolve the currently approved Source of Truth entries for the
        project linked to a verification task, plus the resolved project id.

        Traces task → EngineeringExperience (verification_task_id) →
        TaskDelivery → ManagedProject → approved ProjectSourceOfTruth
        entries. Returns ``([], None)`` when no chain can be resolved or
        no entries are approved. Best-effort: never raises for missing
        links.
        """
        try:
            exp_result = await db.execute(
                select(EngineeringExperience).where(
                    EngineeringExperience.verification_task_id == task_id
                )
            )
            experience = exp_result.scalar_one_or_none()
            if experience is None:
                return [], None
            del_result = await db.execute(
                select(TaskDelivery).where(
                    TaskDelivery.experience_id == experience.id
                )
            )
            deliveries = list(del_result.scalars().all())
            if not deliveries:
                return [], None
            project_id = deliveries[0].managed_project_id
            entries = await self.get_approved_source_of_truth(
                db, project_id=project_id
            )
            return list(entries), project_id
        except Exception:
            # Best-effort historical binding: never fail evaluation
            # because Source of Truth resolution failed.
            return [], None

    async def resolve_source_of_truth_entry_ids_for_task(
        self,
        db: AsyncSession,
        *,
        task_id: int,
    ) -> list[int]:
        """Resolve the currently approved Source of Truth entry IDs for
        the project linked to a verification task.

        Traces task → EngineeringExperience (verification_task_id) →
        TaskDelivery → ManagedProject → approved ProjectSourceOfTruth
        entries. Returns an empty list when no chain can be resolved or
        no entries are approved. Best-effort: never raises for missing
        links.
        """
        try:
            exp_result = await db.execute(
                select(EngineeringExperience).where(
                    EngineeringExperience.verification_task_id == task_id
                )
            )
            experience = exp_result.scalar_one_or_none()
            if experience is None:
                return []
            del_result = await db.execute(
                select(TaskDelivery).where(
                    TaskDelivery.experience_id == experience.id
                )
            )
            deliveries = list(del_result.scalars().all())
            if not deliveries:
                return []
            project_id = deliveries[0].managed_project_id
            entries = await self.get_approved_source_of_truth(
                db, project_id=project_id
            )
            return [e.id for e in entries]
        except Exception:
            # Best-effort historical binding: never fail evaluation
            # because Source of Truth resolution failed.
            return []

    # ----------------------------------------------------------
    # Source of Truth verified submission and change detection
    # ----------------------------------------------------------

    async def submit_source_of_truth_entry(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
        file_path: str,
        normalized_path: str,
        scope: str,
        content_hash: str,
        content_snapshot: str | None,
        content: bytes | None,
    ) -> ProjectSourceOfTruth:
        """Submit a file for Source of Truth approval with verified content.

        The backend independently recomputes SHA-256 over the submitted
        content bytes and rejects the submission if it does not match the
        declared ``content_hash``. The entry is created as ``pending`` and
        is not authoritative until explicitly approved via
        ``approve_source_of_truth_entry``.

        Sensitive files (env files, keys, credentials) are rejected
        outright. Oversized content is rejected.
        """
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")

        # Reject sensitive files.
        if _is_sensitive_path(normalized_path):
            raise ValueError(
                f"Source of Truth entry {normalized_path!r} is a "
                "sensitive file and cannot be registered as authority."
            )

        # Validate and recompute content hash.
        if content is None:
            raise ValueError(
                "Content bytes are required for verified submission."
            )
        if len(content) > SOURCE_OF_TRUTH_MAX_CONTENT_BYTES:
            raise ValueError(
                f"Content exceeds {SOURCE_OF_TRUTH_MAX_CONTENT_BYTES} bytes; "
                "refusing submission."
            )
        try:
            content.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(
                f"Content for {normalized_path!r} is not valid UTF-8 "
                "and cannot be safely stored as authority."
            )
        computed_hash = hashlib.sha256(content).hexdigest()
        if computed_hash != content_hash:
            raise ValueError(
                f"Content hash mismatch for {normalized_path!r}: "
                "submitted hash does not match computed hash."
            )

        # Bounded, redacted snapshot for display.
        snapshot = content.decode("utf-8")
        if len(snapshot) > 10_000:
            snapshot = snapshot[:10_000] + "\n…(truncated)"

        entry = ProjectSourceOfTruth(
            project_id=project_id,
            user_id=user_id,
            file_path=file_path,
            normalized_path=normalized_path,
            scope=scope,
            content_hash=content_hash,
            content_snapshot=snapshot,
            status="pending",
            version=1,
        )
        db.add(entry)
        await db.flush()
        await db.commit()
        return entry

    async def sync_source_of_truth_change_detection(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
        reported_hashes: dict[str, str],
        reported_missing: list[str] | None = None,
        reported_unavailable: list[str] | None = None,
    ) -> dict[str, Any]:
        """Compare reported current hashes against approved versions.

        Only entries whose reported hash differs from the approved hash
        are marked ``review_required``. Matching entries remain approved.
        Missing files are recorded distinctly. Unavailable files produce
        an explicit unknown result (not treated as unchanged).

        Returns a summary dict with counts per outcome.
        """
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")

        reported_missing = reported_missing or []
        reported_unavailable = reported_unavailable or []

        result = await db.execute(
            select(ProjectSourceOfTruth).where(
                ProjectSourceOfTruth.project_id == project_id,
                ProjectSourceOfTruth.status == "approved",
            )
        )
        entries = list(result.scalars().all())

        summary: dict[str, Any] = {
            "approved_current": 0,
            "review_required": 0,
            "missing": 0,
            "unavailable": 0,
            "not_reported": 0,
            "entries": [],
        }

        reported_paths = set(reported_hashes.keys())
        reported_paths.update(reported_missing)
        reported_paths.update(reported_unavailable)

        for entry in entries:
            path = entry.normalized_path
            entry_info = {
                "id": entry.id,
                "normalized_path": path,
                "previous_status": entry.status,
                "new_status": entry.status,
                "reason": None,
            }

            if path in reported_unavailable:
                # Explicit unknown: preserve the historical approval status
                # but require fresh review so the Evaluation Engine cannot
                # mistake an unavailable file for confirmed current
                # authority (Stage 3B requirement 7B).
                entry.review_required = True
                entry.changed_at = datetime.now(timezone.utc)
                summary["unavailable"] += 1
                entry_info["new_status"] = "approved"
                entry_info["reason"] = "synchronization unavailable; fresh review required"
                summary["entries"].append(entry_info)
                continue

            if path in reported_missing:
                # Missing file: mark review_required.
                entry.review_required = True
                entry.changed_at = datetime.now(timezone.utc)
                entry.status = "review_required"
                summary["missing"] += 1
                entry_info["new_status"] = "review_required"
                entry_info["reason"] = "file missing from project"
                summary["entries"].append(entry_info)
                continue

            if path not in reported_paths:
                # Not reported at all: cannot establish currency.
                # Leave the historical approval in place (status stays
                # "approved") but mark currency unconfirmed so the
                # Evaluation Engine cannot mistake this entry for
                # confirmed current authority. It is counted distinctly
                # as not_reported so the caller and UI never mistake an
                # omitted entry for a current one.
                entry.review_required = True
                entry.changed_at = datetime.now(timezone.utc)
                summary["not_reported"] += 1
                entry_info["reason"] = "not reported in synchronization"
                summary["entries"].append(entry_info)
                continue

            current_hash = reported_hashes[path]
            if current_hash == entry.content_hash:
                # Hash matches: remains approved.
                summary["approved_current"] += 1
                entry_info["reason"] = "hash matches approved version"
            else:
                # Hash differs: requires fresh approval.
                entry.review_required = True
                entry.changed_at = datetime.now(timezone.utc)
                entry.status = "review_required"
                summary["review_required"] += 1
                entry_info["new_status"] = "review_required"
                entry_info["reason"] = "content hash changed since approval"

            summary["entries"].append(entry_info)

        await db.flush()
        await db.commit()
        return summary

    # ----------------------------------------------------------
    # Source of Truth candidate discovery (reported by the CLI)
    # ----------------------------------------------------------

    SOT_CANDIDATE_TTL_SECONDS = 86400  # 24 hours

    def _validate_candidate_normalized_path(self, normalized_path: str) -> str:
        """Syntactically validate a candidate path (backend side).

        The backend cannot access the local filesystem, so it enforces
        relative-path hygiene only: no absolute paths, no traversal, no
        NUL bytes, no drive letters. Full root confinement is performed
        by the CLI before discovery/reporting.
        """
        text = (normalized_path or "").strip()
        if not text:
            raise ValueError("candidate path is empty")
        if len(text) > 1024:
            raise ValueError("candidate path exceeds length limit")
        if "\x00" in text:
            raise ValueError("candidate path contains NUL byte")
        if re.match(r"^[A-Za-z]:", text):
            raise ValueError("candidate path must not be a drive-letter path")
        normalized = text.replace("\\", "/")
        if normalized.startswith("/"):
            raise ValueError("candidate path must be relative")
        if any(part == ".." for part in normalized.split("/")):
            raise ValueError("candidate path must not traverse upwards")
        return normalized

    async def report_discovered_candidates(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
        device_id: int,
        candidates: list[dict[str, Any]],
    ) -> list[SourceOfTruthCandidate]:
        """Receive candidate file metadata discovered by the CLI.

        The backend never reads the local filesystem; it validates the
        reported paths syntactically, marks any previously reported
        candidates for this (project, device) as expired, and inserts
        the new discovery batch. Candidates are short-lived proposals,
        not authoritative records.
        """
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")

        if len(candidates) > 10_000:
            raise ValueError(
                "candidate batch exceeds 10,000 entries; refusing report."
            )

        # Expire the previous discovery batch for this (project, device)
        # so stale candidates are not treated as current.
        await db.execute(
            update(SourceOfTruthCandidate).where(
                SourceOfTruthCandidate.project_id == project_id,
                SourceOfTruthCandidate.device_id == device_id,
                SourceOfTruthCandidate.status == "discovered",
            ).values(
                status="expired",
                updated_at=datetime.now(timezone.utc),
            )
        )

        inserted: list[SourceOfTruthCandidate] = []
        expires_at = datetime.now(timezone.utc) + timedelta(
            seconds=self.SOT_CANDIDATE_TTL_SECONDS
        )
        now = datetime.now(timezone.utc)

        for candidate in candidates:
            normalized_path = self._validate_candidate_normalized_path(
                candidate.get("normalized_path") or candidate.get("path", "")
            )
            if _is_sensitive_path(normalized_path):
                # Sensitive files are reported but flagged; they cannot be
                # auto-registered as authority through this path.
                candidate["sensitive"] = True

            content_sha256 = candidate.get("content_sha256")
            if content_sha256 is not None and len(content_sha256) != 64:
                content_sha256 = None

            entry = SourceOfTruthCandidate(
                project_id=project_id,
                device_id=device_id,
                user_id=user_id,
                normalized_path=normalized_path,
                size=int(candidate.get("size", 0)),
                content_sha256=content_sha256,
                file_type=candidate.get("type") or candidate.get("file_type"),
                mtime=candidate.get("mtime"),
                discovery_timestamp=candidate.get(
                    "discovery_timestamp", now.isoformat()
                ),
                sensitive=bool(candidate.get("sensitive", False)),
                oversized=bool(candidate.get("oversized", False)),
                binary=bool(candidate.get("binary", False)),
                status="discovered",
                expires_at=expires_at,
            )
            db.add(entry)
            inserted.append(entry)

        await db.flush()
        return inserted

    async def list_discovered_candidates(
        self,
        db: AsyncSession,
        *,
        project_id: int,
        user_id: int,
        device_id: int | None = None,
        include_expired: bool = False,
    ) -> list[SourceOfTruthCandidate]:
        """List discovered (non-authoritative) candidates for a project."""
        from app.devices.service import get_owned_project

        project = await get_owned_project(
            db, user_id=user_id, project_id=project_id
        )
        if project is None:
            raise ValueError("Project not found or not owned by user.")

        stmt = select(SourceOfTruthCandidate).where(
            SourceOfTruthCandidate.project_id == project_id
        )
        if device_id is not None:
            stmt = stmt.where(
                SourceOfTruthCandidate.device_id == device_id
            )
        if not include_expired:
            stmt = stmt.where(
                SourceOfTruthCandidate.status == "discovered"
            )
        stmt = stmt.order_by(
            SourceOfTruthCandidate.normalized_path.asc()
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())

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
        if status not in WRITABLE_CRITERION_STATUSES:
            raise ValueError(
                f"Status '{status}' cannot be set on creation. New "
                "criteria start as 'proposed'; use the explicit "
                "approve operation to approve and the supersede "
                "operation to replace approved criteria."
            )
        if status == FROZEN_STATUS and authority == "agent_proposed":
            raise ValueError(
                "Agent-proposed criteria cannot be created as "
                "'approved'. Approve them explicitly with a "
                "non-agent source first."
            )
        requirement_class = item.get("requirement_class")
        if requirement_class is not None:
            validate_requirement_class(requirement_class)
        criterion_weight = item.get("weight")
        if criterion_weight is not None and criterion_weight < 0:
            raise ValueError("Criterion weight must be >= 0.")
        criterion = AcceptanceCriterion(
            task_id=task_id,
            description=item["description"],
            source_type=source_type,
            source_ref=item.get("source_ref"),
            authority=authority,
            is_mandatory=item.get("is_mandatory", True),
            requirement_class=requirement_class,
            weight=criterion_weight,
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
        if new_status not in WRITABLE_CRITERION_STATUSES:
            raise ValueError(
                f"Status '{new_status}' cannot be set by update. Use "
                "the explicit approve operation to approve and the "
                "supersede operation to replace approved criteria."
            )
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
        if "requirement_class" in item:
            new_class = item["requirement_class"]
            if new_class is not None:
                validate_requirement_class(new_class)
            criterion.requirement_class = new_class
        if "weight" in item:
            new_weight = item["weight"]
            if new_weight is not None and new_weight < 0:
                raise ValueError("Criterion weight must be >= 0.")
            criterion.weight = new_weight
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
        method = canonical_method(method)
        weight = item.get("weight")
        if weight is not None and weight < 0:
            raise ValueError("Check weight must be >= 0.")
        target_ref = item.get("target_ref")
        if target_ref is not None:
            target_ref = self._normalize_target_ref(target_ref)
        check = VerificationCheck(
            task_id=task_id,
            criterion_id=criterion_id,
            description=item["description"],
            method=method,
            target_ref=target_ref,
            is_mandatory=item.get("is_mandatory", True),
            weight=weight,
            expected_result=item.get("expected_result"),
            evidence_required=item.get("evidence_required"),
        )
        db.add(check)
        await db.flush()
        return check

    @staticmethod
    def _normalize_target_ref(target_ref: Any) -> str:
        """Validate a check target without touching the filesystem.

        Targets must be project-relative paths. Absolute paths and
        parent-directory escapes are rejected so stored targets can
        never steer the runner outside the project root.
        """
        text = str(target_ref).strip()
        if not text:
            raise ValueError("target_ref must not be empty.")
        from pathlib import Path as _Path

        candidate = _Path(text)
        if candidate.is_absolute():
            raise ValueError(
                "target_ref must be a project-relative path."
            )
        if ".." in candidate.parts:
            raise ValueError(
                "target_ref must not contain parent-directory escapes."
            )
        return text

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
            check.method = canonical_method(item["method"])
        if "target_ref" in item:
            raw_target = item["target_ref"]
            check.target_ref = (
                None
                if raw_target is None
                else self._normalize_target_ref(raw_target)
            )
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
