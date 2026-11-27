"""DevActive Analyzer history API.

Persistent analyzer sessions owned by the authenticated user.
Retrieval and deletion endpoints are server-side ownership-checked so a
user can never read or delete another user's analyses. Sessions are
retained indefinitely (there is no automatic deletion limit).
"""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import AnalyzerSession, User
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/analyzer", tags=["Analyzer History"])

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class AnalyzerSessionOut(BaseModel):
    id: int
    engine: str
    title: str | None
    code: str
    language: str
    instruction: str
    result: str
    provider: str | None
    model_name: str | None
    latency_ms: int | None
    inference_source: str | None
    parent_session_id: int | None
    created_at: str


class SessionListOut(BaseModel):
    items: list[AnalyzerSessionOut]
    total: int
    limit: int
    offset: int
    has_more: bool


class SessionCreateRequest(BaseModel):
    engine: str = Field(min_length=1, max_length=20)
    title: str | None = Field(default=None, max_length=255)
    code: str = Field(min_length=1)
    language: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    result: str = Field(min_length=1)
    provider: str | None = Field(default=None, max_length=100)
    model_name: str | None = Field(default=None, max_length=100)
    latency_ms: int | None = Field(default=None, ge=0)
    inference_source: str | None = Field(default=None, max_length=20)
    parent_session_id: int | None = None


class SessionDeleteResponse(BaseModel):
    ok: bool
    message: str


def _session_out(s: AnalyzerSession) -> AnalyzerSessionOut:
    return AnalyzerSessionOut(
        id=s.id,
        engine=s.engine,
        title=s.title,
        code=s.code,
        language=s.language,
        instruction=s.instruction,
        result=s.result,
        provider=s.provider,
        model_name=s.model_name,
        latency_ms=s.latency_ms,
        inference_source=s.inference_source,
        parent_session_id=s.parent_session_id,
        created_at=s.created_at.isoformat(),
    )


@router.get("/sessions", response_model=SessionListOut)
async def list_analyzer_sessions(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
    limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    offset: int = Query(0, ge=0),
):
    base = select(AnalyzerSession).where(AnalyzerSession.user_id == current_user.id)

    count_result = await db.execute(
        select(func.count()).select_from(base.subquery())
    )
    total = count_result.scalar_one()

    result = await db.execute(
        base.order_by(AnalyzerSession.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    sessions = result.scalars().all()

    return SessionListOut(
        items=[_session_out(s) for s in sessions],
        total=total,
        limit=limit,
        offset=offset,
        has_more=offset + len(sessions) < total,
    )


@router.get("/sessions/{session_id}", response_model=AnalyzerSessionOut)
async def get_analyzer_session(
    session_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    result = await db.execute(
        select(AnalyzerSession).where(
            AnalyzerSession.id == session_id,
            AnalyzerSession.user_id == current_user.id,
        )
    )
    session = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Analyzer session not found")
    return _session_out(session)


@router.post("/sessions", response_model=AnalyzerSessionOut, status_code=status.HTTP_201_CREATED)
async def create_analyzer_session(
    payload: SessionCreateRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    # Validate parent session ownership if provided.
    if payload.parent_session_id is not None:
        parent_result = await db.execute(
            select(AnalyzerSession).where(
                AnalyzerSession.id == payload.parent_session_id,
                AnalyzerSession.user_id == current_user.id,
            )
        )
        parent = parent_result.scalar_one_or_none()
        if parent is None:
            raise HTTPException(
                status_code=404, detail="Parent analyzer session not found"
            )

    session = AnalyzerSession(
        user_id=current_user.id,
        engine=payload.engine,
        title=payload.title,
        code=payload.code,
        language=payload.language,
        instruction=payload.instruction,
        result=payload.result,
        provider=payload.provider,
        model_name=payload.model_name,
        latency_ms=payload.latency_ms,
        inference_source=payload.inference_source,
        parent_session_id=payload.parent_session_id,
    )
    db.add(session)
    try:
        await db.commit()
        await db.refresh(session)
    except Exception:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Session could not be saved.",
        )
    return _session_out(session)


@router.delete("/sessions/{session_id}", response_model=SessionDeleteResponse)
async def delete_analyzer_session(
    session_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    result = await db.execute(
        select(AnalyzerSession).where(
            AnalyzerSession.id == session_id,
            AnalyzerSession.user_id == current_user.id,
        )
    )
    session = result.scalar_one_or_none()
    if session is None:
        raise HTTPException(status_code=404, detail="Analyzer session not found")

    try:
        await db.delete(session)
        await db.commit()
    except Exception:
        await db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Session could not be deleted.",
        )

    return SessionDeleteResponse(ok=True, message="Session deleted.")
