"""Human review workflow (Agent Console, append-only).

Reviews reference verification evaluations but never modify them.
The reviewer must differ from the requester — enforced here, not
in the frontend. The agent has no code path that creates a review
decision: decisions only come from the authenticated reviewer
endpoint.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.controller import LifecycleForbiddenError
from app.database.models import HumanReview

_VALID_DECISIONS = (
    "approved",
    "rejected",
    "corrections_requested",
)


class ReviewService:
    """Request, decide, and audit human reviews."""

    async def request_review(
        self,
        db: AsyncSession,
        *,
        experience,
        requester_id: int,
        evaluation_id: int | None = None,
        comment: str | None = None,
        evidence_refs: dict | None = None,
    ) -> HumanReview:
        existing = await db.execute(
            select(HumanReview)
            .where(
                HumanReview.experience_id == experience.id,
                HumanReview.evaluation_id == evaluation_id,
                HumanReview.status == "pending",
            )
            .order_by(HumanReview.id.desc())
        )
        for found in existing.scalars().all():
            if (found.evidence_refs or None) == (evidence_refs or None):
                return found
        review = HumanReview(
            experience_id=experience.id,
            evaluation_id=evaluation_id,
            requested_by_user_id=requester_id,
            status="pending",
            comment=(comment or "")[:4000] or None,
            evidence_refs=evidence_refs,
        )
        db.add(review)
        await db.commit()
        await db.refresh(review)
        return review

    async def decide_review(
        self,
        db: AsyncSession,
        *,
        review: HumanReview,
        reviewer_id: int,
        decision: str,
        comment: str | None = None,
        plan_digest: str | None = None,
        proposal_digest: str | None = None,
        source_state_fingerprint: str | None = None,
    ) -> HumanReview:
        if review.status != "pending":
            raise LifecycleForbiddenError(
                "This review has already been decided."
            )
        if reviewer_id == review.requested_by_user_id:
            raise LifecycleForbiddenError(
                "The reviewer must differ from the requester."
            )
        if decision not in _VALID_DECISIONS:
            raise LifecycleForbiddenError(
                f"Unknown review decision {decision!r}."
            )
        # When approving an execution proposal, bind the approval to the
        # exact proposal state the reviewer saw. Reject stale submissions
        # (proposal changed between display and submission) fail closed.
        refs = review.evidence_refs or {}
        if isinstance(refs, dict) and refs.get(
            "review_type"
        ) == "execution_proposal" and decision == "approved":
            if (
                plan_digest is None
                or proposal_digest is None
                or source_state_fingerprint is None
            ):
                raise ValueError(
                    "Approving an execution proposal requires the "
                    "plan, proposal, and source-state fingerprints."
                )
            if refs.get("plan_digest") != plan_digest:
                raise ValueError(
                    "Plan digest mismatch: the proposal has changed "
                    "since it was reviewed. Request a fresh review."
                )
            if refs.get("proposal_digest") != proposal_digest:
                raise ValueError(
                    "Proposal digest mismatch: the proposal has changed "
                    "since it was reviewed. Request a fresh review."
                )
            if (
                refs.get("source_state_fingerprint")
                != source_state_fingerprint
            ):
                raise ValueError(
                    "Source-state fingerprint mismatch: the approved "
                    "source state has changed. Request a fresh review."
                )
        review.reviewer_user_id = reviewer_id
        review.decision = decision
        review.status = decision
        if comment is not None:
            review.comment = comment[:4000]
        review.decided_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(review)
        return review

    async def get_review(
        self,
        db: AsyncSession,
        *,
        experience_id: int,
        review_id: int,
    ) -> HumanReview | None:
        result = await db.execute(
            select(HumanReview).where(
                HumanReview.id == review_id,
                HumanReview.experience_id == experience_id,
            )
        )
        return result.scalar_one_or_none()

    async def list_reviews(
        self,
        db: AsyncSession,
        *,
        experience_id: int,
        status: str | None = None,
    ) -> list[HumanReview]:
        query = select(HumanReview).where(
            HumanReview.experience_id == experience_id
        )
        if status is not None:
            query = query.where(HumanReview.status == status)
        result = await db.execute(
            query.order_by(HumanReview.id.asc())
        )
        return list(result.scalars().all())

    async def pending_queue(
        self,
        db: AsyncSession,
        *,
        user_id: int,
    ) -> list[dict[str, Any]]:
        """Pending reviews the user may decide (did not request).

        Task-scoped evidence stays owner-only; the queue exposes
        just enough to review: the recorded evaluation outcome
        (decision/score/coverage, no file paths or excerpts) plus
        the request comment. This reveals the existence of tasks
        with pending reviews — documented v1 tradeoff until
        explicit reviewer assignment exists.
        """
        from app.database.models import EngineeringExperience
        from app.verification.models import Evaluation

        result = await db.execute(
            select(HumanReview, EngineeringExperience, Evaluation)
            .join(
                EngineeringExperience,
                EngineeringExperience.id
                == HumanReview.experience_id,
            )
            .outerjoin(
                Evaluation,
                Evaluation.id == HumanReview.evaluation_id,
            )
            .where(
                HumanReview.status == "pending",
                HumanReview.requested_by_user_id != user_id,
            )
            .order_by(HumanReview.id.asc())
        )
        items = []
        for review, experience, evaluation in result.all():
            items.append(
                {
                    "review": review,
                    "task_title": experience.title,
                    "evaluation_decision": (
                        evaluation.decision
                        if evaluation is not None
                        else None
                    ),
                    "evaluation_score": (
                        evaluation.score
                        if evaluation is not None
                        else None
                    ),
                    "evaluation_coverage": (
                        evaluation.coverage
                        if evaluation is not None
                        else None
                    ),
                }
            )
        return items

    async def get_any_review(
        self,
        db: AsyncSession,
        *,
        review_id: int,
    ) -> HumanReview | None:
        """Global lookup for the decide endpoint (authz in service)."""
        result = await db.execute(
            select(HumanReview).where(HumanReview.id == review_id)
        )
        return result.scalar_one_or_none()


review_service = ReviewService()
