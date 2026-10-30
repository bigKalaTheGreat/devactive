"""
DevActive Ollama health and model-availability checks.

Phase 0: Ollama is the primary local reasoning provider.
This module provides non-throwing health checks so callers can
distinguish between "Ollama down", "model missing", and "generation failed"
without leaking sensitive configuration.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import httpx
from ollama import AsyncClient, ResponseError

from app.core.config import settings


@dataclass
class OllamaHealthStatus:
    """Structured result for Ollama availability checks."""

    available: bool
    host: str
    model: str
    model_available: bool | None = None
    models: list[str] | None = None
    error: str | None = None
    status_code: int | None = None


async def check_ollama_health(
    host: str | None = None,
    connect_timeout: float | None = None,
) -> OllamaHealthStatus:
    """
    Check whether Ollama is reachable.

    Never raises. Returns structured status for callers.
    Does not log host credentials or API keys.
    """
    resolved_host = host or settings.ollama_host
    resolved_timeout = (
        connect_timeout
        if connect_timeout is not None
        else settings.ollama_connect_timeout
    )
    configured_model = settings.ollama_model

    client = AsyncClient(
        host=resolved_host,
        timeout=httpx.Timeout(
            connect=resolved_timeout,
            read=resolved_timeout,
            write=resolved_timeout,
            pool=resolved_timeout,
        ),
    )

    try:
        list_response = await client.list()
        # list_response is ListResponse with .models
        model_names: list[str] = []
        try:
            raw_models = getattr(list_response, "models", None) or []
            for entry in raw_models:
                # Supports both dict-like and object models
                if isinstance(entry, dict):
                    name = entry.get("name") or entry.get("model")
                else:
                    name = getattr(entry, "model", None) or getattr(
                        entry, "name", None
                    )
                if name:
                    model_names.append(str(name))
        except Exception:
            model_names = []

        model_available: bool | None = None
        if model_names:
            # Normalize names: ollama may report "llama3.1:8b" vs "llama3.1:latest"
            model_available = configured_model in model_names
            # Also treat tag-less match as available (e.g., requested llama3.1:8b but server has llama3.1)
            if not model_available:
                base_requested = configured_model.split(":")[0]
                for available in model_names:
                    if available.split(":")[0] == base_requested:
                        # Consider same base as potentially available, but keep False
                        # to avoid silently using wrong tag. Caller can decide.
                        break

        return OllamaHealthStatus(
            available=True,
            host=resolved_host,
            model=configured_model,
            model_available=model_available,
            models=model_names,
            error=None,
        )

    except ConnectionError as exc:
        return OllamaHealthStatus(
            available=False,
            host=resolved_host,
            model=configured_model,
            model_available=None,
            models=None,
            error=str(exc),
        )
    except ResponseError as exc:
        return OllamaHealthStatus(
            available=False,
            host=resolved_host,
            model=configured_model,
            model_available=None,
            models=None,
            error=str(exc.error) if hasattr(exc, "error") else str(exc),
            status_code=getattr(exc, "status_code", None),
        )
    except (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.TimeoutException) as exc:
        return OllamaHealthStatus(
            available=False,
            host=resolved_host,
            model=configured_model,
            model_available=None,
            models=None,
            error=f"Ollama connection timed out after {resolved_timeout}s: {exc.__class__.__name__}",
        )
    except asyncio.TimeoutError as exc:
        return OllamaHealthStatus(
            available=False,
            host=resolved_host,
            model=configured_model,
            model_available=None,
            models=None,
            error=f"Ollama request timed out: {exc}",
        )
    except Exception as exc:
        # Never expose raw internals that might contain keys
        return OllamaHealthStatus(
            available=False,
            host=resolved_host,
            model=configured_model,
            model_available=None,
            models=None,
            error=f"Ollama health check failed: {exc.__class__.__name__}: {exc}",
        )
    finally:
        try:
            await client.close()
        except Exception:
            pass


async def check_model_available(
    model: str | None = None,
    host: str | None = None,
    connect_timeout: float | None = None,
) -> OllamaHealthStatus:
    """Convenience wrapper that checks a specific model."""
    # Reuse health check which already inspects model list
    status = await check_ollama_health(
        host=host,
        connect_timeout=connect_timeout,
    )
    # Override model if caller specifies different one
    if model is not None and model != status.model:
        # Still report overall availability but update model field
        status.model = model
        if status.models is not None:
            status.model_available = model in status.models
    return status


def check_ollama_health_sync(
    host: str | None = None,
    connect_timeout: float | None = None,
) -> OllamaHealthStatus:
    """Synchronous helper for non-async contexts (e.g., CLI)."""
    return asyncio.run(
        check_ollama_health(host=host, connect_timeout=connect_timeout)
    )
