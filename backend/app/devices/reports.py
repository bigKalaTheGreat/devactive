"""Device-reported execution outcomes (Stage 3.6C).

Reports are claims about local CLI runs, never verification
proof. All identity (owner, device, project) is derived from the
authenticated device and its delivery row — never from client
fields. Retries sharing an idempotency key return the original
row; conflicting reuse is rejected. History is append-only.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Device,
    ExecutionReport,
    ManagedProject,
    TaskDelivery,
)
from app.devices.delivery import (
    DeliveryConflict,
    DeliveryError,
    DeliveryNotFound,
    DeliveryUnauthorized,
    _fresh_device_status,
    _fresh_project_status,
    get_device_delivery,
)
from app.devices.service import DEVICE_ACTIVE, PROJECT_AUTHORIZED

REPORT_STATUSES = ("completed", "failed", "cancelled", "interrupted")

MAX_SUMMARY = 2000
MAX_OUTPUT = 6000
MAX_REASON = 2000
MAX_FILES = 200
MAX_FILE_LEN = 512
MAX_KEY_LEN = 64


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


_SECRET_PATTERNS = (
    re.compile(
        r"(?i)(api[_-]?key|client[_-]?secret|password|passwd|"
        r"token|secret)\s*[:=]\s*['\"]?([^\s'\",}]+)['\"]?"
    ),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-~+/=]+"),
    re.compile(
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?"
        r"-----END [A-Z ]*PRIVATE KEY-----"
    ),
)


def _redact(text: str | None) -> str | None:
    if not text:
        return text
    out = str(text)
    out = _SECRET_PATTERNS[0].sub(
        lambda m: m.group(0).replace(m.group(2), "***"), out
    )
    out = _SECRET_PATTERNS[1].sub("Bearer ***", out)
    out = _SECRET_PATTERNS[2].sub(
        "-----BEGIN PRIVATE KEY----- *** -----END PRIVATE KEY-----",
        out,
    )
    return out


def _coerce_files(raw: object) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise DeliveryError("changed_files must be a list.")
    if len(raw) > MAX_FILES:
        raise DeliveryError(
            f"changed_files exceeds {MAX_FILES} entries."
        )
    cleaned: list[str] = []
    for entry in raw:
        if not isinstance(entry, str):
            raise DeliveryError("changed_files must be strings.")
        name = entry.strip()
        if not name:
            continue
        if len(name) > MAX_FILE_LEN:
            raise DeliveryError("changed_files entry too long.")
        cleaned.append(name)
    return cleaned


def _validate_payload(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise DeliveryError("Invalid execution report.")
    status = payload.get("status")
    if status not in REPORT_STATUSES:
        raise DeliveryError(
            f"Invalid execution status {status!r}."
        )
    key = payload.get("idempotency_key")
    if not isinstance(key, str) or not key.strip():
        raise DeliveryError("idempotency_key is required.")
    if len(key.strip()) > MAX_KEY_LEN:
        raise DeliveryError("idempotency_key too long.")
    summary = payload.get("summary")
    if summary is not None and len(str(summary)) > MAX_SUMMARY:
        raise DeliveryError("summary exceeds size limit.")
    output = payload.get("output_excerpt")
    if output is not None and len(str(output)) > MAX_OUTPUT:
        raise DeliveryError("output_excerpt exceeds size limit.")
    reason = payload.get("failure_reason")
    if reason is not None and len(str(reason)) > MAX_REASON:
        raise DeliveryError("failure_reason exceeds size limit.")
    exit_code = payload.get("exit_code")
    if exit_code is not None and not isinstance(exit_code, int):
        raise DeliveryError("exit_code must be an integer.")
    duration = payload.get("duration_s")
    if duration is not None and not isinstance(duration, (int, float)):
        raise DeliveryError("duration_s must be a number.")
    return {
        "status": status,
        "idempotency_key": key.strip(),
        "summary": _redact(str(summary)) if summary is not None else None,
        "output_excerpt": _redact(str(output)) if output is not None else None,
        "failure_reason": _redact(str(reason)) if reason is not None else None,
        "exit_code": exit_code,
        "duration_s": float(duration) if duration is not None else None,
        "changed_files": _coerce_files(payload.get("changed_files")),
        "started_at": payload.get("started_at"),
        "completed_at": payload.get("completed_at"),
    }


def _matches(row: ExecutionReport, fields: dict) -> bool:
    return (
        row.status == fields["status"]
        and row.exit_code == fields["exit_code"]
        and row.duration_s == fields["duration_s"]
        and (row.summary or None) == fields["summary"]
        and (row.output_excerpt or None) == fields["output_excerpt"]
        and (row.failure_reason or None) == fields["failure_reason"]
        and list(row.changed_files or []) == fields["changed_files"]
    )


async def submit_report(
    db: AsyncSession, *, device: Device, delivery_id: int, payload: dict
) -> tuple[ExecutionReport, bool]:
    """Store a device-reported outcome. Returns (row, created).

    Identity comes from the authenticated device and its delivery
    row. A repeated idempotency key returns the original row when
    the core fields match, else raises ``DeliveryConflict``.
    """
    delivery = await get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise DeliveryNotFound("Delivery not found.")
    if await _fresh_device_status(db, device_id=device.id) != DEVICE_ACTIVE:
        from app.devices.service import DeviceForbidden

        raise DeviceForbidden("Device is revoked.")
    project_status = await _fresh_project_status(
        db, project_id=delivery.managed_project_id
    )
    if project_status != PROJECT_AUTHORIZED:
        raise DeliveryUnauthorized("Project is not authorized.")
    fields = _validate_payload(payload or {})
    existing = (
        await db.execute(
            select(ExecutionReport).where(
                ExecutionReport.delivery_id == delivery.id,
                ExecutionReport.idempotency_key == fields["idempotency_key"],
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if _matches(existing, fields):
            return existing, False
        raise DeliveryConflict(
            "Idempotency key was already used with different content."
        )
    row = ExecutionReport(
        delivery_id=delivery.id,
        managed_project_id=delivery.managed_project_id,
        device_id=device.id,
        user_id=delivery.user_id,
        status=fields["status"],
        started_at=fields["started_at"],
        completed_at=fields["completed_at"],
        exit_code=fields["exit_code"],
        duration_s=fields["duration_s"],
        summary=fields["summary"],
        changed_files=fields["changed_files"],
        output_excerpt=fields["output_excerpt"],
        failure_reason=fields["failure_reason"],
        idempotency_key=fields["idempotency_key"],
    )
    db.add(row)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        existing = (
            await db.execute(
                select(ExecutionReport).where(
                    ExecutionReport.delivery_id == delivery.id,
                    ExecutionReport.idempotency_key
                    == fields["idempotency_key"],
                )
            )
        ).scalar_one_or_none()
        if existing is not None and _matches(existing, fields):
            return existing, False
        raise DeliveryConflict(
            "Idempotency key was already used with different content."
        )
    await db.refresh(row)
    return row, True


async def list_delivery_reports(
    db: AsyncSession, *, user_id: int, project_id: int, delivery_id: int
) -> list[ExecutionReport]:
    """Owner-scoped reports for one delivery (newest first)."""
    delivery = (
        await db.execute(
            select(TaskDelivery).where(TaskDelivery.id == delivery_id)
        )
    ).scalar_one_or_none()
    if (
        delivery is None
        or delivery.user_id != user_id
        or delivery.managed_project_id != project_id
    ):
        raise DeliveryNotFound("Delivery not found.")
    result = await db.execute(
        select(ExecutionReport)
        .where(ExecutionReport.delivery_id == delivery.id)
        .order_by(ExecutionReport.created_at.desc())
        .limit(100)
    )
    return list(result.scalars().all())


async def list_project_reports(
    db: AsyncSession, *, user_id: int, project_id: int
) -> list[ExecutionReport]:
    """Owner-scoped reports for a project (newest first)."""
    project = (
        await db.execute(
            select(ManagedProject).where(ManagedProject.id == project_id)
        )
    ).scalar_one_or_none()
    if project is None or project.user_id != user_id:
        raise DeliveryNotFound("Project not found.")
    result = await db.execute(
        select(ExecutionReport)
        .where(ExecutionReport.managed_project_id == project.id)
        .order_by(ExecutionReport.created_at.desc())
        .limit(100)
    )
    return list(result.scalars().all())
