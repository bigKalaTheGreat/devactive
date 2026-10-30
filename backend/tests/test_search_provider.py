"""Stage C — Live Internet Search tests.

Covers:
- provider configuration via settings
- Serper success, missing key, HTTP failures, timeouts, empty results
- orchestrator web vs coding distinction
- search-tool invocation and source attribution
- Baseten prompt injection
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
import httpx

from app.ai.orchestrator import orchestrator, Decision
from app.core.config import settings
from app.tools.search.base import SearchResult
from app.tools.search.factory import create_search_provider
from app.tools.search.google import GoogleSearchProvider
from app.tools.web_search import WebSearchTool


# -------------------------------------------------------------------
# Factory / config
# -------------------------------------------------------------------


def test_search_provider_config_defaults_to_serper(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "serper")
    provider = create_search_provider()
    assert provider.name == "google"  # Serper provider reports as google


def test_search_provider_config_searxng(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "searxng")
    provider = create_search_provider()
    assert provider.name == "searxng"


def test_search_provider_config_duckduckgo(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "duckduckgo")
    provider = create_search_provider()
    assert provider.name == "duckduckgo"


def test_search_provider_unsupported_raises(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "unknown")
    with pytest.raises(ValueError, match="Unsupported search provider"):
        create_search_provider()


def test_create_provider_explicit_arg_overrides_settings(monkeypatch):
    monkeypatch.setattr(settings, "search_provider", "searxng")
    provider = create_search_provider(provider_name="serper")
    assert provider.name == "google"


# -------------------------------------------------------------------
# Google/Serper provider
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_serper_success(monkeypatch):
    monkeypatch.setattr(settings, "serper_api_key", "fake-key")

    provider = GoogleSearchProvider(api_key="fake-key")

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "organic": [
            {"title": "England fixture", "link": "https://example.com/eng", "snippet": "England vs France this weekend"},
            {"title": "Other", "link": "https://example.com/other", "snippet": "snip"},
        ]
    }
    mock_response.raise_for_status = MagicMock()

    with patch("httpx.AsyncClient") as MockClient:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.post = AsyncMock(return_value=mock_response)
        MockClient.return_value = mock_client

        results = await provider.search("England fixture this weekend", max_results=2)

    assert len(results) == 2
    assert results[0].title == "England fixture"
    assert results[0].url == "https://example.com/eng"
    assert results[0].source == "google"


@pytest.mark.asyncio
async def test_serper_missing_api_key(monkeypatch):
    monkeypatch.setattr(settings, "serper_api_key", None)
    provider = GoogleSearchProvider(api_key=None)
    with pytest.raises(RuntimeError, match="SERPER_API_KEY is not configured"):
        await provider.search("test query")


@pytest.mark.asyncio
async def test_serper_empty_query_returns_empty(monkeypatch):
    monkeypatch.setattr(settings, "serper_api_key", "fake-key")
    provider = GoogleSearchProvider(api_key="fake-key")
    results = await provider.search("", max_results=5)
    assert results == []
    results = await provider.search("   ", max_results=5)
    assert results == []


@pytest.mark.asyncio
async def test_serper_401_rejected_key(monkeypatch):
    monkeypatch.setattr(settings, "serper_api_key", "bad-key")
    provider = GoogleSearchProvider(api_key="bad-key")

    mock_response = MagicMock()
    mock_response.status_code = 401
    error = httpx.HTTPStatusError("Unauthorized", request=MagicMock(), response=mock_response)

    with patch("httpx.AsyncClient") as MockClient:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.post = AsyncMock(side_effect=error)
        MockClient.return_value = mock_client

        with pytest.raises(RuntimeError, match="rejected the.*API key"):
            await provider.search("test")


@pytest.mark.asyncio
async def test_serper_timeout_handling(monkeypatch):
    monkeypatch.setattr(settings, "serper_api_key", "fake-key")
    provider = GoogleSearchProvider(api_key="fake-key")

    with patch("httpx.AsyncClient") as MockClient:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.post = AsyncMock(side_effect=httpx.ConnectTimeout("timeout"))
        MockClient.return_value = mock_client

        with pytest.raises(RuntimeError, match="Could not connect.*connection timeout"):
            await provider.search("test")


@pytest.mark.asyncio
async def test_serper_empty_results(monkeypatch):
    monkeypatch.setattr(settings, "serper_api_key", "fake-key")
    provider = GoogleSearchProvider(api_key="fake-key")
    mock_response = MagicMock()
    mock_response.json.return_value = {"organic": []}
    mock_response.raise_for_status = MagicMock()

    with patch("httpx.AsyncClient") as MockClient:
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client.post = AsyncMock(return_value=mock_response)
        MockClient.return_value = mock_client

        results = await provider.search("no results query")
        assert results == []


# -------------------------------------------------------------------
# WebSearchTool
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_web_search_tool_success():
    tool = WebSearchTool()
    mock_results = [
        SearchResult(title="T", url="https://example.com", snippet="snip", source="google")
    ]
    with patch.object(tool.provider, "search", new_callable=AsyncMock) as mock_search:
        mock_search.return_value = mock_results
        result = await tool.execute(query="England fixture")
        assert result.success is True
        assert len(result.data) == 1
        assert result.data[0]["url"] == "https://example.com"


@pytest.mark.asyncio
async def test_web_search_tool_empty_query():
    tool = WebSearchTool()
    result = await tool.execute(query="   ")
    assert result.success is False
    assert "cannot be empty" in result.error


@pytest.mark.asyncio
async def test_web_search_tool_provider_failure():
    tool = WebSearchTool()
    with patch.object(tool.provider, "search", new_callable=AsyncMock) as mock_search:
        mock_search.side_effect = RuntimeError("SERPER_API_KEY is not configured")
        result = await tool.execute(query="test")
        assert result.success is False
        assert "Search provider failed" in result.error
        assert "SERPER_API_KEY" in result.error


# -------------------------------------------------------------------
# Orchestrator — web vs coding
# -------------------------------------------------------------------


def test_orchestrator_triggers_web_search_for_fixture():
    decision = orchestrator.decide("Is it the England fixture this weekend?")
    assert decision.decision == Decision.WEB_SEARCH
    assert decision.tool_name == "web_search"


def test_orchestrator_triggers_web_search_for_current_info():
    for q in [
        "What is the latest news today?",
        "Current weather in London",
        "Recent stock prices",
        "What are the current fixtures?",
    ]:
        assert orchestrator.decide(q).decision == Decision.WEB_SEARCH, f"Failed for: {q}"


def test_orchestrator_no_web_search_for_coding():
    for q in [
        "Fix my Python bug",
        "Explain FastAPI dependency injection",
        "How does SQLAlchemy work?",
        "Write a React component",
        "Debug my project",
    ]:
        decision = orchestrator.decide(q)
        assert decision.decision != Decision.WEB_SEARCH, f"Should not trigger web search for: {q}"


# -------------------------------------------------------------------
# AIService — search injection and source attribution
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ai_service_injects_search_results_into_prompt(monkeypatch):
    from app.tools.executor import tool_executor
    from app.ai.service import AIService
    from app.tools.base import ToolResult

    # Mock tool_executor to return fake search results
    mock_tool_result = MagicMock()
    mock_tool_result.success = True
    mock_tool_result.data = [
        {"title": "England vs France", "url": "https://example.com/fixture", "snippet": "England plays France Saturday", "source": "google"}
    ]
    mock_tool_result.error = None
    mock_tool_result.tool_name = "web_search"

    async def fake_execute(tool_name, **kwargs):
        assert tool_name == "web_search"
        assert "England fixture" in kwargs.get("query", "")
        mock = MagicMock()
        mock.success = True
        mock.data = mock_tool_result.data
        mock.error = None
        mock.tool_name = "web_search"
        return mock

    monkeypatch.setattr(tool_executor, "execute", fake_execute)

    # Mock provider
    captured_prompt = {}

    class FakeProvider:
        async def generate(self, prompt: str):
            captured_prompt["prompt"] = prompt
            return "Mocked answer with source"

    monkeypatch.setattr(settings, "search_provider", "serper")
    monkeypatch.setattr(settings, "serper_api_key", "fake-key")
    # Use direct AIService with mocked provider
    service = AIService(provider_name="baseten")
    service.provider = FakeProvider()

    result = await service.generate_response("Is it the England fixture this weekend?")
    assert "Mocked answer" in result
    prompt = captured_prompt["prompt"]
    # Verify search results were injected
    assert "England vs France" in prompt or "example.com/fixture" in prompt
    assert "TOOL RESULTS" in prompt


@pytest.mark.asyncio
async def test_ai_service_handles_search_failure_gracefully(monkeypatch):
    from app.tools.executor import tool_executor

    mock_tool_result = MagicMock()
    mock_tool_result.success = False
    mock_tool_result.data = None
    mock_tool_result.error = "Search provider failed: SERPER_API_KEY is not configured"
    mock_tool_result.tool_name = "web_search"

    async def fake_execute(tool_name, **kwargs):
        mock = MagicMock()
        mock.success = False
        mock.data = None
        mock.error = "Search provider failed: SERPER_API_KEY is not configured"
        mock.tool_name = "web_search"
        return mock

    monkeypatch.setattr(tool_executor, "execute", fake_execute)

    captured_prompt = {}

    class FakeProvider:
        async def generate(self, prompt: str):
            captured_prompt["prompt"] = prompt
            return "I could not verify current fixtures because search failed."

    from app.ai.service import AIService

    service = AIService(provider_name="baseten")
    service.provider = FakeProvider()
    await service.generate_response("Is it the England fixture this weekend?")
    prompt = captured_prompt["prompt"]
    assert "Search provider failed" in prompt
    assert "STATUS: FAILED" in prompt


@pytest.mark.asyncio
async def test_ai_service_no_search_for_coding_question(monkeypatch):
    from app.tools.executor import tool_executor

    called = {"search": False}

    async def fake_execute(tool_name, **kwargs):
        called["search"] = True
        raise AssertionError("Web search should not be called for coding question")

    monkeypatch.setattr(tool_executor, "execute", fake_execute)

    class FakeProvider:
        async def generate(self, prompt: str):
            assert "No external tools were executed" in prompt
            return "Here is your Python fix"

    from app.ai.service import AIService

    service = AIService(provider_name="baseten")
    service.provider = FakeProvider()
    result = await service.generate_response("Fix my Python bug where login fails")
    assert not called["search"]
    assert "Python fix" in result
