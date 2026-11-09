"""Device-credential authentication (Stage 3.2).

Dedicated scheme, separate from JWT bearer auth: the CLI presents
``X-Device-UUID`` and ``X-Device-Secret`` headers. The secret is
verified against the stored SHA-256 hash with a constant-time
comparison. A device credential authenticates exactly one device
row and therefore exactly one user — it can never impersonate an
arbitrary user.

Revoked or unknown devices are rejected; every successful check
refreshes ``last_seen_at``.
"""

from __future__ import annotations

import hmac
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.database.models import Device
from app.devices.service import hash_device_secret


async def get_current_device(
    request: Request,
    db: AsyncSession = Depends(get_database),
) -> Device:
    """Authenticate one registered device by its credential pair."""
    device_uuid = (request.headers.get("x-device-uuid") or "").strip()
    secret = request.headers.get("x-device-secret") or ""
    if not device_uuid or not secret:
        raise HTTPException(
            status_code=401, detail="Invalid device credentials."
        )
    result = await db.execute(
        select(Device).where(Device.device_uuid == device_uuid)
    )
    device = result.scalar_one_or_none()
    # Generic message either way: no device enumeration.
    if device is None or not hmac.compare_digest(
        hash_device_secret(secret), device.credential_hash
    ):
        raise HTTPException(
            status_code=401, detail="Invalid device credentials."
        )
    if device.status != "active":
        raise HTTPException(
            status_code=403, detail="Device is revoked."
        )
    device.last_seen_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(device)
    return device
