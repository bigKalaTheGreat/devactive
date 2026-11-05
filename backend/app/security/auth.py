from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.database.connection import get_database
from app.database.models import User
from app.users.types import get_user_type


oauth2_scheme = OAuth2PasswordBearer(
    tokenUrl="/auth/login"
)


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_database),
):
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
        )

        # Refresh tokens cannot be used to access protected routes.
        if payload.get("type") == "refresh":
            raise HTTPException(
                status_code=401,
                detail="Refresh token cannot be used here",
            )

        user_id = payload.get("sub")

        if user_id is None:
            raise HTTPException(
                status_code=401,
                detail="Invalid token",
            )

    except JWTError:
        raise HTTPException(
            status_code=401,
            detail="Invalid token",
        )

    result = await db.execute(
        select(User).where(User.id == int(user_id))
    )

    user = result.scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=404,
            detail="User not found",
        )

    token_version = payload.get("auth_version")

    if token_version is None:
        # Legacy JWT issued before auth_version claims: reject
        # explicitly rather than silently treating it as valid.
        raise HTTPException(
            status_code=401,
            detail="Session expired. Please log in again.",
        )

    if token_version != (user.auth_version or 1):
        raise HTTPException(
            status_code=401,
            detail="Session expired. Please log in again.",
        )

    # New accounts must verify their email before accessing protected
    # functionality. Existing accounts were backfilled as verified by
    # migration; getattr keeps the interface compatible with User rows
    # that predate the verification columns.
    if not getattr(user, "email_verified", True):
        raise HTTPException(
            status_code=403,
            detail="Email verification required.",
        )

    # Convert the database User into NormalUser or VIPUser.
    return get_user_type(user)