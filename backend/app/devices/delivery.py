"""Task delivery queue (Stage 3.5: delivery only, never execution).

A console task (``EngineeringExperience``) is assigned to the
active device of an authorized managed project. Devices poll and
claim with their own credentials; the server derives identity
from the credential, never from client fields. Claims are atomic
single-row updates so repeated polling cannot duplicate them.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Device,
    EngineeringExperience,
    ManagedProject,
    TaskDelivery,
)
from app.devices.service import (
    DEVICE_ACTIVE,
    PROJECT_AUTHORIZED,
    DeviceForbidden,
)

DELIVERY_TTL_HOURS = 24

STATUS_PENDING = "pending"
STATUS_CLAIMED = "claimed"
STATUS_DELIVERED = "delivered"
STATUS_CANCELLED = "cancelled"
STATUS_EXPIRED = "expired"

_ACTIVE_STATES = (STATUS_PENDING, STATUS_CLAIMED)


class DeliveryError(ValueError):
    """Invalid delivery request, state, or ownership."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


async def _owned_project(
    db: AsyncSession, *, user_id: int, project_id: int
) -> ManagedProject | None:
    result = await db.execute(
        select(ManagedProject).where(ManagedProject.id == project_id)
    )
    project = result.scalar_one_or_none()
    if project is None or project.user_id != user_id:
        return None
    return project


async def _owned_experience(
    db: AsyncSession, *, user_id: int, experience_id: int
) -> EngineeringExperience | None:
    result = await db.execute(
        select(EngineeringExperience).where(
            EngineeringExperience.id == experience_id
        )
    )
    experience = result.scalar_one_or_none()
    if experience is None or experience.user_id != user_id:
        return None
    return experience


