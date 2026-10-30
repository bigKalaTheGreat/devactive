"""
Phase 0 — LocalProvider tests with mocked Ollama.

All Ollama network calls are mocked; no running server required.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.ai.providers.local import LocalProvider
from app.ai.service import AIService
from app.core.config import settings


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


class FakeGenerateResponse:
    def __init__(self, text: str):
        self.response = text


# -------------------------------------------------------------------
# LocalProvider.generate — success
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_generate_success(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")
    monkeypatch.setattr(settings, "ollama_connect_timeout", 5.0)
    monkeypatch.setattr(settings, "ollama_generate_timeout", 30.0)

    provider = LocalProvider()

    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(
        return_value=FakeGenerateResponse("Hello from Ollama")
    )
    provider._client = fake_client

    result = await provider.generate("Say hello")

    assert result == "Hello from Ollama"
    fake_client.generate.assert_awaited_once()
    call_kwargs = fake_client.generate.call_args.kwargs
    assert call_kwargs["model"] == "llama3.1:8b"
    assert call_kwargs["prompt"] == "Say hello"
    assert call_kwargs["stream"] is False


@pytest.mark.asyncio
async def test_local_provider_generate_dict_response(monkeypatch):
    # Some ollama versions may return dict-like
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "test-model")

    provider = LocalProvider()
    provider._client = AsyncMock()
    provider._client.generate = AsyncMock(return_value={"response": "dict response"})

    result = await provider.generate("prompt")
    assert result == "dict response"


@pytest.mark.asyncio
async def test_local_provider_generate_empty_prompt_raises(monkeypatch):
    provider = LocalProvider(host="http://localhost:11434", model="test")
    provider._client = AsyncMock()

    with pytest.raises(ValueError, match="non-empty string"):
        await provider.generate("")

    with pytest.raises(ValueError, match="non-empty string"):
        await provider.generate("   ")


# -------------------------------------------------------------------
# Error handling — Ollama unavailable
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_ollama_unavailable(monkeypatch):
    provider = LocalProvider(host="http://localhost:11434", model="llama3.1:8b")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(side_effect=ConnectionError("Failed to connect to Ollama. Please check that Ollama is downloaded, running and accessible. https://ollama.com/download"))
    provider._client = fake_client

    with pytest.raises(RuntimeError, match="Ollama unavailable"):
        await provider.generate("hello")

    # Must mention host but not leak secrets (no API key in message)
    try:
        await provider.generate("hello")
    except RuntimeError as exc:
        msg = str(exc)
        assert "http://localhost:11434" in msg
        assert "API_KEY" not in msg
        assert "GEMINI_API_KEY" not in msg


# -------------------------------------------------------------------
# Error handling — model not installed (404)
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_model_not_found_404(monkeypatch):
    from ollama import ResponseError

    provider = LocalProvider(host="http://localhost:11434", model="missing-model")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(
        side_effect=ResponseError("model 'missing-model' not found", status_code=404)
    )
    provider._client = fake_client

    with pytest.raises(RuntimeError, match="not found"):
        await provider.generate("hello")

    # Check actionable hint
    try:
        await provider.generate("hello")
    except RuntimeError as exc:
        assert "ollama pull missing-model" in str(exc)


@pytest.mark.asyncio
async def test_local_provider_model_not_found_message(monkeypatch):
    from ollama import ResponseError

    provider = LocalProvider(host="http://localhost:11434", model="my-model")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(
        side_effect=ResponseError("model my-model not found, try pulling it first")
    )
    provider._client = fake_client

    with pytest.raises(RuntimeError, match="not found"):
        await provider.generate("hello")


# -------------------------------------------------------------------
# Error handling — timeout
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_generation_timeout(monkeypatch):
    provider = LocalProvider(
        host="http://localhost:11434", model="llama3.1:8b", generate_timeout=120.0
    )
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(side_effect=httpx.ReadTimeout("read timeout"))
    provider._client = fake_client

    with pytest.raises(TimeoutError, match="timed out after 120"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_local_provider_connect_timeout(monkeypatch):
    provider = LocalProvider(host="http://localhost:11434", model="llama3.1:8b")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(side_effect=asyncio.TimeoutError("timeout"))
    provider._client = fake_client

    with pytest.raises(TimeoutError):
        await provider.generate("hello")


# -------------------------------------------------------------------
# Error handling — invalid / empty response
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_empty_response_raises(monkeypatch):
    provider = LocalProvider(host="http://localhost:11434", model="test")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(return_value=FakeGenerateResponse(""))
    provider._client = fake_client

    with pytest.raises(RuntimeError, match="empty response"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_local_provider_whitespace_response_raises(monkeypatch):
    provider = LocalProvider(host="http://localhost:11434", model="test")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(return_value=FakeGenerateResponse("   \n"))
    provider._client = fake_client

    with pytest.raises(RuntimeError, match="empty response"):
        await provider.generate("hello")


@pytest.mark.asyncio
async def test_local_provider_none_response_raises(monkeypatch):
    provider = LocalProvider(host="http://localhost:11434", model="test")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(return_value=FakeGenerateResponse(None))  # type: ignore
    provider._client = fake_client

    with pytest.raises(RuntimeError, match="empty response"):
        await provider.generate("hello")


# -------------------------------------------------------------------
# Provider preserves AIProvider interface
# -------------------------------------------------------------------


def test_local_provider_implements_interface():
    from app.ai.providers.base import AIProvider

    assert issubclass(LocalProvider, AIProvider)
    provider = LocalProvider(host="http://localhost:11434", model="test")
    assert hasattr(provider, "generate")
    assert hasattr(provider, "health")
    assert hasattr(provider, "close")


# -------------------------------------------------------------------
# AIService provider selection
# -------------------------------------------------------------------


def test_ai_service_default_is_local(monkeypatch):
    # Phase 0: default provider is local, but respect existing .env if set
    # We explicitly set to local to test default behavior
    monkeypatch.setattr(settings, "ai_provider", "local")
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "test-model")

    service = AIService(provider_name="local")
    assert service.provider.__class__.__name__ == "LocalProvider"


def test_ai_service_gemini_selection(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "gemini")
    # Gemini requires API key — mock env
    monkeypatch.setenv("GEMINI_API_KEY", "fake-key-for-test")
    service = AIService(provider_name="gemini")
    assert service.provider.__class__.__name__ == "GeminiProvider"


def test_ai_service_baseten_selection(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "baseten")
    monkeypatch.setattr(settings, "baseten_api_key", "fake-baseten-key")
    monkeypatch.setattr(settings, "baseten_model", "meta-models/muse-spark-open-1026")
    monkeypatch.setattr(settings, "baseten_base_url", "https://inference.baseten.co/v1")
    service = AIService(provider_name="baseten")
    assert service.provider.__class__.__name__ == "BasetenProvider"


def test_ai_service_unsupported_provider_raises(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "unknown_provider")
    with pytest.raises(ValueError, match="Unsupported AI provider"):
        AIService()


def test_ai_service_reload_provider(monkeypatch):
    monkeypatch.setattr(settings, "ai_provider", "local")
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "test-model")
    service = AIService(provider_name="local")
    assert service.provider.__class__.__name__ == "LocalProvider"

    monkeypatch.setenv("GEMINI_API_KEY", "fake-key")
    service.reload_provider(provider_name="gemini")
    assert service.provider.__class__.__name__ == "GeminiProvider"


def test_ai_service_uses_settings_not_os_getenv_directly(monkeypatch):
    # Ensure AIService reads from settings.ai_provider which is
    # populated from .env via pydantic, not hardcoded os.getenv("AI_PROVIDER","gemini")
    monkeypatch.setattr(settings, "ai_provider", "local")
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "test-model")
    service = AIService()
    assert service.provider.__class__.__name__ == "LocalProvider"


# -------------------------------------------------------------------
# Configurable timeouts & host
# -------------------------------------------------------------------


def test_local_provider_custom_timeouts(monkeypatch):
    provider = LocalProvider(
        host="http://custom:11434",
        model="custom-model",
        connect_timeout=5.0,
        generate_timeout=60.0,
        keep_alive="2m",
    )
    assert provider.host == "http://custom:11434"
    assert provider.model == "custom-model"
    assert provider.connect_timeout == 5.0
    assert provider.generate_timeout == 60.0
    assert provider.keep_alive == "2m"


def test_local_provider_reads_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://from-settings:11434")
    monkeypatch.setattr(settings, "ollama_model", "from-settings-model")
    monkeypatch.setattr(settings, "ollama_connect_timeout", 7.0)
    monkeypatch.setattr(settings, "ollama_generate_timeout", 77.0)
    monkeypatch.setattr(settings, "ollama_keep_alive", "10m")

    provider = LocalProvider()
    assert provider.host == "http://from-settings:11434"
    assert provider.model == "from-settings-model"
    assert provider.connect_timeout == 7.0
    assert provider.generate_timeout == 77.0
    assert provider.keep_alive == "10m"


# -------------------------------------------------------------------
# No silent fallback — ensure error propagates
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_does_not_silently_fallback(monkeypatch):
    """
    Phase 0 requirement: Do not silently fall back to external provider.
    Local failures must raise clearly, not return gemini/baseten result.
    """
    provider = LocalProvider(host="http://localhost:11434", model="test")
    fake_client = AsyncMock()
    fake_client.generate = AsyncMock(side_effect=ConnectionError("down"))
    provider._client = fake_client

    with pytest.raises(RuntimeError) as exc_info:
        await provider.generate("hello")

    # Error must be from LocalProvider, not silently succeeded
    assert "Ollama unavailable" in str(exc_info.value)
    assert fake_client.generate.await_count == 1
