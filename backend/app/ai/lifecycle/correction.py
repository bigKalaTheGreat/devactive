"""Bounded, evidence-driven correction loop (Agent Console).

One call performs at most one correction cycle: inspect the latest
evaluation, decide whether correction is safe and allowed, execute
once through the supervised adapter, memo, and re-verify. The
"loop" is a sequence of such bounded calls (e.g. a console "retry"
action), each persisting its own CorrectionRun with a terminal
stop reason. Infinite retry is impossible by construction: every
path either stops or consumes attempt budget.

Stage 7E.3 (progressive correction): once a correction has actually
executed and independent verification left the work unresolved, the
next cycle first performs a fresh investigation of the current project
state and builds the new repair plan from that evidence. The fresh
root cause and repair targets are part of the plan, so they are bound
to the plan fingerprint and covered by the human approval gate. When
the fresh investigation fails or yields no evidence-backed finding, the
cycle fails closed instead of repeating the previous repair.

The controller has NO write access to approvals, supersession,
policy, thresholds, or criteria. It imports only the read-side
evaluation results and the run-creation path. Tests enforce this
boundary (no approve/supersede/policy symbols may be referenced).
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.controller import (
    LifecycleError,
    lifecycle_controller,
)
from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.planning.planner import (
    EngineeringPlanner,
    RepairContentValidationError,
    RepairContentValidator,
)
from app.ai.service import ai_service
from app.core.config import settings
from app.database.models import (
    CorrectionRun,
    ExperienceAttempt,
)
from app.verification.models import Evaluation
from app.verification.projects import resolve_authorized_root

_UNRESOLVED = ("fail", "blocked", "needs_human_review", "incomplete")


class CorrectionController:
    """One bounded correction cycle per call."""

    @staticmethod
    async def _next_attempt_number(
        db: AsyncSession, experience_id: int, retries: int = 3
    ) -> int:
        from sqlalchemy.exc import IntegrityError

        for _ in range(retries):
            result = await db.execute(
                select(func.max(ExperienceAttempt.attempt_number))
                .where(
                    ExperienceAttempt.experience_id == experience_id
                )
            )
            current = result.scalar() or 0
            probe = ExperienceAttempt(
                experience_id=experience_id,
                attempt_number=current + 1,
                outcome="attempted",
            )
            db.add(probe)
            try:
                await db.flush()
            except IntegrityError:
                await db.rollback()
                continue
            await db.delete(probe)
            await db.flush()
            return current + 1
        raise LifecycleError(
            "Could not allocate an attempt number; please retry."
        )

    async def reserve_device_attempt(
        self,
        db: AsyncSession,
        *,
        experience,
        correction_run: CorrectionRun,
        request_id: str,
    ) -> ExperienceAttempt:
        """Create the attempt identity for an approved device request.

        This reserves an attempt record only; it does not dispatch work,
        mark a repair as executed, or claim a successful outcome.
        """
        if correction_run.experience_id != experience.id:
            raise LifecycleError(
                "Correction run does not belong to this task."
            )
        if correction_run.stop_reason != "approval_required":
            raise LifecycleError(
                "Correction run is not awaiting approved execution."
            )
        plan = correction_run.correction_plan
        if not isinstance(plan, dict) or not plan.get("structured_steps"):
            raise LifecycleError(
                "Correction run has no validated structured repair plan."
            )
        if correction_run.retry_number > int(
            settings.agent_max_correction_attempts
        ):
            raise LifecycleError("Correction attempt limit is exhausted.")
        if await self._budget_spent_s(db, experience.id) >= float(
            settings.agent_correction_budget_seconds
        ):
            raise LifecycleError("Correction execution budget is exhausted.")
        if await self._is_duplicate_repair(
            db, experience.id, correction_run.id, plan
        ):
            raise LifecycleError(
                "This repair was already executed and cannot be repeated."
            )

        attempt_number = await self._next_attempt_number(
            db, experience.id
        )
        attempt = ExperienceAttempt(
            experience_id=experience.id,
            attempt_number=attempt_number,
            description="Approved device execution request",
            outcome="attempted",
            attempt_kind="correction",
            tool_operations_count=0,
            started_at=None,
            evidence={
                "execution_mode": "device",
                "execution_request_id": request_id,
                "correction_run_id": correction_run.id,
                "request_state": "issued",
            },
        )
        db.add(attempt)
        await db.flush()
        experience.attempts_count = attempt_number
        await db.flush()
        return attempt

    async def finalize_device_attempt(
        self,
        db: AsyncSession,
        *,
        experience,
        correction_run: CorrectionRun,
        attempt: ExperienceAttempt,
        request,
    ) -> CorrectionRun:
        """Finalize a device correction from its exact linked evaluation."""
        request_id = getattr(request, "request_id", None)
        if (
            correction_run.experience_id != experience.id
            or correction_run.id != getattr(request, "correction_run_id", None)
            or correction_run.correction_attempt_id not in (None, attempt.id)
            or attempt.experience_id != experience.id
            or attempt.id != getattr(request, "execution_attempt_id", None)
            or attempt.verification_run_id is None
            or attempt.evaluation_id is None
            or (attempt.evidence or {}).get("execution_request_id")
            != request_id
            or (attempt.evidence or {}).get("verification_request_id")
            != request_id
        ):
            raise LifecycleError(
                "Device correction attempt is not bound to this request."
            )
        evaluation = (
            await db.execute(
                select(Evaluation).where(
                    Evaluation.id == attempt.evaluation_id,
                    Evaluation.task_id == experience.verification_task_id,
                    Evaluation.run_id == attempt.verification_run_id,
                )
            )
        ).scalar_one_or_none()
        if evaluation is None:
            raise LifecycleError(
                "Exact-attempt Verification Engine evaluation is unavailable."
            )
        if correction_run.evaluation_id not in (None, evaluation.id):
            raise LifecycleError(
                "Correction run is linked to another evaluation."
            )
        if correction_run.stop_reason not in (
            "approval_required",
            "verified",
            "completed_unresolved",
        ):
            raise LifecycleError(
                "Correction run is not eligible for device finalization."
            )
        correction_run.correction_attempt_id = attempt.id
        correction_run.evaluation_id = evaluation.id
        correction_run.stop_reason = (
            "verified"
            if evaluation.decision == "VERIFIED"
            else "completed_unresolved"
        )
        correction_run.detail = (
            "Exact reserved attempt passed independent Verification Engine "
            "evaluation."
            if evaluation.decision == "VERIFIED"
            else "Exact reserved attempt remains unresolved after "
            "Verification Engine evaluation."
        )
        attempt.outcome = (
            "success" if evaluation.decision == "VERIFIED" else "failed"
        )
        if attempt.finished_at is None:
            attempt.finished_at = datetime.now(timezone.utc)
        correction_run.finished_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(correction_run)
        return correction_run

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
        parent = await self._latest_attempt(db, experience.id)
        evaluation = None
        if parent is not None and parent.evaluation_id is not None:
            evaluation_result = await db.execute(
                select(Evaluation).where(
                    Evaluation.id == parent.evaluation_id,
                    Evaluation.run_id == parent.verification_run_id,
                    Evaluation.task_id == experience.verification_task_id,
                )
            )
            evaluation = evaluation_result.scalar_one_or_none()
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

        # Defense-in-depth: confirm the requester owns this experience.
        # The route layer enforces _owned_task, but the correction loop
        # must not trust requester_id alone when retrieving an approval.
        if getattr(experience, "user_id", None) is not None and int(
            experience.user_id
        ) != int(owner_id):
            return await self._finish(
                db,
                record,
                "cannot_proceed",
                "Requester does not own this experience.",
            )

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

        # Stage 7E.4: If a plan was already approved but never executed,
        # reuse it exactly. Never regenerate or substitute approved
        # repair content. Proceed straight to source freshness and
        # execution using the persisted plan.
        approved_plan = await self._retrieve_approved_plan(
            db, experience.id, owner_id
        )
        structured_plan: EngineeringPlan | None = None
        reused_approved_plan = False
        if approved_plan is not None:
            record.correction_plan = dict(approved_plan)
            await db.flush()
            structured_plan = self._structured_plan_from_dict(
                approved_plan, experience.project_root
            )
            reused_approved_plan = True

            # Duplicate protection: a reused approved plan must not
            # re-execute an identical previously executed modification.
            # The current run is excluded from comparison; only runs with
            # a non-null correction_attempt_id (actually executed) count.
            if await self._is_duplicate_repair(
                db, experience.id, record.id, record.correction_plan
            ):
                return await self._finish(
                    db,
                    record,
                    "duplicate_repair",
                    "This approved repair plan was already executed and "
                    "did not resolve the issue. Repeating identical repairs "
                    "is not permitted.",
                )

        investigation = None
        if not reused_approved_plan:
            # A previous correction that actually executed and still left
            # the work unresolved must not simply be re-planned from the
            # same stale evidence. Stage 7E.3 requires a fresh
            # investigation of the current project state before another
            # repair is generated. The investigation is fail-closed:
            # without it we never execute.
            has_executed = await self._has_executed_correction(db, experience.id)
            if has_executed:
                try:
                    investigation = await lifecycle_controller.investigate(
                        db, experience=experience
                    )
                except Exception as exc:
                    return await self._finish(
                        db,
                        record,
                        "cannot_proceed",
                        "Fresh investigation failed after an executed "
                        "correction; refusing to repeat a repair without new "
                        f"evidence: {exc}",
                    )

            record.evaluation_id = evaluation.id
            record.correction_plan = self._build_plan(
                unresolved, evaluation, investigation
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

            # A fresh investigation that produced no evidence-backed finding
            # cannot justify another repair. Fail safely instead of
            # re-executing a repair with unchanged knowledge.
            if investigation is not None and not self._investigation_evidence(
                investigation
            ):
                return await self._finish(
                    db,
                    record,
                    "cannot_proceed",
                    "Fresh investigation produced no actionable evidence; "
                    "another repair cannot be justified from the current "
                    "project state.",
                )

            # Build a validated, content-grounded structured repair plan from
            # the fresh investigation evidence. The generated modifications
            # are stored in the correction plan so they are bound to approval
            # and applied exactly by the executor. Fail closed if generation
            # or deterministic validation fails.
            if investigation is not None:
                try:
                    structured_plan = await self._build_structured_repair_plan(
                        experience, unresolved, investigation
                    )
                except RepairContentValidationError as exc:
                    return await self._finish(
                        db,
                        record,
                        "cannot_proceed",
                        "Structured repair content failed validation: "
                        f"{exc}",
                    )
                if structured_plan is not None:
                    record.correction_plan[
                        "structured_steps"
                    ] = [
                        {
                            "order": step.order,
                            "action": step.action,
                            "target": step.target,
                            "modification_type": step.modification_type,
                            "proposed_content": step.proposed_content,
                            "root_cause": step.root_cause,
                            "priority": step.priority,
                            "evidence": step.evidence,
                            "source_content_hash": step.source_content_hash,
                        }
                        for step in structured_plan.steps
                    ]
                    await db.flush()

            # Require fresh, explicit human approval bound to the exact
            # correction plan. Any plan change — including generated content —
            # changes the fingerprint and invalidates prior approval.
            plan_fingerprint = self._compute_plan_fingerprint(
                record.correction_plan
            )
            record.correction_plan = {
                **record.correction_plan,
                "plan_fingerprint": plan_fingerprint,
            }
            await db.flush()
        else:
            plan_fingerprint = record.correction_plan.get(
                "plan_fingerprint", ""
            )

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

        # Source freshness: verify the current source state matches the
        # approved source hash before any structured modification is made.
        # Fail closed: a changed source invalidates the approved plan and
        # forces fresh investigation/planning/approval on the next cycle.
        if structured_plan is not None:
            freshness_issue = self._verify_source_freshness(
                structured_plan, experience.project_root
            )
            if freshness_issue is not None:
                return await self._finish(
                    db,
                    record,
                    "cannot_proceed",
                    freshness_issue,
                )

        try:
            correction_attempt = (
                await lifecycle_controller.execute_attempt(
                    db,
                    experience=experience,
                    owner_id=owner_id,
                    kind="correction",
                    instruction=self._execution_instruction(
                        instruction, record.correction_plan
                    ),
                    structured_plan=structured_plan,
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

    @staticmethod
    async def _has_executed_correction(
        db: AsyncSession, experience_id: int
    ) -> bool:
        """True when a correction was actually executed for this task.

        A non-null ``correction_attempt_id`` marks a correction attempt
        that reached execution, regardless of its outcome: a failed
        validation, a rollback, or an empty ``files_changed`` list all
        still count as an executed attempt. Only never-executed
        corrections (pending approval, blocked, duplicate) leave the id
        null and are therefore excluded.
        """
        result = await db.execute(
            select(CorrectionRun.id)
            .where(
                CorrectionRun.experience_id == experience_id,
                CorrectionRun.correction_attempt_id.is_not(None),
            )
            .limit(1)
        )
        return result.scalar_one_or_none() is not None

    @staticmethod
    def _investigation_evidence(
        investigation: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Extract evidence-backed findings from an investigation bundle.

        A finding counts as actionable only when it is backed by at
        least one successful evidence item. Findings without evidence
        are not proof and never justify another repair.
        """
        if not isinstance(investigation, dict):
            return []
        evidence: list[dict[str, Any]] = []
        for result in investigation.get("engine_results") or []:
            if not isinstance(result, dict):
                continue
            items = result.get("evidence") or []
            successful = [
                item
                for item in items
                if isinstance(item, dict) and item.get("success")
            ]
            if not successful:
                continue
            finding = result.get("finding") or {}
            if not isinstance(finding, dict):
                finding = {}
            evidence.append(
                {
                    "type": finding.get("type"),
                    "path": finding.get("path"),
                    "file": finding.get("file"),
                    "classification": result.get("classification"),
                    "tools": sorted(
                        {
                            str(item.get("tool"))
                            for item in successful
                            if item.get("tool")
                        }
                    ),
                }
            )
        return evidence

    @staticmethod
    def _root_cause_summary(evidence: list[dict[str, Any]]) -> str:
        """Short, deterministic root-cause summary from evidence.

        Built only from evidence-backed classifications and the
        inspected location. Narrative wording is never used to decide
        whether a repair is novel.
        """
        if not evidence:
            return ""
        parts = []
        for item in evidence:
            location = item.get("file") or item.get("path") or item.get("type")
            parts.append(
                f"{item.get('classification') or 'FINDING'}"
                f"{f' at {location}' if location else ''}"
            )
        return "; ".join(dict.fromkeys(parts))[:2000]

    async def _is_duplicate_repair(
        self,
        db: AsyncSession,
        experience_id: int,
        current_run_id: int,
        correction_plan: dict,
    ) -> bool:
        """Return True if this repair plan was already attempted.

        Duplicate detection is conservative. A prior run counts as an
        executed attempt when its ``correction_attempt_id`` is non-null
        — rolled-back and empty-change executions included.

        Two plans are duplicates when they target the same criteria and
        carry the same evidence-backed root-cause identity. Novelty is
        never inferred from different file names, generated descriptions,
        or narrative text alone: when either plan lacks a comparable
        evidence-backed identity, the plans are treated as duplicates
        and the cycle fails closed.

        The current run is excluded so a plan is never compared against
        itself. Fail closed: any database error propagates.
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
        current_identity = self._repair_identity(correction_plan)
        current_has_structured = bool(correction_plan.get("structured_steps"))
        current_struct_identity = (
            self._structured_repair_identity(correction_plan)
            if current_has_structured
            else ""
        )

        for run in previous:
            prev_plan = run.correction_plan or {}
            if not isinstance(prev_plan, dict):
                continue
            prev_fps = set(prev_plan.get("attempted_fingerprints", []))
            if current_fps and current_fps & prev_fps:
                return True
            prev_key = self._plan_target_key(prev_plan)
            if not current_key or current_key != prev_key:
                continue
            prev_has_structured = bool(prev_plan.get("structured_steps"))

            if current_has_structured and prev_has_structured:
                # Modification-aware duplicate detection for structured
                # repairs: compare the actual proposed modification
                # (target, operation, source hash, content hash), not
                # merely criterion and root-cause classification.
                prev_struct_identity = self._structured_repair_identity(
                    prev_plan
                )
                if not current_struct_identity:
                    # Cannot show the current modification differs from a
                    # previous attempt. Fail closed.
                    return True
                if not prev_struct_identity:
                    # Previous run had no usable structured identity; the
                    # current modification is materially different.
                    continue
                if current_struct_identity != prev_struct_identity:
                    # Same criteria, materially different proposed
                    # modification. Not a duplicate; still must pass the
                    # approval gate, limits, and execution safeguards.
                    continue
                return True  # Identical modification already attempted.

            # Legacy path for unstructured or mixed plans: compare
            # evidence-backed root-cause identity.
            prev_identity = self._repair_identity(prev_plan)
            if not current_identity:
                # Per AGENTS.md §23: when repair identity evidence is
                # insufficient to determine whether a repair is new, fail
                # safely — treat as a duplicate rather than assuming the
                # repair is new.
                return True
            if not prev_identity:
                continue
            if current_identity != prev_identity:
                continue
            return True

        return False

    @staticmethod
    def _structured_repair_identity(correction_plan: dict) -> str:
        """Modification-aware identity for structured repair plans.

        Considers target path, operation, original source hash, and
        proposed content hash — the actual modification, not merely
        criterion or root-cause classification. Different content
        targeting the same file with the same operation yields a
        different identity. This only establishes a different proposed
        modification, not a different engineering strategy.
        """
        steps = correction_plan.get("structured_steps") or []
        if not steps:
            return ""
        parts = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            target = str(step.get("target") or "")
            op = str(step.get("modification_type") or "none")
            source_hash = str(step.get("source_content_hash") or "")
            content = str(step.get("proposed_content") or "")
            content_hash = hashlib.sha256(
                content.encode("utf-8")
            ).hexdigest()[:16]
            parts.append(
                f"{target}|{op}|{source_hash}|{content_hash}"
            )
        if not parts:
            return ""
        return "#".join(sorted(parts))

    @staticmethod
    def _repair_identity(correction_plan: dict) -> str:
        """Evidence-backed repair identity used for novelty comparison.

        The identity is derived only from the criterion targets and the
        evidence-backed root-cause classification of the investigation
        that informed the plan. File names and generated descriptions are
        deliberately excluded so a cosmetic change never counts as a new
        repair strategy. An empty identity means the plan carries no
        evidence-backed root cause and can never be shown to differ from
        a previously executed repair.
        """
        targets = correction_plan.get("targets") or []
        criteria = sorted(
            f"{t.get('criterion_id')}:{t.get('outcome')}:"
            f"{t.get('mandatory')}"
            for t in targets
            if isinstance(t, dict)
        )
        evidence = correction_plan.get("investigation_evidence") or []
        causes = sorted(
            {
                str(item.get("classification") or "")
                for item in evidence
                if isinstance(item, dict) and item.get("classification")
            }
        )
        if not causes:
            return ""
        return "|".join(criteria) + "#" + ",".join(causes)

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

        Expiry limitation: HumanReview has no expires_at column and no
        approval expiry setting exists in configuration, so approved
        reviews are intentionally indefinite. They remain valid until
        explicitly superseded by a new review decision or until the plan
        fingerprint changes. A future migration adding expires_at would
        be required to enforce time-limited approvals.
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
    async def _retrieve_approved_plan(
        db: AsyncSession,
        experience_id: int,
        requester_id: int,
    ) -> dict[str, Any] | None:
        """Retrieve the latest already-approved, unexecuted correction plan.

        Returns the persisted correction plan dict of the most recent
        CorrectionRun for this experience when:
          * it has a correction_plan,
          * it was never executed (correction_attempt_id is None),
          * an approved HumanReview binds its plan fingerprint, and
          * the approving reviewer differs from the requester.

        Older runs are ignored: only the latest run's plan may be reused.
        Returns None when no such plan exists.

        Expiry limitation: HumanReview has no expires_at column and no
        approval expiry setting exists in configuration, so an approved
        review remains valid indefinitely (until explicitly superseded or
        invalidated by a changed plan fingerprint). Callers should be
        aware that a previously approved plan can be reused at any later
        time provided source freshness and duplicate checks still pass.
        A future migration adding expires_at would be required to enforce
        time-limited approvals.
        """
        from app.database.models import CorrectionRun, HumanReview

        result = await db.execute(
            select(HumanReview).where(
                HumanReview.experience_id == experience_id,
                HumanReview.status == "approved",
                HumanReview.decision == "approved",
            )
        )
        approved_fingerprints: set[str] = set()
        for review in result.scalars().all():
            if review.reviewer_user_id == requester_id:
                continue
            refs = review.evidence_refs or {}
            if not isinstance(refs, dict):
                continue
            fingerprint = refs.get("plan_fingerprint")
            if fingerprint:
                approved_fingerprints.add(fingerprint)
        if not approved_fingerprints:
            return None

        # Only the latest correction run with a plan may supply a reusable
        # plan. The current run (just created, plan still None) is skipped.
        run_result = await db.execute(
            select(CorrectionRun)
            .where(
                CorrectionRun.experience_id == experience_id,
                CorrectionRun.correction_plan.is_not(None),
            )
            .order_by(CorrectionRun.id.desc())
            .limit(1)
        )
        run = run_result.scalar_one_or_none()
        if run is None:
            return None
        plan = run.correction_plan or {}
        if not isinstance(plan, dict):
            return None
        if run.correction_attempt_id is not None:
            return None
        if plan.get("plan_fingerprint") not in approved_fingerprints:
            return None
        return plan

    @staticmethod
    def _structured_plan_from_dict(
        correction_plan: dict[str, Any], project_root: str | None
    ) -> EngineeringPlan | None:
        """Reconstruct an EngineeringPlan from a persisted correction plan.

        Only modification steps (write / replace / delete) are rebuilt.
        Returns None when there are no structured steps.
        """
        steps = correction_plan.get("structured_steps") or []
        if not steps:
            return None
        plan_steps: list[PlanStep] = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            plan_steps.append(
                PlanStep(
                    order=int(step.get("order") or 0),
                    action=str(step.get("action") or "write"),
                    target=str(step.get("target") or ""),
                    reason=str(step.get("root_cause") or ""),
                    priority=str(step.get("priority") or "medium"),
                    modification_type=str(
                        step.get("modification_type") or "write"
                    ),
                    proposed_content=step.get("proposed_content"),
                    root_cause=step.get("root_cause"),
                    evidence=list(step.get("evidence") or []),
                    source_content_hash=step.get("source_content_hash"),
                )
            )
        if not plan_steps:
            return None
        return EngineeringPlan(
            project_root=project_root or "",
            objective="Reused approved plan",
            steps=plan_steps,
        )

    @staticmethod
    def _build_plan(
        unresolved,
        evaluation,
        investigation: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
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
        plan: dict[str, Any] = {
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
        evidence = CorrectionController._investigation_evidence(
            investigation
        )
        if evidence:
            plan["investigation_evidence"] = evidence
            plan["root_cause"] = CorrectionController._root_cause_summary(
                evidence
            )
            plan["repair_targets"] = sorted(
                {
                    str(item.get("file") or item.get("path"))
                    for item in evidence
                    if item.get("file") or item.get("path")
                }
            )
            plan["strategy"] = (
                "A previous repair was executed and did not resolve the "
                "deficiency. Fresh investigation evidence identified a "
                "new root cause; apply the smallest fix at the listed "
                "repair targets that addresses this root cause and "
                "satisfies every criterion. Do not repeat the previously "
                "attempted repair. Do not touch requirements, policy, or "
                "thresholds."
            )
        return plan

    async def _build_structured_repair_plan(
        self,
        experience: Any,
        unresolved: list[Any],
        investigation: dict[str, Any] | None,
    ) -> EngineeringPlan | None:
        """Build a validated, content-grounded repair plan from fresh
        investigation evidence using the existing EngineeringPlanner and
        RepairContentGenerator.

        Only CONFIRMED_BUG findings with evidence references produce
        repair steps, preserving the existing evidence-integrity contract.
        Generated content is produced by RepairContentGenerator and
        validated by RepairContentValidator (inside
        generate_repair_content). Returns None when there is no
        confirmed, evidence-backed investigation finding to ground a
        structured repair. Raises RepairContentValidationError if the
        generated content fails deterministic validation; the caller
        fails closed.
        """
        evidence = self._investigation_evidence(investigation)
        if not evidence:
            return None

        findings: list[dict[str, Any]] = []
        evidence_items: list[dict[str, Any]] = []
        for item in evidence:
            if item.get("classification") != "CONFIRMED_BUG":
                continue
            path = item.get("file") or item.get("path")
            if not path:
                continue
            eid = hashlib.sha256(
                f"{path}:{item.get('classification')}".encode("utf-8")
            ).hexdigest()[:16]
            findings.append(
                {
                    "classification": "CONFIRMED_BUG",
                    "path": path,
                    "evidence_ids": [eid],
                    "message": item.get("classification") or "confirmed bug",
                    "severity": "high",
                }
            )
            evidence_items.append(
                {
                    "id": eid,
                    "excerpt": (
                        f"{item.get('classification')} at {path}"
                    ),
                    "tool": (
                        (item.get("tools") or [None])[0]
                        if item.get("tools")
                        else None
                    ),
                }
            )

        if not findings:
            return None

        root = resolve_authorized_root(
            experience.project_root or "",
            allowlist=settings.verification_project_roots,
        )
        planner = EngineeringPlanner(root=root)
        eng_plan = planner.plan_repair(
            findings, objective="Repair confirmed defects"
        )
        eng_plan = await planner.generate_repair_content(
            ai_service, eng_plan, findings, evidence_items
        )
        return eng_plan

    @staticmethod
    def _verify_source_freshness(
        structured_plan: EngineeringPlan, project_root: str | None
    ) -> str | None:
        """Verify current source state matches approved source hashes.

        Returns None when every modification step's source is unchanged
        from approval time. Returns a human-readable reason string when
        any step's source has changed, a file that should exist is missing,
        or a file that should not exist has appeared. Fail closed.
        """
        if project_root is None:
            return "No project root available for source freshness check."
        root = Path(project_root).resolve()
        for step in structured_plan.steps:
            if step.modification_type not in ("write", "replace", "delete"):
                continue
            target = (step.target or "").strip()
            if not target:
                return (
                    f"Step {step.order}: modification requires a target path."
                )
            target_path = (root / target).resolve()
            try:
                target_path.relative_to(root)
            except ValueError:
                return (
                    f"Step {step.order}: target {target!r} resolves "
                    "outside the authorized project root."
                )
            approved_hash = step.source_content_hash
            current_exists = target_path.exists()

            if step.modification_type == "delete":
                if not current_exists:
                    return (
                        f"Step {step.order}: file {target} expected to "
                        "exist for deletion but is missing."
                    )
                current_hash = hashlib.sha256(
                    target_path.read_bytes()
                ).hexdigest()
                if current_hash != approved_hash:
                    return (
                        f"Step {step.order}: source file {target} changed "
                        "since approval; refusing to delete."
                    )
            else:
                if approved_hash is None:
                    # Expected a new file (did not exist at approval).
                    if current_exists:
                        return (
                            f"Step {step.order}: file {target} "
                            "unexpectedly exists; refusing to overwrite."
                        )
                else:
                    # Expected an existing file.
                    if not current_exists:
                        return (
                            f"Step {step.order}: file {target} expected "
                            "to exist but is missing."
                        )
                    current_hash = hashlib.sha256(
                        target_path.read_bytes()
                    ).hexdigest()
                    if current_hash != approved_hash:
                        return (
                            f"Step {step.order}: source file {target} "
                            "changed since approval; refusing to modify."
                        )
        return None

    @classmethod
    def _execution_instruction(
        cls,
        instruction: str | None,
        plan: dict[str, Any],
    ) -> str:
        """Build the correction instruction from the approved plan.

        The caller-supplied instruction is advisory only; the
        investigation-derived root cause and repair targets always
        accompany it so the executed repair is grounded in the fresh
        evidence the reviewer approved.
        """
        base = cls._instruction_text(plan)
        if not instruction:
            return base
        return f"{instruction}\n\n{base}"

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
        root_cause = plan.get("root_cause")
        if root_cause:
            lines.append(f"Fresh investigation root cause: {root_cause}")
        repair_targets = plan.get("repair_targets") or []
        if repair_targets:
            lines.append(
                "Repair targets from fresh investigation: "
                + ", ".join(repair_targets[:20])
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
