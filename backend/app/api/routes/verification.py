"""Stage 1 — Verification tasks, ground truth, and checklist API.

Thin handlers only: authentication, ownership, validation, and
response shaping. All business rules live in
``app.verification.service``.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.verification.evaluation import (
    DuplicateEvaluationError,
    EvidenceIntegrityError,
    MissingSnapshotError,
    UnknownPolicyError,
)
from app.verification.policy import EVALUATION_POLICY_VERSION
from app.verification.schemas import (
    ApproveCriterionRequest,
    ChecklistUpsert,
    CriterionResponse,
    EvaluationCreate,
    EvaluationDetailResponse,
    EvaluationResponse,
    RunCreate,
    RunDetailResponse,
    RunResponse,
    SupersedeCriterionRequest,
    TaskCreate,
    TaskDetailResponse,
    TaskResponse,
)
from app.core.config import settings
from app.verification.projects import (
    ProjectNotAuthorizedError,
    resolve_authorized_root,
)
from app.verification.runner import evaluate_check
from app.verification.service import (
    FrozenCriterionError,
    verification_service,
)

router = APIRouter(prefix="/verification", tags=["Verification"])

logger = logging.getLogger(__name__)


def _require_owner(task, current_user: BaseUser):
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if task.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    return task


@router.post("/tasks", response_model=TaskDetailResponse, status_code=201)
async def create_task(
    payload: TaskCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        task = await verification_service.create_task(
            db, user_id=current_user.id, data=payload.model_dump()
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _task_detail(db, task.id)


@router.get("/tasks", response_model=list[TaskResponse])
async def list_tasks(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    return await verification_service.list_tasks(
        db, user_id=current_user.id, limit=limit, offset=offset
    )


@router.get("/tasks/{task_id}", response_model=TaskDetailResponse)
async def get_task(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    return await _task_detail(db, task.id)


@router.post(
    "/tasks/{task_id}/checklist",
    response_model=TaskDetailResponse,
)
async def upsert_checklist(
    task_id: int,
    payload: ChecklistUpsert,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    try:
        await verification_service.upsert_checklist(
            db,
            task,
            [
                item.model_dump(exclude_unset=True)
                for item in payload.criteria
            ],
        )
    except FrozenCriterionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _task_detail(db, task.id)


@router.post(
    "/tasks/{task_id}/criteria/{criterion_id}/approve",
    response_model=TaskDetailResponse,
)
async def approve_criterion(
    task_id: int,
    criterion_id: int,
    payload: ApproveCriterionRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Explicitly approve a proposed criterion and its checks.

    Records the approving actor (username and id), timestamp, and
    basis. Approval is typically the task owner's self-approval and
    is reported as such, never as independent review.
    """
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    try:
        await verification_service.approve_criterion(
            db,
            task=task,
            criterion_id=criterion_id,
            approver_user_id=current_user.id,
            approver_username=current_user.username,
            basis=payload.basis,
        )
    except FrozenCriterionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        message = str(exc)
        if "not found for this task" in message:
            raise HTTPException(
                status_code=404, detail=message
            ) from exc
        raise HTTPException(status_code=400, detail=message) from exc
    return await _task_detail(db, task.id)


@router.post(
    "/tasks/{task_id}/criteria/{criterion_id}/supersede",
    response_model=TaskDetailResponse,
)
async def supersede_criterion(
    task_id: int,
    criterion_id: int,
    payload: SupersedeCriterionRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Replace an approved criterion while preserving history.

    The original row keeps its content and provenance and is marked
    superseded with a link to the replacement; the replacement starts
    as a new proposed criterion with no inherited provenance.
    """
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    try:
        await verification_service.supersede_criterion(
            db,
            task=task,
            criterion_id=criterion_id,
            replacement=payload.replacement.model_dump(
                exclude_unset=True
            ),
            reason=payload.reason,
            actor_user_id=current_user.id,
            actor_username=current_user.username,
        )
    except FrozenCriterionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        message = str(exc)
        if "not found for this task" in message:
            raise HTTPException(
                status_code=404, detail=message
            ) from exc
        raise HTTPException(status_code=400, detail=message) from exc
    return await _task_detail(db, task.id)


@router.post(
    "/tasks/{task_id}/runs",
    response_model=RunDetailResponse,
    status_code=201,
)
async def start_run(
    task_id: int,
    payload: RunCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Evaluate the task checklist against a project directory.

    Read-only: the runner inspects files through the existing
    read-only tools and never modifies the project, executes code,
    or calls an AI provider.
    """
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)

    try:
        project_root = resolve_authorized_root(
            payload.project_root,
            allowlist=settings.verification_project_roots,
        )
    except ProjectNotAuthorizedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    all_criteria = await verification_service.get_criteria(
        db, task.id
    )
    checks = await verification_service.get_checks_for_run(
        db, task.id
    )
    # The snapshot records exactly what the run evaluates:
    # superseded criteria belong to history, not to this run.
    criteria = [
        criterion
        for criterion in all_criteria
        if criterion.status != "superseded"
    ]

    run = await verification_service.create_run(
        db, task=task, project_root=project_root
    )

    # Snapshot the exact evaluated checklist before evaluating
    # anything. All three writes commit once in finish_run, so a run
    # can never persist without its snapshot.
    await verification_service.save_snapshot(
        db, run=run, criteria=criteria, checks=checks
    )

    for check in checks:
        outcome = await evaluate_check(
            run_id=run.id,
            task_id=task.id,
            criterion_id=check.criterion_id,
            check_id=check.id,
            method=check.method,
            target_ref=check.target_ref,
            project_root=project_root,
        )
        await verification_service.save_result(
            db,
            run_id=run.id,
            task_id=task.id,
            criterion_id=check.criterion_id,
            check_id=check.id,
            status=outcome.status,
            message=outcome.message,
            evidence=outcome.evidence,
            source="backend_observed",
        )

    run = await verification_service.finish_run(db, run)
    return await _run_detail(db, task.id, run.id)


