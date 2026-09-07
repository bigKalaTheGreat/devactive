import os

from dotenv import load_dotenv

from app.tools.search.base import SearchProvider
from app.tools.search.google import GoogleSearchProvider
from app.tools.search.searxng import SearXNGSearchProvider
from app.tools.search.duckduckgo import DuckDuckGoSearchProvider


load_dotenv()


def create_search_provider() -> SearchProvider:
    """
    Create the configured web-search provider.

    DevActive's tools depend on the SearchProvider abstraction,
    so the provider can be changed through environment
    configuration without changing the rest of the system.
    """

    provider_name = os.getenv(
        "SEARCH_PROVIDER",
        "searxng",
    ).strip().lower()
    if provider_name == "duckduckgo":
        return DuckDuckGoSearchProvider()

    if provider_name == "searxng":
        return SearXNGSearchProvider()

    if provider_name == "serper":
        return GoogleSearchProvider()

    raise ValueError(
        f"Unsupported search provider: {provider_name}"
    )