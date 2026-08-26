from __future__ import annotations

import base64
import re

from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse

import httpx


@dataclass
class SearchResult:
    title: str
    url: str
    snippet: str = ""


class SearchParser(HTMLParser):
    """Lightweight parser for DuckDuckGo search results."""

    def __init__(self):
        super().__init__()

        self.results: list[SearchResult] = []

        self.current_url: str | None = None
        self.current_title: list[str] = []
        self.current_snippet: list[str] = []

        self.in_title = False
        self.in_snippet = False

    def handle_starttag(self, tag: str, attrs):
        attributes = dict(attrs)

        classes = attributes.get("class", "")

        if tag == "a":
            href = attributes.get("href", "")

            if href.startswith("//"):
                href = "https:" + href

            if href.startswith(("http://", "https://")):
                self.current_url = href
                self.current_title = []

        if "result__a" in classes:
            self.in_title = True

        if "result__snippet" in classes:
            self.in_snippet = True

    def handle_endtag(self, tag: str):
        if tag == "a" and self.current_url:
            title = "".join(self.current_title).strip()

            if title:
                self.results.append(
                    SearchResult(
                        title=title,
                        url=self.current_url,
                    )
                )

            self.current_url = None
            self.current_title = []

        if tag in ("a", "div", "span"):
            self.in_title = False
            self.in_snippet = False

    def handle_data(self, data: str):
        if self.in_title:
            self.current_title.append(data)

        if self.in_snippet and self.results:
            self.results[-1].snippet += data


