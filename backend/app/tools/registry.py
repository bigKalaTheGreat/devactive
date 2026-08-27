from app.tools.base import BaseTool


class ToolRegistry:
    """
    Central registry for DevActive tools.

    DevActive does not need to know every tool individually.

    Tools register themselves here and the reasoning system
    can inspect the available capabilities dynamically.
    """

    def __init__(self):
        self._tools: dict[str, BaseTool] = {}

    def register(self, tool: BaseTool) -> None:
        """
        Register a tool.
        """

        if tool.name in self._tools:
            raise ValueError(
                f"Tool '{tool.name}' is already registered."
            )

        self._tools[tool.name] = tool

    def get(self, name: str) -> BaseTool | None:
        """
        Retrieve a tool by name.
        """

        return self._tools.get(name)

    def list_tools(self) -> list[BaseTool]:
        """
        Return all registered tools.
        """

        return list(self._tools.values())

    def describe_tools(self) -> list[dict]:
        """
        Return metadata about all available tools.

        This is what the reasoning layer will eventually
        inspect when deciding which tool to use.
        """

        return [
            tool.metadata()
            for tool in self._tools.values()
        ]

    async def execute(
        self,
        name: str,
        **kwargs,
    ):
        """
        Execute a registered tool by name.
        """

        tool = self.get(name)

        if tool is None:
            raise ValueError(
                f"Tool '{name}' is not registered."
            )

        return await tool.execute(**kwargs)


tool_registry = ToolRegistry()