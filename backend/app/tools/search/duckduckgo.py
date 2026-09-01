import httpx

from app.tools.search.base import SearchProvider, SearchResult


class DuckDuckGoSearchProvider(SearchProvider):
    """
    Free web-search provider using DuckDuckGo's HTML results.

    No API key is required.

    DevActive only depends on SearchProvider, so this provider
    can be swapped without changing the rest of the system.
    """

    ENDPOINT = "https://html.duckduckgo.com/html/"

    @property
    def name(self) -> str:
        return "duckduckgo"

    async def search(
        self,
        query: str,
        max_results: int = 5,
    ) -> list[SearchResult]:

        if not query or not query.strip():
            return []

        max_results = max(
            1,
            min(max_results, 10),
        )

        headers = {
            "User-Agent": (
                "Mozilla/5.0 "
                "(X11; Linux x86_64) "
                "AppleWebKit/537.36 "
                "(KHTML, like Gecko) "
                "Chrome/131.0 Safari/537.36"
            ),
            "Accept": "text/html",
        }

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=10.0,
                    read=20.0,
                    write=10.0,
                    pool=10.0,
                ),
                follow_redirects=True,
            ) as client:

                response = await client.post(
                    self.ENDPOINT,
                    data={
                        "q": query.strip(),
                    },
                    headers=headers,
                )

                response.raise_for_status()

        except httpx.TimeoutException as exc:
            raise RuntimeError(
                "DuckDuckGo search timed out."
            ) from exc

        except httpx.HTTPError as exc:
            raise RuntimeError(
                f"DuckDuckGo request failed: {exc}"
            ) from exc

        from html.parser import HTMLParser

        class ResultParser(HTMLParser):

            def __init__(self):
                super().__init__()

                self.results = []
                self.current = None
                self.in_title = False
                self.in_snippet = False

            def handle_starttag(
                self,
                tag,
                attrs,
            ):
                attributes = dict(attrs)

                classes = attributes.get(
                    "class",
                    "",
                )

                if (
                    tag == "a"
                    and "result__a" in classes
                ):
                    self.current = {
                        "title": "",
                        "url": "",
                        "snippet": "",
                    }

                    self.current["url"] = (
                        attributes.get(
                            "href",
                            "",
                        )
                    )

                    self.in_title = True

                elif (
                    self.current
                    and tag in {"a", "div"}
                    and (
                        "result__snippet"
                        in classes
                    )
                ):
                    self.in_snippet = True

            def handle_data(self, data):

                if not self.current:
                    return

                if self.in_title:
                    self.current["title"] += data

                elif self.in_snippet:
                    self.current["snippet"] += data

            def handle_endtag(self, tag):

                if tag == "a" and self.in_title:
                    self.in_title = False

                if (
                    self.current
                    and self.in_snippet
                    and tag in {"a", "div"}
                ):
                    self.in_snippet = False

                    if self.current["url"]:
                        self.results.append(
                            self.current
                        )

                        self.current = None

        parser = ResultParser()
        parser.feed(response.text)

        results = []

        for item in parser.results[:max_results]:

            title = item["title"].strip()
            url = item["url"].strip()
            snippet = item["snippet"].strip()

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