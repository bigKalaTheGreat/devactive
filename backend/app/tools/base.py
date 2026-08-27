from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class ToolResult:
    """
    Standard result returned by every DevActive tool.
    """

    success: bool
    data: Any
    error: str | None = None


class BaseTool(ABC):
    """
    Base interface for all DevActive tools.

    Every tool must provide:

    - a unique name
    - a description
    - an execute method
    """

    @property
    @abstractmethod
    def name(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def description(self) -> str:
        raise NotImplementedError

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult:
        raise NotImplementedError

    def metadata(self) -> dict:
        """
        Return tool metadata that can later be supplied
        to DevActive's reasoning model.
        """

        return {
            "name": self.name,
            "description": self.description,
        }