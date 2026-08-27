import os

import httpx

from dotenv import load_dotenv

from app.tools.base import BaseTool, ToolResult


load_dotenv()


class WebSearchTool(BaseTool):
    """
    Web search capability for DevActive.

    The tool is intentionally independent from the AI provider.

    DevActive decides WHEN web search is required.

    This class is responsible only for:
        1. receiving a search query
        2. contacting the configured search backend
        3. normalizing the results
        4. returning them to DevActive

    The reasoning system does not depend on a specific
    search provider.
    """

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def description(self) -> str:
        return (
            "Search the live web when current, recent, "
            "or externally verified information is required."
        )

    async def execute(self, query: str) -> ToolResult:
        """
        Execute a live web search.
        """

        if not query or not query.strip():
            return ToolResult(
                success=False,
                data=None,
                error="Search query cannot be empty.",
            )

        provider = os.getenv(
            "WEB_SEARCH_PROVIDER",
            "",
        ).lower()

        if not provider:
            return ToolResult(
                success=False,
                data=None,
                error=(
                    "WEB_SEARCH_PROVIDER is not configured. "
                    "Configure a search provider before using "
                    "the web_search tool."
                ),
            )

        try:
            if provider == "google":
                return await self._google_search(query)

            return ToolResult(
                success=False,
                data=None,
                error=(
                    f"Unsupported web search provider: {provider}"
                ),
            )

        except httpx.TimeoutException:
            return ToolResult(
                success=False,
                data=None,
                error="Web search request timed out.",
            )

        except httpx.HTTPError as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Web search HTTP error: {exc}",
            )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Web search failed: {exc}",
            )

    async def _google_search(self, query: str) -> ToolResult:
        """
        Google search backend.

        This method is deliberately isolated from the tool
        interface so the provider can be replaced later.
        """

        api_key = os.getenv("GOOGLE_SEARCH_API_KEY")
        search_engine_id = os.getenv("GOOGLE_SEARCH_ENGINE_ID")

        if not api_key:
            return ToolResult(
                success=False,
                data=None,
                error=(
                    "GOOGLE_SEARCH_API_KEY is not configured."
                ),
            )

        if not search_engine_id:
            return ToolResult(
                success=False,
                data=None,
                error=(
                    "GOOGLE_SEARCH_ENGINE_ID is not configured."
                ),
            )

        url = "https://www.googleapis.com/customsearch/v1"

        params = {
            "key": api_key,
            "cx": search_engine_id,
            "q": query,
            "num": 5,
        }

        async with httpx.AsyncClient(
            timeout=15.0
        ) as client:

            response = await client.get(
                url,
                params=params,
            )

            response.raise_for_status()

            payload = response.json()

        results = []

        for item in payload.get("items", []):
            results.append(
                {
                    "title": item.get("title"),
                    "url": item.get("link"),
                    "snippet": item.get("snippet"),
                }
            )

        if not results:
            return ToolResult(
                success=True,
                data=[],
                error=None,
            )

        return ToolResult(
            success=True,
            data={
                "query": query,
                "results": results,
            },
            error=None,
        )


web_search_tool = WebSearchTool()