@router.get("/tasks/{task_id}/runs", response_model=list[RunResponse])
async def list_runs(
    task_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    runs = await verification_service.list_runs(db, task.id)
    summaries = []
    for run in runs:
        results = await verification_service.get_run_results(
            db, task.id, run.id
        )
        summaries.append(_run_summary(run, results))
    return summaries


@router.get(
    "/tasks/{task_id}/runs/{run_id}",
    response_model=RunDetailResponse,
)
async def get_run(
    task_id: int,
    run_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    run = await verification_service.get_run(db, task.id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return await _run_detail(db, task.id, run.id)


@router.post(
    "/tasks/{task_id}/runs/{run_id}/evaluations",
    response_model=EvaluationDetailResponse,
    status_code=201,
)
async def create_evaluation(
    task_id: int,
    run_id: int,
    payload: EvaluationCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Evaluate a run against its immutable checklist snapshot.

    Deterministic and LLM-free: uses only the run, its snapshot,
    that run's check results, and the selected registered policy.
    One evaluation per (run, policy version); reruns create new
    rows under a new policy, never rewrites.
    """
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    run = await verification_service.get_run(db, task.id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    policy_version = (
        payload.policy_version or EVALUATION_POLICY_VERSION
    )
    # Capture plain ids before evaluation: a rolled-back session
    # expires ORM state, so handlers below must not touch ORM
    # attributes after a failure.
    owner_task_id: int = task.id
    target_run_id: int = run.id
    try:
        report = await verification_service.evaluate_run(
            db,
            task=task,
            run_id=target_run_id,
            policy_version=policy_version,
        )
    except MissingSnapshotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except UnknownPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DuplicateEvaluationError as exc:
        existing = (
            await verification_service.get_evaluation_by_run_policy(
                db,
                task_id=owner_task_id,
                run_id=target_run_id,
                policy_version=policy_version,
            )
        )
        detail: str | dict = str(exc)
        if existing is not None:
            detail = {
                "message": (
                    "An evaluation already exists for this run "
                    "and policy version."
                ),
                "evaluation_id": existing.id,
            }
        raise HTTPException(status_code=409, detail=detail) from exc
    except EvidenceIntegrityError as exc:
        logger.exception(
            "Evidence integrity violation evaluating run %s: %s",
            target_run_id,
            exc,
        )
        raise HTTPException(
            status_code=500,
            detail=(
                "Evaluation failed due to inconsistent verification "
                "data. No evaluation was recorded."
            ),
        ) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _evaluation_detail(
        db, task.id, run.id, report["evaluation"].id
    )


@router.get(
    "/tasks/{task_id}/runs/{run_id}/evaluations",
    response_model=list[EvaluationResponse],
)
async def list_evaluations(
    task_id: int,
    run_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    run = await verification_service.get_run(db, task.id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return await verification_service.list_evaluations(
        db, task_id=task.id, run_id=run.id
    )


@router.get(
    "/tasks/{task_id}/runs/{run_id}/evaluations/{evaluation_id}",
    response_model=EvaluationDetailResponse,
)
async def get_evaluation(
    task_id: int,
    run_id: int,
    evaluation_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    task = await verification_service.get_task(db, task_id)
    _require_owner(task, current_user)
    return await _evaluation_detail(
        db, task.id, run_id, evaluation_id
    )


async def _evaluation_detail(
    db: AsyncSession,
    task_id: int,
    run_id: int,
    evaluation_id: int,
):
    evaluation = await verification_service.get_evaluation(
        db, task_id=task_id, run_id=run_id, evaluation_id=evaluation_id
    )
    if evaluation is None:
        raise HTTPException(
            status_code=404, detail="Evaluation not found"
        )
    rows = await verification_service.get_criterion_evaluations(
        db, task_id=task_id, evaluation_id=evaluation.id
    )
    return {
        "id": evaluation.id,
        "task_id": evaluation.task_id,
        "run_id": evaluation.run_id,
        "snapshot_id": evaluation.snapshot_id,
        "policy_version": evaluation.policy_version,
        "policy_snapshot": evaluation.policy_snapshot,
        "decision": evaluation.decision,
        "decision_reason": evaluation.decision_reason,
        "score": evaluation.score,
        "coverage": evaluation.coverage,
        "coverage_counts": evaluation.coverage_counts,
        "excluded_criteria": evaluation.excluded_criteria,
        "mandatory_summary": evaluation.mandatory_summary,
        "source_of_truth_entry_ids": evaluation.source_of_truth_entry_ids,
        "evaluated_at": evaluation.evaluated_at,
        "criterion_evaluations": rows,
    }


def _run_summary(run, results) -> dict:
    counts = {
        "total_checks": len(results),
        "passed_checks": 0,
        "failed_checks": 0,
        "blocked_checks": 0,
        "needs_human_review_checks": 0,
    }
    for result in results:
        if result.status == "pass":
            counts["passed_checks"] += 1
        elif result.status == "fail":
            counts["failed_checks"] += 1
        elif result.status == "blocked":
            counts["blocked_checks"] += 1
        elif result.status == "needs_human_review":
            counts["needs_human_review_checks"] += 1
    return {
        "id": run.id,
        "task_id": run.task_id,
        "user_id": run.user_id,
        "project_root": run.project_root,
        "status": run.status,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        **counts,
    }


async def _run_detail(db: AsyncSession, task_id: int, run_id: int):
    run = await verification_service.get_run(db, task_id, run_id)
    results = await verification_service.get_run_results(
        db, task_id, run.id
    )
    snapshot = await verification_service.get_snapshot(
        db, task_id, run.id
    )
    return {
        **_run_summary(run, results),
        "results": results,
        "snapshot": snapshot,
        "snapshot_available": snapshot is not None,
    }


async def _task_detail(db: AsyncSession, task_id: int):
    task = await verification_service.get_task(db, task_id)
    criteria = await verification_service.get_criteria(db, task_id)
    checks = await verification_service.get_checks(db, task_id)
    checks_by_criterion: dict[int, list] = {}
    for check in checks:
        checks_by_criterion.setdefault(check.criterion_id, []).append(
            check
        )
    return {
        "id": task.id,
        "user_id": task.user_id,
        "conversation_id": task.conversation_id,
        "title": task.title,
        "objective": task.objective,
        "constraints": task.constraints,
        "original_request": task.original_request,
        "task_type": task.task_type,
        "status": task.status,
        "created_at": task.created_at,
        "updated_at": task.updated_at,
        "criteria": [
            _criterion_detail(task, criterion, checks_by_criterion)
            for criterion in criteria
        ],
    }


def _criterion_detail(task, criterion, checks_by_criterion) -> dict:
    provenance_complete = (
        criterion.status == "approved"
        and criterion.approved_by_user_id is not None
        and criterion.approved_at is not None
        and bool(criterion.approval_basis)
    )
    checks = []
    for check in checks_by_criterion.get(criterion.id, []):
        check_provenance_complete = (
            check.approved_by_user_id is not None
            and check.approved_at is not None
            and bool(check.approval_basis)
        )
        checks.append(
            {
                "id": check.id,
                "task_id": check.task_id,
                "criterion_id": check.criterion_id,
                "description": check.description,
                "method": check.method,
                "target_ref": check.target_ref,
                "is_mandatory": check.is_mandatory,
                "weight": check.weight,
                "expected_result": check.expected_result,
                "evidence_required": check.evidence_required,
                "approved_by_user_id": check.approved_by_user_id,
                "approved_by_username": check.approved_by_username,
                "approved_at": check.approved_at,
                "approval_basis": check.approval_basis,
                "provenance_complete": check_provenance_complete,
                "created_at": check.created_at,
                "updated_at": check.updated_at,
            }
        )
    return {
        "id": criterion.id,
        "task_id": criterion.task_id,
        "description": criterion.description,
        "source_type": criterion.source_type,
        "source_ref": criterion.source_ref,
        "authority": criterion.authority,
        "is_mandatory": criterion.is_mandatory,
        "requirement_class": criterion.requirement_class,
        "weight": criterion.weight,
        "status": criterion.status,
        "approved_by_user_id": criterion.approved_by_user_id,
        "approved_by_username": criterion.approved_by_username,
        "approved_at": criterion.approved_at,
        "approval_basis": criterion.approval_basis,
        "provenance_complete": provenance_complete,
        # True only when a different user approved the owner's task;
        # owner self-approval is recorded accurately as False.
        "independent_review": (
            criterion.approved_by_user_id is not None
            and criterion.approved_by_user_id != task.user_id
        ),
        "superseded_by_criterion_id": (
            criterion.superseded_by_criterion_id
        ),
        "superseded_by_user_id": criterion.superseded_by_user_id,
        "superseded_by_username": criterion.superseded_by_username,
        "superseded_at": criterion.superseded_at,
        "supersede_reason": criterion.supersede_reason,
        "created_at": criterion.created_at,
        "updated_at": criterion.updated_at,
        "checks": checks,
    }


# Re-exported for OpenAPI schema completeness.
__all__ = [
    "router",
    "CriterionResponse",
]
