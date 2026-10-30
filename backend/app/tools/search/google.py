import httpx

from app.core.config import settings
from app.tools.search.base import SearchProvider, SearchResult


class GoogleSearchProvider(SearchProvider):
    """
    Google Search provider backed by Serper.

    Serper is only the transport mechanism.

    The rest of DevActive depends on the SearchProvider
    abstraction, meaning this provider can later be replaced
    without changing the reasoning system.
    """

    SERPER_ENDPOINT = "https://google.serper.dev/search"

    def __init__(self, api_key: str | None = None):
        # Prefer explicit arg, fall back to settings (which reads backend/.env)
        self.api_key = api_key or settings.serper_api_key

    @property
    def name(self) -> str:
        return "google"

    async def search(
        self,
        query: str,
        max_results: int = 5,
    ) -> list[SearchResult]:
        """
        Search Google through Serper.

        Network failures are allowed to propagate to the
        WebSearchTool, which converts them into a standard
        ToolResult.
        """

        if not self.api_key or not str(self.api_key).strip():
            raise RuntimeError(
                "SERPER_API_KEY is not configured. Set SERPER_API_KEY in backend/.env "
                "and restart the backend. See backend/.env.example."
            )

        if not query or not query.strip():
            return []

        max_results = max(
            1,
            min(max_results, 10),
        )

        headers = {
            "X-API-KEY": self.api_key,
            "Content-Type": "application/json",
        }

        payload = {
            "q": query.strip(),
            "num": max_results,
        }

        timeout = httpx.Timeout(
            connect=10.0,
            read=20.0,
            write=10.0,
            pool=10.0,
        )

        try:
            async with httpx.AsyncClient(
                timeout=timeout
            ) as client:

                response = await client.post(
                    self.SERPER_ENDPOINT,
                    headers=headers,
                    json=payload,
                )

            response.raise_for_status()

        except httpx.ConnectTimeout as exc:
            raise RuntimeError(
                "Could not connect to the Google search "
                "provider before the connection timeout."
            ) from exc

        except httpx.ReadTimeout as exc:
            raise RuntimeError(
                "The Google search provider took too long "
                "to return a response."
            ) from exc

        except httpx.ConnectError as exc:
            raise RuntimeError(
                "Could not connect to the Google search provider."
            ) from exc

        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code

            if status == 401:
                raise RuntimeError(
                    "The Google search provider rejected the "
                    "API key."
                ) from exc

            if status == 403:
                raise RuntimeError(
                    "The Google search provider denied the request."
                ) from exc

            if status == 429:
                raise RuntimeError(
                    "The Google search provider rate limit "
                    "was exceeded."
                ) from exc

            raise RuntimeError(
                f"The Google search provider returned HTTP {status}."
            ) from exc

        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"Google search network error: {exc}"
            ) from exc

        try:
            data = response.json()
        except ValueError as exc:
            raise RuntimeError(
                "The Google search provider returned invalid JSON."
            ) from exc

        results: list[SearchResult] = []

        for item in data.get("organic", []):
            title = str(
                item.get("title", "")
            ).strip()

            url = str(
                item.get("link", "")
            ).strip()

            snippet = str(
                item.get("snippet", "")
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