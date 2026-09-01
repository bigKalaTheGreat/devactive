from app.tools.search.base import SearchProvider, SearchResult


class MockSearchProvider(SearchProvider):
    """
    Development-only search provider.

    This provider does not access the internet or require an API key.

    It allows DevActive's tool execution and reasoning pipeline
    to be tested independently from external search services.
    """

    @property
    def name(self) -> str:
        return "mock"

    async def search(
        self,
        query: str,
        max_results: int = 5,
    ) -> list[SearchResult]:
        """
        Return deterministic development search results.
        """

        if not query or not query.strip():
            return []

        results = [
            SearchResult(
                title="Python Generators Documentation",
                url="https://docs.python.org/3/howto/functional.html",
                snippet=(
                    "Generators are functions that produce values "
                    "lazily using the yield statement."
                ),
                source=self.name,
            ),
            SearchResult(
                title="Python Generator Expressions",
                url="https://docs.python.org/3/reference/expressions.html",
                snippet=(
                    "Generator expressions provide a concise way "
                    "to create generator iterators."
                ),
                source=self.name,
            ),
            SearchResult(
                title="Python yield Statement",
                url="https://docs.python.org/3/reference/simple_stmts.html",
                snippet=(
                    "The yield statement is used to produce a value "
                    "from a generator and suspend its execution."
                ),
                source=self.name,
            ),
        ]

        return results[:max_results]