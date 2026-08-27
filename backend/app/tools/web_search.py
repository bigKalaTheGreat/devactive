from app.tools.base import BaseTool, ToolResult
from app.tools.search.base import SearchProvider
from app.tools.search.google import GoogleSearchProvider


class WebSearchTool(BaseTool):
    """
    DevActive's web-search tool.

    The tool does not know how Google or any other search
    provider works.

    It only depends on the SearchProvider abstraction.
    """

    def __init__(self, provider: SearchProvider):
        self.provider = provider

    @property
    def name(self) -> str:
        return "web_search"

    @property
    def description(self) -> str:
        return (
            "Search the live web when current, recent, "
            "or externally verified information is required."
        )

    async def execute(
        self,
        query: str,
    ) -> ToolResult:
        """
        Execute a search through the configured provider.
        """

        if not query or not query.strip():
            return ToolResult(
                success=False,
                data=None,
                error="Search query cannot be empty.",
            )

        try:
            results = await self.provider.search(
                query=query.strip(),
                max_results=5,
            )

            return ToolResult(
                success=True,
                data=[
                    {
                        "title": result.title,
                        "url": result.url,
                        "snippet": result.snippet,
                        "source": result.source,
                    }
                    for result in results
                ],
            )

        except Exception as exc:
            return ToolResult(
                success=False,
                data=None,
                error=f"Search provider failed: {exc}",
            )


# -------------------------------------------------------------
# Active search provider
# -------------------------------------------------------------

google_search_provider = GoogleSearchProvider()


# -------------------------------------------------------------
# Registered DevActive web-search tool
# -------------------------------------------------------------

web_search_tool = WebSearchTool(
    provider=google_search_provider,
)