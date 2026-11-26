"""DevActive Analyzer history API.

Persistent analyzer sessions owned by the authenticated user.
Retrieval endpoints are server-side ownership-checked so a user can
never read another user's analyses. Sessions are retained indefinitely
(there is no automatic deletion limit).
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import AnalyzerSession, User
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/analyzer", tags=["Analyzer History"])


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
    parent_session_id: int | None
    created_at: str


@router.get("/sessions", response_model=list[AnalyzerSessionOut])
async def list_analyzer_sessions(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    result = await db.execute(
        select(AnalyzerSession)
        .where(AnalyzerSession.user_id == current_user.id)
        .order_by(AnalyzerSession.created_at.desc())
    )
    sessions = result.scalars().all()
    return [_session_out(s) for s in sessions]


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
        parent_session_id=s.parent_session_id,
        created_at=s.created_at.isoformat(),
    )
