from app.tools.base import BaseTool, ToolResult
from app.tools.search.factory import create_search_provider


class WebSearchTool(BaseTool):
    """
    DevActive's web-search tool.

    The tool does not know which search engine is being used.

    The configured provider is created through the search-provider
    factory.
    """

    def __init__(self):
        self.provider = create_search_provider()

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


web_search_tool = WebSearchTool()