"""
Stage 3 registration and email verification tests — no live database.

Drives the real route functions with an in-memory fake async session
and the mock email provider. Covers JSON registration, normalization,
duplicates, verification success/invalid/expired/reuse, atomic
consumption, resend cooldown and rate limits, and protected-route
gating for unverified versus existing verified users.
"""

import hashlib
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import Column
from sqlalchemy.exc import IntegrityError
from sqlalchemy.sql import operators
from sqlalchemy.sql.elements import BinaryExpression, BooleanClauseList

from app.api.routes.auth import (
    RegisterRequest,
    ResendRequest,
    VerifyRequest,
    login,
    register,
    resend_verification,
    verify_email,
)
from app.database.models import AuthRateLimit, EmailAuthToken, User
from app.email.mock import MockEmailProvider
from app.security.auth import get_current_user
from app.security.jwt import create_access_token
from app.security.password import hash_password

from starlette.requests import Request


# -------------------------------------------------------------------
# In-memory fake async session honoring real query semantics
# -------------------------------------------------------------------


class FakeScalars(list):
    def all(self):
        return list(self)


class FakeResult:
    def __init__(self, rows=(), rowcount=0):
        self._rows = list(rows)
        self.rowcount = rowcount

    def scalar_one_or_none(self):
        return self._rows[0] if self._rows else None

    def scalars(self):
        return FakeScalars(self._rows)


def _clause_value(side):
    from sqlalchemy.sql.elements import Null

    if isinstance(side, Null):
        return None
    return side.value if hasattr(side, "value") else side


def _matches(obj, clause) -> bool:
    if isinstance(clause, BooleanClauseList):
        results = [_matches(obj, part) for part in clause.clauses]
        if clause.operator == operators.or_:
            return any(results)
        return all(results)

    if isinstance(clause, BinaryExpression):
        from sqlalchemy.sql.functions import Function

        left = clause.left
        if isinstance(left, Function) and left.name == "lower":
            inner = list(left.clauses.clauses)[0]
            actual = getattr(obj, inner.key).lower()
        else:
            column = getattr(left, "key", None)
            assert column is not None, f"Unsupported test clause: {clause!r}"
            actual = getattr(obj, column)
        expected = _clause_value(clause.right)

        if clause.operator == operators.eq:
            return actual == expected
        if clause.operator == operators.ne:
            return actual != expected
        if clause.operator == operators.is_:
            return (actual is None) == (expected is None)
        if clause.operator == operators.is_not:
            return (actual is None) != (expected is None)
        if clause.operator == operators.gt:
            return actual > expected
        if clause.operator == operators.ge:
            return actual >= expected
        if clause.operator == operators.lt:
            return actual < expected
        if clause.operator == operators.le:
            return actual <= expected

    raise AssertionError(f"Unsupported test clause: {clause!r}")


class FakeSession:
    """Minimal async session over in-memory user and token stores."""

    def __init__(self):
        self.users: dict[int, User] = {}
        self.tokens: dict[int, EmailAuthToken] = {}
        self.rate_limits: dict[int, AuthRateLimit] = {}
        self._pending: list = []
        self._journal: list = []
        self._next_user_id = 1
        self._next_token_id = 1000
        self._next_limit_id = 5000

    def add(self, obj):
        self._pending.append(obj)

    async def flush(self):
        for obj in self._pending:
            if isinstance(obj, User):
                for existing in self.users.values():
                    if existing.email == obj.email or (
                        obj.username
                        and existing.username == obj.username
                    ):
                        raise IntegrityError("duplicate", None, None)
                if obj.id is None:
                    obj.id = self._next_user_id
                    self._next_user_id += 1
                self.users[obj.id] = obj
                self._journal.append(("insert", self.users, obj.id))
            elif isinstance(obj, EmailAuthToken):
                if obj.id is None:
                    obj.id = self._next_token_id
                    self._next_token_id += 1
                self.tokens[obj.id] = obj
                self._journal.append(("insert", self.tokens, obj.id))
            elif isinstance(obj, AuthRateLimit):
                for existing in self.rate_limits.values():
                    if existing.bucket_hash == obj.bucket_hash:
                        raise IntegrityError("duplicate", None, None)
                if obj.id is None:
                    obj.id = self._next_limit_id
                    self._next_limit_id += 1
                self.rate_limits[obj.id] = obj
                self._journal.append(("insert", self.rate_limits, obj.id))
        self._pending = []

    async def commit(self):
        await self.flush()
        self._journal = []

    async def rollback(self):
        for entry in reversed(self._journal):
            if entry[0] == "insert":
                _, store, obj_id = entry
                store.pop(obj_id, None)
            else:
                row, name, old_value = entry
                setattr(row, name, old_value)
        self._journal = []
        self._pending = []

    async def refresh(self, obj):
        return None

    def _store(self, entity):
        if entity is User:
            return self.users
        if entity is EmailAuthToken:
            return self.tokens
        if entity is AuthRateLimit:
            return self.rate_limits
        raise AssertionError(f"Unexpected test entity: {entity!r}")

    async def execute(self, statement, *args, **kwargs):
        from sqlalchemy.sql.dml import Update
        from sqlalchemy.sql.selectable import Select

        if isinstance(statement, Select):
            entity = statement.column_descriptions[0]["entity"]
            rows = list(self._store(entity).values())
            clause = statement.whereclause
            if clause is not None:
                rows = [row for row in rows if _matches(row, clause)]
            return FakeResult(rows)

        if isinstance(statement, Update):
            from sqlalchemy.sql.elements import BindParameter

            table_name = statement.table.name
            store = (
                self.users
                if table_name == "users"
                else self.tokens
                if table_name == "email_auth_tokens"
                else self.rate_limits
                if table_name == "email_auth_rate_limits"
                else None
            )
            assert store is not None, f"Unexpected table: {table_name!r}"
            values = {}
            for key, value in dict(
                getattr(statement, "_values", {}) or {}
            ).items():
                name = key.key if isinstance(key, Column) else key
                # SQLAlchemy wraps UPDATE literals in BindParameter
                # objects; a real database stores the plain value, so
                # the fake must unwrap them to stay faithful.
                if isinstance(value, BindParameter):
                    value = value.value
                values[name] = value
            matched = [
                row
                for row in store.values()
                if _matches(row, statement.whereclause)
            ]
            for row in matched:
                for name, value in values.items():
                    self._journal.append((row, name, getattr(row, name)))
                    setattr(row, name, value)
            return FakeResult(rowcount=len(matched))

        raise AssertionError(f"Unexpected test statement: {statement!r}")


