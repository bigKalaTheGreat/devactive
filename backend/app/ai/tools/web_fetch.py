from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urlparse

import httpx


@dataclass
class WebPage:
    url: str
    title: str
    content: str


class PageParser(HTMLParser):
    """Extract readable text from an HTML page."""

    SKIP_TAGS = {
        "script",
        "style",
        "noscript",
        "svg",
        "canvas",
        "iframe",
        "nav",
        "footer",
        "header",
        "form",
    }

    TITLE_TAG = "title"

    def __init__(self):
        super().__init__()

        self.title_parts: list[str] = []
        self.text_parts: list[str] = []

        self.in_title = False
        self.skip_depth = 0

    def handle_starttag(self, tag: str, attrs):
        tag = tag.lower()

        if tag == self.TITLE_TAG:
            self.in_title = True

        if tag in self.SKIP_TAGS:
            self.skip_depth += 1

    def handle_endtag(self, tag: str):
        tag = tag.lower()

        if tag == self.TITLE_TAG:
            self.in_title = False

        if tag in self.SKIP_TAGS and self.skip_depth > 0:
            self.skip_depth -= 1

    def handle_data(self, data: str):
        text = data.strip()

        if not text:
            return

        if self.in_title:
            self.title_parts.append(text)
            return

        if self.skip_depth > 0:
            return

        self.text_parts.append(text)


class WebFetchTool:
    """
    DevActive Web Fetch Tool.

    Responsibilities:

        1. Fetch a web page.
        2. Follow redirects.
        3. Extract the page title.
        4. Remove unnecessary HTML elements.
        5. Extract readable text.
        6. Normalize whitespace.
        7. Detect dynamically rendered pages.
        8. Limit excessive page content.

    Web fetching is an infrastructure capability.
    """

    TIMEOUT = 15.0

    MAX_CONTENT_LENGTH = 12000

    MIN_CONTENT_LENGTH = 200

    USER_AGENT = (
        "Mozilla/5.0 (X11; Linux x86_64) "
        "AppleWebKit/537.36 "
        "(KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    )

    async def fetch(
        self,
        url: str,
    ) -> WebPage | None:
        """Fetch and extract readable content from a URL."""

        url = self._clean_url(url)

        if not url:
            print("[WebFetchTool] Empty URL.")
            return None

        if not self._is_http_url(url):
            print("[WebFetchTool] Invalid HTTP URL.")
            return None

        print(f"[WebFetchTool] Fetching: {url}")

        try:
            async with httpx.AsyncClient(
                timeout=self.TIMEOUT,
                headers={
                    "User-Agent": self.USER_AGENT,
                    "Accept": (
                        "text/html,"
                        "application/xhtml+xml,"
                        "application/json"
                    ),
                    "Accept-Language": "en-US,en;q=0.9",
                },
                follow_redirects=True,
            ) as client:

                response = await client.get(url)

                print(
                    "[WebFetchTool] "
                    f"HTTP status: {response.status_code}"
                )

                if response.status_code != 200:
                    print(
                        "[WebFetchTool] "
                        f"Request failed with status "
                        f"{response.status_code}."
                    )
                    return None

                content_type = response.headers.get(
                    "content-type",
                    "",
                ).lower()

                print(
                    "[WebFetchTool] "
                    f"Content-Type: {content_type}"
                )

                if (
                    "text/html" not in content_type
                    and "application/xhtml" not in content_type
                ):
                    print(
                        "[WebFetchTool] "
                        f"Unsupported content type: {content_type}"
                    )
                    return None

                final_url = str(response.url)

                page = self._parse_html(
                    response.text,
                    final_url,
                )

                if not page:
                    print(
                        "[WebFetchTool] "
                        "Could not extract page content."
                    )
                    return None

                print(
                    "[WebFetchTool] "
                    f"Extracted characters: "
                    f"{len(page.content)}"
                )

                return page

        except httpx.TimeoutException:
            print(
                "[WebFetchTool] "
                "Request timed out."
            )
            return None

        except httpx.HTTPError as exc:
            print(
                "[WebFetchTool] "
                f"HTTP error: {exc}"
            )
            return None

        except Exception as exc:
            print(
                "[WebFetchTool] "
                f"Unexpected error: {exc}"
            )
            return None

    def _parse_html(
        self,
        html: str,
        url: str,
    ) -> WebPage | None:
        """Parse HTML into readable page content."""

        parser = PageParser()

        try:
            parser.feed(html)
        except Exception as exc:
            print(
                "[WebFetchTool] "
                f"HTML parsing error: {exc}"
            )
            return None

        title = self._normalize_text(
            " ".join(parser.title_parts)
        )

        content = self._normalize_content(
            parser.text_parts
        )

        if not content or len(content) < self.MIN_CONTENT_LENGTH:
            print(
                "[WebFetchTool] "
                "Page contains very little readable "
                "HTML content."
            )

            return WebPage(
                url=url,
                title=title or "Untitled page",
                content=(
                    "[This page appears to be dynamically "
                    "rendered and contains little readable "
                    "content in the initial HTML response.]"
                ),
            )

        if len(content) > self.MAX_CONTENT_LENGTH:
            content = content[:self.MAX_CONTENT_LENGTH]

            content = (
                content.rstrip()
                + "\n\n[Content truncated]"
            )

        return WebPage(
            url=url,
            title=title or "Untitled page",
            content=content,
        )

    @staticmethod
    def _normalize_content(
        parts: list[str],
    ) -> str:
        """Convert extracted HTML text into readable text."""

        cleaned_parts: list[str] = []

        previous = ""

        for part in parts:
            text = WebFetchTool._normalize_text(part)

            if not text:
                continue

            if text == previous:
                continue

            cleaned_parts.append(text)
            previous = text

        return "\n".join(cleaned_parts)

    @staticmethod
    def _normalize_text(
        text: str,
    ) -> str:
        """Normalize whitespace."""

        text = text.replace("\xa0", " ")

        text = re.sub(
            r"\s+",
            " ",
            text,
        )

        return text.strip()

    @staticmethod
    def _clean_url(
        url: str,
    ) -> str:
        """Clean a URL before fetching."""

        if not url:
            return ""

        url = url.strip()

        if url.startswith("//"):
            url = "https:" + url

        return url

    @staticmethod
    def _is_http_url(
        url: str,
    ) -> bool:
        """Ensure the URL uses HTTP or HTTPS."""

        try:
            parsed = urlparse(url)

            return (
                parsed.scheme in {
                    "http",
                    "https",
                }
                and bool(parsed.netloc)
            )

        except Exception:
            return False


web_fetch_tool = WebFetchTool()


# ---------------------------------------------------------
# EXECUTABLE TEST
# ---------------------------------------------------------

async def main():
    url = (
        "https://support.microsoft.com/"
        "en-us/windows/deployment/updates-lifecycle/"
        "install-windows-updates"
    )

    page = await web_fetch_tool.fetch(url)

    if not page:
        print("\nFETCH FAILED")
        return

    print("\n===== TITLE =====")
    print(page.title)

    print("\n===== URL =====")
    print(page.url)

    print("\n===== CONTENT =====")
    print(page.content[:5000])


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())