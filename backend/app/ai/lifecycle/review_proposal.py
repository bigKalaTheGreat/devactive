"""Proposal review, approval binding, and invalidation (Milestone 2).

Extends the existing ``ReviewService`` so that:

* A reviewer can inspect the exact, complete proposal (diffs, files,
  operations, hashes, risks, evidence, verification criteria,
  fingerprints) before approving it.
* Approval is bound to the canonical proposal digest, source-state
  fingerprint, ordered operation list, target paths, original and
  proposed content hashes, and verification criteria.
* Any material change to the proposal invalidates prior execution
  authorization through append-only ``ReviewInvalidation`` records;
  the original ``HumanReview`` decision is never overwritten.
* Expired execution requests cannot authorize execution; a fresh
  review is required after expiry.
* Reviewer/requester separation remains enforced.

No local writes are authorized here. No device execution adapter is
implemented. No executable requests are issued.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.execution_policy import (
    get_valid_approval_for_experience,
)
from app.ai.lifecycle.execution_protocol import (
    canonical_digest,
    normalize_proposal_operations,
    operations_from_correction_plan,
    normalize_target_path,
)
from app.ai.lifecycle.reviews import review_service
from app.database.models import (
    CorrectionRun,
    EngineeringExperience,
    HumanReview,
    ReviewInvalidation,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------
# Proposal digest computation
# ----------------------------------------------------------------------


def compute_proposal_digest(proposal: dict[str, Any]) -> str:
    """Canonical SHA-256 digest of a proposal payload.

    The same logical proposal produces the same digest across backend
    and CLI implementations. Used to bind an approval to the exact
    proposal content.
    """
    return canonical_digest(proposal)


def compute_source_state_fingerprint(
    source_hashes: dict[str, str] | None,
) -> str:
    """Canonical fingerprint of the approved source state.

    Derived from the mapping of normalized target path to original
    content SHA-256. Any change to the source hashes changes the
    fingerprint and invalidates prior approval.
    """
    if source_hashes is None:
        source_hashes = {}
    # Normalize keys and sort for determinism.
    normalized: dict[str, str] = {}
    for path, digest in source_hashes.items():
        try:
            normalized[normalize_target_path(path)] = str(digest)
        except ValueError:
            # Fail closed: an un-normalizable path cannot be part of an
            # approved source state.
            raise
    return canonical_digest(normalized)


def compute_plan_digest(plan: dict[str, Any] | None) -> str:
    """Canonical digest of a correction plan (may be empty dict)."""
    return canonical_digest(plan or {})


# ----------------------------------------------------------------------
# Proposal submission for review
# ----------------------------------------------------------------------


class ProposalReviewService:
    """Service for proposal review and approval binding."""

    async def submit_proposal_for_review(
        self,
        db: AsyncSession,
        *,
        experience: EngineeringExperience,
        requester_id: int,
        correction_run_id: int | None = None,
        proposal: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a pending human review carrying the full proposal.

        The proposal payload is stored verbatim in the review's
        ``evidence_refs`` so a reviewer can inspect the exact proposal
        before approving it. Canonical digests are computed and bound
        to the review so any later material change invalidates the
        approval.

        Returns the created review plus the computed digests. No files
        are written and no execution is authorized here.
        """
        # Validate and normalize the proposal's target paths fail
        # closed: an unsafe path means the proposal cannot be reviewed.
        proposal = dict(proposal)
        correction_plan = None
        if correction_run_id is not None:
            correction_run = await db.get(CorrectionRun, correction_run_id)
            if (
                correction_run is None
                or correction_run.experience_id != experience.id
                or correction_run.stop_reason != "approval_required"
                or not isinstance(correction_run.correction_plan, dict)
            ):
                raise ValueError(
                    "The correction run is not an eligible approval request."
                )
            correction_plan = correction_run.correction_plan

        normalized_ops, source_hashes, proposed_hashes = (
            normalize_proposal_operations(proposal)
        )
        raw_files = proposal.get("files")
        raw_operations = proposal.get("operations")
        review_sources = (
            raw_files if isinstance(raw_files, list) else raw_operations
        )
        if not isinstance(review_sources, list) or len(review_sources) != len(
            normalized_ops
        ):
            raise ValueError(
                "The reviewer must receive the complete proposed file diff."
            )
        source_by_target: dict[str, dict[str, Any]] = {}
        for source in review_sources:
            if not isinstance(source, dict):
                raise ValueError("Proposal file entries must be objects.")
            target = normalize_target_path(
                source.get("target") or source.get("path")
            )
            if target in source_by_target:
                raise ValueError(f"Duplicate proposal target: {target}.")
            source_by_target[target] = source
        if set(source_by_target) != {
            operation["target"] for operation in normalized_ops
        }:
            raise ValueError(
                "The reviewer must receive the complete proposed file diff."
            )
        review_files: list[dict[str, Any]] = []
        for operation in normalized_ops:
            source = source_by_target[operation["target"]]
            original_content = source.get("original_content")
            if operation["op"] == "create" and original_content is None:
                original_content = ""
            if not isinstance(original_content, str):
                raise ValueError(
                    f"Original content is required for {operation['target']}."
                )
            if hashlib.sha256(
                original_content.encode("utf-8")
            ).hexdigest() != operation["source_hash"]:
                raise ValueError(
                    f"Original content hash mismatch for {operation['target']}."
                )
            if len(original_content.encode("utf-8")) > 100_000:
                raise ValueError(
                    f"Original content for {operation['target']} is too large."
                )
            review_files.append(
                {
                    "path": operation["target"],
                    "op": operation["op"],
                    "original_sha256": operation["source_hash"],
                    "proposed_sha256": operation["proposed_hash"],
                    "original_content": original_content,
                    "proposed_content": operation["proposed_content"],
                    "step_order": operation["order"],
                }
            )
        proposal["files"] = review_files
        if correction_plan is not None:
            expected_ops = operations_from_correction_plan(correction_plan)
            if canonical_digest(normalized_ops) != canonical_digest(
                expected_ops
            ):
                raise ValueError(
                    "Proposal operations do not match the correction run."
                )
            proposal["plan"] = correction_plan
            criteria_snapshot = await self._verification_criteria_snapshot(
                db, experience=experience
            )
            proposal["verification_criteria_snapshot"] = criteria_snapshot
            proposal["risk_assessment"] = self._risk_assessment(normalized_ops)
            proposal["risks"] = self._risk_labels(normalized_ops)

        proposal["operations"] = normalized_ops
        proposal["source_hashes"] = source_hashes
        proposal["proposed_hashes"] = proposed_hashes

        # Canonical digests bind approval to exact proposal state.
        plan_digest = compute_plan_digest(
            correction_plan if correction_plan is not None else proposal.get("plan")
        )
        proposal_digest = compute_proposal_digest(proposal)
        source_state_fingerprint = compute_source_state_fingerprint(source_hashes)

        evidence_refs: dict[str, Any] = {
            "review_type": "execution_proposal",
            "correction_run_id": correction_run_id,
            "plan_digest": plan_digest,
            "proposal_digest": proposal_digest,
            "source_state_fingerprint": source_state_fingerprint,
            "proposal": proposal,
            "requested_at": _utcnow().isoformat(),
        }

        review = await review_service.request_review(
            db,
            experience=experience,
            requester_id=requester_id,
            evaluation_id=None,
            comment=None,
            evidence_refs=evidence_refs,
        )

        return {
            "review_id": review.id,
            "status": review.status,
            "plan_digest": plan_digest,
            "proposal_digest": proposal_digest,
            "source_state_fingerprint": source_state_fingerprint,
            "evidence_refs": evidence_refs,
        }

    @staticmethod
    async def _verification_criteria_snapshot(
        db: AsyncSession, *, experience: EngineeringExperience
    ) -> dict[str, Any]:
        if experience.verification_task_id is None:
            raise ValueError(
                "Execution proposals require verification ground truth."
            )
        from app.verification.service import verification_service

        task = await verification_service.get_task(
            db, experience.verification_task_id
        )
        if task is None:
            raise ValueError("Verification task was not found.")
        criteria = await verification_service.get_criteria(db, task.id)
        checks = await verification_service.get_checks(db, task.id)
        approved = [
            item
            for item in criteria
            if item.status == "approved"
        ]
        if not approved:
            raise ValueError(
                "Execution proposals require approved verification criteria."
            )
        if any(
            item.approved_by_user_id is None
            or item.approved_at is None
            or not item.approval_basis
            for item in approved
        ):
            raise ValueError(
                "Approved verification criteria need complete provenance."
            )
        return {
            "task_id": task.id,
            "criteria": [
                {
                    "id": item.id,
                    "description": item.description,
                    "source_type": item.source_type,
                    "source_ref": item.source_ref,
                    "authority": item.authority,
                    "is_mandatory": item.is_mandatory,
                    "requirement_class": item.requirement_class,
                    "weight": item.weight,
                    "approval": {
                        "status": item.status,
                        "approved_by_user_id": item.approved_by_user_id,
                        "approved_at": (
                            item.approved_at.isoformat()
                            if item.approved_at
                            else None
                        ),
                        "approval_basis": item.approval_basis,
                    },
                    "checks": [
                        {
                            "id": check.id,
                            "description": check.description,
                            "method": check.method,
                            "target_ref": check.target_ref,
                            "is_mandatory": check.is_mandatory,
                            "weight": check.weight,
                            "expected_result": check.expected_result,
                            "evidence_required": check.evidence_required,
                        }
                        for check in checks
                        if check.criterion_id == item.id
                    ],
                }
                for item in approved
            ],
        }

    @staticmethod
    def _risk_assessment(operations: list[dict[str, Any]]) -> dict[str, Any]:
        return {
            "operation_count": len(operations),
            "operation_types": sorted(
                {operation["op"] for operation in operations}
            ),
            "targets": [operation["target"] for operation in operations],
            "destructive_operations": [
                operation["target"]
                for operation in operations
                if operation["op"] == "delete"
            ],
            "publication_enabled": False,
        }

    @staticmethod
    def _risk_labels(operations: list[dict[str, Any]]) -> list[str]:
        labels = [
            "The authenticated device performs any later local operation; "
            "the backend does not execute or verify it."
        ]
        for operation in operations:
            if operation["op"] == "delete":
                labels.append(
                    f"Destructive deletion: {operation['target']}."
                )
            elif operation["op"] == "create":
                labels.append(f"Creates a new file: {operation['target']}.")
        labels.append("Publication is disabled.")
        return labels

    async def get_proposal_for_review(
        self, db: AsyncSession, *, review_id: int, user_id: int
    ) -> dict[str, Any] | None:
        """Return the proposal payload bound to a review, if any.

        Pending proposals are visible to the task owner and to the
        authenticated non-requester reviewer pool used by the console.
        After a decision, access is limited to the task owner/requester
        and the reviewer recorded on the review. Returns None for
        unauthorized callers, missing reviews, and reviews without an
        execution proposal so callers cannot distinguish those cases.
        """
        result = await db.execute(
            select(HumanReview, EngineeringExperience)
            .join(
                EngineeringExperience,
                EngineeringExperience.id == HumanReview.experience_id,
            )
            .where(HumanReview.id == review_id)
        )
        row = result.one_or_none()
        if row is None:
            return None
        review, experience = row

        if review.status not in {
            "pending",
            "approved",
            "rejected",
            "corrections_requested",
        }:
            return None

        is_task_owner = experience.user_id == user_id
        is_requester = review.requested_by_user_id == user_id
        is_recorded_reviewer = review.reviewer_user_id == user_id
        is_pending_reviewer = (
            review.status == "pending" and not is_requester
        )
        if not (
            is_task_owner
            or is_requester
            or is_recorded_reviewer
            or is_pending_reviewer
        ):
            return None

        refs = review.evidence_refs or {}
        if not isinstance(refs, dict):
            return None
        if refs.get("review_type") != "execution_proposal":
            return None
        return {
            "review_id": review.id,
            "status": review.status,
            "decision": review.decision,
            "requested_by_user_id": review.requested_by_user_id,
            "reviewer_user_id": review.reviewer_user_id,
            "plan_digest": refs.get("plan_digest"),
            "proposal_digest": refs.get("proposal_digest"),
            "source_state_fingerprint": refs.get(
                "source_state_fingerprint"
            ),
            "proposal": refs.get("proposal"),
            "correction_run_id": refs.get("correction_run_id"),
            "requested_at": refs.get("requested_at"),
            "decided_at": (
                review.decided_at.isoformat()
                if review.decided_at is not None
                else None
            ),
            "comment": review.comment,
        }

    async def invalidate_approval(
        self,
        db: AsyncSession,
        *,
        original_review_id: int,
        reason: str,
        invalidated_by_user_id: int | None = None,
        new_review_id: int | None = None,
    ) -> ReviewInvalidation:
        """Append an immutable invalidation record for an approval.

        The original ``HumanReview`` is never modified or erased. The
        invalidation is recorded as a separate row with the reason,
        invalidating actor, and timestamp. Duplicate invalidation
        requests for the same original review are idempotent in effect
        (multiple rows may exist, but existence is what matters for
        authorization).

        Returns the created ``ReviewInvalidation``.
        """
        original = await db.get(HumanReview, original_review_id)
        if original is None:
            raise ValueError(
                f"Original review {original_review_id} not found."
            )
        if new_review_id is not None:
            new_review = await db.get(HumanReview, new_review_id)
            if new_review is None:
                raise ValueError(
                    f"Invalidating review {new_review_id} not found."
                )
        invalidation = ReviewInvalidation(
            original_review_id=original_review_id,
            invalidating_review_id=new_review_id,
            reason=(reason or "").strip() or None,
            invalidated_by_user_id=invalidated_by_user_id,
            created_at=_utcnow(),
        )
        db.add(invalidation)
        await db.flush()
        from app.ai.lifecycle.execution_requests import invalidate_requests

        await invalidate_requests(
            db,
            review_id=original_review_id,
            reason="The approved proposal was invalidated.",
        )
        await db.refresh(invalidation)
        return invalidation

    async def get_valid_approval_for_execution(
        self,
        db: AsyncSession,
        *,
        experience_id: int,
        requester_id: int,
        proposal_digest: str | None = None,
        source_state_fingerprint: str | None = None,
        plan_fingerprint: str | None = None,
    ) -> HumanReview | None:
        """Return an approved review binding the supplied fingerprints.

        Delegates to the execution-policy layer, which enforces
        reviewer/requester separation, expiry, invalidation, and exact
        fingerprint match. Returns None when no valid approval exists
        (including when the proposal has changed since approval).
        """
        return await get_valid_approval_for_experience(
            db,
            experience_id=experience_id,
            requester_id=requester_id,
            plan_fingerprint=plan_fingerprint,
            proposal_digest=proposal_digest,
            source_state_fingerprint=source_state_fingerprint,
        )


proposal_review_service = ProposalReviewService()
