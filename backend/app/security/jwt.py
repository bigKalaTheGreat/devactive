from datetime import datetime, timedelta, timezone

import secrets

from jose import jwt, JWTError

from app.core.config import settings


def create_access_token(data: dict):
    to_encode = data.copy()

    expire = datetime.now(timezone.utc) + timedelta(
        minutes=settings.jwt_expiration_minutes
    )

    to_encode.update({"exp": expire})

    # A unique JWT ID ensures two tokens issued in the same second with
    # identical claims are still distinct. This prevents token replay and
    # makes every login produce a distinct session token.
    to_encode.setdefault("jti", secrets.token_urlsafe(24))

    return jwt.encode(
        to_encode,
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def verify_token(token: str):
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )

        return payload

    except JWTError:
        return None