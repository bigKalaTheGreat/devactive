from app.core.config import settings
from app.tools.search.base import SearchProvider
from app.tools.search.google import GoogleSearchProvider
from app.tools.search.searxng import SearXNGSearchProvider
from app.tools.search.duckduckgo import DuckDuckGoSearchProvider


def create_search_provider(provider_name: str | None = None) -> SearchProvider:
    """
    Create the configured web-search provider.

    DevActive's tools depend on the SearchProvider abstraction,
    so the provider can be changed through environment
    configuration without changing the rest of the system.

    Provider precedence: explicit arg > settings.search_provider > "serper".
    """

    raw = provider_name if provider_name is not None else getattr(settings, "search_provider", "serper")
    provider = str(raw).strip().lower() if raw else "serper"

    if provider == "duckduckgo":
        return DuckDuckGoSearchProvider()

    if provider == "searxng":
        return SearXNGSearchProvider()

    if provider in ("serper", "google"):
        return GoogleSearchProvider()

    raise ValueError(
        f"Unsupported search provider: {provider}. Supported: serper, searxng, duckduckgo"
    )