"""
BasetenProvider tests — mocked OpenAI-compatible client.

No real network calls; no API key required.
Verifies Pydantic-settings wiring, initialization, generation,
error handling, timeout handling, and response validation.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.ai.providers.baseten import BasetenProvider
from app.ai.service import AIService
from app.core.config import settings


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


def _make_openai_response(content: str):
    """Build minimal OpenAI ChatCompletion mock."""
    mock_message = MagicMock()
    mock_message.content = content
    mock_choice = MagicMock()
    mock_choice.message = mock_message
    mock_response = MagicMock()
    mock_response.choices = [mock_choice]
    return mock_response


def _make_openai_empty_response():
    mock_choice = MagicMock()
    mock_choice.message = MagicMock()
    mock_choice.message.content = None
    mock_response = MagicMock()
    mock_response.choices = [mock_choice]
    return mock_response


# -------------------------------------------------------------------
# Initialization — missing credentials
# -------------------------------------------------------------------


def test_baseten_provider_missing_key_raises(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", None)
    monkeypatch.setattr(settings, "baseten_model", "meta-models/muse-spark-open-1026")
    monkeypatch.setattr(settings, "baseten_base_url", "https://inference.baseten.co/v1")

    with pytest.raises(ValueError, match="BASETEN_API_KEY is not set"):
        BasetenProvider()

    # Empty string also treated as missing
    monkeypatch.setattr(settings, "baseten_api_key", "")
    with pytest.raises(ValueError, match="BASETEN_API_KEY is not set"):
        BasetenProvider()

    # Whitespace
    monkeypatch.setattr(settings, "baseten_api_key", "   ")
    with pytest.raises(ValueError, match="BASETEN_API_KEY is not set"):
        BasetenProvider()


def test_baseten_provider_init_uses_settings(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "test-key-123")
    monkeypatch.setattr(settings, "baseten_model", "meta-models/muse-spark-open-1026")
    monkeypatch.setattr(settings, "baseten_base_url", "https://inference.baseten.co/v1")
    monkeypatch.setattr(settings, "baseten_connect_timeout", 7.0)
    monkeypatch.setattr(settings, "baseten_generate_timeout", 77.0)

    provider = BasetenProvider()

    assert provider.api_key == "test-key-123"
    assert provider.model == "meta-models/muse-spark-open-1026"
    assert provider.base_url == "https://inference.baseten.co/v1"
    assert provider.connect_timeout == 7.0
    assert provider.generate_timeout == 77.0
    # Never store raw key in logs — health should not expose it
    health = asyncio.run(provider.health())
    assert "test-key-123" not in str(health)


def test_baseten_provider_init_explicit_args_override(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "from-settings")
    monkeypatch.setattr(settings, "baseten_model", "from-settings-model")
    monkeypatch.setattr(settings, "baseten_base_url", "https://from.settings/v1")

    provider = BasetenProvider(
        api_key="explicit-key",
        model="explicit-model",
        base_url="https://explicit.example/v1",
    )
    assert provider.api_key == "explicit-key"
    assert provider.model == "explicit-model"
    assert provider.base_url == "https://explicit.example/v1"


def test_baseten_provider_default_model_and_endpoint(monkeypatch):
    # Defaults per task spec
    monkeypatch.setattr(settings, "baseten_api_key", "dummy-key")
    # Do not monkeypatch model/base_url — check defaults from config
    # Re-create fresh settings default would be 1026 variant
    assert settings.baseten_model == "meta-models/muse-spark-open-1026"
    assert settings.baseten_base_url == "https://inference.baseten.co/v1"
    provider = BasetenProvider()
    assert provider.model == "meta-models/muse-spark-open-1026"
    assert provider.base_url == "https://inference.baseten.co/v1"


def test_baseten_provider_implements_interface():
    from app.ai.providers.base import AIProvider

    assert issubclass(BasetenProvider, AIProvider)
    # Don't need real key for interface check — mock settings
    from unittest.mock import patch

    with patch.object(settings, "baseten_api_key", "k"):
        p = BasetenProvider(api_key="k", model="m", base_url="https://example/v1")
        assert hasattr(p, "generate")
        assert hasattr(p, "health")
        assert hasattr(p, "close")


# -------------------------------------------------------------------
# Generation — success
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_baseten_generate_success(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    monkeypatch.setattr(settings, "baseten_model", "meta-models/muse-spark-open-1026")
    monkeypatch.setattr(settings, "baseten_base_url", "https://inference.baseten.co/v1")

    provider = BasetenProvider()
    provider.client.chat.completions.create = AsyncMock(
        return_value=_make_openai_response("Hello from Baseten")
    )

    result = await provider.generate("Say hello")
    assert result == "Hello from Baseten"

    # Verify correct model/messages passed
    call_kwargs = provider.client.chat.completions.create.call_args.kwargs
    assert call_kwargs["model"] == "meta-models/muse-spark-open-1026"
    assert call_kwargs["messages"][1]["content"] == "Say hello"
    assert call_kwargs["messages"][0]["role"] == "system"


@pytest.mark.asyncio
async def test_baseten_generate_empty_prompt_raises(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    provider.client.chat.completions.create = AsyncMock()

    with pytest.raises(ValueError, match="non-empty string"):
        await provider.generate("")

    with pytest.raises(ValueError, match="non-empty string"):
        await provider.generate("   ")


@pytest.mark.asyncio
async def test_baseten_generate_empty_response_raises(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    provider.client.chat.completions.create = AsyncMock(
        return_value=_make_openai_empty_response()
    )

    with pytest.raises(RuntimeError, match="empty content"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_baseten_generate_no_choices_raises(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    empty_resp = MagicMock()
    empty_resp.choices = []
    provider.client.chat.completions.create = AsyncMock(return_value=empty_resp)

    with pytest.raises(RuntimeError, match="empty response"):
        await provider.generate("hello")


# -------------------------------------------------------------------
# Error handling — authentication
# -------------------------------------------------------------------

class FakeAuthenticationError(Exception):
    pass
FakeAuthenticationError.__name__ = "AuthenticationError"
# Ensure class name matches exactly what provider checks
type.__setattr__(FakeAuthenticationError, "__name__", "AuthenticationError")  # type: ignore

class FakeRateLimitError(Exception):
    pass
type.__setattr__(FakeRateLimitError, "__name__", "RateLimitError")  # type: ignore

class FakeNotFoundError(Exception):
    pass
type.__setattr__(FakeNotFoundError, "__name__", "NotFoundError")  # type: ignore

class FakeAPIConnectionError(Exception):
    pass
type.__setattr__(FakeAPIConnectionError, "__name__", "APIConnectionError")  # type: ignore

class FakeAPIStatusError(Exception):
    def __init__(self, msg, status_code=500):
        super().__init__(msg)
        self.status_code = status_code
type.__setattr__(FakeAPIStatusError, "__name__", "APIStatusError")  # type: ignore

class FakeAPITimeoutError(Exception):
    pass
type.__setattr__(FakeAPITimeoutError, "__name__", "APITimeoutError")  # type: ignore


@pytest.mark.asyncio
async def test_baseten_authentication_error(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "bad-key")
    provider = BasetenProvider()

    err = FakeAuthenticationError("Incorrect API key")

    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(RuntimeError, match="authentication failed"):
        await provider.generate("hello")

    # Must not leak key in error
    try:
        await provider.generate("hello")
    except RuntimeError as exc:
        assert "bad-key" not in str(exc)
        assert "BASETEN_API_KEY" in str(exc)


@pytest.mark.asyncio
async def test_baseten_rate_limit_error(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    err = FakeRateLimitError("Too many requests")
    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(RuntimeError, match="rate limit"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_baseten_not_found_error(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider(model="missing-model")
    err = FakeNotFoundError("Model not found")
    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(RuntimeError, match="not found"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_baseten_connection_error(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    err = FakeAPIConnectionError("Failed to connect")
    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(RuntimeError, match="unavailable"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_baseten_api_status_error(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    err = FakeAPIStatusError("Internal Server Error", status_code=500)
    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(RuntimeError, match="request failed"):
        await provider.generate("hello")
    try:
        await provider.generate("hello")
    except RuntimeError as exc:
        assert "500" in str(exc)
        assert "fake-key" not in str(exc)


@pytest.mark.asyncio
async def test_baseten_timeout_error(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    monkeypatch.setattr(settings, "baseten_generate_timeout", 90.0)
    provider = BasetenProvider()

    err = FakeAPITimeoutError("Request timed out")
    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(TimeoutError, match="timed out after 90"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_baseten_httpx_timeout(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    provider.client.chat.completions.create = AsyncMock(
        side_effect=httpx.ReadTimeout("read timeout")
    )

    with pytest.raises(TimeoutError):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_baseten_asyncio_timeout(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key")
    provider = BasetenProvider()
    provider.client.chat.completions.create = AsyncMock(
        side_effect=asyncio.TimeoutError("timeout")
    )

    with pytest.raises(TimeoutError):
        await provider.generate("hello")


# -------------------------------------------------------------------
# Never expose API key in logs / errors
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_baseten_never_exposes_api_key(monkeypatch):
    secret = "sk-super-secret-12345"
    monkeypatch.setattr(settings, "baseten_api_key", secret)
    provider = BasetenProvider()

    # Simulate error that might include key in message (defensive)
    # Provider should not echo the key; health must not contain it
    err = RuntimeError("failed with some internal detail")
    provider.client.chat.completions.create = AsyncMock(side_effect=err)

    with pytest.raises(RuntimeError):
        await provider.generate("hello")

    health = await provider.health()
    assert secret not in str(health)
    assert secret not in str(health.values())
    # Error message itself should not contain the secret since we didn't inject it
    try:
        await provider.generate("hello")
    except RuntimeError as exc:
        assert secret not in str(exc)


# -------------------------------------------------------------------
# AIService still supports baseten
# -------------------------------------------------------------------


def test_ai_service_baseten_via_settings(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", "fake-key-123")
    monkeypatch.setattr(settings, "baseten_model", "meta-models/muse-spark-open-1026")
    monkeypatch.setattr(settings, "baseten_base_url", "https://inference.baseten.co/v1")
    service = AIService(provider_name="baseten")
    assert service.provider.__class__.__name__ == "BasetenProvider"
    assert service.provider.model == "meta-models/muse-spark-open-1026"


def test_ai_service_baseten_missing_key_raises(monkeypatch):
    monkeypatch.setattr(settings, "baseten_api_key", None)
    with pytest.raises(ValueError, match="BASETEN_API_KEY is not set"):
        AIService(provider_name="baseten")
