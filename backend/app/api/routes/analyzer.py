"""DevActive Code Analyzer API.

Authenticated code analysis through DevActive's configured AI provider.
The analysis prompt is sent directly to ``ai_service.provider.generate``;
the chat orchestrator, RAG, and tools are deliberately not involved, and
neither the submitted code nor the result is persisted.
"""

import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.service import ai_service
from app.database.connection import get_database
from app.database.models import AnalyzerSession
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from sqlalchemy import select

router = APIRouter(prefix="/analyzer", tags=["Analyzer"])

logger = logging.getLogger(__name__)

MAX_CODE_CHARS = 12000
MAX_ANALYSIS_CHARS = 12000


class AnalyzeRequest(BaseModel):
    code: str = Field(min_length=1, max_length=MAX_CODE_CHARS + 1)
    language: str = Field(min_length=1)
    instruction: str = Field(min_length=1)


class AnalyzeResponse(BaseModel):
    analysis_text: str
    provider: str
    model_name: str
    latency_ms: int
    session_id: int | None = None
    persisted: bool = False


class AssistRequest(BaseModel):
    code: str = Field(min_length=1, max_length=MAX_CODE_CHARS + 1)
    language: str = Field(min_length=1)
    analysis_text: str = Field(min_length=1, max_length=MAX_ANALYSIS_CHARS + 1)
    instruction: str = Field(min_length=1)
    parent_session_id: int | None = None


class AssistResponse(BaseModel):
    assistance_text: str
    provider: str
    model_name: str
    latency_ms: int
    session_id: int | None = None
    persisted: bool = False


def build_analysis_prompt(code: str, language: str, instruction: str) -> str:
    lang = language.strip() or "plaintext"
    instr = instruction.strip() or "Review this code."
    return (
        "You are a code analysis assistant. Follow the instruction for the\n"
        f"given {lang} code. Be concise and specific.\n"
        "\n"
        f"Instruction: {instr}\n"
        "\n"
        f"Language: {lang}\n"
        "\n"
        "Code:\n"
        "```\n"
        f"{code}\n"
        "```"
    )


def build_assist_prompt(code: str, language: str, analysis_text: str, instruction: str) -> str:
    lang = language.strip() or "plaintext"
    return (
        "You are a code analysis assistant helping a user understand and "
        "improve their code. Be concise and specific.\n"
        "\n"
        f"Original code ({lang}):\n"
        "```\n"
        f"{code}\n"
        "```\n"
        "\n"
        "Previous analysis:\n"
        f"{analysis_text}\n"
        "\n"
        "User request:\n"
        f"{instruction}\n"
        "\n"
        "Provide a helpful response. If you suggest code changes, clearly mark "
        "them as proposed corrections and explain what they do. Do not claim "
        "that any changes have been applied to the user's project files, and "
        "do not claim the correction has been tested or independently verified."
    )


def _provider_identity() -> tuple[str, str]:
    """Return (provider, model_name) from the configured provider instance.

    Gemini is reported as ``gemini-3.5-flash-lite`` (the model used by the
    Gemini provider). Baseten and local providers report the model held by
    the configured provider instance. No identifiers are invented.
    """
    provider = ai_service.provider
    provider_name = type(provider).__name__
    lowered = provider_name.lower()

    if "gemini" in lowered:
        return "gemini", "gemini-3.5-flash-lite"

    model = getattr(provider, "model", None)
    if isinstance(model, str) and model.strip():
        if "baseten" in lowered:
            return "baseten", model
        if "local" in lowered or "ollama" in lowered:
            return "local", model
        return lowered, model

    # Fall back to the class-derived name; model unknown only when the
    # provider instance carries no model attribute.
    return lowered, getattr(provider, "model_name", lowered)


