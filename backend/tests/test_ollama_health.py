"""
Phase 0 — Ollama health/model availability tests (mocked).

No running Ollama required.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

from app.ai.ollama import check_ollama_health, check_model_available
from app.core.config import settings


class FakeModel:
    def __init__(self, name: str):
        self.model = name
        self.name = name


class FakeListResponse:
    def __init__(self, models):
        self.models = models


# -------------------------------------------------------------------
# Health — success
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ollama_health_success(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")
    monkeypatch.setattr(settings, "ollama_connect_timeout", 5.0)

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(
        return_value=FakeListResponse(
            [FakeModel("llama3.1:8b"), FakeModel("mistral:latest")]
        )
    )
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_ollama_health()

    assert status.available is True
    assert status.host == "http://localhost:11434"
    assert status.model == "llama3.1:8b"
    assert status.model_available is True
    assert "llama3.1:8b" in status.models
    assert status.error is None
    fake_client.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_ollama_health_dict_models(monkeypatch):
    # Ollama may return dicts
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(
        return_value=FakeListResponse(
            [{"name": "llama3.1:8b"}, {"model": "mistral:latest"}]
        )
    )
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_ollama_health()

    assert status.available is True
    assert status.model_available is True
    assert "llama3.1:8b" in status.models


@pytest.mark.asyncio
async def test_ollama_health_model_missing(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(
        return_value=FakeListResponse([FakeModel("mistral:latest")])
    )
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_ollama_health()

    assert status.available is True
    assert status.model_available is False
    assert "mistral:latest" in status.models


# -------------------------------------------------------------------
# Health — Ollama down
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ollama_health_connection_error(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(side_effect=ConnectionError("Failed to connect to Ollama. Please check that Ollama is downloaded, running and accessible. https://ollama.com/download"))
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_ollama_health()

    assert status.available is False
    assert status.error is not None
    assert "Failed to connect" in status.error
    assert status.models is None


@pytest.mark.asyncio
async def test_ollama_health_timeout(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")
    monkeypatch.setattr(settings, "ollama_connect_timeout", 2.0)

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(side_effect=httpx.ConnectTimeout("timeout"))
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_ollama_health()

    assert status.available is False
    assert "timed out" in status.error.lower()
    assert "2.0s" in status.error


@pytest.mark.asyncio
async def test_ollama_health_response_error(monkeypatch):
    from ollama import ResponseError

    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "test-model")

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(
        side_effect=ResponseError("internal server error", status_code=500)
    )
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_ollama_health()

    assert status.available is False
    assert status.status_code == 500
    assert "internal server error" in status.error


# -------------------------------------------------------------------
# check_model_available wrapper
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_check_model_available_specific(monkeypatch):
    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "default-model")

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(
        return_value=FakeListResponse([FakeModel("qwen2.5-coder:7b")])
    )
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        status = await check_model_available(model="qwen2.5-coder:7b")

    assert status.available is True
    assert status.model == "qwen2.5-coder:7b"
    assert status.model_available is True


# -------------------------------------------------------------------
# LocalProvider.health delegates to check_ollama_health
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_local_provider_health(monkeypatch):
    from app.ai.providers.local import LocalProvider

    monkeypatch.setattr(settings, "ollama_host", "http://localhost:11434")
    monkeypatch.setattr(settings, "ollama_model", "llama3.1:8b")
    monkeypatch.setattr(settings, "ollama_connect_timeout", 5.0)

    provider = LocalProvider()

    fake_client = AsyncMock()
    fake_client.list = AsyncMock(
        return_value=FakeListResponse([FakeModel("llama3.1:8b")])
    )
    fake_client.close = AsyncMock()

    with patch("app.ai.ollama.AsyncClient", return_value=fake_client):
        health = await provider.health()

    assert health["available"] is True
    assert health["model"] == "llama3.1:8b"
    assert health["host"] == "http://localhost:11434"
    assert health["model_available"] is True
