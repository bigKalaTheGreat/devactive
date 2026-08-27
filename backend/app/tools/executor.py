from dataclasses import dataclass
from typing import Any

from app.tools.registry import tool_registry
from app.tools.base import ToolResult


@dataclass
class ToolExecutionResult:
    """
    Standard result produced by DevActive's tool execution layer.
    """

    tool_name: str
    success: bool
    data: Any = None
    error: str | None = None


class ToolExecutor:
    """
    Executes DevActive tools through the central ToolRegistry.

    The executor does not know how individual tools work.

    It only knows how to:
        1. find a registered tool
        2. execute it
        3. normalize the result

    This keeps DevActive's reasoning system independent
    from individual tool implementations.
    """

    async def execute(
        self,
        tool_name: str,
        **kwargs,
    ) -> ToolExecutionResult:
        """
        Execute a registered tool.
        """

        tool = tool_registry.get(tool_name)

        if tool is None:
            return ToolExecutionResult(
                tool_name=tool_name,
                success=False,
                error=f"Tool '{tool_name}' is not registered.",
            )

        try:
            result: ToolResult = await tool_registry.execute(
                tool_name,
                **kwargs,
            )

        except Exception as exc:
            return ToolExecutionResult(
                tool_name=tool_name,
                success=False,
                error=str(exc),
            )

        return ToolExecutionResult(
            tool_name=tool_name,
            success=result.success,
            data=result.data,
            error=result.error,
        )

    def available_tools(self) -> list[dict]:
        """
        Return metadata for all currently registered tools.

        The reasoning layer can use this information to
        understand which capabilities DevActive currently has.
        """

        return tool_registry.describe_tools()


tool_executor = ToolExecutor()