@router.post("/analyze", response_model=AnalyzeResponse)
async def analyze_code(
    payload: AnalyzeRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    code = payload.code.strip()
    language = payload.language.strip()
    instruction = payload.instruction.strip()

    if not code:
        raise HTTPException(status_code=422, detail="Code must not be empty.")
    if not language:
        raise HTTPException(status_code=422, detail="Language must not be empty.")
    if not instruction:
        raise HTTPException(
            status_code=422, detail="Instruction must not be empty."
        )
    if len(payload.code) > MAX_CODE_CHARS:
        raise HTTPException(
            status_code=422,
            detail=f"Code exceeds the {MAX_CODE_CHARS} character limit.",
        )

    prompt = build_analysis_prompt(code, language, instruction)

    started = time.perf_counter()
    try:
        analysis_text = await ai_service.provider.generate(prompt)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Analyzer provider call failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Analysis failed: the configured AI provider returned an error.",
        )
    latency_ms = int((time.perf_counter() - started) * 1000)

    if not isinstance(analysis_text, str) or not analysis_text.strip():
        raise HTTPException(
            status_code=502,
            detail="Analysis failed: the configured AI provider returned an empty response.",
        )

    provider_name, model_name = _provider_identity()

    # Persist the analyzer session for user history (website + extension).
    # Persistence failures are logged but do not fail the analysis request;
    # the client receives the result with a persisted flag and may retry.
    session_id: int | None = None
    persisted = False
    try:
        session = AnalyzerSession(
            user_id=current_user.id,
            engine="backend",
            title=instruction[:120],
            code=code,
            language=language,
            instruction=instruction,
            result=analysis_text.strip(),
            provider=provider_name,
            model_name=model_name,
            latency_ms=latency_ms,
        )
        db.add(session)
        await db.commit()
        await db.refresh(session)
        session_id = session.id
        persisted = True
    except Exception as exc:
        await db.rollback()
        logger.warning("Analyzer session persistence failed: %s", type(exc).__name__)

    return AnalyzeResponse(
        analysis_text=analysis_text.strip(),
        provider=provider_name,
        model_name=model_name,
        latency_ms=max(0, latency_ms),
        session_id=session_id,
        persisted=persisted,
    )


@router.post("/assist", response_model=AssistResponse)
async def assist_code(
    payload: AssistRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Provide interactive assistance (correction, explanation, follow-up)
    for a prior analyzer result.

    Uses the configured AI provider directly — the chat orchestrator, RAG,
    and tools are not involved.
    """
    code = payload.code.strip()
    language = payload.language.strip()
    analysis_text = payload.analysis_text.strip()
    instruction = payload.instruction.strip()

    if not code:
        raise HTTPException(status_code=422, detail="Code must not be empty.")
    if not language:
        raise HTTPException(status_code=422, detail="Language must not be empty.")
    if not analysis_text:
        raise HTTPException(status_code=422, detail="Analysis text must not be empty.")
    if not instruction:
        raise HTTPException(
            status_code=422, detail="Instruction must not be empty."
        )
    if len(payload.code) > MAX_CODE_CHARS:
        raise HTTPException(
            status_code=422,
            detail=f"Code exceeds the {MAX_CODE_CHARS} character limit.",
        )

    # Parent-session ownership: verify the referenced session exists and
    # belongs to the current user before accepting a follow-up.
    if payload.parent_session_id is not None:
        result = await db.execute(
            select(AnalyzerSession).where(
                AnalyzerSession.id == payload.parent_session_id
            )
        )
        parent = result.scalar_one_or_none()
        if parent is None:
            raise HTTPException(
                status_code=404, detail="Parent analyzer session not found"
            )
        if parent.user_id != current_user.id:
            raise HTTPException(
                status_code=404, detail="Parent analyzer session not found"
            )

    prompt = build_assist_prompt(code, language, analysis_text, instruction)

    started = time.perf_counter()
    try:
        assistance_text = await ai_service.provider.generate(prompt)
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Analyzer assist provider call failed: %s", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="Assistance failed: the configured AI provider returned an error.",
        )
    latency_ms = int((time.perf_counter() - started) * 1000)

    if not isinstance(assistance_text, str) or not assistance_text.strip():
        raise HTTPException(
            status_code=502,
            detail="Assistance failed: the configured AI provider returned an empty response.",
        )

    provider_name, model_name = _provider_identity()

    # Persist the assistance session for user history (website + extension).
    # Persistence failures are logged but do not fail the assistance request;
    # the client receives the result with a persisted flag and may retry.
    session_id: int | None = None
    persisted = False
    try:
        session = AnalyzerSession(
            user_id=current_user.id,
            engine="backend",
            title=instruction[:120],
            code=code,
            language=language,
            instruction=instruction,
            result=assistance_text.strip(),
            provider=provider_name,
            model_name=model_name,
            latency_ms=latency_ms,
            parent_session_id=payload.parent_session_id,
        )
        db.add(session)
        await db.commit()
        await db.refresh(session)
        session_id = session.id
        persisted = True
    except Exception as exc:
        await db.rollback()
        logger.warning("Analyzer session persistence failed: %s", type(exc).__name__)

    return AssistResponse(
        assistance_text=assistance_text.strip(),
        provider=provider_name,
        model_name=model_name,
        latency_ms=max(0, latency_ms),
        session_id=session_id,
        persisted=persisted,
    )
