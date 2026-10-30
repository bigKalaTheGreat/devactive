"""Phase 1 — Engineering Experiences API."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import EngineeringExperience
from app.knowledge.schemas import (
    AttemptCreate,
    AttemptResponse,
    ExperienceCreate,
    ExperienceResponse,
    ExperienceStatusUpdate,
    ExperienceUpdate,
)
from app.knowledge.service import experience_service
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/experiences", tags=["Engineering Experiences"])


@router.post("/", response_model=ExperienceResponse, status_code=201)
async def create_experience(
    payload: ExperienceCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        exp = await experience_service.create(
            db, user_id=current_user.id, data=payload.model_dump()
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return exp


@router.get("/", response_model=list[ExperienceResponse])
async def list_experiences(
    status: str | None = Query(default=None),
    project_name: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        items = await experience_service.list(
            db,
            user_id=current_user.id,
            status=status,
            project_name=project_name,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return items


@router.get("/{experience_id}", response_model=ExperienceResponse)
async def get_experience(
    experience_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    exp = await experience_service.get(db, experience_id)
    if not exp:
        raise HTTPException(status_code=404, detail="Experience not found")
    if exp.user_id is not None and exp.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    return exp


@router.patch("/{experience_id}", response_model=ExperienceResponse)
async def update_experience(
    experience_id: int,
    payload: ExperienceUpdate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    exp = await experience_service.get(db, experience_id)
    if not exp:
        raise HTTPException(status_code=404, detail="Experience not found")
    if exp.user_id is not None and exp.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    try:
        updated = await experience_service.update(
            db, exp, payload.model_dump(exclude_unset=True)
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return updated


@router.post("/{experience_id}/status", response_model=ExperienceResponse)
async def transition_experience_status(
    experience_id: int,
    payload: ExperienceStatusUpdate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    exp = await experience_service.get(db, experience_id)
    if not exp:
        raise HTTPException(status_code=404, detail="Experience not found")
    if exp.user_id is not None and exp.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    try:
        updated = await experience_service.transition_status(
            db, exp, payload.status, payload.evidence
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return updated


@router.post("/{experience_id}/attempts", response_model=AttemptResponse, status_code=201)
async def record_attempt(
    experience_id: int,
    payload: AttemptCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    exp = await experience_service.get(db, experience_id)
    if not exp:
        raise HTTPException(status_code=404, detail="Experience not found")
    if exp.user_id is not None and exp.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    try:
        attempt = await experience_service.record_attempt(
            db, exp, payload.model_dump()
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return attempt


@router.get("/{experience_id}/attempts", response_model=list[AttemptResponse])
async def list_attempts(
    experience_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    exp = await experience_service.get(db, experience_id)
    if not exp:
        raise HTTPException(status_code=404, detail="Experience not found")
    if exp.user_id is not None and exp.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    attempts = await experience_service.list_attempts(db, experience_id)
    return attempts
