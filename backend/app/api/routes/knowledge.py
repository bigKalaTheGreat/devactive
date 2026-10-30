"""Phase 1 — Reusable Knowledge API."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.knowledge.schemas import (
    KnowledgeCreate,
    KnowledgeResponse,
    KnowledgeStatusUpdate,
    KnowledgeUpdate,
)
from app.knowledge.service import experience_service, knowledge_service
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/knowledge", tags=["Reusable Knowledge"])


@router.post("/", response_model=KnowledgeResponse, status_code=201)
async def create_knowledge(
    payload: KnowledgeCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        kn = await knowledge_service.create(
            db, created_by_user_id=current_user.id, data=payload.model_dump()
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return kn


@router.get("/", response_model=list[KnowledgeResponse])
async def list_knowledge(
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        items = await knowledge_service.list(
            db, status=status, category=category, limit=limit, offset=offset
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return items


@router.get("/{knowledge_id}", response_model=KnowledgeResponse)
async def get_knowledge(
    knowledge_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    kn = await knowledge_service.get(db, knowledge_id)
    if not kn:
        raise HTTPException(status_code=404, detail="Knowledge not found")
    return kn


@router.patch("/{knowledge_id}", response_model=KnowledgeResponse)
async def update_knowledge(
    knowledge_id: int,
    payload: KnowledgeUpdate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    kn = await knowledge_service.get(db, knowledge_id)
    if not kn:
        raise HTTPException(status_code=404, detail="Knowledge not found")
    # Only creator or any authenticated user can update general fields;
    # for Phase 1 allow any authenticated user to update active knowledge.
    try:
        updated = await knowledge_service.update(
            db, kn, payload.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return updated


@router.post("/{knowledge_id}/status", response_model=KnowledgeResponse)
async def transition_knowledge_status(
    knowledge_id: int,
    payload: KnowledgeStatusUpdate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    kn = await knowledge_service.get(db, knowledge_id)
    if not kn:
        raise HTTPException(status_code=404, detail="Knowledge not found")
    try:
        updated = await knowledge_service.transition_status(
            db, kn, payload.status, payload.evidence
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return updated


@router.post("/from-experience/{experience_id}", response_model=KnowledgeResponse, status_code=201)
async def create_knowledge_from_experience(
    experience_id: int,
    payload: KnowledgeCreate,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    exp = await experience_service.get(db, experience_id)
    if not exp:
        raise HTTPException(status_code=404, detail="Experience not found")
    if exp.user_id is not None and exp.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")
    try:
        kn = await knowledge_service.create_from_experience(
            db, exp, payload.model_dump(), created_by_user_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return kn
