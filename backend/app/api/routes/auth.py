import hashlib
import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.connection import get_database
from app.database.models import AuthRateLimit, EmailAuthToken, User
from app.email.base import EmailMessage, EmailProvider
from app.email.factory import get_email_provider
from app.security.email_tokens import (
    EMAIL_VERIFICATION_PURPOSE,
    PASSWORD_RESET_PURPOSE,
    generate_raw_token,
    hash_token,
    normalize_email,
    reset_link,
    token_expiry,
    validate_registration,
    verification_link,
)
from app.security.jwt import create_access_token
from app.security.password import (
    hash_password,
    validate_password,
    verify_password,
)


logger = logging.getLogger(__name__)


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


# -------------------------------------------------------------------
# Request models (JSON bodies — passwords and tokens never travel in
# query parameters or URLs on the backend API).
# -------------------------------------------------------------------


class RegisterRequest(BaseModel):
    email: str = Field(min_length=1, max_length=255)
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1)


class VerifyRequest(BaseModel):
    token: str = Field(min_length=1)


class ResendRequest(BaseModel):
    email: str = Field(min_length=1, max_length=255)


class ForgotRequest(BaseModel):
    email: str = Field(min_length=1, max_length=255)


class ResetRequest(BaseModel):
    token: str = Field(min_length=1)
    new_password: str = Field(min_length=1)


# -------------------------------------------------------------------
# Dependencies
# -------------------------------------------------------------------


async def get_mailer() -> EmailProvider:
    """Return the configured email provider (overridable in tests)."""
    return get_email_provider()


# -------------------------------------------------------------------
# Rate limiting
# -------------------------------------------------------------------
# Per-account issuance limits are enforced from PostgreSQL token rows
# and per-IP limits from PostgreSQL rate-limit buckets, so both are
# shared across backend workers. Raw IPs are never stored; only
# SHA-256 bucket hashes persist. All six auth endpoints (register,
# verify, resend-verification, forgot-password, reset-password, login)
# share the hourly per-IP bucket.

async def _optional_request(request: Request) -> Request | None:
    """Expose the ASGI request as an optional dependency.

    Endpoints stay callable without a request (direct calls in tests,
    internal reuse such as register delegating to resend), while
    FastAPI injects the real request in production. A bare
    `Request | None = None` parameter would make FastAPI treat it as a
    Pydantic field and fail route setup.
    """
    return request


IP_SCOPE = "auth_ip"

_IP_WINDOW = timedelta(hours=1)
_IP_MAX_PER_WINDOW = 30

# Heavily probed single-use tokens stop working even before expiry.
# Unknown hashes have no row to count against, so shared per-IP limits
# remain the primary anti-guessing control; this cap is defense in
# depth for rows an attacker keeps resubmitting.
_MAX_TOKEN_ATTEMPTS = 10


def _ip_bucket_hash(client_ip: str) -> str:
    return hashlib.sha256(f"auth_ip|{client_ip}".encode("utf-8")).hexdigest()


def _client_ip(request: Request | None) -> str:
    # Direct calls (tests, internal reuse) may omit the request or pass
    # the Depends placeholder; only a real Request carries a client IP.
    if not isinstance(request, Request) or request.client is None:
        return "unknown"

    return request.client.host


async def _check_ip_limit(
    db: AsyncSession, client_ip: str, now: datetime
) -> None:
    """Enforce the shared hourly per-IP limit, resetting each window.

    The bucket increment is committed immediately so the limit holds
    across workers even when the endpoint later returns without
    committing (generic unknown-account responses, 400s, 429s). This
    runs before any endpoint writes, so committing here is safe.
    """
    window_start = now.replace(minute=0, second=0, microsecond=0)
    bucket = _ip_bucket_hash(client_ip)

    result = await db.execute(
        select(AuthRateLimit).where(AuthRateLimit.bucket_hash == bucket)
    )
    row = result.scalar_one_or_none()

    if row is None or row.window_started_at < window_start:
        if row is None:
            db.add(
                AuthRateLimit(
                    bucket_hash=bucket,
                    scope=IP_SCOPE,
                    window_started_at=window_start,
                    attempt_count=1,
                )
            )
        else:
            row.window_started_at = window_start
            row.attempt_count = 1

        try:
            await db.flush()
            await db.commit()
        except IntegrityError:
            # Another worker inserted the bucket concurrently; fall
            # through to the shared increment path below. This runs
            # before any endpoint writes, so rollback is safe here.
            await db.rollback()
            result = await db.execute(
                select(AuthRateLimit).where(
                    AuthRateLimit.bucket_hash == bucket
                )
            )
            row = result.scalar_one_or_none()

            if row is None:
                return

            row.attempt_count += 1
            await db.flush()
            await db.commit()

            if row.attempt_count > _IP_MAX_PER_WINDOW:
                raise HTTPException(
                    status_code=429,
                    detail="Too many requests. Please try again later.",
                )

            return

        return

    if row.attempt_count >= _IP_MAX_PER_WINDOW:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please try again later.",
        )

    row.attempt_count += 1
    await db.flush()
    await db.commit()


