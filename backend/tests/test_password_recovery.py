"""
Stage 4 password recovery and JWT invalidation tests — no live database.

Reuses the in-memory fake session from the Stage 3 suite to drive the
real forgot/reset route functions and the mock email provider. Covers
generic forgot responses, reset-link fragments, hashing, expiry,
single-use and atomic consumption, password change with auth_version
bump, old-JWT rejection, legacy-JWT rejection, per-account and shared
per-IP rate limits, and preserved verified-user access.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.api.routes.auth import (
    ForgotRequest,
    ResetRequest,
    forgot_password,
    login,
    reset_password,
)
from app.database.models import AuthRateLimit, EmailAuthToken, User
from app.email.mock import MockEmailProvider
from app.security.auth import get_current_user
from app.security.email_tokens import PASSWORD_RESET_PURPOSE, hash_token
from app.security.jwt import create_access_token
from app.security.password import hash_password, verify_password

from test_registration_verification import (
    FakeSession,
    _register_verified_user,
    _request,
)


def _extract_reset_token(html: str) -> str:
    match = re.search(r"/reset-password#token=([A-Za-z0-9\-_]+)", html)
    assert match is not None, "reset link fragment missing"
    return match.group(1)


def _versioned_token(user: User) -> str:
    return create_access_token(
        {
            "sub": str(user.id),
            "email": user.email,
            "auth_version": user.auth_version or 1,
            "type": "access",
        }
    )


# -------------------------------------------------------------------
# Forgot password
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_forgot_unknown_email_is_generic():
    db = FakeSession()
    mailer = MockEmailProvider()

    response = await forgot_password(
        ForgotRequest(email="ghost@example.com"), _request(), db, mailer
    )

    assert response["message"].startswith("If this address is registered")
    assert db.tokens == {}
    assert mailer.sent == []


@pytest.mark.asyncio
async def test_forgot_sends_fragment_link_with_hashed_token():
    db = FakeSession()
    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="u@example.com")

    response = await forgot_password(
        ForgotRequest(email="u@example.com"), _request(), db, mailer
    )

    assert response["message"].startswith("If this address is registered")
    assert len(mailer.sent) == 1
    html = mailer.sent[0].html
    assert "/reset-password#token=" in html
    assert "?token=" not in html

    raw = _extract_reset_token(html)
    stored = next(iter(db.tokens.values()))
    assert stored.purpose == PASSWORD_RESET_PURPOSE
    assert stored.user_id == user.id
    assert stored.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert stored.token_hash != raw
    assert stored.consumed_at is None
    lifetime = stored.expires_at - stored.created_at
    assert timedelta(minutes=29) < lifetime <= timedelta(minutes=30)


@pytest.mark.asyncio
async def test_forgot_cooldown_suppresses_second_email():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="w@example.com")

    await forgot_password(
        ForgotRequest(email="w@example.com"), _request(), db, mailer
    )
    response = await forgot_password(
        ForgotRequest(email="w@example.com"), _request(), db, mailer
    )

    assert response["message"].startswith("If this address is registered")
    assert len(mailer.sent) == 1


@pytest.mark.asyncio
async def test_forgot_hourly_limit_is_postgres_backed():
    db = FakeSession()
    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="h@example.com")

    now = datetime.now(timezone.utc)
    for index in range(5):
        db.add(
            EmailAuthToken(
                user_id=user.id,
                purpose=PASSWORD_RESET_PURPOSE,
                token_hash=f"reset-hash-{index}",
                expires_at=now + timedelta(minutes=30),
                created_at=now - timedelta(minutes=30),
                attempt_count=0,
            )
        )
    await db.commit()

    response = await forgot_password(
        ForgotRequest(email="h@example.com"), _request(), db, mailer
    )

    assert response["message"].startswith("If this address is registered")
    assert mailer.sent == []


# -------------------------------------------------------------------
# Reset password
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reset_success_changes_password_and_version():
    db = FakeSession()
    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="s@example.com")
    old_token = _versioned_token(user)

    await forgot_password(
        ForgotRequest(email="s@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)

    response = await reset_password(
        ResetRequest(token=raw, new_password="BrandNewPass1"), db
    )

    assert response["message"] == "Password has been reset."
    assert user.auth_version == 2
    assert verify_password("BrandNewPass1", user.password_hash) is True
    assert verify_password("ExistingPass123", user.password_hash) is False
    assert next(iter(db.tokens.values())).consumed_at is not None

    # Old JWT stops working immediately.
    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=old_token, db=db)
    assert excinfo.value.status_code == 401

    # Fresh login issues a working versioned token.
    fresh = await login(
        SimpleNamespace(username="s@example.com", password="BrandNewPass1"),
        db,
    )
    current = await get_current_user(token=fresh["access_token"], db=db)
    assert current.email == "s@example.com"


@pytest.mark.asyncio
async def test_reset_rejects_invalid_and_expired_tokens():
    db = FakeSession()

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token="bogus", new_password="Whatever1"), db
        )
    assert excinfo.value.status_code == 400
    assert "bogus" not in str(excinfo.value.detail)

    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="x@example.com")
    await forgot_password(
        ForgotRequest(email="x@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)
    next(iter(db.tokens.values())).expires_at = datetime.now(
        timezone.utc
    ) - timedelta(minutes=1)

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token=raw, new_password="Whatever1"), db
        )
    assert excinfo.value.status_code == 400
    assert verify_password("ExistingPass123", user.password_hash) is True
    assert user.auth_version == 1


@pytest.mark.asyncio
async def test_reset_token_cannot_be_reused():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="r@example.com")
    await forgot_password(
        ForgotRequest(email="r@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)

    await reset_password(
        ResetRequest(token=raw, new_password="FirstNewPass1"), db
    )

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token=raw, new_password="SecondNewPass1"), db
        )
    assert excinfo.value.status_code == 400


@pytest.mark.asyncio
async def test_reset_consumes_sibling_tokens():
    db = FakeSession()
    mailer = MockEmailProvider()
    user = await _register_verified_user(db, email="m@example.com")

    # Two outstanding tokens: the second issuance retires the first.
    await forgot_password(
        ForgotRequest(email="m@example.com"), _request(ip="10.0.0.1"), db, mailer
    )
    first_hash = next(iter(db.tokens.values())).token_hash
    for token in db.tokens.values():
        token.created_at -= timedelta(minutes=5)
    await forgot_password(
        ForgotRequest(email="m@example.com"), _request(ip="10.0.0.2"), db, mailer
    )
    assert len(db.tokens) == 2
    retired = [t for t in db.tokens.values() if t.token_hash == first_hash][0]
    assert retired.consumed_at is not None

    raw = _extract_reset_token(mailer.sent[1].html)
    await reset_password(
        ResetRequest(token=raw, new_password="SiblingOkPass1"), db
    )
    assert all(t.consumed_at is not None for t in db.tokens.values())
    assert user.auth_version == 2


@pytest.mark.asyncio
async def test_reset_rejects_overlong_password_without_consuming():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="p@example.com")
    await forgot_password(
        ForgotRequest(email="p@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token=raw, new_password="x" * 73), db
        )
    assert excinfo.value.status_code == 422

    # Rollback preserved the token: a valid retry still works.
    await reset_password(
        ResetRequest(token=raw, new_password="GoodPass123"), db
    )
    assert next(iter(db.users.values())).auth_version == 2


# -------------------------------------------------------------------
# JWT version handling
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_legacy_jwt_without_version_is_rejected():
    db = FakeSession()
    user = await _register_verified_user(db, email="l@example.com")

    legacy = create_access_token(
        {"sub": str(user.id), "email": user.email, "type": "access"}
    )
    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=legacy, db=db)
    assert excinfo.value.status_code == 401
    assert "log in again" in str(excinfo.value.detail)


@pytest.mark.asyncio
async def test_verified_user_login_and_access_still_work():
    db = FakeSession()
    await _register_verified_user(db, email="ok@example.com")

    response = await login(
        SimpleNamespace(username="ok@example.com", password="ExistingPass123"),
        db,
    )
    current = await get_current_user(token=response["access_token"], db=db)
    assert current.email == "ok@example.com"


# -------------------------------------------------------------------
# Shared per-IP rate limiting
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ip_limit_blocks_31st_request_and_stores_only_hashes():
    db = FakeSession()
    mailer = MockEmailProvider()

    for _ in range(30):
        response = await forgot_password(
            ForgotRequest(email="nobody@example.com"),
            _request(ip="203.0.113.7"),
            db,
            mailer,
        )
        assert response["message"].startswith("If this address is registered")

    with pytest.raises(Exception) as excinfo:
        await forgot_password(
            ForgotRequest(email="nobody@example.com"),
            _request(ip="203.0.113.7"),
            db,
            mailer,
        )
    assert excinfo.value.status_code == 429

    # A different IP is unaffected.
    response = await forgot_password(
        ForgotRequest(email="nobody@example.com"),
        _request(ip="198.51.100.9"),
        db,
        mailer,
    )
    assert response["message"].startswith("If this address is registered")

    # Buckets persist hashed identifiers only — never the raw IP.
    assert len(db.rate_limits) == 2
    for bucket in db.rate_limits.values():
        assert bucket.scope == "auth_ip"
        assert len(bucket.bucket_hash) == 64
        assert "203.0.113.7" not in bucket.bucket_hash
        assert "198.51.100.9" not in bucket.bucket_hash
