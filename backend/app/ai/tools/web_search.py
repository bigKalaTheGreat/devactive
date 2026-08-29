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

    This class is responsible for:
        1. receiving a search query
        2. cleaning the query
        3. contacting the configured search backend
        4. normalizing the results
        5. formatting results for the AI
        6. returning them to DevActive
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

    # =========================================================
    # QUERY CLEANING
    # =========================================================

    @staticmethod
    def clean_query(message: str) -> str:
        """
        Convert a natural-language request into a clean
        web-search query.
        """

        if not message:
            return ""

        query = message.strip()

        prefixes = (
            "search the web for ",
            "search web for ",
            "search for ",
            "search ",
            "find current information about ",
            "find information about ",
            "look up ",
            "look for ",
            "tell me the latest about ",
            "what is the latest about ",
            "what's the latest about ",
        )

        lowered = query.lower()

        for prefix in prefixes:
            if lowered.startswith(prefix):
                query = query[len(prefix):].strip()
                break

        if query.endswith("?"):
            query = query[:-1].strip()

        return query

    # =========================================================
    # TOOL EXECUTION
    # =========================================================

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

    # =========================================================
    # SEARCH COMPATIBILITY METHOD
    # =========================================================

    async def search(
        self,
        query: str,
    ) -> list[dict]:
        """
        Compatibility wrapper used by AgentExecutor.

        Returns a simple list of normalized search results.
        """

        result = await self.execute(query)

        if not result.success:
            raise RuntimeError(
                result.error or "Web search failed."
            )

        if not result.data:
            return []

        if isinstance(result.data, dict):
            return result.data.get(
                "results",
                [],
            )

        if isinstance(result.data, list):
            return result.data

        return []

    # =========================================================
    # RESULT FORMATTING
    # =========================================================

    @staticmethod
    def format_results(
        results: list[dict],
    ) -> str:
        """
        Format normalized search results into text that
        can be supplied to the AI provider.
        """

        if not results:
            return "No search results were found."

        formatted = []

        for index, result in enumerate(
            results,
            start=1,
        ):
            title = result.get(
                "title",
                "Untitled",
            )

            url = result.get(
                "url",
                "",
            )

            snippet = result.get(
                "snippet",
                "",
            )

            formatted.append(
                f"""Source {index}
Title: {title}
URL: {url}
Snippet: {snippet}
"""
            )

        return "\n".join(formatted)

    # =========================================================
    # GOOGLE SEARCH
    # =========================================================

    async def _google_search(
        self,
        query: str,
    ) -> ToolResult:
        """
        Google Custom Search backend.

        This method is deliberately isolated from the
        public tool interface so another provider can
        be added later.
        """

        api_key = os.getenv(
            "GOOGLE_SEARCH_API_KEY"
        )

        search_engine_id = os.getenv(
            "GOOGLE_SEARCH_ENGINE_ID"
        )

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

        url = (
            "https://www.googleapis.com/"
            "customsearch/v1"
        )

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

        for item in payload.get(
            "items",
            [],
        ):
            results.append(
                {
                    "title": item.get(
                        "title"
                    ),
                    "url": item.get(
                        "link"
                    ),
                    "snippet": item.get(
                        "snippet"
                    ),
                }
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