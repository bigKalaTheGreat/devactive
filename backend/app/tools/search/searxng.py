import os

import httpx
from dotenv import load_dotenv

from app.tools.search.base import SearchProvider, SearchResult


load_dotenv()


class SearXNGSearchProvider(SearchProvider):
    """
    Free web-search provider backed by a SearXNG instance.

    The rest of DevActive only depends on SearchProvider,
    so the search backend can be replaced without changing
    the orchestrator, tool executor, RAG, memory, or AI provider.
    """

    DEFAULT_ENDPOINT = "https://search.sapti.me/search"

    def __init__(self):
        self.endpoint = os.getenv(
            "SEARXNG_URL",
            self.DEFAULT_ENDPOINT,
        ).rstrip("/")

    @property
    def name(self) -> str:
        return "searxng"

    async def search(
        self,
        query: str,
        max_results: int = 5,
    ) -> list[SearchResult]:
        """
        Search the web through SearXNG.
        """

        if not query or not query.strip():
            return []

        max_results = max(
            1,
            min(max_results, 10),
        )

        params = {
            "q": query.strip(),
            "format": "json",
            "language": "en",
        }

        async with httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
        ) as client:

            response = await client.get(
                f"{self.endpoint}/search",
                params=params,
                headers={
                    "Accept": "application/json",
                },
            )

        response.raise_for_status()

        payload = response.json()

        results: list[SearchResult] = []

        for item in payload.get("results", [])[:max_results]:
            title = item.get(
                "title",
                "",
            ).strip()

            url = item.get(
                "url",
                "",
            ).strip()

            snippet = item.get(
                "content",
                "",
            ).strip()

            if not url:
                continue

            results.append(
                SearchResult(
                    title=title,
                    url=url,
                    snippet=snippet,
                    source=self.name,
                )
            )

        return results