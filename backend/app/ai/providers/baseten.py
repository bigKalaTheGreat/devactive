"""
DevActive BasetenProvider — Baseten Muse Spark Open 1026 via OpenAI-compatible API.

Uses central Pydantic settings (app.core.config.settings) for all configuration.
Never logs or exposes API keys. All provider selection remains explicit;
no silent fallback is performed — see app.ai.service.AIService.

Phase 0: Baseten is an external assistance provider. Ollama remains the
primary local reasoning engine. This provider is activated only when
AI_PROVIDER=baseten and BASETEN_API_KEY is configured in backend/.env.
"""

from __future__ import annotations

import asyncio

import httpx

try:
    import openai
    from openai import AsyncOpenAI
except ImportError:  # pragma: no cover — openai is in requirements
    openai = None  # type: ignore[assignment]
    AsyncOpenAI = None  # type: ignore[assignment]

from app.ai.providers.base import AIProvider
from app.core.config import settings


class BasetenProvider(AIProvider):
    """Baseten provider for DevActive's external reasoning."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        connect_timeout: float | None = None,
        generate_timeout: float | None = None,
    ):
        # Resolve via settings (Pydantic loads backend/.env).
        # Explicit arguments take precedence for tests / overrides.
        resolved_key = (
            api_key if api_key is not None else settings.baseten_api_key
        )
        # Treat empty string as missing as well.
        if not resolved_key or not str(resolved_key).strip():
            raise ValueError(
                "BASETEN_API_KEY is not set. "
                "Set BASETEN_API_KEY in backend/.env to use AI_PROVIDER=baseten. "
                "See backend/.env.example for the required variables. "
                "Never commit the .env file."
            )

        self.api_key: str = str(resolved_key).strip()
        self.model: str = model or settings.baseten_model
        self.base_url: str = base_url or settings.baseten_base_url

        self.connect_timeout: float = (
            connect_timeout
            if connect_timeout is not None
            else float(settings.baseten_connect_timeout)
        )
        self.generate_timeout: float = (
            generate_timeout
            if generate_timeout is not None
            else float(settings.baseten_generate_timeout)
        )

        if AsyncOpenAI is None:
            raise ImportError(
                "openai package is required for BasetenProvider. "
                "Install with: pip install openai>=1.0"
            )

        # OpenAI client timeout uses httpx.Timeout; we map connect/read separately.
        self.client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
            timeout=httpx.Timeout(
                connect=self.connect_timeout,
                read=self.generate_timeout,
                write=self.generate_timeout,
                pool=self.connect_timeout,
            ),
            max_retries=0,  # Do not silently retry; surface errors explicitly.
        )

    async def generate(self, prompt: str) -> str:
        """
        Generate a response via Baseten's OpenAI-compatible endpoint.

        Raises:
            ValueError    — empty prompt
            RuntimeError  — authentication, connection, API error, or empty response
            TimeoutError  — generation exceeded BASENTEN_GENERATE_TIMEOUT
        """
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt must be a non-empty string.")

        try:
            response = await self.client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "You are DevActive, an expert software "
                            "engineering AI agent. Help developers "
                            "understand, analyse, and improve software."
                        ),
                    },
                    {
                        "role": "user",
                        "content": prompt,
                    },
                ],
            )
        except asyncio.TimeoutError as exc:
            raise TimeoutError(
                f"Baseten request timed out after {self.generate_timeout}s "
                f"for model '{self.model}'. "
                f"Consider increasing BASENTEN_GENERATE_TIMEOUT."
            ) from exc
        except Exception as exc:
            # OpenAI-specific error handling — inspect type without exposing key.
            # Use string matching on class name to avoid hard dependency on error hierarchy.
            exc_name = exc.__class__.__name__
            exc_msg = str(exc)

            # Timeout errors from openai / httpx
            if exc_name in (
                "APITimeoutError",
                "TimeoutError",
                "ReadTimeout",
                "ConnectTimeout",
            ) or isinstance(exc, (httpx.TimeoutException, httpx.ConnectTimeout, httpx.ReadTimeout)):
                raise TimeoutError(
                    f"Baseten request timed out after {self.generate_timeout}s "
                    f"for model '{self.model}' at {self.base_url}. "
                    f"Details: {exc_name}"
                ) from exc

            # Authentication errors — 401 / invalid key
            if exc_name in ("AuthenticationError", "PermissionDeniedError"):
                raise RuntimeError(
                    f"Baseten authentication failed for model '{self.model}'. "
                    f"Check BASETEN_API_KEY in backend/.env is correct and not expired."
                ) from exc

            # Rate limiting
            if exc_name == "RateLimitError":
                raise RuntimeError(
                    f"Baseten rate limit exceeded for model '{self.model}'. "
                    f"Please retry after a short delay. Details: {exc_msg}"
                ) from exc

            # Connection errors — DNS, refused, etc.
            if exc_name in ("APIConnectionError", "ConnectionError") or isinstance(
                exc, httpx.ConnectError
            ):
                raise RuntimeError(
                    f"Baseten unavailable at {self.base_url}. "
                    f"Check network connectivity and BASENTEN_BASE_URL. "
                    f"Details: {exc_name}"
                ) from exc

            # Not found — wrong model or endpoint
            if exc_name in ("NotFoundError",):
                raise RuntimeError(
                    f"Baseten model '{self.model}' not found at {self.base_url}. "
                    f"Verify BASENTEN_MODEL and BASENTEN_BASE_URL in backend/.env."
                ) from exc

            # Generic API status errors (4xx/5xx)
            if exc_name in (
                "APIStatusError",
                "APIError",
                "BadRequestError",
                "InternalServerError",
                "UnprocessableEntityError",
            ):
                status = getattr(exc, "status_code", None)
                # Sanitize message — never include api_key
                safe_msg = exc_msg
                # Defensive: ensure key not in message even if openai includes it
                if self.api_key and self.api_key in safe_msg:
                    safe_msg = safe_msg.replace(self.api_key, "***")
                suffix = f" (status {status})" if status else ""
                raise RuntimeError(
                    f"Baseten request failed for model '{self.model}'{suffix}: {safe_msg}"
                ) from exc

            # Fallback — preserve RuntimeError/ValueError/TimeoutError semantics
            if isinstance(exc, (RuntimeError, ValueError, TimeoutError)):
                raise
            raise RuntimeError(
                f"Baseten generation failed for model '{self.model}': "
                f"{exc_name}: {exc_msg}"
            ) from exc

        # Validate response shape
        try:
            if not response or not getattr(response, "choices", None):
                raise RuntimeError(
                    f"Baseten returned an empty response for model '{self.model}'."
                )

            choice = response.choices[0]
            # OpenAI response: choice.message.content
            message = getattr(choice, "message", None)
            content: str | None = None
            if message is not None:
                content = getattr(message, "content", None)
            # Fallback for dict-like
            if content is None and isinstance(choice, dict):
                content = choice.get("message", {}).get("content")

            if not isinstance(content, str) or not content.strip():
                raise RuntimeError(
                    f"Baseten returned an empty content for model '{self.model}'. "
                    f"Check model availability with BASETEN_MODEL={self.model}"
                )

            return content

        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(
                f"Baseten returned an invalid response for model '{self.model}': "
                f"{exc.__class__.__name__}: {exc}"
            ) from exc

    async def health(self) -> dict:
        """
        Return provider configuration health (no network call).

        Suitable for /health/ai inspection. Never exposes secrets.
        """
        return {
            "provider": "baseten",
            "model": self.model,
            "base_url": self.base_url,
            "configured": bool(self.api_key),
            "connect_timeout": self.connect_timeout,
            "generate_timeout": self.generate_timeout,
        }

    async def close(self) -> None:
        """Close underlying HTTP client."""
        try:
            await self.client.close()
        except Exception:
            pass
