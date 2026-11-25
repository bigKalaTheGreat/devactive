"""Project-wide automated-test boundaries.

Two guarantees for the ordinary suite (``PYTHONPATH=. python3 -m pytest``):

1. No real external AI provider calls. The shared ``ai_service``
   singleton is fitted with :class:`BlockedAIProvider`, whose
   ``generate`` raises instead of touching the network. Any test that
   needs the provider must install its own fake (existing tests
   already do via ``monkeypatch``), which overrides this guard.
   Deliberate live-provider tests opt out with
   ``@pytest.mark.integration`` and run only under
   ``PYTHONPATH=. python3 -m pytest -m integration``. Running those
   may consume API credits.

2. Auth rate-limit isolation. All HTTP tests share httpx's ASGI
   transport default client IP (``127.0.0.1``), so without isolation
   they all draw from one PostgreSQL hourly bucket (30/hour) and
   later tests fail with HTTP 429 depending on execution order. The
   ``_isolate_auth_rate_limits`` fixture maps that transport-default
   IP to a unique per-test value. Direct-call tests using crafted IPs
   and production behavior are untouched: the wrapper delegates every
   other host to the real ``_client_ip``.

Production code is never modified by these fixtures.
"""

from __future__ import annotations

import uuid

import pytest

import app.api.routes.auth as auth_routes
from app.ai.providers.base import AIProvider
from app.ai.service import ai_service


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "integration: deliberate live external-provider tests "
        "(may consume API credits; excluded from normal runs)",
    )


def pytest_collection_modifyitems(config, items):
    """Keep integration tests out of ordinary runs.

    Plain ``pytest`` deselects ``@pytest.mark.integration`` items.
    An explicit ``-m integration`` run opts in.
    """
    if "integration" in (config.option.markexpr or ""):
        return
    items[:] = [
        item
        for item in items
        if item.get_closest_marker("integration") is None
    ]


class BlockedAIProvider(AIProvider):
    """Test guard standing in for every external AI provider.

    Installed on the shared ``ai_service`` singleton for ordinary
    tests. Any unmocked ``generate`` call fails loudly instead of
    reaching Baseten, Ollama, Gemini, or any future provider.
    """

    async def generate(self, prompt: str) -> str:
        raise RuntimeError(
            "BlockedAIProvider.generate called during automated tests. "
            "Install a fake provider (monkeypatch) or mark the test "
            "@pytest.mark.integration for a deliberate live-provider run "
            "(may consume API credits). No network request was made."
        )


@pytest.fixture(autouse=True)
def _block_external_ai_providers(request, monkeypatch):
    if request.node.get_closest_marker("integration") is not None:
        return
    monkeypatch.setattr(ai_service, "provider", BlockedAIProvider())


# httpx's ASGI transport default; every HTTP test shares it, which is
# what collapsed all tests into one rate-limit bucket.
_TEST_TRANSPORT_HOSTS = frozenset({"127.0.0.1"})


@pytest.fixture(autouse=True)
def _isolate_auth_rate_limits(monkeypatch):
    scoped_ip = f"pytest-{uuid.uuid4().hex}"
    original_client_ip = auth_routes._client_ip

    def _scoped_client_ip(request):
        client = getattr(request, "client", None)
        if getattr(client, "host", None) in _TEST_TRANSPORT_HOSTS:
            return scoped_ip
        return original_client_ip(request)

    monkeypatch.setattr(auth_routes, "_client_ip", _scoped_client_ip)


@pytest.fixture(autouse=True)
async def _fresh_db_engine():
    """Ensure a clean database connection pool for every async test.

    Some correction tests call ``await engine.dispose()``, closing the
    asyncpg pool bound to their event loop. When analyzer tests run
    afterward with a different (module-scoped) event loop, asyncpg
    Futures from the old loop cause cross-loop errors. Disposing the
    engine before each test forces SQLAlchemy to create fresh
    connections bound to the current loop.
    """
    from app.database.connection import engine as _engine

    await _engine.dispose()
    yield
    await _engine.dispose()
