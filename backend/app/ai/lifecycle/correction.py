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

import hashlib
import json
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

        # Reject duplicate repairs: if the same correction targets (or
        # fingerprints) were already attempted for this experience, fail
        # closed rather than re-executing an identical repair.
        if await self._is_duplicate_repair(
            db, experience.id, record.id, record.correction_plan
        ):
            return await self._finish(
                db,
                record,
                "duplicate_repair",
                "This repair plan was already attempted and did not "
                "resolve the issue. Repeating identical repairs is not "
                "permitted.",
            )

        # Require fresh, explicit human approval bound to the exact
        # correction plan. Any plan change invalidates prior approval.
        plan_fingerprint = self._compute_plan_fingerprint(
            record.correction_plan
        )
        record.correction_plan = {
            **record.correction_plan,
            "plan_fingerprint": plan_fingerprint,
        }
        await db.flush()

        if not await self._has_valid_approval(
            db, experience.id, owner_id, plan_fingerprint
        ):
            # Auto-request a review so a reviewer can approve it. This is
            # not automatic execution: the review must still be decided
            # by a reviewer who differs from the requester.
            from app.ai.lifecycle.reviews import review_service

            await review_service.request_review(
                db,
                experience=experience,
                requester_id=owner_id,
                evaluation_id=evaluation.id,
                comment=(
                    "Correction approval required for plan fingerprint "
                    f"{plan_fingerprint[:12]}."
                ),
                evidence_refs={"plan_fingerprint": plan_fingerprint},
            )
            return await self._finish(
                db,
                record,
                "approval_required",
                "Correction requires explicit human approval bound to "
                "this plan before execution.",
            )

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
        # Record attempted fingerprints for future duplicate detection.
        # Fingerprints are only available when the repair pipeline
        # supplies them; criterion-target matching covers the common case.
        if correction_attempt.details:
            fps = correction_attempt.details.get("attempted_fingerprints", [])
            if isinstance(fps, list) and fps:
                plan = record.correction_plan or {}
                existing = set(plan.get("attempted_fingerprints", []))
                plan["attempted_fingerprints"] = list(existing | set(fps))
                record.correction_plan = plan
                await db.flush()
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

    async def _is_duplicate_repair(
        self,
        db: AsyncSession,
        experience_id: int,
        current_run_id: int,
        correction_plan: dict,
    ) -> bool:
        """Return True if this repair plan was already attempted.

        A plan is a duplicate when it targets the same criteria with the
        same outcomes, or when it shares step fingerprints with a
        previous attempt. The current run is excluded so a plan is never
        compared against itself. Fail closed: any database error
        propagates.
        """
        result = await db.execute(
            select(CorrectionRun).where(
                CorrectionRun.experience_id == experience_id,
                CorrectionRun.id != current_run_id,
                CorrectionRun.correction_plan.is_not(None),
                CorrectionRun.correction_attempt_id.is_not(None),
            )
        )
        previous = result.scalars().all()

        current_key = self._plan_target_key(correction_plan)
        current_fps = set(correction_plan.get("attempted_fingerprints", []))

        for run in previous:
            prev_plan = run.correction_plan or {}
            if not isinstance(prev_plan, dict):
                continue
            prev_key = self._plan_target_key(prev_plan)
            if current_key and current_key == prev_key:
                return True
            prev_fps = set(prev_plan.get("attempted_fingerprints", []))
            if current_fps and current_fps & prev_fps:
                return True

        return False

    @staticmethod
    def _plan_target_key(correction_plan: dict) -> str:
        """Build a stable key from correction plan targets for duplicate
        detection.

        The key is based on criterion IDs, outcomes, and mandatory
        flags — the values that define what a correction is trying to
        fix. Two plans targeting the same criteria are duplicates.
        """
        targets = correction_plan.get("targets") or []
        if not targets:
            return ""
        parts = []
        for t in targets:
            parts.append(
                f"{t.get('criterion_id')}:{t.get('outcome')}:{t.get('mandatory')}"
            )
        return "|".join(sorted(parts))

    @staticmethod
    def _compute_plan_fingerprint(correction_plan: dict) -> str:
        """Deterministic SHA-256 fingerprint of a correction plan.

        Any change to targets, outcomes, mandatory flags, or strategy
        changes the fingerprint, invalidating any prior approval.
        Target order is normalized so equivalent plans match.
        """
        plan = dict(correction_plan)
        targets = plan.get("targets") or []
        normalized_targets = sorted(
            targets,
            key=lambda t: json.dumps(t, sort_keys=True, separators=(",", ":")),
        )
        plan["targets"] = normalized_targets
        canonical = json.dumps(
            plan, sort_keys=True, separators=(",", ":")
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    async def _has_valid_approval(
        self,
        db: AsyncSession,
        experience_id: int,
        requester_id: int,
        plan_fingerprint: str,
    ) -> bool:
        """Return True if an approved HumanReview binds this plan
        fingerprint.

        The approving reviewer must differ from the requester (enforced
        by decide_review and re-checked here for defense in depth).
        Only status == "approved" and decision == "approved" count.
        Stale, mismatched, revoked, or unauthorized approvals never
        satisfy this check.
        """
        from app.database.models import HumanReview

        result = await db.execute(
            select(HumanReview).where(
                HumanReview.experience_id == experience_id,
                HumanReview.status == "approved",
                HumanReview.decision == "approved",
            )
        )
        for review in result.scalars().all():
            if review.reviewer_user_id == requester_id:
                continue
            refs = review.evidence_refs or {}
            if not isinstance(refs, dict):
                continue
            if refs.get("plan_fingerprint") == plan_fingerprint:
                return True
        return False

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
