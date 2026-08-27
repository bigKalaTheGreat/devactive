from app.tools.registry import tool_registry
from app.tools.web_search import web_search_tool


def load_tools() -> None:
    """
    Register all DevActive tools.
    """

    tool_registry.register(web_search_tool)