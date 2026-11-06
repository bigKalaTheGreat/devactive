"""Stage 1 — Verification tasks, ground truth, and checklist API.

Thin handlers only: authentication, ownership, validation, and
response shaping. All business rules live in
``app.verification.service``.
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.verification.schemas import (
    ChecklistUpsert,
    CriterionResponse,
    TaskCreate,
    TaskDetailResponse,
    TaskResponse,
)
from app.verification.service import (
    FrozenCriterionError,
    verification_service,
)

router = APIRouter(prefix="/verification", tags=["Verification"])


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
            {
                "id": criterion.id,
                "task_id": criterion.task_id,
                "description": criterion.description,
                "source_type": criterion.source_type,
                "source_ref": criterion.source_ref,
                "authority": criterion.authority,
                "is_mandatory": criterion.is_mandatory,
                "status": criterion.status,
                "created_at": criterion.created_at,
                "updated_at": criterion.updated_at,
                "checks": [
                    check
                    for check in checks_by_criterion.get(
                        criterion.id, []
                    )
                ],
            }
            for criterion in criteria
        ],
    }


# Re-exported for OpenAPI schema completeness.
__all__ = [
    "router",
    "CriterionResponse",
]
