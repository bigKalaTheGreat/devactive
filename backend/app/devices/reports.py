"""Device-reported execution outcomes (Stage 3.6C).

Reports are claims about local CLI runs, never verification
proof. All identity (owner, device, project) is derived from the
authenticated device and its delivery row — never from client
fields. Retries sharing an idempotency key return the original
row; conflicting reuse is rejected. History is append-only.

Stage 3.6I adds an optional, structured ``findings`` field to
execution reports: device-reported investigation findings (top-level
project structure, detected technologies, entry points, test suites,
and similar structured metadata). Findings are device-reported
evidence, never verification proof, and are persisted exactly as
reported (redacted, bounded) without any independent evaluation.
"""

from __future__ import annotations

import json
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

# ---------------------------------------------------------------------------
# Findings schema (Stage 3.6I)
# ---------------------------------------------------------------------------

FINDINGS_SCHEMA_VERSION = "1"

MAX_FINDINGS = 50
MAX_FINDING_ID_LEN = 128
MAX_FINDING_CATEGORY_LEN = 100
MAX_FINDING_TITLE_LEN = 200
MAX_FINDING_DESCRIPTION_LEN = 2000
MAX_FINDING_METHOD_LEN = 100
MAX_FINDING_PATH_LEN = 512
MAX_FINDING_EXCERPT_LEN = 2000
MAX_FINDINGS_PAYLOAD_BYTES = 50000

FINDING_REQUIRED_FIELDS = frozenset(
    {
        "id",
        "category",
        "title",
        "description",
        "method",
        "paths",
        "collected_at",
    }
)

FINDING_OPTIONAL_FIELDS = frozenset({"excerpt", "line_start", "line_end"})

FINDING_ALLOWED_FIELDS = FINDING_REQUIRED_FIELDS | FINDING_OPTIONAL_FIELDS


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


def _validate_target_ref(raw: object) -> str:
    """Validate a single project-relative path target.

    Rejects absolute paths, parent-directory escapes, empty values,
    and overlong paths. Mirrors the backend verification runner's
    ``validate_target`` so device-reported findings can never steer
    outside the project root.
    """
    if not isinstance(raw, str):
        raise DeliveryError("finding path must be a string.")
    text = raw.strip()
    if not text:
        raise DeliveryError("finding path must not be empty.")
    if len(text) > MAX_FINDING_PATH_LEN:
        raise DeliveryError("finding path is too long.")
    if text.startswith("/"):
        raise DeliveryError("finding path must be project-relative.")
    parts = text.replace("\\", "/").split("/")
    if ".." in parts:
        raise DeliveryError("finding path must not traverse upwards.")
    return text


def _coerce_collected_at(raw: object) -> str:
    """Coerce and validate an ISO-8601 collection timestamp."""
    if not isinstance(raw, str) or not raw.strip():
        raise DeliveryError("finding collected_at is required.")
    text = raw.strip()
    try:
        datetime.fromisoformat(text)
    except ValueError:
        raise DeliveryError("finding collected_at must be ISO-8601.")
    return text