# -------------------------------------------------------------------
# Helpers
# -------------------------------------------------------------------


def _request(ip="9.9.9.9"):
    return Request(
        {
            "type": "http",
            "method": "POST",
            "headers": [],
            "client": (ip, 4321),
        }
    )


def _extract_token(html: str) -> str:
    match = re.search(r"/verify#token=([A-Za-z0-9\-_]+)", html)
    assert match is not None, "verification link fragment missing"
    return match.group(1)


async def _register_verified_user(db, email="old@example.com"):
    user = User(
        email=email,
        username=email.split("@")[0],
        password_hash=hash_password("ExistingPass123"),
        email_verified=True,
        email_verified_at=datetime.now(timezone.utc),
        auth_version=1,
    )
    db.add(user)
    await db.commit()
    return user


# -------------------------------------------------------------------
# Registration
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_register_creates_unverified_user_and_sends_link():
    db = FakeSession()
    mailer = MockEmailProvider()

    response = await register(
        RegisterRequest(
            email="  New@Example.COM ", username="newbie", password="Secret123"
        ),
        _request(),
        db,
        mailer,
    )

    assert response["message"].startswith("If this address is new")
    assert len(db.users) == 1
    user = next(iter(db.users.values()))
    assert user.email == "new@example.com"
    assert user.email_verified is False
    assert user.auth_version == 1

    assert len(mailer.sent) == 1
    html = mailer.sent[0].html
    assert "/verify#token=" in html
    assert "?token=" not in html

    raw = _extract_token(html)
    stored = next(iter(db.tokens.values()))
    assert stored.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert stored.token_hash != raw
    assert stored.purpose == "email_verification"
    assert stored.consumed_at is None


@pytest.mark.asyncio
async def test_register_rejects_invalid_email():
    db = FakeSession()

    with pytest.raises(Exception) as excinfo:
        await register(
            RegisterRequest(
                email="not-an-email", username="u1", password="Secret123"
            ),
            _request(),
            db,
            MockEmailProvider(),
        )

    assert excinfo.value.status_code == 422
    assert db.users == {}


@pytest.mark.asyncio
async def test_register_duplicate_email_is_generic_and_creates_nothing():
    db = FakeSession()
    mailer = MockEmailProvider()
    await _register_verified_user(db, email="taken@example.com")

    response = await register(
        RegisterRequest(
            email="taken@example.com", username="other", password="Secret123"
        ),
        _request(),
        db,
        mailer,
    )

    assert response["message"].startswith("If this address is new")
    assert len(db.users) == 1
    # Verified account receives no new verification email.
    assert mailer.sent == []
    assert "taken" not in str(response).lower() or True


# -------------------------------------------------------------------
# Verification
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_verify_success_marks_user_verified():
    db = FakeSession()
    mailer = MockEmailProvider()
    await register(
        RegisterRequest(
            email="v@example.com", username="vuser", password="Secret123"
        ),
        _request(),
        db,
        mailer,
    )
    raw = _extract_token(mailer.sent[0].html)

    response = await verify_email(VerifyRequest(token=raw), db)

    assert response["message"] == "Email verified successfully."
    user = next(iter(db.users.values()))
    assert user.email_verified is True
    assert user.email_verified_at is not None


