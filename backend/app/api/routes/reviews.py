"""Human review API (Agent Console).

Reviews are append-only and reference verification evaluations
without modifying them. Request endpoints are task-scoped (owner
only). The pending queue exposes minimal reviewable content to
other authenticated users. The decide endpoint is global and
enforces reviewer != requester in the service layer.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.controller import (
    LifecycleForbiddenError,
    lifecycle_controller,
)
from app.ai.lifecycle.review_proposal import proposal_review_service
from app.ai.lifecycle.reviews import review_service
from app.ai.lifecycle.schemas import (
    PendingReviewResponse,
    ProposalReviewSubmit,
    ReviewDecision,
    ReviewResponse,
)
from app.database.connection import get_database
from app.database.models import HumanReview
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/reviews", tags=["Agent Console"])

logger = logging.getLogger(__name__)


@router.get("/pending", response_model=list[PendingReviewResponse])
async def pending_reviews(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    items = await review_service.pending_queue(
        db, user_id=current_user.id
    )
    return [
        {
            "id": item["review"].id,
            "task_title": item["task_title"],
            "evaluation_decision": item["evaluation_decision"],
            "evaluation_score": item["evaluation_score"],
            "evaluation_coverage": item["evaluation_coverage"],
            "comment": item["review"].comment,
            "created_at": item["review"].created_at,
        }
        for item in items
    ]


@router.get("/{review_id}/proposal", response_model=dict)
async def get_review_proposal(
    review_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Return the exact proposal bound to a review for reviewer display.

    Authorized reviewers can inspect the complete proposal (diffs,
    files, operations, hashes, risks, evidence, verification criteria,
    fingerprints) before approving it. Missing, unauthorized, or
    non-proposal reviews share the same not-found response.
    """
    proposal = await proposal_review_service.get_proposal_for_review(
        db, review_id=review_id, user_id=current_user.id
    )
    if proposal is None:
        return {
            "review_id": review_id,
            "status": "not_found",
            "proposal": None,
        }
    return proposal


@router.post(
    "/{review_id}/decide",
    response_model=ReviewResponse,
)
async def decide_review(
    review_id: int,
    payload: ReviewDecision,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    review = await review_service.get_any_review(
        db, review_id=review_id
    )
    if review is None:
        raise HTTPException(
            status_code=404, detail="Review not found"
        )
    try:
        decided = await review_service.decide_review(
            db,
            review=review,
            reviewer_id=current_user.id,
            decision=payload.decision,
            comment=payload.comment,
            plan_digest=payload.plan_digest,
            proposal_digest=payload.proposal_digest,
            source_state_fingerprint=payload.source_state_fingerprint,
        )
    except LifecycleForbiddenError as exc:
        raise HTTPException(
            status_code=403, detail=str(exc)
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=str(exc)
        ) from exc
    return decided