def _validate_finding(raw: object, index: int) -> dict:
    """Validate one device-reported finding.

    Returns a redacted, coerced finding dict. Raises
    ``DeliveryError`` on any malformed or unsafe finding.
    """
    prefix = f"finding[{index}]"
    if not isinstance(raw, dict):
        raise DeliveryError(f"{prefix} must be an object.")
    unknown = set(raw) - FINDING_ALLOWED_FIELDS
    if unknown:
        raise DeliveryError(
            f"{prefix} has unknown fields: {sorted(unknown)}."
        )
    missing = FINDING_REQUIRED_FIELDS - set(raw)
    if missing:
        raise DeliveryError(
            f"{prefix} missing required fields: {sorted(missing)}."
        )

    finding_id = raw["id"]
    if not isinstance(finding_id, str) or not finding_id.strip():
        raise DeliveryError(f"{prefix}.id must be a non-empty string.")
    if len(finding_id) > MAX_FINDING_ID_LEN:
        raise DeliveryError(f"{prefix}.id is too long.")

    category = raw["category"]
    if not isinstance(category, str) or not category.strip():
        raise DeliveryError(f"{prefix}.category must be a non-empty string.")
    if len(category) > MAX_FINDING_CATEGORY_LEN:
        raise DeliveryError(f"{prefix}.category is too long.")

    title = raw["title"]
    if not isinstance(title, str) or not title.strip():
        raise DeliveryError(f"{prefix}.title must be a non-empty string.")
    if len(title) > MAX_FINDING_TITLE_LEN:
        raise DeliveryError(f"{prefix}.title is too long.")

    description = raw["description"]
    if not isinstance(description, str) or not description.strip():
        raise DeliveryError(
            f"{prefix}.description must be a non-empty string."
        )
    if len(description) > MAX_FINDING_DESCRIPTION_LEN:
        raise DeliveryError(f"{prefix}.description is too long.")

    method = raw["method"]
    if not isinstance(method, str) or not method.strip():
        raise DeliveryError(f"{prefix}.method must be a non-empty string.")
    if len(method) > MAX_FINDING_METHOD_LEN:
        raise DeliveryError(f"{prefix}.method is too long.")

    paths_raw = raw["paths"]
    if not isinstance(paths_raw, list):
        raise DeliveryError(f"{prefix}.paths must be a list.")
    paths = [_validate_target_ref(p) for p in paths_raw]

    excerpt = raw.get("excerpt")
    if excerpt is not None:
        if not isinstance(excerpt, str):
            raise DeliveryError(f"{prefix}.excerpt must be a string.")
        if len(excerpt) > MAX_FINDING_EXCERPT_LEN:
            raise DeliveryError(f"{prefix}.excerpt is too long.")
        excerpt = _redact(excerpt)

    line_start = raw.get("line_start")
    if line_start is not None:
        if not isinstance(line_start, int) or isinstance(line_start, bool):
            raise DeliveryError(f"{prefix}.line_start must be an integer.")
        if line_start < 1:
            raise DeliveryError(f"{prefix}.line_start must be >= 1.")

    line_end = raw.get("line_end")
    if line_end is not None:
        if not isinstance(line_end, int) or isinstance(line_end, bool):
            raise DeliveryError(f"{prefix}.line_end must be an integer.")
        if line_start is not None and line_end < line_start:
            raise DeliveryError(
                f"{prefix}.line_end must be >= line_start."
            )

    collected_at = _coerce_collected_at(raw["collected_at"])

    return {
        "id": finding_id.strip(),
        "category": category.strip(),
        "title": _redact(title.strip()),
        "description": _redact(description.strip()),
        "method": method.strip(),
        "paths": paths,
        "excerpt": excerpt,
        "line_start": line_start,
        "line_end": line_end,
        "collected_at": collected_at,
    }


def _validate_findings_payload(raw: object) -> list | None:
    """Validate the optional ``findings`` payload.

    Returns a list of validated findings, or ``None`` when findings
    are absent (backward compatible with clients that do not send
    findings). Rejects malformed schema versions, oversized payloads,
    and unsafe finding content.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise DeliveryError("findings must be an object.")
    schema_version = raw.get("schema_version")
    if schema_version != FINDINGS_SCHEMA_VERSION:
        raise DeliveryError(
            f"unsupported findings schema_version {schema_version!r}; "
            f"expected {FINDINGS_SCHEMA_VERSION!r}."
        )
    findings_raw = raw.get("findings")
    if findings_raw is None:
        return None
    if not isinstance(findings_raw, list):
        raise DeliveryError("findings must be a list.")
    if len(findings_raw) > MAX_FINDINGS:
        raise DeliveryError(
            f"findings exceeds {MAX_FINDINGS} entries."
        )
    findings = [
        _validate_finding(item, index)
        for index, item in enumerate(findings_raw)
    ]
    serialized = json.dumps(findings, default=str)
    if len(serialized.encode("utf-8")) > MAX_FINDINGS_PAYLOAD_BYTES:
        raise DeliveryError("findings payload is too large.")
    return findings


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
    findings = _validate_findings_payload(payload.get("findings"))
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
        "findings": findings,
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
        and (row.findings or None) == fields["findings"]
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
        findings=fields["findings"],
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
