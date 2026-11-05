"""
Stage 7 backend password policy tests — no live database.

Covers the shared minimum-length policy: unit checks for the
validator (short, exact, long, empty, whitespace-only, Unicode,
byte-limit boundaries) plus registration and password-reset
enforcement through the real route functions, with existing-user
login behavior preserved.
"""

import re

import pytest

from app.api.routes.auth import (
    ForgotRequest,
    RegisterRequest,
    ResetRequest,
    forgot_password,
    login,
    register,
    reset_password,
)
from app.email.mock import MockEmailProvider
from app.security.password import (
    MAX_PASSWORD_BYTES,
    MIN_PASSWORD_LENGTH,
    hash_password,
    validate_password,
    verify_password,
)

from test_registration_verification import (
    FakeSession,
    _register_verified_user,
    _request,
)


def _extract_reset_token(html: str) -> str:
    match = re.search(r"/reset-password#token=([A-Za-z0-9\-_]+)", html)
    assert match is not None, "reset link fragment missing"
    return match.group(1)


# -------------------------------------------------------------------
# Validator unit behavior
# -------------------------------------------------------------------


def test_policy_constants_match_frontend_requirement():
    assert MIN_PASSWORD_LENGTH == 8
    assert MAX_PASSWORD_BYTES == 72


def test_rejects_shorter_than_minimum():
    with pytest.raises(ValueError):
        validate_password("Abc1234")


def test_accepts_exactly_minimum():
    validate_password("Abcd1234")


def test_accepts_longer_password():
    validate_password("A much longer valid password 123!")


def test_rejects_empty_and_whitespace_only():
    for bad in ("", "   ", "        ", "\t\n "):
        with pytest.raises(ValueError):
            validate_password(bad)


def test_rejects_non_string_input():
    with pytest.raises(ValueError):
        validate_password(None)


def test_unicode_counts_characters_not_code_units():
    # Eight emoji are eight characters and 32 bytes: valid.
    validate_password("🔑🔑🔑🔑🔑🔑🔑🔑")
    # Accented characters count as one character each.
    validate_password("pässwörd1")


def test_unicode_byte_limit_still_applies():
    # Twenty emoji are twenty characters but 80 bytes: rejected.
    with pytest.raises(ValueError):
        validate_password("🔑" * 20)


def test_byte_limit_boundaries():
    validate_password("x" * 72)

    with pytest.raises(ValueError):
        validate_password("x" * 73)


def test_hash_password_still_enforces_byte_limit():
    validate_password("x" * 72)
    assert verify_password("x" * 72, hash_password("x" * 72)) is True

    with pytest.raises(ValueError):
        hash_password("x" * 73)


# -------------------------------------------------------------------
# Registration enforcement
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_rejects_short_password():
    db = FakeSession()
    mailer = MockEmailProvider()

    with pytest.raises(Exception) as excinfo:
        await register(
            RegisterRequest(
                email="short@example.com", username="shorty", password="Abc1234"
            ),
            _request(),
            db,
            mailer,
        )

    assert excinfo.value.status_code == 422
    assert "Abc1234" not in str(excinfo.value.detail)
    assert db.users == {}
    assert mailer.sent == []


@pytest.mark.asyncio
async def test_register_rejects_whitespace_only_password():
    db = FakeSession()
    mailer = MockEmailProvider()

    with pytest.raises(Exception) as excinfo:
        await register(
            RegisterRequest(
                email="blank@example.com",
                username="blanky",
                password="        ",
            ),
            _request(),
            db,
            mailer,
        )

    assert excinfo.value.status_code == 422
    assert db.users == {}


@pytest.mark.asyncio
async def test_register_accepts_minimum_length_password():
    db = FakeSession()
    mailer = MockEmailProvider()

    response = await register(
        RegisterRequest(
            email="ok8@example.com", username="okeight", password="Abcd1234"
        ),
        _request(),
        db,
        mailer,
    )

    assert response["message"].startswith("If this address is new")
    user = next(iter(db.users.values()))
    assert verify_password("Abcd1234", user.password_hash) is True


# -------------------------------------------------------------------
# Password-reset enforcement
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_reset_rejects_short_password_without_consuming():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="s@example.com")

    await forgot_password(
        ForgotRequest(email="s@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token=raw, new_password="Abc1234"),
            db,
            _request(),
        )

    assert excinfo.value.status_code == 422
    assert "Abc1234" not in str(excinfo.value.detail)
    assert verify_password(
        "ExistingPass123", next(iter(db.users.values())).password_hash
    )

    # The token was not consumed: a valid retry still works.
    await reset_password(
        ResetRequest(token=raw, new_password="BrandNewPass1"),
        db,
        _request(),
    )
    assert verify_password(
        "BrandNewPass1", next(iter(db.users.values())).password_hash
    )


@pytest.mark.asyncio
async def test_reset_rejects_byte_overlong_unicode_password():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="u@example.com")

    await forgot_password(
        ForgotRequest(email="u@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)

    with pytest.raises(Exception) as excinfo:
        await reset_password(
            ResetRequest(token=raw, new_password="🔑" * 20),
            db,
            _request(),
        )

    assert excinfo.value.status_code == 422


@pytest.mark.asyncio
async def test_reset_accepts_unicode_password():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="w@example.com")

    await forgot_password(
        ForgotRequest(email="w@example.com"), _request(), db, mailer
    )
    raw = _extract_reset_token(mailer.sent[0].html)

    response = await reset_password(
        ResetRequest(token=raw, new_password="🔑🔑🔑🔑🔑🔑🔑🔑"),
        db,
        _request(),
    )

    assert response["message"] == "Password has been reset."
    assert verify_password(
        "🔑🔑🔑🔑🔑🔑🔑🔑",
        next(iter(db.users.values())).password_hash,
    )


# -------------------------------------------------------------------
# Existing-user login compatibility
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_with_existing_password_still_works():
    from types import SimpleNamespace

    from app.security.auth import get_current_user

    db = FakeSession()
    await _register_verified_user(db, email="old@example.com")

    response = await login(
        SimpleNamespace(
            username="old@example.com", password="ExistingPass123"
        ),
        db,
        _request(),
    )

    assert response["token_type"] == "bearer"
    current = await get_current_user(token=response["access_token"], db=db)
    assert current.email == "old@example.com"
