import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.core.config import settings, validate_production_settings
from app.core.loader import configure_logging
from app.database.connection import engine
from app.api.routes.auth import router as auth_router
from app.api.routes import users
from app.api.routes import conversations
from app.api.routes import messages
from app.api.routes import experiences, knowledge
from app.api.routes import verification
from app.api.routes import agent_tasks, reviews
from app.api.routes import analyzer
from app.api.routes import analyzer_history
from app.api.routes import deliveries, devices, projects
from app.tools.loader import load_tools




configure_logging()

validate_production_settings(settings)


logger = logging.getLogger(__name__)


def _init_tools():
    try:
        load_tools()
        logger.info("ToolRegistry initialized")
    except Exception as exc:
        # Do not crash app if tool init fails (e.g., missing SERPER_API_KEY
        # will be handled gracefully at search time via ToolResult error).
        logger.warning(f"ToolRegistry init warning: {exc}")


_init_tools()

app = FastAPI(
    title=settings.app_name,
    version="0.1.0",
)

_cors_origins = [
    origin.strip()
    for origin in settings.cors_allowed_origins.split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(users.router)
app.include_router(conversations.router)
app.include_router(messages.router)
app.include_router(experiences.router)
app.include_router(knowledge.router)
app.include_router(verification.router)
app.include_router(agent_tasks.router)
app.include_router(analyzer.router)
app.include_router(analyzer_history.router)
app.include_router(reviews.router)
app.include_router(devices.router)
app.include_router(projects.router)
app.include_router(deliveries.router)



@app.get("/")
async def root():
    return {
        "name": settings.app_name,
        "version": "0.1.0",
        "status": "running",
    }


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "environment": settings.environment,
    }


@app.get("/health/db")
async def database_health():
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))

    return {
        "database": "connected"
    }


@app.get("/health/ollama")
async def ollama_health():
    """
    Check Ollama local reasoning availability.

    Reports whether Ollama is reachable and whether the configured
    model is installed. Never exposes secrets. Used for Phase 0
    local reasoning verification.
    """
    from app.ai.ollama import check_ollama_health

    status = await check_ollama_health()

    return {
        "available": status.available,
        "host": status.host,
        "model": status.model,
        "model_available": status.model_available,
        "models": status.models,
        "error": status.error,
        "status_code": status.status_code,
    }


@app.get("/health/ai")
async def ai_provider_health():
    """
    Report currently configured AI provider.

    Does not expose API keys. Shows provider name and,
    for local provider, delegates to Ollama health.
    """
    provider_name = settings.ai_provider

    result: dict = {
        "provider": provider_name,
    }

    if provider_name.lower() in ("local", "ollama"):
        from app.ai.ollama import check_ollama_health

        status = await check_ollama_health()
        result.update(
            {
                "ollama_available": status.available,
                "ollama_host": status.host,
                "ollama_model": status.model,
                "ollama_model_available": status.model_available,
                "ollama_models": status.models,
                "ollama_error": status.error,
            }
        )

    return result
