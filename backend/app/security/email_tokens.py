"""Email verification token helpers (Stage 3).

Pure helpers with no database or network access. Raw tokens are
generated with a cryptographically secure generator, only SHA-256
hashes are stored, and raw tokens never appear in logs or errors.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import datetime, timedelta

from app.security.password import validate_password

EMAIL_VERIFICATION_PURPOSE = "email_verification"
PASSWORD_RESET_PURPOSE = "password_reset"

_TOKEN_BYTES = 32
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(raw_email: str) -> str:
    """Normalize and validate an email address.

    Raises ValueError with a safe message when invalid.
    """
    email = (raw_email or "").strip().lower()

    if not email or len(email) > 255 or not _EMAIL_RE.match(email):
        raise ValueError("Invalid email address")

    return email


def validate_registration(
    email: str, username: str, password: str
) -> str:
    """Validate registration inputs, returning the normalized email."""
    normalized = normalize_email(email)

    clean_username = (username or "").strip()

    if not clean_username or len(clean_username) > 100:
        raise ValueError("Invalid username")

    validate_password(password)

    return normalized


def generate_raw_token() -> str:
    """Generate a cryptographically secure one-time token."""
    return secrets.token_urlsafe(_TOKEN_BYTES)


def hash_token(raw_token: str) -> str:
    """Hash a token for storage; raw tokens are never stored."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verification_link(frontend_base_url: str, raw_token: str) -> str:
    """Build a verification link with the token in the URL fragment.

    The fragment is never sent to the server on link open; the frontend
    extracts it and POSTs it as JSON.
    """
    base = (frontend_base_url or "").rstrip("/")

    return f"{base}/verify#token={raw_token}"


def reset_link(frontend_base_url: str, raw_token: str) -> str:
    """Build a password-reset link with the token in the URL fragment."""
    base = (frontend_base_url or "").rstrip("/")

    return f"{base}/reset-password#token={raw_token}"


def token_expiry(now: datetime, expires_minutes: int) -> datetime:
    """Compute a token expiry timestamp from now."""
    return now + timedelta(minutes=expires_minutes)
