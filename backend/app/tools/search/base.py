from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class SearchResult:
    """
    A normalized search result.

    Every search provider must return this same structure.
    DevActive's reasoning system therefore does not need to
    understand how a particular search engine works.
    """

    title: str
    url: str
    snippet: str
    source: str


class SearchProvider(ABC):
    """
    Abstract interface for live web search providers.

    DevActive depends on this interface rather than directly
    depending on Google, Bing, DuckDuckGo, or another provider.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Return the provider name."""
        raise NotImplementedError

    @abstractmethod
    async def search(
        self,
        query: str,
        max_results: int = 5,
    ) -> list[SearchResult]:
        """
        Search the web and return normalized results.
        """
        raise NotImplementedError