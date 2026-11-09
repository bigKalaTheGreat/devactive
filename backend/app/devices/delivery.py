"""Task delivery queue (Stage 3.5: delivery only, never execution).

A console task (``EngineeringExperience``) is assigned to the
active device of an authorized managed project. Devices poll and
claim with their own credentials; the server derives identity
from the credential, never from client fields. Claims are atomic
single-row updates so repeated polling cannot duplicate them.

Revocation semantics (Stage 3.5.1):

* Revoking a device blocks all future device calls at
  authentication time. Rows already claimed by that device stay
  ``claimed`` — they are never auto-reassigned, auto-acked, or
  handed to another device. The outcome is either owner
  cancellation or TTL expiry (``expired``), after which the owner
  may issue a fresh delivery.
* Revoking a project's authorization blocks new claims/acks for
  that project's rows (enforced inside the guarded UPDATE, so a
  revocation racing an in-flight request still wins). Already
  delivered rows are unaffected history.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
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


class DeliveryNotFound(DeliveryError):
    """No such delivery for this caller (unknown id or wrong device)."""


class DeliveryExpired(DeliveryError):
    """The delivery TTL has passed; it can no longer be claimed/acked."""


class DeliveryConflict(DeliveryError):
    """State conflict: already claimed/delivered or a duplicate live row."""


class DeliveryUnauthorized(DeliveryError):
    """The delivery's project is not authorized."""


class DeliveryNotCancellable(DeliveryError):
    """Only live (pending/claimed) deliveries can be cancelled."""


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


async def _fresh_device_status(
    db: AsyncSession, *, device_id: int
) -> str | None:
    result = await db.execute(
        select(Device.status).where(Device.id == device_id)
    )
    return result.scalar_one_or_none()