async def create_delivery(
    db: AsyncSession,
    *,
    user_id: int,
    project_id: int,
    experience_id: int,
    ttl_hours: float = DELIVERY_TTL_HOURS,
) -> TaskDelivery:
    """Assign an owned task to an authorized project (owner JWT).

    Requires: project owned + authorized, reporting device active,
    task owned by the same user. Refuses a second live delivery
    for the same task/project pair.
    """
    project = await _owned_project(
        db, user_id=user_id, project_id=project_id
    )
    if project is None:
        raise DeliveryError("Project not found.")
    if project.status != PROJECT_AUTHORIZED:
        raise DeliveryError("Project is not authorized.")
    device = (
        await db.execute(select(Device).where(Device.id == project.device_id))
    ).scalar_one_or_none()
    if device is None or device.status != DEVICE_ACTIVE:
        raise DeviceForbidden("The reporting device is not active.")
    experience = await _owned_experience(
        db, user_id=user_id, experience_id=experience_id
    )
    if experience is None:
        raise DeliveryError("Task not found.")
    existing = await db.execute(
        select(TaskDelivery).where(
            TaskDelivery.experience_id == experience_id,
            TaskDelivery.managed_project_id == project_id,
            TaskDelivery.status.in_(_ACTIVE_STATES),
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise DeliveryError(
            "This task already has a live delivery for the project."
        )
    if ttl_hours <= 0:
        raise DeliveryError("ttl_hours must be positive.")
    delivery = TaskDelivery(
        experience_id=experience_id,
        managed_project_id=project_id,
        device_id=device.id,
        user_id=user_id,
        status=STATUS_PENDING,
        expires_at=_utcnow() + timedelta(hours=ttl_hours),
    )
    db.add(delivery)
    await db.commit()
    await db.refresh(delivery)
    return delivery


async def sweep_expired(
    db: AsyncSession, *, device_id: int | None = None
) -> int:
    """Mark past-due live deliveries expired. Returns rows changed."""
    now = _utcnow()
    stmt = (
        update(TaskDelivery)
        .where(
            TaskDelivery.status.in_(_ACTIVE_STATES),
            TaskDelivery.expires_at <= now,
        )
        .values(status=STATUS_EXPIRED)
    )
    if device_id is not None:
        stmt = stmt.where(TaskDelivery.device_id == device_id)
    result = await db.execute(stmt)
    await db.commit()
    return result.rowcount or 0


async def list_device_deliveries(
    db: AsyncSession, *, device: Device, include_terminal: bool = True
) -> list[TaskDelivery]:
    """Deliveries for the authenticated device, newest first."""
    await sweep_expired(db, device_id=device.id)
    stmt = (
        select(TaskDelivery)
        .where(TaskDelivery.device_id == device.id)
        .order_by(TaskDelivery.created_at.desc())
        .limit(100)
    )
    if not include_terminal:
        stmt = stmt.where(TaskDelivery.status.in_(_ACTIVE_STATES))
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_device_delivery(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> TaskDelivery | None:
    """One delivery iff it belongs to the authenticated device."""
    result = await db.execute(
        select(TaskDelivery).where(TaskDelivery.id == delivery_id)
    )
    delivery = result.scalar_one_or_none()
    if delivery is None or delivery.device_id != device.id:
        return None
    return delivery


async def claim_delivery(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> TaskDelivery:
    """Atomically claim a pending delivery for the device.

    The single UPDATE only fires when the row is still pending,
    unexpired, and assigned to this device — concurrent or
    repeated claims affect zero rows and are rejected. The
    project must still be authorized at claim time.
    """
    delivery = await get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise DeliveryError("Delivery not found.")
    if delivery.status != STATUS_PENDING:
        raise DeliveryError(
            f"Delivery is {delivery.status}, not pending."
        )
    if delivery.expires_at <= _utcnow():
        await sweep_expired(db, device_id=device.id)
        raise DeliveryError("Delivery has expired.")
    project = (
        await db.execute(
            select(ManagedProject).where(
                ManagedProject.id == delivery.managed_project_id
            )
        )
    ).scalar_one_or_none()
    if project is None or project.status != PROJECT_AUTHORIZED:
        raise DeliveryError("Project is not authorized.")
    now = _utcnow()
    result = await db.execute(
        update(TaskDelivery)
        .where(
            TaskDelivery.id == delivery_id,
            TaskDelivery.device_id == device.id,
            TaskDelivery.status == STATUS_PENDING,
            TaskDelivery.expires_at > now,
        )
        .values(
            status=STATUS_CLAIMED,
            claimed_at=now,
            claim_count=TaskDelivery.claim_count + 1,
        )
    )
    await db.commit()
    if (result.rowcount or 0) == 0:
        raise DeliveryError("Delivery was already claimed.")
    await db.refresh(delivery)
    return delivery


async def ack_delivered(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> TaskDelivery:
    """Record receipt of a claimed delivery (polling acknowledgement)."""
    result = await db.execute(
        update(TaskDelivery)
        .where(
            TaskDelivery.id == delivery_id,
            TaskDelivery.device_id == device.id,
            TaskDelivery.status == STATUS_CLAIMED,
        )
        .values(status=STATUS_DELIVERED, delivered_at=_utcnow())
    )
    await db.commit()
    if (result.rowcount or 0) == 0:
        raise DeliveryError("Delivery is not claimed by this device.")
    delivery = await get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    assert delivery is not None
    return delivery


async def cancel_delivery(
    db: AsyncSession,
    *,
    user_id: int,
    delivery_id: int,
    reason: str | None = None,
) -> TaskDelivery:
    """Owner cancels a live delivery. Terminal states are refused."""
    result = await db.execute(
        select(TaskDelivery).where(TaskDelivery.id == delivery_id)
    )
    delivery = result.scalar_one_or_none()
    if delivery is None or delivery.user_id != user_id:
        raise DeliveryError("Delivery not found.")
    if delivery.status not in _ACTIVE_STATES:
        raise DeliveryError(
            f"Delivery is {delivery.status} and cannot be cancelled."
        )
    delivery.status = STATUS_CANCELLED
    delivery.cancel_reason = (reason or "").strip() or None
    await db.commit()
    await db.refresh(delivery)
    return delivery


async def experience_brief(
    db: AsyncSession, *, experience_id: int
) -> dict:
    """Task title/description for delivery display (metadata only)."""
    result = await db.execute(
        select(EngineeringExperience).where(
            EngineeringExperience.id == experience_id
        )
    )
    experience = result.scalar_one_or_none()
    if experience is None:
        return {"title": None, "description": None}
    return {
        "title": experience.title,
        "description": experience.description,
    }
