"""Durable tests for the automated-test boundaries in conftest.py.

- Unmocked singleton provider calls fail loudly (no network).
- Auth rate-limit client scoping isolates httpx-driven tests while
  passing through crafted and unknown clients unchanged.
"""

import pytest

import app.api.routes.auth as auth_routes
from app.ai.service import ai_service


@pytest.mark.asyncio
async def test_unmocked_provider_generate_is_blocked():
    assert type(ai_service.provider).__name__ == "BlockedAIProvider"
    with pytest.raises(RuntimeError, match="No network request was made"):
        await ai_service.provider.generate("Say hello")


def test_rate_limit_scoping_passes_through_explicit_ips():
    from fastapi import Request

    def _request_with_client(host):
        return Request(
            {
                "type": "http",
                "method": "POST",
                "headers": [],
                "client": (host, 123) if host is not None else None,
            }
        )

    scoped = auth_routes._client_ip(_request_with_client("127.0.0.1"))
    assert scoped.startswith("pytest-")

    assert (
        auth_routes._client_ip(_request_with_client("203.0.113.7"))
        == "203.0.113.7"
    )
    assert (
        auth_routes._client_ip(_request_with_client(None)) == "unknown"
    )
    assert auth_routes._client_ip(object()) == "unknown"
