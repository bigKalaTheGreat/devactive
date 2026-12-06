"""Agent Console task lifecycle API (thin handlers).

All business rules live in ``app.ai.lifecycle`` services; routes do
authentication, ownership, validation, and response shaping. The
verification engine is used read-only except for creating runs and
evaluations through its existing service.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.controller import (
    LifecycleError,
    LifecycleForbiddenError,
    lifecycle_controller,
)
from app.ai.lifecycle.correction import correction_controller
from app.ai.lifecycle import execution_requests as execution_request_service
from app.ai.lifecycle.execution_requests import (
    ExecutionRequestConflict,
    ExecutionRequestError,
    ExecutionRequestExpired,
    ExecutionRequestForbidden,
    ExecutionRequestNotFound,
)
from app.ai.lifecycle.review_proposal import proposal_review_service
from app.ai.lifecycle.reviews import review_service
from app.ai.lifecycle.schemas import (
    AgentTaskCreate,
    AgentTaskResponse,
    AttemptCreate,
    AttemptResponse,
    CorrectionCreate,
    CorrectionResponse,
    MemoResponse,
    ProposalReviewSubmit,
    ReviewDecision,
    ReviewRequestCreate,
    ReviewResponse,
)
from app.database.connection import get_database
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.verification.evaluation import (
    DuplicateEvaluationError,
    EvidenceIntegrityError,
    MissingSnapshotError,
    UnknownPolicyError,
)
from app.verification.projects import ProjectNotAuthorizedError

router = APIRouter(prefix="/agent-tasks", tags=["Agent Console"])

logger = logging.getLogger(__name__)


class ExecutionRequestIssue(BaseModel):
    review_id: int = Field(gt=0)
    delivery_id: int = Field(gt=0)


class ExecutionRequestInvalidation(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


def _require_task(experience, task_id: int):
    if experience is None:
        raise HTTPException(
            status_code=404, detail="Task not found"
        )
    return experience


def _map_lifecycle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ProjectNotAuthorizedError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, LifecycleForbiddenError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, MissingSnapshotError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, UnknownPolicyError):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, DuplicateEvaluationError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, EvidenceIntegrityError):
        logger.exception("Lifecycle verification failure: %s", exc)
        return HTTPException(
            status_code=500,
            detail=(
                "Verification failed due to inconsistent "
                "verification data. No evaluation was recorded."
            ),
        )
    if isinstance(exc, LifecycleError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    raise exc


async def _owned_task(db, owner_id: int, task_id: int):
    experience = await lifecycle_controller.get_task(
        db, owner_id=owner_id, experience_id=task_id
    )
    return _require_task(experience, task_id)


@router.post("", response_model=AgentTaskResponse, status_code=201)
async def create_agent_task(
    payload: AgentTaskCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        experience = await lifecycle_controller.submit_task(
            db,
            owner_id=current_user.id,
            owner_username=current_user.username,
            title=payload.title,
            description=payload.description,
            project_root=payload.project_root,
            requirements=[
                item.model_dump() for item in payload.requirements
            ],
            constraints=payload.constraints,
            expected_deliverables=payload.expected_deliverables,
            managed_project_id=payload.managed_project_id,
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc
    return experience


@router.get("", response_model=list[AgentTaskResponse])
async def list_agent_tasks(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    return await lifecycle_controller.list_tasks(
        db, owner_id=current_user.id
    )


@router.get("/{task_id}", response_model=dict)
async def get_agent_task_status(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    return await lifecycle_controller.task_status(
        db, experience=experience
    )


@router.post("/{task_id}/investigate", response_model=dict)
async def investigate_task(
    task_id: int,
    payload: dict | None = None,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    try:
        return await lifecycle_controller.investigate(
            db,
            experience=experience,
            investigation_results=(payload or {}).get(
                "investigation_results"
            ),
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc


@router.post("/{task_id}/plan", response_model=dict)
async def plan_task(
    task_id: int,
    payload: dict | None = None,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    try:
        return await lifecycle_controller.build_plan(
            db,
            experience=experience,
            objective=(payload or {}).get("objective"),
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc


@router.post("/{task_id}/propose", response_model=dict)
async def propose_task_repair(
    task_id: int,
    payload: dict | None = None,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Generate a repair proposal from the task's investigation and
    plan, then submit it for human review.

    In device mode, the request body may include a ``proposal`` dict
    with operations, source hashes, and proposed hashes supplied by the
    connected CLI.
    """
    experience = await _owned_task(db, current_user.id, task_id)
    try:
        return await lifecycle_controller.propose(
            db,
            experience=experience,
            requester_id=current_user.id,
            proposal=(payload or {}).get("proposal"),
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc


@router.post(
    "/{task_id}/attempts",
    response_model=AttemptResponse,
    status_code=201,
)
async def start_attempt(
    task_id: int,
    payload: AttemptCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    if payload.kind != "initial":
        raise HTTPException(
            status_code=400,
            detail="Use the correction endpoint for retries.",
        )
    try:
        return await lifecycle_controller.execute_attempt(
            db,
            experience=experience,
            owner_id=current_user.id,
            kind="initial",
            instruction=payload.instruction,
            timeout_s=payload.timeout_s,
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc


@router.get("/{task_id}/attempts", response_model=list[AttemptResponse])
async def list_attempts(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    status = await lifecycle_controller.task_status(
        db, experience=experience
    )
    attempt_ids = [a["id"] for a in status["attempts"]]
    from sqlalchemy import select

    from app.database.models import ExperienceAttempt

    result = await db.execute(
        select(ExperienceAttempt)
        .where(ExperienceAttempt.id.in_(attempt_ids))
        .order_by(ExperienceAttempt.attempt_number.asc())
    )
    return list(result.scalars().all())


@router.post(
    "/{task_id}/attempts/{attempt_id}/memo",
    response_model=MemoResponse,
    status_code=201,
)
async def create_memo(
    task_id: int,
    attempt_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    from sqlalchemy import select

    from app.database.models import ExperienceAttempt

    experience = await _owned_task(db, current_user.id, task_id)
    result = await db.execute(
        select(ExperienceAttempt).where(
            ExperienceAttempt.id == attempt_id,
            ExperienceAttempt.experience_id == experience.id,
        )
    )
    attempt = result.scalar_one_or_none()
    if attempt is None:
        raise HTTPException(
            status_code=404, detail="Attempt not found"
        )
    evaluation = None
    if attempt.evaluation_id is not None:
        from app.verification.models import Evaluation

        # attempt is already scoped to this experience; the
        # evaluation id comes from that scoped row.
        eval_result = await db.execute(
            select(Evaluation).where(
                Evaluation.id == attempt.evaluation_id,
            )
        )
        evaluation = eval_result.scalar_one_or_none()
    try:
        return await lifecycle_controller.generate_memo(
            db,
            experience=experience,
            attempt=attempt,
            evaluation=evaluation,
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc


@router.get("/{task_id}/memos", response_model=list[MemoResponse])
async def list_memos(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    from sqlalchemy import select

    from app.database.models import WorkMemo

    experience = await _owned_task(db, current_user.id, task_id)
    result = await db.execute(
        select(WorkMemo)
        .where(WorkMemo.experience_id == experience.id)
        .order_by(WorkMemo.id.asc())
    )
    return list(result.scalars().all())


@router.post(
    "/{task_id}/attempts/{attempt_id}/verify",
    response_model=dict,
    status_code=201,
)
async def verify_attempt(
    task_id: int,
    attempt_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    from sqlalchemy import select

    from app.database.models import ExperienceAttempt

    experience = await _owned_task(db, current_user.id, task_id)
    result = await db.execute(
        select(ExperienceAttempt).where(
            ExperienceAttempt.id == attempt_id,
            ExperienceAttempt.experience_id == experience.id,
        )
    )
    attempt = result.scalar_one_or_none()
    if attempt is None:
        raise HTTPException(
            status_code=404, detail="Attempt not found"
        )
    try:
        report = await lifecycle_controller.verify_attempt(
            db, experience=experience, attempt=attempt
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc
    evaluation = report["evaluation"]
    return {
        "run_id": report["evaluation"].run_id,
        "evaluation_id": evaluation.id,
        "decision": evaluation.decision,
        "decision_reason": evaluation.decision_reason,
        "score": evaluation.score,
        "coverage": evaluation.coverage,
    }


@router.post(
    "/{task_id}/correct",
    response_model=dict,
    status_code=201,
)
async def correct_task(
    task_id: int,
    payload: CorrectionCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    try:
        record = await correction_controller.run_cycle(
            db,
            experience=experience,
            owner_id=current_user.id,
            owner_username=current_user.username,
            max_attempts=payload.max_attempts,
            budget_s=payload.budget_s,
            instruction=payload.instruction,
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc
    return {
        "id": record.id,
        "retry_number": record.retry_number,
        "stop_reason": record.stop_reason,
        "detail": record.detail,
        "parent_attempt_id": record.parent_attempt_id,
        "correction_attempt_id": record.correction_attempt_id,
        "evaluation_id": record.evaluation_id,
    }


@router.get("/{task_id}/corrections", response_model=list[dict])
async def list_corrections(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    experience = await _owned_task(db, current_user.id, task_id)
    status = await lifecycle_controller.task_status(
        db, experience=experience
    )
    return status["corrections"]


@router.post(
    "/{task_id}/corrections/{correction_run_id}/execution-request",
    response_model=dict,
    status_code=201,
)
async def issue_device_execution_request(
    task_id: int,
    correction_run_id: int,
    payload: ExecutionRequestIssue,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Issue a single-use device request from an approved correction plan."""
    await _owned_task(db, current_user.id, task_id)
    try:
        row = await execution_request_service.issue_request(
            db,
            user_id=current_user.id,
            task_id=task_id,
            correction_run_id=correction_run_id,
            review_id=payload.review_id,
            delivery_id=payload.delivery_id,
        )
    except ExecutionRequestNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExecutionRequestExpired as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ExecutionRequestForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ExecutionRequestConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except (ExecutionRequestError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return execution_request_service.request_response(row)


@router.post(
    "/{task_id}/execution-requests/{request_id}/invalidate",
    response_model=dict,
)
async def invalidate_device_execution_request(
    task_id: int,
    request_id: str,
    payload: ExecutionRequestInvalidation,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    await _owned_task(db, current_user.id, task_id)
    try:
        row = await execution_request_service.invalidate_request(
            db,
            user_id=current_user.id,
            task_id=task_id,
            request_id=request_id,
            reason=payload.reason,
        )
    except ExecutionRequestNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ExecutionRequestExpired as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ExecutionRequestForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ExecutionRequestConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ExecutionRequestError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return execution_request_service.request_response(row)


@router.post(
    "/{task_id}/reviews",
    response_model=dict,
    status_code=201,
)
async def request_task_review(
    task_id: int,
    payload: dict | None = None,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    from app.ai.lifecycle.reviews import review_service

    experience = await _owned_task(db, current_user.id, task_id)
    body = payload or {}
    proposal = body.get("proposal")
    correction_run_id = body.get("correction_run_id")
    try:
        if proposal is not None:
            result = await proposal_review_service.submit_proposal_for_review(
                db,
                experience=experience,
                requester_id=current_user.id,
                correction_run_id=correction_run_id,
                proposal=proposal,
            )
            review = await review_service.get_review(
                db,
                experience_id=experience.id,
                review_id=result["review_id"],
            )
            return {
                "id": review.id,
                "status": review.status,
                "evaluation_id": review.evaluation_id,
                "plan_digest": result["plan_digest"],
                "proposal_digest": result["proposal_digest"],
                "source_state_fingerprint": result[
                    "source_state_fingerprint"
                ],
            }
        review = await review_service.request_review(
            db,
            experience=experience,
            requester_id=current_user.id,
            evaluation_id=body.get("evaluation_id"),
            comment=body.get("comment"),
        )
    except Exception as exc:
        raise _map_lifecycle_error(exc) from exc
    return {
        "id": review.id,
        "status": review.status,
        "evaluation_id": review.evaluation_id,
    }


@router.get("/{task_id}/reviews", response_model=list[dict])
async def list_task_reviews(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    from app.ai.lifecycle.reviews import review_service

    experience = await _owned_task(db, current_user.id, task_id)
    reviews = await review_service.list_reviews(
        db, experience_id=experience.id
    )
    return [
        {
            "id": review.id,
            "status": review.status,
            "decision": review.decision,
            "requested_by_user_id": review.requested_by_user_id,
            "reviewer_user_id": review.reviewer_user_id,
            "comment": review.comment,
            "created_at": review.created_at,
            "decided_at": review.decided_at,
            "evidence_refs": review.evidence_refs,
        }
        for review in reviews
    ]
