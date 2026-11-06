"""Bounded, evidence-driven correction loop (Agent Console).

One call performs at most one correction cycle: inspect the latest
evaluation, decide whether correction is safe and allowed, execute
once through the supervised adapter, memo, and re-verify. The
"loop" is a sequence of such bounded calls (e.g. a console "retry"
action), each persisting its own CorrectionRun with a terminal
stop reason. Infinite retry is impossible by construction: every
path either stops or consumes attempt budget.

The controller has NO write access to approvals, supersession,
policy, thresholds, or criteria. It imports only the read-side
evaluation results and the run-creation path. Tests enforce this
boundary (no approve/supersede/policy symbols may be referenced).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.controller import (
    LifecycleError,
    lifecycle_controller,
)
from app.core.config import settings
from app.database.models import (
    CorrectionRun,
    ExperienceAttempt,
)

_UNRESOLVED = ("fail", "blocked", "needs_human_review", "incomplete")


class CorrectionController:
    """One bounded correction cycle per call."""

    async def run_cycle(
        self,
        db: AsyncSession,
        *,
        experience,
        owner_id: int,
        owner_username: str,
        max_attempts: int | None = None,
        budget_s: float | None = None,
        instruction: str | None = None,
    ) -> CorrectionRun:
        """Inspect, optionally correct once, and record the outcome."""
        limit = (
            max_attempts
            if max_attempts is not None
            else int(settings.agent_max_correction_attempts)
        )
        budget = (
            budget_s
            if budget_s is not None
            else float(settings.agent_correction_budget_seconds)
        )
        evaluation = await lifecycle_controller.latest_evaluation(
            db, experience=experience
        )
        parent = await self._latest_attempt(db, experience.id)
        record = CorrectionRun(
            experience_id=experience.id,
            parent_attempt_id=(
                parent.id if parent is not None else None
            ),
            retry_number=await self._retry_count(db, experience.id)
            + 1,
        )
        db.add(record)
        await db.flush()

        if parent is None or evaluation is None:
            return await self._finish(
                db,
                record,
                "cannot_proceed",
                "No evaluated attempt exists to correct.",
            )
        if evaluation.decision == "VERIFIED":
            return await self._finish(
                db, record, "verified", "Already verified."
            )
        if record.retry_number > limit:
            return await self._finish(
                db,
                record,
                "retry_limit_reached",
                f"Retry {record.retry_number} exceeds limit {limit}.",
            )
        if await self._budget_spent_s(db, experience.id) >= budget:
            return await self._finish(
                db,
                record,
                "budget_exhausted",
                f"Execution budget of {budget:g}s is exhausted.",
            )

        rows = await self._criterion_rows(db, evaluation.id)
        unresolved = [
            r for r in rows if r.outcome in _UNRESOLVED
        ]
        needs_human = [
            r for r in unresolved if r.outcome == "needs_human_review"
        ]
        if needs_human:
            from app.ai.lifecycle.reviews import review_service

            await review_service.request_review(
                db,
                experience=experience,
                requester_id=owner_id,
                evaluation_id=evaluation.id,
                comment=(
                    "Correction paused: "
                    f"{len(needs_human)} criterion/criteria need "
                    "human judgment."
                ),
            )
            return await self._finish(
                db,
                record,
                "human_review_required",
                "Human judgment is required before correcting.",
            )

        if not unresolved:
            return await self._finish(
                db,
                record,
                "cannot_proceed",
                "No actionable unresolved criteria found.",
            )

        record.evaluation_id = evaluation.id
        record.correction_plan = self._build_plan(
            unresolved, evaluation
        )
        await db.flush()
        try:
            correction_attempt = (
                await lifecycle_controller.execute_attempt(
                    db,
                    experience=experience,
                    owner_id=owner_id,
                    kind="correction",
                    instruction=instruction
                    or self._instruction_text(record.correction_plan),
                )
            )
        except Exception as exc:
            return await self._finish(
                db,
                record,
                "execution_failed",
                f"Correction execution failed: {exc}",
            )
        record.correction_attempt_id = correction_attempt.id
        await lifecycle_controller.generate_memo(
            db,
            experience=experience,
            attempt=correction_attempt,
        )
        try:
            report = await lifecycle_controller.verify_attempt(
                db,
                experience=experience,
                attempt=correction_attempt,
            )
        except Exception as exc:
            return await self._finish(
                db,
                record,
                "execution_failed",
                f"Re-verification failed: {exc}",
            )
        new_decision = report["evaluation"].decision
        if new_decision == "VERIFIED":
            return await self._finish(
                db, record, "verified", "Correction verified."
            )
        return await self._finish(
            db,
            record,
            "completed_unresolved",
            f"Correction executed; evaluation is {new_decision}.",
        )

    # ----------------------------------------------------------
    # Helpers
    # ----------------------------------------------------------

    @staticmethod
    async def _latest_attempt(db, experience_id: int):
        result = await db.execute(
            select(ExperienceAttempt)
            .where(
                ExperienceAttempt.experience_id == experience_id
            )
            .order_by(ExperienceAttempt.attempt_number.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def _retry_count(db, experience_id: int) -> int:
        result = await db.execute(
            select(func.count(CorrectionRun.id)).where(
                CorrectionRun.experience_id == experience_id
            )
        )
        return result.scalar() or 0

    @staticmethod
    async def _budget_spent_s(db, experience_id: int) -> float:
        result = await db.execute(
            select(ExperienceAttempt).where(
                ExperienceAttempt.experience_id == experience_id
            )
        )
        total = 0.0
        for attempt in result.scalars().all():
            if attempt.started_at and attempt.finished_at:
                total += (
                    attempt.finished_at - attempt.started_at
                ).total_seconds()
        return total

    @staticmethod
    async def _criterion_rows(db, evaluation_id: int):
        from app.verification.models import CriterionEvaluation

        result = await db.execute(
            select(CriterionEvaluation)
            .where(
                CriterionEvaluation.evaluation_id == evaluation_id
            )
            .order_by(CriterionEvaluation.id.asc())
        )
        return list(result.scalars().all())

    @staticmethod
    def _build_plan(unresolved, evaluation) -> dict[str, Any]:
        targets = []
        for row in unresolved:
            definition = row.snapshot_definition or {}
            refs = row.evidence_refs or []
            targets.append(
                {
                    "criterion_id": row.criterion_id,
                    "requirement_class": (
                        row.requirement_class_used
                    ),
                    "outcome": row.outcome,
                    "reason": row.reason,
                    "mandatory": row.mandatory,
                    "evidence_refs": refs,
                    "criterion": str(
                        definition.get("description", "")
                    )[:1000],
                }
            )
        return {
            "evaluation_decision": evaluation.decision,
            "evaluation_reason": evaluation.decision_reason,
            "targets": targets,
            "strategy": (
                "Address each target in order: reproduce the "
                "observed deficiency from its evidence, apply the "
                "smallest fix satisfying the criterion, then stop. "
                "Do not touch requirements, policy, or thresholds."
            ),
        }

    @staticmethod
    def _instruction_text(plan: dict[str, Any]) -> str:
        lines = [
            "Correct the deficiencies identified by independent "
            f"verification (decision: {plan['evaluation_decision']})."
        ]
        for target in plan["targets"][:10]:
            lines.append(
                f"- Criterion {target['criterion_id']} "
                f"({target['outcome']}): {target['criterion']} "
                f"Reason: {target['reason']}"
            )
        return "\n".join(lines)

    @staticmethod
    async def _finish(
        db: AsyncSession,
        record: CorrectionRun,
        stop_reason: str,
        detail: str,
    ) -> CorrectionRun:
        record.stop_reason = stop_reason
        record.detail = detail[:2000]
        record.finished_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(record)
        return record


correction_controller = CorrectionController()