async def _token_limited(
    db: AsyncSession, user_id: int, purpose: str, now: datetime
) -> bool:
    """Check PostgreSQL-backed issuance cooldown and hourly limits."""
    result = await db.execute(
        select(EmailAuthToken).where(
            EmailAuthToken.user_id == user_id,
            EmailAuthToken.purpose == purpose,
        )
    )
    tokens = result.scalars().all()

    if tokens:
        latest = max(token.created_at for token in tokens)

        if now - latest < timedelta(
            seconds=settings.email_resend_cooldown_seconds
        ):
            return True

    hour_ago = now - timedelta(hours=1)
    recent_count = sum(1 for token in tokens if token.created_at >= hour_ago)

    return recent_count >= settings.email_max_attempts_per_hour


async def _verification_limited(
    db: AsyncSession, user_id: int, now: datetime
) -> bool:
    """Check PostgreSQL-backed resend cooldown and hourly limits."""
    return await _token_limited(
        db, user_id, EMAIL_VERIFICATION_PURPOSE, now
    )


async def _issue_token(
    db: AsyncSession, user: User, purpose: str, lifetime_minutes: int,
    now: datetime,
) -> EmailAuthToken:
    """Create a single-use token row and invalidate older ones."""
    raw_token = generate_raw_token()

    token = EmailAuthToken(
        user_id=user.id,
        purpose=purpose,
        token_hash=hash_token(raw_token),
        expires_at=token_expiry(now, lifetime_minutes),
        created_at=now,
        attempt_count=0,
    )
    token._raw_token = raw_token  # type: ignore[attr-defined]

    db.add(token)
    await db.flush()

    # Older outstanding tokens of the same purpose must not survive.
    await db.execute(
        update(EmailAuthToken)
        .where(
            EmailAuthToken.user_id == user.id,
            EmailAuthToken.purpose == purpose,
            EmailAuthToken.consumed_at.is_(None),
            EmailAuthToken.id != token.id,
        )
        .values(consumed_at=now)
    )

    return token


async def _issue_verification_token(
    db: AsyncSession, user: User, now: datetime
) -> EmailAuthToken:
    """Create a verification token row and invalidate older ones."""
    return await _issue_token(
        db,
        user,
        EMAIL_VERIFICATION_PURPOSE,
        settings.email_verification_token_expires_minutes,
        now,
    )


async def _send_verification_email(
    mailer: EmailProvider, address: str, raw_token: str
) -> None:
    link = verification_link(settings.frontend_base_url, raw_token)

    result = await mailer.send(
        EmailMessage(
            to=address,
            subject="Verify your DevActive email",
            html=(
                "<p>Verify your DevActive email by opening this link:</p>"
                f'<p><a href="{link}">Verify email</a></p>'
                "<p>This link expires in 30 minutes and can only be used once.</p>"
            ),
            text=(
                "Verify your DevActive email by opening this link:\n"
                f"{link}\n"
                "This link expires in 30 minutes and can only be used once."
            ),
        )
    )

    if not result.success:
        # Never log the address token material; report delivery failure.
        logger.warning("Verification email delivery failed")


async def _send_password_reset_email(
    mailer: EmailProvider, address: str, raw_token: str
) -> None:
    link = reset_link(settings.frontend_base_url, raw_token)

    result = await mailer.send(
        EmailMessage(
            to=address,
            subject="Reset your DevActive password",
            html=(
                "<p>Reset your DevActive password by opening this link:</p>"
                f'<p><a href="{link}">Reset password</a></p>'
                "<p>This link expires in 30 minutes and can only be used once. "
                "If you did not request this, you can ignore this email.</p>"
            ),
            text=(
                "Reset your DevActive password by opening this link:\n"
                f"{link}\n"
                "This link expires in 30 minutes and can only be used once. "
                "If you did not request this, you can ignore this email."
            ),
        )
    )

    if not result.success:
        # Never log the address token material; report delivery failure.
        logger.warning("Password reset email delivery failed")


async def _record_token_attempt(
    db: AsyncSession, token: EmailAuthToken, now: datetime
) -> None:
    """Persist one failed attempt against a known token row.

    Committed immediately so probing is recorded even though the
    endpoint answers with a generic 400 and never commits. Best
    effort: concurrent failures may overwrite each other's count, but
    the atomic claim below remains the gating control.
    """
    new_count = (token.attempt_count or 0) + 1
    await db.execute(
        update(EmailAuthToken)
        .where(EmailAuthToken.id == token.id)
        .values(
            attempt_count=new_count,
            last_attempt_at=now,
        )
    )
    token.attempt_count = new_count
    token.last_attempt_at = now
    await db.flush()
    await db.commit()


