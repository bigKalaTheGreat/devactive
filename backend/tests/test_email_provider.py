"""
Stage 1 email provider tests — no real network calls, no secrets required.

Covers the reusable provider abstraction: mock delivery, Resend adapter
success/failure/timeout handling via mocked HTTP, factory selection, the
production mock-provider guard, and production config checks.
"""

import httpx
import pytest

from app.email.base import EmailMessage
from app.email.factory import (
    get_email_provider,
    production_email_config_errors,
)
from app.email.mock import MockEmailProvider
from app.email.resend import ResendEmailProvider


def _message() -> EmailMessage:
    return EmailMessage(
        to="user@example.com",
        subject="Verify your email",
        html="<p>Verify</p>",
    )


def _settings(**overrides):
    from app.core.config import Settings

    values = {
        "email_provider": "mock",
        "environment": "development",
        "resend_api_key": None,
        "resend_from_email": None,
    }
    values.update(overrides)
    return Settings(**values)


# -------------------------------------------------------------------
# Mock provider
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mock_provider_records_message():
    provider = MockEmailProvider()

    result = await provider.send(_message())

    assert result.success is True
    assert result.provider == "mock"
    assert len(provider.sent) == 1
    assert provider.sent[0].to == "user@example.com"


# -------------------------------------------------------------------
# Factory selection and production guard
# -------------------------------------------------------------------


def test_factory_returns_mock_in_development():
    provider = get_email_provider(_settings(email_provider="mock"))

    assert isinstance(provider, MockEmailProvider)


def test_factory_refuses_mock_in_production():
    with pytest.raises(RuntimeError, match="disabled in production"):
        get_email_provider(
            _settings(email_provider="mock", environment="production")
        )


def test_factory_rejects_unknown_provider():
    with pytest.raises(ValueError, match="Unknown email provider"):
        get_email_provider(_settings(email_provider="carrier-pigeon"))


def test_resend_factory_requires_key_and_sender():
    with pytest.raises(ValueError, match="RESEND_API_KEY"):
        get_email_provider(_settings(email_provider="resend"))

    with pytest.raises(ValueError, match="RESEND_FROM_EMAIL"):
        get_email_provider(
            _settings(email_provider="resend", resend_api_key="key")
        )


def test_production_config_errors_name_settings_only():
    errors = production_email_config_errors(
        _settings(email_provider="mock", environment="production")
    )

    assert any("EMAIL_PROVIDER" in error for error in errors)
    assert any("RESEND_API_KEY" in error for error in errors)
    assert any("RESEND_FROM_EMAIL" in error for error in errors)
    # Secret values must never appear in the report.
    assert not any("re_" in error for error in errors)


# -------------------------------------------------------------------
# Resend adapter with mocked HTTP (no network)
# -------------------------------------------------------------------


class _FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {"id": "abc"}

    def json(self):
        return self._payload


class _FakeClient:
    def __init__(self, response=None, exc=None):
        self._response = response
        self._exc = exc
        self.seen_url = None
        self.seen_headers = None
        self.seen_json = None

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, headers=None, json=None):
        self.seen_url = url
        self.seen_headers = headers
        self.seen_json = json
        if self._exc is not None:
            raise self._exc
        return self._response


def _provider(monkeypatch, client):
    monkeypatch.setattr(httpx, "AsyncClient", lambda timeout=None: client)
    return ResendEmailProvider(
        api_key="test-key",
        from_email="DevActive <onboarding@resend.dev>",
    )


@pytest.mark.asyncio
async def test_resend_send_success(monkeypatch):
    client = _FakeClient(_FakeResponse(200, {"id": "msg-1"}))
    provider = _provider(monkeypatch, client)

    result = await provider.send(_message())

    assert result.success is True
    assert result.message_id == "msg-1"
    assert client.seen_url.endswith("/emails")
    assert client.seen_json["from"] == "DevActive <onboarding@resend.dev>"
    # Authorization header is sent, but never logged or returned.
    assert client.seen_headers["Authorization"] == "Bearer test-key"
    assert result.error is None


@pytest.mark.asyncio
async def test_resend_send_rejection_is_not_silent(monkeypatch):
    client = _FakeClient(_FakeResponse(400, {"message": "bad"}))
    provider = _provider(monkeypatch, client)

    result = await provider.send(_message())

    assert result.success is False
    assert result.status_code == 400
    assert result.error is not None


@pytest.mark.asyncio
async def test_resend_send_timeout_is_retryable(monkeypatch):
    client = _FakeClient(exc=httpx.TimeoutException("slow"))
    provider = _provider(monkeypatch, client)

    result = await provider.send(_message())

    assert result.success is False
    assert result.retryable is True