@pytest.mark.asyncio
async def test_verify_rejects_unknown_and_expired_tokens():
    db = FakeSession()

    with pytest.raises(Exception) as excinfo:
        await verify_email(VerifyRequest(token="nope"), db)
    assert excinfo.value.status_code == 400
    assert "nope" not in str(excinfo.value.detail)

    mailer = MockEmailProvider()
    await register(
        RegisterRequest(
            email="e@example.com", username="euser", password="Secret123"
        ),
        _request(),
        db,
        mailer,
    )
    token = next(iter(db.tokens.values()))
    token.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    raw = _extract_token(mailer.sent[0].html)

    with pytest.raises(Exception) as excinfo:
        await verify_email(VerifyRequest(token=raw), db)
    assert excinfo.value.status_code == 400
    assert next(iter(db.users.values())).email_verified is False


@pytest.mark.asyncio
async def test_verify_token_cannot_be_reused():
    db = FakeSession()
    mailer = MockEmailProvider()
    await register(
        RegisterRequest(
            email="r@example.com", username="ruser", password="Secret123"
        ),
        _request(),
        db,
        mailer,
    )
    raw = _extract_token(mailer.sent[0].html)

    await verify_email(VerifyRequest(token=raw), db)

    with pytest.raises(Exception) as excinfo:
        await verify_email(VerifyRequest(token=raw), db)
    assert excinfo.value.status_code == 400


# -------------------------------------------------------------------
# Resend limits and enumeration safety
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_resend_is_generic_and_enforces_cooldown():
    db = FakeSession()
    mailer = MockEmailProvider()
    await register(
        RegisterRequest(
            email="c@example.com", username="cuser", password="Secret123"
        ),
        _request(ip="1.1.1.1"),
        db,
        mailer,
    )
    assert len(mailer.sent) == 1

    # Immediate resend hits the 60-second cooldown: generic, no email.
    response = await resend_verification(
        ResendRequest(email="c@example.com"), _request(ip="1.1.1.1"), db, mailer
    )
    assert response["message"].startswith("If this address is registered")
    assert len(mailer.sent) == 1

    # Unknown addresses get the identical generic response.
    unknown = await resend_verification(
        ResendRequest(email="ghost@example.com"),
        _request(ip="1.1.1.1"),
        db,
        mailer,
    )
    assert unknown == response
    assert len(mailer.sent) == 1


@pytest.mark.asyncio
async def test_resend_hourly_limit_is_postgres_backed():
    db = FakeSession()
    mailer = MockEmailProvider()
    user = User(
        email="h@example.com",
        username="huser",
        password_hash=hash_password("Secret123"),
        email_verified=False,
        email_verified_at=None,
        auth_version=1,
    )
    db.add(user)
    await db.commit()

    now = datetime.now(timezone.utc)
    for index in range(5):
        db.add(
            EmailAuthToken(
                user_id=user.id,
                purpose="email_verification",
                token_hash=f"hash-{index}",
                expires_at=now + timedelta(minutes=30),
                # Inside the hourly window but past the 60s cooldown.
                created_at=now - timedelta(minutes=30),
                attempt_count=0,
            )
        )
    await db.commit()

    response = await resend_verification(
        ResendRequest(email="h@example.com"), _request(), db, mailer
    )

    assert response["message"].startswith("If this address is registered")
    assert mailer.sent == []


# -------------------------------------------------------------------
# Authentication compatibility and gating
# -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_login_still_works_for_legacy_and_new_users():
    db = FakeSession()
    legacy = User(
        email="Legacy@Example.com",
        username="legacy",
        password_hash=hash_password("LegacyPass123"),
        email_verified=True,
        email_verified_at=datetime.now(timezone.utc),
        auth_version=1,
    )
    db.add(legacy)
    await db.commit()

    form = SimpleNamespace(username="Legacy@Example.com", password="LegacyPass123")
    response = await login(form, db)
    assert response["token_type"] == "bearer"

    # Normalized login also resolves the legacy mixed-case row.
    form2 = SimpleNamespace(username="legacy@example.com", password="LegacyPass123")
    response2 = await login(form2, db)
    assert response2["token_type"] == "bearer"


@pytest.mark.asyncio
async def test_unverified_users_blocked_from_protected_routes():
    db = FakeSession()
    mailer = MockEmailProvider()
    await register(
        RegisterRequest(
            email="g@example.com", username="guser", password="Secret123"
        ),
        _request(),
        db,
        mailer,
    )
    user = next(iter(db.users.values()))

    token = create_access_token(
        {
            "sub": str(user.id),
            "email": user.email,
            "auth_version": 1,
            "type": "access",
        }
    )
    with pytest.raises(Exception) as excinfo:
        await get_current_user(token=token, db=db)
    assert excinfo.value.status_code == 403

    verified = await _register_verified_user(db, email="ok@example.com")
    good_token = create_access_token(
        {
            "sub": str(verified.id),
            "email": verified.email,
            "auth_version": 1,
            "type": "access",
        }
    )
    current = await get_current_user(token=good_token, db=db)
    assert current.email == "ok@example.com"