async def _consume_token(
    db: AsyncSession, token_hash: str, purpose: str, now: datetime
) -> EmailAuthToken | None:
    """Atomically consume a single-use token; concurrent reuse fails."""
    result = await db.execute(
        select(EmailAuthToken).where(
            EmailAuthToken.token_hash == token_hash,
        )
    )
    token = result.scalar_one_or_none()

    if token is None:
        # Unknown hash: nothing to record; the shared per-IP limit on
        # the endpoint is the anti-guessing control.
        return None

    if (
        token.purpose != purpose
        or token.consumed_at is not None
        or token.expires_at <= now
        or (token.attempt_count or 0) >= _MAX_TOKEN_ATTEMPTS
    ):
        await _record_token_attempt(db, token, now)
        return None

    claimed = await db.execute(
        update(EmailAuthToken)
        .where(
            EmailAuthToken.id == token.id,
            EmailAuthToken.consumed_at.is_(None),
            EmailAuthToken.attempt_count < _MAX_TOKEN_ATTEMPTS,
        )
        .values(
            consumed_at=now,
            attempt_count=(token.attempt_count or 0) + 1,
            last_attempt_at=now,
        )
    )

    if claimed.rowcount != 1:
        # Another request consumed the token concurrently, or the cap
        # was reached between the read and the claim.
        await db.rollback()
        return None

    token.consumed_at = now
    token.attempt_count = (token.attempt_count or 0) + 1
    token.last_attempt_at = now

    return token


_GENERIC_REGISTER_MESSAGE = (
    "If this address is new to DevActive, a verification link has been sent."
)
_GENERIC_RESEND_MESSAGE = (
    "If this address is registered and unverified, "
    "a verification link has been sent."
)


@router.post("/register", status_code=201)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_database),
    mailer: EmailProvider = Depends(get_mailer),
):
    now = datetime.now(timezone.utc)
    await _check_ip_limit(db, _client_ip(request), now)

    try:
        email = validate_registration(
            payload.email, payload.username, payload.password
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    username = payload.username.strip()

    try:
        password_hash = hash_password(payload.password)
    except ValueError:
        raise HTTPException(status_code=422, detail="Invalid password")

    existing = await db.execute(select(User).where(User.email == email))

    if existing.scalar_one_or_none() is not None:
        # Same generic response as a new registration: no enumeration.
        await resend_verification(
            ResendRequest(email=email),
            request,
            db,
            mailer,
        )
        return {"message": _GENERIC_REGISTER_MESSAGE}

    name_clash = await db.execute(
        select(User).where(User.username == username)
    )

    if name_clash.scalar_one_or_none() is not None:
        return {"message": _GENERIC_REGISTER_MESSAGE}

    user = User(
        email=email,
        username=username,
        password_hash=password_hash,
        email_verified=False,
        email_verified_at=None,
        auth_version=1,
    )

    db.add(user)

    try:
        await db.flush()
    except IntegrityError:
        # Concurrent duplicate registration: no enumeration, no duplicate.
        await db.rollback()
        return {"message": _GENERIC_REGISTER_MESSAGE}

    if await _verification_limited(db, user.id, now):
        await db.commit()
        return {"message": _GENERIC_REGISTER_MESSAGE}

    token = await _issue_verification_token(db, user, now)
    await db.commit()

    await _send_verification_email(mailer, email, token._raw_token)  # type: ignore[attr-defined]

    return {"message": _GENERIC_REGISTER_MESSAGE}


@router.post("/verify")
async def verify_email(
    payload: VerifyRequest,
    db: AsyncSession = Depends(get_database),
    request: Request | None = Depends(_optional_request),
):
    now = datetime.now(timezone.utc)
    await _check_ip_limit(db, _client_ip(request), now)
    token = await _consume_token(
        db,
        hash_token(payload.token.strip()),
        EMAIL_VERIFICATION_PURPOSE,
        now,
    )

    if token is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired verification link.",
        )

    user_result = await db.execute(select(User).where(User.id == token.user_id))
    user = user_result.scalar_one_or_none()

    if user is None:
        await db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired verification link.",
        )

    user.email_verified = True
    user.email_verified_at = now

    # Any other outstanding verification tokens are no longer valid.
    await db.execute(
        update(EmailAuthToken)
        .where(
            EmailAuthToken.user_id == user.id,
            EmailAuthToken.purpose == EMAIL_VERIFICATION_PURPOSE,
            EmailAuthToken.consumed_at.is_(None),
            EmailAuthToken.id != token.id,
        )
        .values(consumed_at=now)
    )

    await db.commit()

    return {"message": "Email verified successfully."}


