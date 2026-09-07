from app.tools.registry import tool_registry
from app.tools.web_search import WebSearchTool
from app.tools.project_intelligence import ProjectIntelligenceTool
from app.tools.project_read import ProjectReadTool
from app.tools.project_search import ProjectSearchTool
from app.tools.project_compare import ProjectCompareTool
from app.tools.syntax_validator import SyntaxValidatorTool


def load_tools() -> None:
    """
    Register all DevActive tools.
    """

    web_search_tool = WebSearchTool()

    tool_registry.register(
        web_search_tool
    )

    tool_registry.register(
        ProjectIntelligenceTool()
    )
    tool_registry.register(
    ProjectReadTool()
    )

    tool_registry.register(
        ProjectSearchTool()
    )

    tool_registry.register(
        ProjectCompareTool()
    )
    tool_registry.register(
        SyntaxValidatorTool()
    )