"""Preview-only fix proposals for device deliveries (Stage 3.6G).

Accepts explicitly selected source files from the authenticated
CLI, generates a validated proposal through the existing
``AgentExecutor`` + provider orchestration, and returns bounded
unified diffs. NOTHING is written, committed, or applied here —
acceptance on the CLI only approves a future apply stage.

Identity comes from the authenticated device and its delivery
row. The instruction text is derived from the server-side task,
never from client fields. Source contents are never logged or
stored; only hashes travel back.
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Device
from app.devices.delivery import (
    DeliveryError,
    DeliveryNotFound,
    DeliveryUnauthorized,
    _fresh_device_status,
    _fresh_project_status,
    get_device_delivery,
)
from app.devices.service import DEVICE_ACTIVE, PROJECT_AUTHORIZED

PROPOSAL_MAX_FILES = 30
PROPOSAL_MAX_FILE_CHARS = 10_000
PROPOSAL_MAX_TOTAL_CHARS = 300_000
PROPOSAL_MAX_INSTRUCTION_CHARS = 2_000


def _validate_path(raw: Any) -> str:
    if not isinstance(raw, str):
        raise DeliveryError("Proposal file path is invalid.")
    text = raw.strip()
    if not text:
        raise DeliveryError("Proposal file path is invalid.")
    if len(text) > 512:
        raise DeliveryError("Proposal file path exceeds size limit.")
    if "\x00" in text:
        raise DeliveryError("Proposal file path is invalid.")
    if re.match(r"^[A-Za-z]:", text):
        raise DeliveryError("Proposal file path must be relative.")
    normalized = text.replace("\\", "/")
    if normalized.startswith("/"):
        raise DeliveryError("Proposal file path must be relative.")
    if any(part == ".." for part in normalized.split("/")):
        raise DeliveryError("Proposal file path must not traverse.")
    return normalized


def _validate_payload(payload: dict) -> list[dict[str, str]]:
    if not isinstance(payload, dict):
        raise DeliveryError("Invalid proposal request.")
    files = payload.get("files")
    if not isinstance(files, list) or not files:
        raise DeliveryError("Between 1 and 30 files are required.")
    if len(files) > PROPOSAL_MAX_FILES:
        raise DeliveryError(
            f"At most {PROPOSAL_MAX_FILES} files are allowed."
        )
    cleaned: list[dict[str, str]] = []
    total = 0
    for entry in files:
        if not isinstance(entry, dict):
            raise DeliveryError("Proposal files must be objects.")
        path = _validate_path(entry.get("path"))
        content = entry.get("content")
        if not isinstance(content, str):
            raise DeliveryError("Proposal file content must be text.")
        if len(content) > PROPOSAL_MAX_FILE_CHARS:
            raise DeliveryError(
                f"File {path!r} exceeds the 10 KB limit."
            )
        total += len(content)
        if total > PROPOSAL_MAX_TOTAL_CHARS:
            raise DeliveryError(
                "Proposal context exceeds the 300 KB limit."
            )
        cleaned.append({"path": path, "content": content})
    return cleaned


async def request_proposal(
    db: AsyncSession, *, device: Device, delivery_id: int, payload: dict
) -> dict[str, Any]:
    """Generate a preview-only proposal for the device's delivery."""
    from app.ai.agent.executor import agent_executor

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
    files = _validate_payload(payload or {})
    # Authoritative instruction comes from the server-side task.
    from app.database.models import EngineeringExperience
    from sqlalchemy import select

    experience = (
        await db.execute(
            select(EngineeringExperience).where(
                EngineeringExperience.id == delivery.experience_id
            )
        )
    ).scalar_one_or_none()
    if experience is None:
        raise DeliveryNotFound("Task not found.")
    instruction = (
        f"{experience.title or ''}\n{experience.description or ''}"
    ).strip()[:PROPOSAL_MAX_INSTRUCTION_CHARS]
    try:
        proposal = await agent_executor.propose_fix_preview(
            instruction=instruction or "Propose a safe fix.",
            root_label=f"project #{delivery.managed_project_id}",
            files=files,
        )
    except ValueError as exc:
        raise DeliveryError(str(exc)) from exc
    return {
        "delivery_id": delivery.id,
        "summary": proposal.get("summary", ""),
        "files": proposal.get("files", []),
    }