class WebSearchTool:
    """
    DevActive Web Search Tool.

    Responsibilities:

        1. Clean natural-language queries.
        2. Detect the most relevant topic.
        3. Preserve the user's actual search intent.
        4. Search DuckDuckGo.
        5. Fall back to Bing.
        6. Decode search-engine redirect URLs.
        7. Remove duplicate results.
        8. Rank results by relevance.
        9. Return structured sources.

    Web search is a retrieval mechanism.

    It is NOT limited to football.

    The user's actual question determines what is searched.
    """

    DUCKDUCKGO_URL = (
        "https://html.duckduckgo.com/html/"
    )

    BING_URL = (
        "https://www.bing.com/search"
    )

    USER_AGENT = (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    MAX_RESULTS = 5
    MAX_CANDIDATE_RESULTS = 20
    TIMEOUT = 15.0

    TOPIC_KEYWORDS = {
        "football": {
            "arsenal",
            "chelsea",
            "liverpool",
            "manchester united",
            "man united",
            "manchester city",
            "tottenham",
            "newcastle",
            "football",
            "soccer",
            "premier league",
            "champions league",
            "europa league",
            "conference league",
            "fa cup",
            "la liga",
            "serie a",
            "bundesliga",
            "fixtures",
            "fixture",
            "matches",
            "match",
            "transfer",
            "transfers",
            "signing",
            "signings",
            "manager",
            "coach",
            "player",
        },
        "crypto": {
            "bitcoin",
            "btc",
            "ethereum",
            "eth",
            "solana",
            "sol",
            "crypto",
            "cryptocurrency",
            "usdc",
            "usdt",
            "binance",
            "bybit",
            "blockchain",
            "wallet",
            "token",
        },
        "technology": {
            "python",
            "javascript",
            "typescript",
            "golang",
            "go language",
            "programming",
            "software",
            "github",
            "api",
            "database",
            "postgresql",
            "postgres",
            "fastapi",
            "sqlalchemy",
            "docker",
            "kubernetes",
            "linux",
            "ubuntu",
            "windows",
            "npm",
            "node",
            "react",
            "nextjs",
            "next.js",
            "alembic",
        },
        "finance": {
            "stock",
            "stocks",
            "share price",
            "shares",
            "exchange rate",
            "forex",
            "currency",
            "interest rate",
            "inflation",
            "market",
            "markets",
            "investment",
            "investing",
            "nasdaq",
            "dow jones",
            "s&p",
        },
        "weather": {
            "weather",
            "temperature",
            "rain",
            "forecast",
            "humidity",
            "storm",
            "wind",
        },
        "news": {
            "news",
            "breaking news",
            "latest news",
            "current events",
            "today",
            "recent",
        },
    }

    PREFERRED_DOMAINS = {
        "football": {
            "premierleague.com",
            "arsenal.com",
            "bbc.com",
            "bbc.co.uk",
            "espn.com",
            "skysports.com",
            "theguardian.com",
            "goal.com",
        },
        "crypto": {
            "coindesk.com",
            "cointelegraph.com",
            "reuters.com",
            "bloomberg.com",
            "coingecko.com",
            "coinmarketcap.com",
            "binance.com",
            "bybit.com",
        },
        "technology": {
            "github.com",
            "stackoverflow.com",
            "python.org",
            "docs.python.org",
            "developer.mozilla.org",
            "go.dev",
            "fastapi.tiangolo.com",
            "docs.docker.com",
            "postgresql.org",
            "docs.sqlalchemy.org",
        },
        "finance": {
            "reuters.com",
            "bloomberg.com",
            "investing.com",
            "finance.yahoo.com",
            "wsj.com",
            "cnbc.com",
        },
        "weather": {
            "weather.com",
            "accuweather.com",
            "bbc.com",
            "bbc.co.uk",
        },
        "news": {
            "reuters.com",
            "bbc.com",
            "bbc.co.uk",
            "apnews.com",
            "theguardian.com",
        },
    }

    def clean_query(
        self,
        query: str,
    ) -> str:
        """
        Clean natural-language instructions.

        Important search words such as:

            latest
            today
            current
            update
            fixtures
            transfer

        are preserved.
        """

        query = query.strip()

        if not query:
            return ""

        prefixes = (
            "what is ",
            "what are ",
            "who is ",
            "who are ",
            "where is ",
            "where are ",
            "when is ",
            "when are ",
            "tell me ",
            "give me ",
            "show me ",
            "find ",
            "search for ",
            "look up ",
        )

        lowered = query.lower()

        for prefix in prefixes:
            if lowered.startswith(prefix):
                query = query[len(prefix):].strip()
                break

        query = query.rstrip("?!.")

        return query.strip()

    def detect_topic(
        self,
        query: str,
    ) -> str | None:
        """
        Detect the most relevant topic.

        This is primarily used for ranking.

        It does NOT force unrelated words
        into the search query.
        """

        lowered = query.lower()

        best_topic = None
        best_score = 0

        for topic, keywords in self.TOPIC_KEYWORDS.items():
            score = 0

            for keyword in keywords:
                if keyword in lowered:
                    score += 1

            if score > best_score:
                best_score = score
                best_topic = topic

        return best_topic

    def extract_important_tokens(
        self,
        query: str,
    ) -> set[str]:
        """
        Extract meaningful tokens from the user's query.

        Common conversational words are ignored.

        Important domain words, names, technologies,
        products, organizations and current-information
        terms are preserved.
        """

        stop_words = {
            "what",
            "are",
            "is",
            "the",
            "a",
            "an",
            "on",
            "in",
            "of",
            "to",
            "for",
            "and",
            "or",
            "has",
            "have",
            "had",
            "been",
            "be",
            "this",
            "that",
            "these",
            "those",
            "me",
            "my",
            "you",
            "your",
            "can",
            "could",
            "would",
            "should",
            "please",
            "tell",
            "give",
            "show",
            "find",
            "latest",
            "update",
            "updates",
            "current",
            "recent",
            "information",
            "information",
            "about",
        }

        words = re.findall(
            r"[a-zA-Z0-9][a-zA-Z0-9'.+-]*",
            query.lower(),
        )

        return {
            word
            for word in words
            if len(word) > 2
            and word not in stop_words
        }

    def build_search_query(
        self,
        query: str,
    ) -> str:
        """
        Build a focused search query from the user's
        natural-language question.

        IMPORTANT:

        The search query is based on the user's actual
        question.

        We do NOT append:

            football fixtures
            programming
            cryptocurrency
            financial market
            weather forecast

        unless those words are actually relevant to
        the user's original question.
        """

        cleaned = self.clean_query(query)

        if not cleaned:
            return ""

        filler_patterns = [
            r"\bplease\b",
            r"\bcan you\b",
            r"\bcould you\b",
            r"\bwould you\b",
            r"\bi want to know\b",
            r"\bi would like to know\b",
            r"\bi need to know\b",
            r"\bi want you to\b",
            r"\bi need you to\b",
        ]

        for pattern in filler_patterns:
            cleaned = re.sub(
                pattern,
                " ",
                cleaned,
                flags=re.IGNORECASE,
            )

        cleaned = re.sub(
            r"\s+",
            " ",
            cleaned,
        ).strip()

        return cleaned

    async def search(
        self,
        query: str,
    ) -> list[SearchResult]:
        """
        Search the public web.
        """

        search_query = self.build_search_query(query)

        if not search_query:
            return []

        print(
            f"[WebSearchTool] Original query: {query}"
        )

        print(
            f"[WebSearchTool] Search query: "
            f"{search_query}"
        )

        topic = self.detect_topic(query)

        print(
            f"[WebSearchTool] Detected topic: "
            f"{topic or 'general'}"
        )

        results = await self._search_duckduckgo(
            search_query
        )

        print(
            f"[WebSearchTool] DuckDuckGo results: "
            f"{len(results)}"
        )

        if not results:
            print(
                "[WebSearchTool] "
                "DuckDuckGo returned no results. "
                "Trying Bing..."
            )

            results = await self._search_bing(
                search_query
            )

            print(
                f"[WebSearchTool] Bing results: "
                f"{len(results)}"
            )

        results = self._rank_results(
            results,
            query,
        )

        return results[:self.MAX_RESULTS]

    async def _search_duckduckgo(
        self,
        query: str,
    ) -> list[SearchResult]:

        try:
            async with httpx.AsyncClient(
                timeout=self.TIMEOUT,
                headers={
                    "User-Agent": self.USER_AGENT,
                    "Accept": "text/html",
                    "Accept-Language": "en-US,en;q=0.9",
                },
                follow_redirects=True,
            ) as client:

                response = await client.get(
                    self.DUCKDUCKGO_URL,
                    params={
                        "q": query,
                    },
                )

                print(
                    "[WebSearchTool] "
                    f"DuckDuckGo HTTP "
                    f"{response.status_code}"
                )

                if response.status_code != 200:
                    return []

                print(
                    "[WebSearchTool] "
                    f"DuckDuckGo response characters: "
                    f"{len(response.text)}"
                )

                results = self._parse_duckduckgo(
                    response.text
                )

                print(
                    "[WebSearchTool] "
                    f"DuckDuckGo parsed results: "
                    f"{len(results)}"
                )

                return results

        except httpx.TimeoutException:
            print(
                "[WebSearchTool] "
                "DuckDuckGo request timed out."
            )

            return []

        except httpx.HTTPError as exc:
            print(
                "[WebSearchTool] "
                f"DuckDuckGo error: {exc}"
            )

            return []

        except Exception as exc:
            print(
                "[WebSearchTool] "
                f"DuckDuckGo unexpected error: {exc}"
            )

            return []

    async def _search_bing(
        self,
        query: str,
    ) -> list[SearchResult]:

        try:
            async with httpx.AsyncClient(
                timeout=self.TIMEOUT,
                headers={
                    "User-Agent": self.USER_AGENT,
                    "Accept": "text/html",
                    "Accept-Language": "en-US,en;q=0.9",
                },
                follow_redirects=True,
            ) as client:

                response = await client.get(
                    self.BING_URL,
                    params={
                        "q": query,
                    },
                )

                print(
                    "[WebSearchTool] "
                    f"Bing HTTP "
                    f"{response.status_code}"
                )

                if response.status_code != 200:
                    return []

                print(
                    "[WebSearchTool] "
                    f"Bing response characters: "
                    f"{len(response.text)}"
                )

                results = self._parse_bing(
                    response.text
                )

                print(
                    "[WebSearchTool] "
                    f"Bing parsed results: "
                    f"{len(results)}"
                )

                return results

        except httpx.TimeoutException:
            print(
                "[WebSearchTool] "
                "Bing request timed out."
            )

            return []

        except httpx.HTTPError as exc:
            print(
                "[WebSearchTool] "
                f"Bing error: {exc}"
            )

            return []

        except Exception as exc:
            print(
                "[WebSearchTool] "
                f"Bing unexpected error: {exc}"
            )

            return []

    def _parse_duckduckgo(
        self,
        html: str,
    ) -> list[SearchResult]:

        parser = SearchParser()

        try:
            parser.feed(html)

        except Exception as exc:
            print(
                "[WebSearchTool] "
                f"DuckDuckGo parser error: {exc}"
            )

            return []

        return self._unique_results(
            parser.results
        )

    def _parse_bing(
        self,
        html: str,
    ) -> list[SearchResult]:
        """
        Parse Bing result pages.
        """

        class BingParser(HTMLParser):

            def __init__(self):
                super().__init__()

                self.results: list[
                    SearchResult
                ] = []

                self.current_url: str | None = None

                self.current_title: list[
                    str
                ] = []

                self.current_snippet: list[
                    str
                ] = []

                self.in_result = False
                self.in_heading = False
                self.in_snippet = False

            def handle_starttag(
                self,
                tag: str,
                attrs,
            ):
                attributes = dict(attrs)

                classes = attributes.get(
                    "class",
                    "",
                )

                if (
                    tag == "li"
                    and "b_algo" in classes
                ):
                    self.in_result = True

                    self.current_url = None

                    self.current_title = []

                    self.current_snippet = []

                if (
                    self.in_result
                    and tag == "a"
                ):
                    href = attributes.get(
                        "href",
                        "",
                    )

                    if href.startswith(
                        (
                            "http://",
                            "https://",
                        )
                    ):
                        self.current_url = href

                if (
                    self.in_result
                    and tag == "h2"
                ):
                    self.in_heading = True

                if (
                    self.in_result
                    and tag in (
                        "p",
                        "div",
                    )
                    and "b_caption" in classes
                ):
                    self.in_snippet = True

            def handle_endtag(
                self,
                tag: str,
            ):

                if (
                    tag == "h2"
                    and self.in_heading
                ):
                    self.in_heading = False

                if (
                    tag in (
                        "p",
                        "div",
                    )
                    and self.in_snippet
                ):
                    self.in_snippet = False

                if (
                    tag == "li"
                    and self.in_result
                ):

                    title = "".join(
                        self.current_title
                    ).strip()

                    snippet = "".join(
                        self.current_snippet
                    ).strip()

                    if (
                        self.current_url
                        and title
                    ):
                        self.results.append(
                            SearchResult(
                                title=title,
                                url=self.current_url,
                                snippet=snippet,
                            )
                        )

                    self.in_result = False
                    self.in_heading = False
                    self.in_snippet = False

                    self.current_url = None

                    self.current_title = []

                    self.current_snippet = []

            def handle_data(
                self,
                data: str,
            ):

                if self.in_heading:
                    self.current_title.append(
                        data
                    )

                if self.in_snippet:
                    self.current_snippet.append(
                        data
                    )

        parser = BingParser()

        try:
            parser.feed(html)

        except Exception as exc:
            print(
                "[WebSearchTool] "
                f"Bing parser error: {exc}"
            )

            return []

        return self._unique_results(
            parser.results
        )

    def _decode_bing_url(
        self,
        url: str,
    ) -> str:
        """
        Convert a Bing tracking URL into
        the real destination URL.
        """

        try:
            parsed = urlparse(url)

            hostname = parsed.netloc.lower()

            if not (
                hostname == "bing.com"
                or hostname.endswith(".bing.com")
            ):
                return url

            query = parse_qs(
                parsed.query
            )

            encoded = query.get(
                "u",
                [None],
            )[0]

            if not encoded:
                return url

            encoded = unquote(encoded)

            if encoded.startswith("a1"):
                encoded = encoded[2:]

            padding = "=" * (
                -len(encoded) % 4
            )

            decoded = (
                base64.urlsafe_b64decode(
                    encoded + padding
                )
                .decode(
                    "utf-8",
                    errors="ignore",
                )
            )

            if decoded.startswith(
                (
                    "http://",
                    "https://",
                )
            ):
                return decoded

        except Exception:
            pass

        return url

    def _decode_duckduckgo_url(
        self,
        url: str,
    ) -> str:
        """
        Convert a DuckDuckGo redirect URL
        into the actual destination URL.
        """

        try:
            if url.startswith("//"):
                url = "https:" + url

            parsed = urlparse(url)

            hostname = parsed.netloc.lower()

            if hostname not in (
                "duckduckgo.com",
                "www.duckduckgo.com",
            ):
                return url

            query = parse_qs(
                parsed.query
            )

            destination = query.get(
                "uddg",
                [None],
            )[0]

            if not destination:
                return url

            destination = unquote(
                destination
            )

            if destination.startswith(
                (
                    "http://",
                    "https://",
                )
            ):
                return destination

        except Exception:
            pass

        return url

    def _normalize_url(
        self,
        url: str,
    ) -> str:

        url = url.strip()

        if not url:
            return ""

        url = self._decode_duckduckgo_url(
            url
        )

        url = self._decode_bing_url(
            url
        )

        return url

    def _rank_results(
        self,
        results: list[SearchResult],
        query: str,
    ) -> list[SearchResult]:
        """
        Rank search results according to the actual
        user query.

        Topic-specific domains receive a bonus,
        but relevance to the user's actual words
        remains the primary factor.
        """

        topic = self.detect_topic(query)

        preferred_domains = (
            self.PREFERRED_DOMAINS.get(
                topic,
                set(),
            )
        )

        query_words = (
            self.extract_important_tokens(
                query
            )
        )

        scored: list[
            tuple[int, SearchResult]
        ] = []

        for result in results:

            title = result.title.lower()

            snippet = result.snippet.lower()

            url = result.url.lower()

            score = 0

            for word in query_words:

                if word in title:
                    score += 5

                if word in snippet:
                    score += 2

                if word in url:
                    score += 1

            hostname = urlparse(
                result.url
            ).netloc.lower()

            hostname = hostname.removeprefix(
                "www."
            )

            for domain in preferred_domains:

                if (
                    hostname == domain
                    or hostname.endswith(
                        "." + domain
                    )
                ):
                    score += 5
                    break

            scored.append(
                (
                    score,
                    result,
                )
            )

        scored.sort(
            key=lambda item: item[0],
            reverse=True,
        )

        return [
            result
            for _, result in scored
        ]

    def _unique_results(
        self,
        results: list[SearchResult],
    ) -> list[SearchResult]:
        """
        Normalize and remove duplicate URLs.
        """

        unique: list[
            SearchResult
        ] = []

        seen: set[str] = set()

        for result in results:

            url = self._normalize_url(
                result.url
            )

            if not url:
                continue

            if url in seen:
                continue

            seen.add(url)

            unique.append(
                SearchResult(
                    title=result.title.strip(),
                    url=url,
                    snippet=result.snippet.strip(),
                )
            )

            if (
                len(unique)
                >= self.MAX_CANDIDATE_RESULTS
            ):
                break

        return unique

    def format_results(
        self,
        results: list[SearchResult],
    ) -> str:
        """
        Format retrieved sources for the AI provider.
        """

        if not results:
            return (
                "No live web search results "
                "were retrieved."
            )

        formatted = []

        for index, result in enumerate(
            results,
            start=1,
        ):
            formatted.append(
                (
                    f"SOURCE {index}\n"
                    f"Title: {result.title}\n"
                    f"URL: {result.url}\n"
                    f"Snippet: {result.snippet}"
                )
            )

        return "\n\n".join(
            formatted
        )


web_search_tool = WebSearchTool()