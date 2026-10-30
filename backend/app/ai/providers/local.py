"""
DevActive LocalProvider — Ollama-backed reasoning.

Phase 0: Makes Ollama the primary local inference engine.
Uses ollama.AsyncClient (httpx-based) with explicit timeouts.
Preserves AIProvider interface so AIService, AgentExecutor,
conversation summarization and CLI all reuse the same provider.

Safety: Never silently falls back. Every failure raises a clear
RuntimeError/TimeoutError with actionable message. Never logs
secrets. Supports configurable host, model, and timeouts.
"""

from __future__ import annotations

import asyncio

import httpx
from ollama import AsyncClient, ResponseError

from app.ai.providers.base import AIProvider
from app.core.config import settings


class LocalProvider(AIProvider):
    """
    Ollama-backed provider for DevActive's local reasoning.

    Environment / Settings:
        OLLAMA_HOST               (default: http://localhost:11434)
        OLLAMA_MODEL              (default: llama3.1:8b)
        OLLAMA_CONNECT_TIMEOUT    (default: 10s)
        OLLAMA_GENERATE_TIMEOUT   (default: 120s)
        OLLAMA_KEEP_ALIVE         (default: 5m, passed to Ollama)
    """

    def __init__(
        self,
        host: str | None = None,
        model: str | None = None,
        connect_timeout: float | None = None,
        generate_timeout: float | None = None,
        keep_alive: str | None = None,
    ):
        self.host: str = host or settings.ollama_host
        self.model: str = model or settings.ollama_model
        self.connect_timeout: float = (
            connect_timeout
            if connect_timeout is not None
            else float(settings.ollama_connect_timeout)
        )
        self.generate_timeout: float = (
            generate_timeout
            if generate_timeout is not None
            else float(settings.ollama_generate_timeout)
        )
        self.keep_alive: str = keep_alive or settings.ollama_keep_alive

        # httpx Timeout allows separate connect vs read timeouts.
        # For generate we need long read timeout.
        self._client = AsyncClient(
            host=self.host,
            timeout=httpx.Timeout(
                connect=self.connect_timeout,
                read=self.generate_timeout,
                write=self.generate_timeout,
                pool=self.connect_timeout,
            ),
        )

    async def generate(self, prompt: str) -> str:
        """
        Generate a response from the local model.

        Raises:
            RuntimeError  — Ollama unavailable, model missing, invalid response
            TimeoutError  — generation exceeded OLLAMA_GENERATE_TIMEOUT
            ValueError    — empty prompt
        """
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt must be a non-empty string.")

        try:
            response = await self._client.generate(
                model=self.model,
                prompt=prompt,
                stream=False,
                keep_alive=self.keep_alive,
            )
        except ConnectionError as exc:
            # Raised by ollama.AsyncClient when httpx.ConnectError occurs
            raise RuntimeError(
                f"Ollama unavailable at {self.host}. "
                f"Is Ollama running? Try: ollama serve  "
                f"Details: {exc}"
            ) from exc
        except ResponseError as exc:
            # Extract safe message; never include host internals beyond model name
            msg = getattr(exc, "error", str(exc))
            status = getattr(exc, "status_code", -1)
            msg_lower = str(msg).lower()

            if status == 404 or "model" in msg_lower and (
                "not found" in msg_lower or "not exist" in msg_lower or "missing" in msg_lower
            ):
                raise RuntimeError(
                    f"Ollama model '{self.model}' not found on {self.host}. "
                    f"Install it with: ollama pull {self.model}  "
                    f"Details: {msg} (status {status})"
                ) from exc

            # Generic response error (e.g., 500)
            raise RuntimeError(
                f"Ollama request failed for model '{self.model}': {msg} (status {status})"
            ) from exc
        except (
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.WriteTimeout,
            httpx.TimeoutException,
        ) as exc:
            raise TimeoutError(
                f"Ollama generation timed out after {self.generate_timeout}s "
                f"for model '{self.model}' at {self.host}. "
                f"Consider increasing OLLAMA_GENERATE_TIMEOUT. Details: {exc.__class__.__name__}"
            ) from exc
        except asyncio.TimeoutError as exc:
            raise TimeoutError(
                f"Ollama generation timed out after {self.generate_timeout}s "
                f"for model '{self.model}' at {self.host}. Details: {exc}"
            ) from exc
        except Exception as exc:
            # Preserve RuntimeError/ValueError/TimeoutError semantics
            if isinstance(exc, (RuntimeError, ValueError, TimeoutError)):
                raise
            raise RuntimeError(
                f"Ollama generation failed for model '{self.model}': "
                f"{exc.__class__.__name__}: {exc}"
            ) from exc

        # Validate response shape
        try:
            # ollama.GenerateResponse is a pydantic model with .response
            if hasattr(response, "response"):
                text = getattr(response, "response")
            elif isinstance(response, dict):
                text = response.get("response")
            else:
                text = str(response)
        except Exception as exc:
            raise RuntimeError(
                f"Ollama returned an invalid response type for model '{self.model}': "
                f"{exc.__class__.__name__}: {exc}"
            ) from exc

        if not isinstance(text, str) or not text.strip():
            raise RuntimeError(
                f"Ollama returned an empty response for model '{self.model}'. "
                f"Check model health with: ollama list  and  ollama show {self.model}"
            )

        return text

    async def health(self) -> dict:
        """
        Check Ollama and model availability.

        Returns dict with keys: available, host, model, model_available, models, error
        Never raises; suitable for /health/ollama endpoint.
        """
        from app.ai.ollama import check_ollama_health

        status = await check_ollama_health(
            host=self.host,
            connect_timeout=self.connect_timeout,
        )
        return {
            "available": status.available,
            "host": status.host,
            "model": status.model,
            "model_available": status.model_available,
            "models": status.models,
            "error": status.error,
            "status_code": status.status_code,
        }

    async def close(self) -> None:
        """Close underlying httpx client."""
        try:
            await self._client.close()
        except Exception:
            pass
