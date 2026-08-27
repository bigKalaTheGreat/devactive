import os

import httpx
from dotenv import load_dotenv

from app.tools.search.base import SearchProvider, SearchResult


load_dotenv()


class SearXNGSearchProvider(SearchProvider):
    """
    Free web-search provider backed by a SearXNG instance.

    DevActive depends only on SearchProvider, so the rest of
    the application does not care which search backend is used.
    """

    DEFAULT_URL = "https://search.sapti.me"

    def __init__(self):
        self.base_url = os.getenv(
            "SEARXNG_URL",
            self.DEFAULT_URL,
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

        try:
            async with httpx.AsyncClient(
                timeout=15.0,
                follow_redirects=True,
            ) as client:

                response = await client.get(
                    f"{self.base_url}/search",
                    params=params,
                    headers={
                        "Accept": "application/json",
                    },
                )

                response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise RuntimeError(
                "SearXNG search timed out."
            ) from exc

        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"SearXNG request failed: {exc}"
            ) from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "SearXNG returned an invalid JSON response."
            ) from exc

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