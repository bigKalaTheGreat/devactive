"""Device registration and managed-project registry services.

Thin business rules behind the ``/devices`` and ``/projects``
routes. Authentication and ownership come from the existing
``get_current_user`` dependency; task lifecycle, execution, and
verification are untouched.

Hosted-cloud rule: ``ManagedProject.local_path`` is opaque
client-reported metadata. This module never resolves it, never
checks its existence, and never applies
``VERIFICATION_PROJECT_ROOTS`` to it. Local filesystem validation
is a future CLI responsibility.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Device,
    ManagedProject,
    ProjectAuthorization,
)


class DeviceError(ValueError):
    """Invalid device input or state."""


class DeviceForbidden(PermissionError):
    """The caller may not use this device."""


class ProjectError(ValueError):
    """Invalid project input or state."""


DEVICE_ACTIVE = "active"
DEVICE_REVOKED = "revoked"

PROJECT_DISCOVERED = "discovered"
PROJECT_AUTHORIZED = "authorized"
PROJECT_REVOKED = "revoked"

_MAX_LOCAL_PATH_LEN = 1024


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def hash_device_secret(raw_secret: str) -> str:
    """SHA-256 hex of a device secret for storage and lookup."""
    return hashlib.sha256(raw_secret.encode("utf-8")).hexdigest()


def normalize_local_path(raw: str | None) -> str:
    """Normalize an opaque client-reported path label.

    String cleanup only: surrounding whitespace and trailing
    separators are removed. The value is never resolved against
    the cloud filesystem and may be Windows-style or point
    nowhere on this host.
    """
    if raw is None:
        raise ProjectError("A project local_path label is required.")
    cleaned = raw.strip().rstrip("/\\").strip()
    if not cleaned:
        raise ProjectError("A project local_path label is required.")
    if len(raw.strip()) > _MAX_LOCAL_PATH_LEN:
        raise ProjectError("local_path label is too long.")
    return cleaned


async def register_device(
    db: AsyncSession,
    *,
    user_id: int,
    platform: str | None = None,
    hostname_label: str | None = None,
) -> tuple[Device, str]:
    """Register a computer against an authenticated user.

    Returns the persisted device and the raw secret, which is
    shown once and never stored.
    """
    raw_secret = secrets.token_urlsafe(32)
    device = Device(
        user_id=user_id,
        device_uuid=uuid.uuid4().hex,
        platform=(platform or "").strip()[:50] or None,
        hostname_label=(hostname_label or "").strip()[:255] or None,
        credential_hash=hash_device_secret(raw_secret),
        credential_version=1,
        status=DEVICE_ACTIVE,
    )
    db.add(device)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise DeviceError("Device registration collided; retry.") from exc
    await db.refresh(device)
    return device, raw_secret


async def rotate_device_secret(
    db: AsyncSession, *, device: Device
) -> tuple[Device, str]:
    """Issue a fresh device secret, invalidating the previous one.

    Owner-authenticated only (see routes). The raw secret is
    returned once; only its hash is stored.
    """
    if device.status != DEVICE_ACTIVE:
        raise DeviceForbidden("Device is revoked.")
    raw_secret = secrets.token_urlsafe(32)
    device.credential_hash = hash_device_secret(raw_secret)
    device.credential_version += 1
    await db.commit()
    await db.refresh(device)
    return device, raw_secret


async def get_owned_device(
    db: AsyncSession, *, user_id: int, device_uuid: str
) -> Device | None:
    """Owner-scoped device lookup. Foreign rows are invisible."""
    result = await db.execute(
        select(Device).where(Device.device_uuid == device_uuid)
    )
    device = result.scalar_one_or_none()
    if device is None or device.user_id != user_id:
        return None
    return device


async def list_devices(
    db: AsyncSession, *, user_id: int
) -> list[Device]:
    result = await db.execute(
        select(Device)
        .where(Device.user_id == user_id)
        .order_by(Device.created_at.desc())
    )
    return list(result.scalars().all())


async def heartbeat(
    db: AsyncSession, *, device: Device
) -> Device:
    """Record a device heartbeat. Revoked devices are refused."""
    if device.status != DEVICE_ACTIVE:
        raise DeviceForbidden("Device is revoked.")
    device.last_seen_at = _utcnow()
    await db.commit()
    await db.refresh(device)
    return device


async def revoke_device(
    db: AsyncSession, *, device: Device
) -> Device:
    """Revoke a device. Idempotent; the row is preserved."""
    if device.status != DEVICE_REVOKED:
        device.status = DEVICE_REVOKED
        await db.commit()
        await db.refresh(device)
    return device


async def register_project(
    db: AsyncSession,
    *,
    user_id: int,
    device_uuid: str,
    name: str,
    local_path: str,
    technologies: list | None = None,
    markers: list | None = None,
) -> ManagedProject:
    """Register discovered-project metadata from an owned device.

    Metadata only — no source code is accepted here. New rows are
    always ``discovered``; this function never authorizes.
    """
    result = await db.execute(
        select(Device).where(Device.device_uuid == device_uuid)
    )
    device = result.scalar_one_or_none()
    if device is None or device.user_id != user_id:
        raise DeviceForbidden("Device is not registered to you.")
    return await register_project_for_device(
        db,
        device=device,
        name=name,
        local_path=local_path,
        technologies=technologies,
        markers=markers,
    )


async def register_project_for_device(
    db: AsyncSession,
    *,
    device: Device,
    name: str,
    local_path: str,
    technologies: list | None = None,
    markers: list | None = None,
) -> ManagedProject:
    """Register metadata for a device proven by authentication.

    Identity comes from the verified credential, never from a
    client-supplied UUID. New rows are always ``discovered``.
    """
    if device.status != DEVICE_ACTIVE:
        raise DeviceForbidden("Device is revoked.")
    clean_name = (name or "").strip()
    if not clean_name:
        raise ProjectError("A project name is required.")
    project = ManagedProject(
        user_id=device.user_id,
        device_id=device.id,
        name=clean_name[:255],
        local_path=normalize_local_path(local_path),
        technologies=technologies,
        markers=markers,
        status=PROJECT_DISCOVERED,
    )
    db.add(project)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ProjectError(
            "This project is already registered for the device."
        ) from exc
    await db.refresh(project)
    return project


async def get_owned_project(
    db: AsyncSession, *, user_id: int, project_id: int
) -> ManagedProject | None:
    """Owner-scoped project lookup. Foreign rows are invisible."""
    result = await db.execute(
        select(ManagedProject).where(
            ManagedProject.id == project_id
        )
    )
    project = result.scalar_one_or_none()
    if project is None or project.user_id != user_id:
        return None
    return project


async def list_device_projects(
    db: AsyncSession, *, device_id: int
) -> list[ManagedProject]:
    """Projects reported by one device, oldest first."""
    result = await db.execute(
        select(ManagedProject)
        .where(ManagedProject.device_id == device_id)
        .order_by(ManagedProject.created_at.asc())
    )
    return list(result.scalars().all())


async def list_projects(
    db: AsyncSession, *, user_id: int
) -> list[ManagedProject]:
    result = await db.execute(
        select(ManagedProject)
        .where(ManagedProject.user_id == user_id)
        .order_by(ManagedProject.created_at.desc())
    )
    return list(result.scalars().all())


async def authorize_project(
    db: AsyncSession,
    *,
    user_id: int,
    project: ManagedProject,
    reason: str | None = None,
) -> tuple[ManagedProject, ProjectAuthorization]:
    """Explicitly authorize a discovered project by its owner.

    Only projects of active devices can be authorized: a revoked
    (or deleted) device's projects stay unauthorized.
    """
    if project.status == PROJECT_AUTHORIZED:
        raise ProjectError("Project is already authorized.")
    result = await db.execute(
        select(Device).where(Device.id == project.device_id)
    )
    device = result.scalar_one_or_none()
    if device is None or device.status != DEVICE_ACTIVE:
        raise DeviceForbidden(
            "The reporting device is not active."
        )
    record = ProjectAuthorization(
        project_id=project.id,
        user_id=user_id,
        action="granted",
        reason=(reason or "").strip() or None,
    )
    db.add(record)
    project.status = PROJECT_AUTHORIZED
    project.authorized_at = _utcnow()
    project.revoked_at = None
    await db.commit()
    await db.refresh(project)
    await db.refresh(record)
    return project, record


async def revoke_project_authorization(
    db: AsyncSession,
    *,
    user_id: int,
    project: ManagedProject,
    reason: str | None = None,
) -> tuple[ManagedProject, ProjectAuthorization]:
    """Revoke project authorization. The row and history survive."""
    if project.status != PROJECT_AUTHORIZED:
        raise ProjectError("Project is not authorized.")
    record = ProjectAuthorization(
        project_id=project.id,
        user_id=user_id,
        action="revoked",
        reason=(reason or "").strip() or None,
    )
    db.add(record)
    project.status = PROJECT_REVOKED
    project.revoked_at = _utcnow()
    await db.commit()
    await db.refresh(project)
    await db.refresh(record)
    return project, record


async def authorization_history(
    db: AsyncSession, *, project_id: int
) -> list[ProjectAuthorization]:
    result = await db.execute(
        select(ProjectAuthorization)
        .where(ProjectAuthorization.project_id == project_id)
        .order_by(ProjectAuthorization.id.asc())
    )
    return list(result.scalars().all())


def is_project_authorized(project: ManagedProject) -> bool:
    """Execution gate helper for the future CLI stage.

    Only ``authorized`` projects may receive tasks. Discovered or
    revoked projects are never executable, regardless of history.
    """
    return project.status == PROJECT_AUTHORIZED
