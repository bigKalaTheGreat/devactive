from abc import ABC, abstractmethod


class AIProvider(ABC):
    """Base interface for all DevActive AI providers."""

    @abstractmethod
    async def generate(self, prompt: str) -> str:
        """Generate a response from a prompt."""
        raise NotImplementedError