@router.post("/resend-verification")
async def resend_verification(
    payload: ResendRequest,
    request: Request,
    db: AsyncSession = Depends(get_database),
    mailer: EmailProvider = Depends(get_mailer),
):
    now = datetime.now(timezone.utc)
    await _check_ip_limit(db, _client_ip(request), now)

    try:
        email = normalize_email(payload.email)
    except ValueError:
        # Generic response even for malformed input: no enumeration.
        return {"message": _GENERIC_RESEND_MESSAGE}

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None or user.email_verified:
        return {"message": _GENERIC_RESEND_MESSAGE}

    if await _verification_limited(db, user.id, now):
        return {"message": _GENERIC_RESEND_MESSAGE}

    token = await _issue_verification_token(db, user, now)
    await db.commit()

    await _send_verification_email(mailer, email, token._raw_token)  # type: ignore[attr-defined]

    return {"message": _GENERIC_RESEND_MESSAGE}


_GENERIC_FORGOT_MESSAGE = (
    "If this address is registered, a password reset link has been sent."
)


@router.post("/forgot-password")
async def forgot_password(
    payload: ForgotRequest,
    request: Request,
    db: AsyncSession = Depends(get_database),
    mailer: EmailProvider = Depends(get_mailer),
):
    now = datetime.now(timezone.utc)
    await _check_ip_limit(db, _client_ip(request), now)

    try:
        email = normalize_email(payload.email)
    except ValueError:
        # Generic response even for malformed input: no enumeration.
        return {"message": _GENERIC_FORGOT_MESSAGE}

    result = await db.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()

    if user is None:
        return {"message": _GENERIC_FORGOT_MESSAGE}

    if await _token_limited(db, user.id, PASSWORD_RESET_PURPOSE, now):
        return {"message": _GENERIC_FORGOT_MESSAGE}

    token = await _issue_token(
        db,
        user,
        PASSWORD_RESET_PURPOSE,
        settings.password_reset_token_expires_minutes,
        now,
    )
    await db.commit()

    await _send_password_reset_email(mailer, email, token._raw_token)  # type: ignore[attr-defined]

    return {"message": _GENERIC_FORGOT_MESSAGE}


@router.post("/reset-password")
async def reset_password(
    payload: ResetRequest,
    db: AsyncSession = Depends(get_database),
    request: Request | None = Depends(_optional_request),
):
    now = datetime.now(timezone.utc)
    await _check_ip_limit(db, _client_ip(request), now)
    token = await _consume_token(
        db,
        hash_token(payload.token.strip()),
        PASSWORD_RESET_PURPOSE,
        now,
    )

    if token is None:
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset link.",
        )

    user_result = await db.execute(select(User).where(User.id == token.user_id))
    user = user_result.scalar_one_or_none()

    if user is None:
        await db.rollback()
        raise HTTPException(
            status_code=400,
            detail="Invalid or expired password reset link.",
        )

    try:
        validate_password(payload.new_password)
        password_hash = hash_password(payload.new_password)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc))

    # Password change, session invalidation marker, and sibling-token
    # invalidation commit atomically; old JWTs stop working at once.
    user.password_hash = password_hash
    user.auth_version = (user.auth_version or 0) + 1

    await db.execute(
        update(EmailAuthToken)
        .where(
            EmailAuthToken.user_id == user.id,
            EmailAuthToken.purpose == PASSWORD_RESET_PURPOSE,
            EmailAuthToken.consumed_at.is_(None),
            EmailAuthToken.id != token.id,
        )
        .values(consumed_at=now)
    )

    await db.commit()

    return {"message": "Password has been reset."}


@router.post("/login")
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_database),
    request: Request | None = Depends(_optional_request),
):
    now = datetime.now(timezone.utc)
    await _check_ip_limit(db, _client_ip(request), now)

    # Case-insensitive match so accounts created before email
    # normalization keep working with any casing.
    typed = (form_data.username or "").strip().lower()
    result = await db.execute(
        select(User).where(func.lower(User.email) == typed)
    )

    user = result.scalar_one_or_none()

    if not user:
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
        )

    if not verify_password(
        form_data.password,
        user.password_hash,
    ):
        raise HTTPException(
            status_code=401,
            detail="Invalid credentials",
        )

    token = create_access_token(
        {
            "sub": str(user.id),
            "email": user.email,
            "auth_version": user.auth_version or 1,
            "type": "access",
        }
    )

    return {
        "access_token": token,
        "token_type": "bearer",
    }
