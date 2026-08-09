from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import User
from app.security.jwt import create_access_token
from app.security.password import hash_password, verify_password


router = APIRouter(
    prefix="/auth",
    tags=["Authentication"],
)


@router.post("/register")
async def register(
    email: str,
    username: str,
    password: str,
    db: AsyncSession = Depends(get_database),
):
    existing_user = await db.execute(
        select(User).where(User.email == email)
    )

    if existing_user.scalar_one_or_none():
        raise HTTPException(
            status_code=400,
            detail="Email already registered",
        )

    user = User(
        email=email,
        username=username,
        password_hash=hash_password(password),
    )

    db.add(user)

    await db.commit()
    await db.refresh(user)

    return {
        "message": "User created successfully",
        "user_id": user.id,
    }


@router.post("/login")
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_database),
):
    result = await db.execute(
        select(User).where(User.email == form_data.username)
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
            "type": "access",
        }
    )

    return {
        "access_token": token,
        "token_type": "bearer",
    }