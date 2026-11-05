"""
Stage 6 auth hardening tests — no live database.

Drives the real route functions with the in-memory fake session from
the Stage 3 suite. Covers shared per-IP limits on verify, reset and
login, failed-attempt recording on known token rows, the per-token
attempt cap, and generic error responses without token or account
disclosure.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.api.routes.auth import (
    _MAX_TOKEN_ATTEMPTS,
    ResetRequest,
    VerifyRequest,
    forgot_password,
    ForgotRequest,
    login,
    reset_password,
    verify_email,
)
from app.database.models import EmailAuthToken
from app.email.mock import MockEmailProvider
from app.security.password import hash_password, verify_password

from test_registration_verification import (
    FakeSession,
    _register_verified_user,
    _request,
)


# -------------------------------------------------------------------
# Shared per-IP limits on verify / reset / login
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verify_ip_limit_blocks_31st_request():
    db = FakeSession()

    for _ in range(30):
        with pytest.raises(Exception) as excinfo:
            await verify_email(
                VerifyRequest(token="bogus-token"), db, _request(ip="203.0.113.7")
            )
        assert excinfo.value.status_code == 400
        assert "bogus-token" not in str(excinfo.value.detail)

    with pytest.raises(Exception) as excinfo:
        await verify_email(
            VerifyRequest(token="bogus-token"), db, _request(ip="203.0.113.7")
        )
    assert excinfo.value.status_code == 429
    assert excinfo.value.detail == "Too many requests. Please try again later."
    assert "bogus-token" not in str(excinfo.value.detail)

    # A different IP is unaffected.
    with pytest.raises(Exception) as excinfo:
        await verify_email(
            VerifyRequest(token="bogus-token"), db, _request(ip="198.51.100.9")
        )
    assert excinfo.value.status_code == 400


@pytest.mark.asyncio
async def test_reset_ip_limit_blocks_31st_request():
    db = FakeSession()

    for _ in range(30):
        with pytest.raises(Exception) as excinfo:
            await reset_password(
                ResetRequest(token="bogus-token", new_password="Whatever1"),
                db,
                _request(ip="203.0.113.8"),
            )
        assert excinfo.value.status_code == 400
        assert "bogus-token" not in str(excinfo.value.detail)

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token="bogus-token", new_password="Whatever1"),
            db,
            _request(ip="203.0.113.8"),
        )
    assert excinfo.value.status_code == 429
    assert excinfo.value.detail == "Too many requests. Please try again later."

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token="bogus-token", new_password="Whatever1"),
            db,
            _request(ip="198.51.100.10"),
        )
    assert excinfo.value.status_code == 400


@pytest.mark.asyncio
async def test_login_ip_limit_blocks_31st_request():
    db = FakeSession()
    await _register_verified_user(db, email="victim@example.com")

    for _ in range(30):
        with pytest.raises(Exception) as excinfo:
            await login(
                SimpleNamespace(
                    username="victim@example.com", password="WrongPass1"
                ),
                db,
                _request(ip="203.0.113.9"),
            )
        assert excinfo.value.status_code == 401

    with pytest.raises(Exception) as excinfo:
        await login(
            SimpleNamespace(username="victim@example.com", password="WrongPass1"),
            db,
            _request(ip="203.0.113.9"),
        )
    assert excinfo.value.status_code == 429
    assert excinfo.value.detail == "Too many requests. Please try again later."
    assert "victim@example.com" not in str(excinfo.value.detail)

    # A different IP still gets the plain credential error.
    with pytest.raises(Exception) as excinfo:
        await login(
            SimpleNamespace(username="victim@example.com", password="WrongPass1"),
            db,
            _request(ip="198.51.100.11"),
        )
    assert excinfo.value.status_code == 401


# -------------------------------------------------------------------
# Token attempt recording and cap
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_expired_token_failure_increments_attempt_count():
    import hashlib

    from app.security.email_tokens import hash_token

    db = FakeSession()
    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="e@example.com")

    now = datetime.now(timezone.utc)
    raw = "expired-pre-image-token"
    db.add(
        EmailAuthToken(
            user_id=user.id,
            purpose="email_verification",
            token_hash=hash_token(raw),
            expires_at=now - timedelta(minutes=1),
            created_at=now - timedelta(minutes=31),
            attempt_count=0,
        )
    )
    await db.commit()
    assert hashlib.sha256(raw.encode()).hexdigest() == hash_token(raw)

    for _ in range(2):
        with pytest.raises(Exception) as excinfo:
            await verify_email(
                VerifyRequest(token=raw), db, _request(ip="10.1.1.2")
            )
        assert excinfo.value.status_code == 400
        assert raw not in str(excinfo.value.detail)

    assert next(iter(db.tokens.values())).attempt_count == 2
    assert mailer.sent == []


@pytest.mark.asyncio
async def test_token_attempt_cap_rejects_and_fresh_token_still_works():
    from app.security.email_tokens import hash_token

    db = FakeSession()
    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="capped@example.com")

    now = datetime.now(timezone.utc)
    raw = "heavily-probed-token"
    db.add(
        EmailAuthToken(
            user_id=user.id,
            purpose="password_reset",
            token_hash=hash_token(raw),
            expires_at=now + timedelta(minutes=30),
            created_at=now - timedelta(minutes=5),
            attempt_count=_MAX_TOKEN_ATTEMPTS,
        )
    )
    await db.commit()

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token=raw, new_password="BrandNewPass1"),
            db,
            _request(ip="10.2.2.2"),
        )
    assert excinfo.value.status_code == 400
    assert raw not in str(excinfo.value.detail)
    assert verify_password("ExistingPass123", user.password_hash) is True

    # A legitimate user can still request a fresh token.
    for token in db.tokens.values():
        token.created_at -= timedelta(minutes=5)
    response = await forgot_password(
        ForgotRequest(email="capped@example.com"),
        _request(ip="10.2.2.3"),
        db,
        mailer,
    )
    assert response["message"].startswith("If this address is registered")
    assert len(mailer.sent) == 1
