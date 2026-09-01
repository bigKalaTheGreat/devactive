from app.tools.registry import tool_registry
from app.tools.web_search import WebSearchTool
from app.tools.search.factory import create_search_provider


def load_tools() -> None:
    """
    Register all DevActive tools.
    """

    search_provider = create_search_provider()

    web_search_tool = WebSearchTool(
        provider=search_provider,
    )

    tool_registry.register(
        web_search_tool
    )