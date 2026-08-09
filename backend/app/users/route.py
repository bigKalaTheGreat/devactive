from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.security.dependencies import get_current_user
from app.users.types import BaseUser, VIPUser


router = APIRouter(
    prefix="/users",
    tags=["Users"],
)


@router.get("/me")
async def get_me(
    current_user: BaseUser = Depends(get_current_user),
):
    return {
        "id": current_user.id,
        "email": current_user.email,
        "username": current_user.username,
        "is_vip": current_user.is_vip,
        "user_class": current_user.__class__.__name__,
    }


@router.post("/vip/activate")
async def activate_vip(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    if isinstance(current_user, VIPUser):
        raise HTTPException(
            status_code=400,
            detail="User is already VIP",
        )

    current_user.user.user_type = "vip"
    current_user.user.is_vip = True
    current_user.user.vip_expires_at = None

    await db.commit()
    await db.refresh(current_user.user)

    return {
        "message": "VIP activated successfully",
        "user_id": current_user.id,
        "is_vip": current_user.user.is_vip,
        "user_class": "VIPUser",
    }


@router.post("/vip/deactivate")
async def deactivate_vip(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    if not current_user.is_vip:
        raise HTTPException(
            status_code=400,
            detail="User is not VIP",
        )

    if isinstance(current_user, VIPUser):
        current_user.deactivate_vip()

    await db.commit()
    await db.refresh(current_user.user)

    return {
        "message": "VIP deactivated successfully",
        "user_id": current_user.id,
        "is_vip": current_user.user.is_vip,
        "user_class": "NormalUser",
    }