async def _fresh_project_status(
    db: AsyncSession, *, project_id: int
) -> str | None:
    result = await db.execute(
        select(ManagedProject.status).where(
            ManagedProject.id == project_id
        )
    )
    return result.scalar_one_or_none()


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

    Task/project affinity: ``EngineeringExperience`` carries only
    free-form context (``project_name``/``project_root`` strings
    and an optional ``verification_task_id`` pointing at
    verification ground truth, not at a managed project). There is
    no reliable stored binding between a console task and a
    managed project, so no affinity rule is enforced here. The
    policy stays: same owner plus explicit project authorization.
    A partial unique index (see migration) backs the live-pair
    check against concurrent inserts.
    """
    project = await _owned_project(
        db, user_id=user_id, project_id=project_id
    )
    if project is None:
        raise DeliveryNotFound("Project not found.")
    if project.status != PROJECT_AUTHORIZED:
        raise DeliveryUnauthorized("Project is not authorized.")
    device = (
        await db.execute(select(Device).where(Device.id == project.device_id))
    ).scalar_one_or_none()
    if device is None or device.status != DEVICE_ACTIVE:
        raise DeviceForbidden("The reporting device is not active.")
    experience = await _owned_experience(
        db, user_id=user_id, experience_id=experience_id
    )
    if experience is None:
        raise DeliveryNotFound("Task not found.")
    existing = await db.execute(
        select(TaskDelivery).where(
            TaskDelivery.experience_id == experience_id,
            TaskDelivery.managed_project_id == project_id,
            TaskDelivery.status.in_(_ACTIVE_STATES),
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise DeliveryConflict(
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
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise DeliveryConflict(
            "This task already has a live delivery for the project."
        ) from exc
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


async def _diagnose_claim_failure(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> DeliveryError:
    """Typed reason for a guarded claim UPDATE that changed zero rows."""
    delivery = await get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        return DeliveryNotFound("Delivery not found.")
    if await _fresh_device_status(db, device_id=device.id) != DEVICE_ACTIVE:
        return DeviceForbidden("Device is revoked.")
    if delivery.expires_at <= _utcnow():
        await sweep_expired(db, device_id=device.id)
        return DeliveryExpired("Delivery has expired.")
    project_status = await _fresh_project_status(
        db, project_id=delivery.managed_project_id
    )
    if project_status != PROJECT_AUTHORIZED:
        return DeliveryUnauthorized("Project is not authorized.")
    if delivery.status != STATUS_PENDING:
        return DeliveryConflict(
            f"Delivery was already {delivery.status}."
        )
    return DeliveryConflict("Delivery was already claimed.")


async def claim_delivery(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> TaskDelivery:
    """Atomically claim a pending delivery for the device.

    The single UPDATE only fires when the row is still pending,
    unexpired, assigned to this device, on an active device, and
    on an authorized project — so a device revocation, project
    deauthorization, or TTL expiry racing an in-flight claim still
    wins and the claim fails with a typed error.
    """
    now = _utcnow()
    device_active = (
        select(Device.id)
        .where(Device.id == device.id, Device.status == DEVICE_ACTIVE)
        .exists()
    )
    project_ok = (
        select(ManagedProject.id)
        .where(
            ManagedProject.id == TaskDelivery.managed_project_id,
            ManagedProject.status == PROJECT_AUTHORIZED,
        )
        .exists()
    )
    result = await db.execute(
        update(TaskDelivery)
        .where(
            TaskDelivery.id == delivery_id,
            TaskDelivery.device_id == device.id,
            TaskDelivery.status == STATUS_PENDING,
            TaskDelivery.expires_at > now,
            device_active,
            project_ok,
        )
        .values(
            status=STATUS_CLAIMED,
            claimed_at=now,
            claim_count=TaskDelivery.claim_count + 1,
        )
    )
    await db.commit()
    if (result.rowcount or 0) == 1:
        delivery = await get_device_delivery(
            db, device=device, delivery_id=delivery_id
        )
        assert delivery is not None
        await db.refresh(delivery)
        return delivery
    raise await _diagnose_claim_failure(
        db, device=device, delivery_id=delivery_id
    )


async def _diagnose_ack_failure(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> DeliveryError:
    """Typed reason for a guarded ack UPDATE that changed zero rows."""
    delivery = await get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        return DeliveryNotFound("Delivery not found.")
    if await _fresh_device_status(db, device_id=device.id) != DEVICE_ACTIVE:
        return DeviceForbidden("Device is revoked.")
    if delivery.expires_at <= _utcnow():
        await sweep_expired(db, device_id=device.id)
        return DeliveryExpired("Delivery has expired.")
    project_status = await _fresh_project_status(
        db, project_id=delivery.managed_project_id
    )
    if project_status != PROJECT_AUTHORIZED:
        return DeliveryUnauthorized("Project is not authorized.")
    if delivery.status == STATUS_DELIVERED:
        return DeliveryConflict("Delivery was already delivered.")
    if delivery.status != STATUS_CLAIMED:
        return DeliveryConflict(
            f"Delivery is {delivery.status}, not claimed."
        )
    return DeliveryConflict("Delivery is not claimed by this device.")


async def ack_delivered(
    db: AsyncSession, *, device: Device, delivery_id: int
) -> TaskDelivery:
    """Record receipt of a claimed delivery (polling acknowledgement).

    Only fires for a claimed, unexpired row on an active device
    and authorized project. Repeating an ack for an already
    delivered row raises ``DeliveryConflict`` without changing
    state, so retries are safe.
    """
    now = _utcnow()
    device_active = (
        select(Device.id)
        .where(Device.id == device.id, Device.status == DEVICE_ACTIVE)
        .exists()
    )
    project_ok = (
        select(ManagedProject.id)
        .where(
            ManagedProject.id == TaskDelivery.managed_project_id,
            ManagedProject.status == PROJECT_AUTHORIZED,
        )
        .exists()
    )
    result = await db.execute(
        update(TaskDelivery)
        .where(
            TaskDelivery.id == delivery_id,
            TaskDelivery.device_id == device.id,
            TaskDelivery.status == STATUS_CLAIMED,
            TaskDelivery.expires_at > now,
            device_active,
            project_ok,
        )
        .values(status=STATUS_DELIVERED, delivered_at=now)
    )
    await db.commit()
    if (result.rowcount or 0) == 1:
        delivery = await get_device_delivery(
            db, device=device, delivery_id=delivery_id
        )
        assert delivery is not None
        return delivery
    raise await _diagnose_ack_failure(
        db, device=device, delivery_id=delivery_id
    )


async def cancel_delivery(
    db: AsyncSession,
    *,
    user_id: int,
    delivery_id: int,
    reason: str | None = None,
    project_id: int | None = None,
) -> TaskDelivery:
    """Owner cancels a live delivery. Terminal states are refused.

    When ``project_id`` is given, the delivery's project
    association and ownership are validated before any state
    change; a mismatch raises ``DeliveryNotFound`` and the row is
    left untouched.
    """
    result = await db.execute(
        select(TaskDelivery).where(TaskDelivery.id == delivery_id)
    )
    delivery = result.scalar_one_or_none()
    if delivery is None or delivery.user_id != user_id:
        raise DeliveryNotFound("Delivery not found.")
    if project_id is not None and delivery.managed_project_id != project_id:
        raise DeliveryNotFound("Delivery not found.")
    if delivery.status not in _ACTIVE_STATES:
        raise DeliveryNotCancellable(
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
        return {
            "title": None,
            "description": None,
            "instructions": {
                "status": "unavailable",
                "bundle": None,
                "reason": "Task not found.",
            },
        }
    from app.devices.instructions import instruction_envelope

    return {
        "title": experience.title,
        "description": experience.description,
        "instructions": instruction_envelope(experience),
    }
