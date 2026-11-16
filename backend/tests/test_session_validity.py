"""Token-bound session validity tests.

Authoritative rule under test: an authenticated session lives exactly
as long as the access token issued at login. The backend is the sole
judge — it validates signature, the ``exp`` claim, and the user's
``auth_version`` on every protected request. There is no refresh-token
issuance or endpoint that could silently extend the original session.

No live database is used for the direct-call tests (fake session from
``test_registration_verification``); the HTTP tests only exercise
rejections that occur before any database access. No external AI call
is ever made.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from jose import jwt as jose_jwt

from app.api.routes.auth import login
from app.core.config import settings
from app.main import app
from app.security.auth import get_current_user
from app.security.jwt import create_access_token, verify_token

from test_registration_verification import (
    FakeSession,
    _register_verified_user,
)


PASSWORD = "ExistingPass123"


def _token_for(user, **overrides):
    payload = {
        "sub": str(user.id),
        "email": user.email,
        "auth_version": user.auth_version or 1,
        "type": "access",
    }
    payload.update(overrides)
    return create_access_token(payload)


def _expired_token_for(user):
    return jose_jwt.encode(
        {
            "sub": str(user.id),
            "email": user.email,
            "auth_version": user.auth_version or 1,
            "type": "access",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


async def _client():
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    )


# -------------------------------------------------------------------
# Direct validation through the real dependency
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_valid_token_permits_authenticated_access():
    db = FakeSession()
    user = await _register_verified_user(db, email="valid@example.com")

    current = await get_current_user(token=_token_for(user), db=db)

    assert current.email == "valid@example.com"
    assert current.id == user.id


@pytest.mark.asyncio
async def test_expired_token_rejected_by_backend():
    db = FakeSession()
    user = await _register_verified_user(db, email="expired@example.com")

    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=_expired_token_for(user), db=db)

    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_tampered_signature_rejected_by_backend():
    db = FakeSession()
    user = await _register_verified_user(db, email="tamper@example.com")

    valid = _token_for(user)
    tampered = valid.rsplit(".", 1)[0] + ".aaaa-not-a-real-signature"

    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=tampered, db=db)

    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_auth_version_mismatch_rejected_by_backend():
    db = FakeSession()
    user = await _register_verified_user(db, email="bumped@example.com")

    # Simulates a password reset elsewhere bumping auth_version: the
    # original login session must die with it.
    stale = _token_for(user, auth_version=user.auth_version + 1)

    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=stale, db=db)

    assert excinfo.value.status_code == 401
    assert "Session expired" in excinfo.value.detail


@pytest.mark.asyncio
async def test_token_without_auth_version_rejected_by_backend():
    db = FakeSession()
    user = await _register_verified_user(db, email="legacy@example.com")

    legacy = create_access_token(
        {"sub": str(user.id), "email": user.email, "type": "access"}
    )

    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=legacy, db=db)

    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_refresh_type_token_rejected_by_backend():
    db = FakeSession()
    user = await _register_verified_user(db, email="refresh@example.com")

    refresh_like = _token_for(user, type="refresh")

    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=refresh_like, db=db)

    assert excinfo.value.status_code == 401


@pytest.mark.asyncio
async def test_one_users_token_cannot_authenticate_another():
    db = FakeSession()
    user_a = await _register_verified_user(db, email="alice@example.com")
    user_b = await _register_verified_user(db, email="bob@example.com")

    current = await get_current_user(token=_token_for(user_a), db=db)
    other = await get_current_user(token=_token_for(user_b), db=db)

    assert current.id == user_a.id
    assert other.id == user_b.id
    assert current.id != other.id
    assert current.email != other.email


# -------------------------------------------------------------------
# HTTP-level rejections (occur before any database access)
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_missing_token_rejected_over_http():
    async with await _client() as client:
        response = await client.get("/users/me")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_expired_token_rejected_over_http():
    # Decoding fails on `exp` before any database lookup, so a token
    # whose subject does not exist locally is sufficient.
    expired = jose_jwt.encode(
        {
            "sub": "9999",
            "email": "gone@example.com",
            "auth_version": 1,
            "type": "access",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    async with await _client() as client:
        response = await client.get(
            "/users/me",
            headers={"Authorization": f"Bearer {expired}"},
        )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_garbage_token_rejected_over_http():
    async with await _client() as client:
        response = await client.get(
            "/users/me",
            headers={"Authorization": "Bearer not.a.token"},
        )

    assert response.status_code == 401


# -------------------------------------------------------------------
# No silent refresh; fresh logins establish fresh sessions
# -------------------------------------------------------------------


def test_no_refresh_token_endpoint_exists():
    paths = [
        getattr(route, "path", "")
        for route in app.routes
    ]
    assert not any("refresh" in path for path in paths), paths


def test_no_refresh_token_is_ever_issued():
    import inspect

    import app.api.routes.auth as auth_routes

    source = inspect.getsource(auth_routes)
    # Rejection of type=="refresh" exists as a guard; issuance of a
    # refresh token (create_access_token({... "type": "refresh" ...}))
    # must not.
    assert '"type": "refresh"' not in source
    assert '"type":"refresh"' not in source


@pytest.mark.asyncio
async def test_fresh_login_issues_new_distinct_session_token():
    db = FakeSession()
    user = await _register_verified_user(db, email="relongin@example.com")

    form = SimpleNamespace(username="relongin@example.com", password=PASSWORD)
    first = await login(form, db)
    second = await login(form, db)

    token_one = first["access_token"]
    token_two = second["access_token"]

    # A new login establishes a new, independent session token.
    assert token_one != token_two
    assert first["token_type"] == "bearer"

    payload_one = verify_token(token_one)
    payload_two = verify_token(token_two)
    assert payload_one is not None and payload_two is not None
    assert payload_one["sub"] == payload_two["sub"] == str(user.id)
    assert payload_one["type"] == "access"
    # Each token carries its own fresh expiry — nothing renews the old one.
    assert payload_two["exp"] >= payload_one["exp"]


def test_token_expiration_matches_configured_policy():
    token = create_access_token({"sub": "1", "type": "access"})
    payload = verify_token(token)

    assert payload is not None
    expires_at = datetime.fromtimestamp(payload["exp"], tz=timezone.utc)
    remaining = expires_at - datetime.now(timezone.utc)

    lower = timedelta(minutes=settings.jwt_expiration_minutes - 1)
    upper = timedelta(minutes=settings.jwt_expiration_minutes + 1)
    assert lower <= remaining <= upper


def test_verify_token_returns_none_for_expired_tokens():
    expired = jose_jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
        },
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )

    assert verify_token(expired) is None
