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

import hashlib
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.planning.planner import (
    EngineeringPlan,
    RepairContentValidator,
    RepairContentValidationError,
)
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


# -------------------------------------------------------------------
# Repair plan to supervised proposal conversion (Stage 7C.2)
# -------------------------------------------------------------------


def repair_plan_to_proposal(
    plan: EngineeringPlan,
    investigation_findings: list[dict[str, Any]],
    evidence_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Convert a validated, content-generated repair plan into a
    CLI-compatible supervised proposal dict.

    The returned dict mirrors the journal proposal format produced by
    ``cli/devactive/cli.py:cmd_tasks_propose`` so it can be stored in
    the CLI execution journal and consumed by
    ``cli/devactive/cli.py:cmd_tasks_apply`` without bypassing its
    preflight, source-hash checks, backup, rollback, or post-write
    validation.

    Every proposal entry binds the repair plan's identity and
    integrity:

      - ``plan_id`` — originating plan identity
      - ``step_fingerprint`` — content integrity fingerprint
      - ``step_order`` — step ordering
      - ``target`` / ``path`` — the file to modify
      - ``modification_type`` — original planner modification type
      - ``source_content_hash`` — pre-modification source snapshot
      - ``evidence`` — supporting evidence references
      - ``root_cause`` — identified root cause
      - ``proposed_content`` / ``proposed_sha256`` — the exact change
        that approval is bound to

    Operations supported: ``create`` (new file), ``write`` (overwrite
    existing file), ``replace`` (replace existing file), ``delete``
    (remove existing file). Unsupported modification types raise
    ``RepairContentValidationError``.

    Args:
        plan: An ``EngineeringPlan`` whose modification steps already
            carry ``proposed_content``, ``source_content_hash``, and
            ``step_fingerprint`` from
            ``EngineeringPlanner.generate_repair_content()``.
        investigation_findings: Confirmed investigation findings used
            for fingerprint re-validation.
        evidence_items: Collected evidence items used for fingerprint
            re-validation.

    Returns:
        A proposal dict with ``summary`` and ``files`` keys, matching
        the CLI journal proposal entry schema.

    Raises:
        RepairContentValidationError: If the plan fails fingerprint or
            content integrity validation, contains unsupported
            modification types, unsafe paths, or oversized content.
    """
    # Re-validate fingerprints and content integrity before conversion.
    # Defense in depth: the plan should already have passed
    # RepairContentValidator inside generate_repair_content(), but we
    # re-check here so a tampered plan can never reach a proposal.
    validator = RepairContentValidator(str(plan.project_root))
    errors = validator.validate(plan, investigation_findings, evidence_items)
    if errors:
        raise RepairContentValidationError(
            "Repair plan failed integrity validation: "
            + "; ".join(errors)
        )

    entries: list[dict[str, Any]] = []
    for step in plan.steps:
        if step.modification_type == "none":
            continue

        target = (step.target or "").strip()
        if not target:
            continue

        # ---- Lexical path safety (mirrors CLI _validate_bundle_path) ----
        if "\x00" in target:
            raise RepairContentValidationError(
                f"Step {step.order}: target path contains NUL byte."
            )
        if re.match(r"^[A-Za-z]:", target):
            raise RepairContentValidationError(
                f"Step {step.order}: absolute Windows path rejected."
            )
        normalized = target.replace("\\", "/")
        if normalized.startswith("/"):
            raise RepairContentValidationError(
                f"Step {step.order}: absolute path rejected."
            )
        if any(part == ".." for part in normalized.split("/")):
            raise RepairContentValidationError(
                f"Step {step.order}: path traversal rejected."
            )

        # ---- Determine operation from modification type and source ----
        modification_type = step.modification_type
        source_content = step.source_content or ""
        source_hash = step.source_content_hash or ""

        if modification_type == "replace":
            if not source_hash:
                raise RepairContentValidationError(
                    f"Step {step.order}: replace requires a source "
                    "content hash."
                )
            op = "replace"
            create = False
        elif modification_type == "write":
            if source_hash:
                op = "write"
                create = False
            else:
                op = "create"
                create = True
                source_hash = hashlib.sha256(b"").hexdigest()
        elif modification_type == "delete":
            op = "delete"
            create = False
        else:
            raise RepairContentValidationError(
                f"Step {step.order}: unsupported modification type "
                f"{modification_type!r}."
            )

        # ---- Proposed content and hash ----
        proposed_content = step.proposed_content or ""
        proposed_hash = hashlib.sha256(
            proposed_content.encode("utf-8")
        ).hexdigest()

        # ---- Size limits (mirrors CLI APPLY_MAX_FILE_BYTES) ----
        if len(source_content.encode("utf-8")) > 100_000:
            raise RepairContentValidationError(
                f"Step {step.order}: original content exceeds "
                "100,000 byte limit."
            )
        if len(proposed_content.encode("utf-8")) > 100_000:
            raise RepairContentValidationError(
                f"Step {step.order}: proposed content exceeds "
                "100,000 byte limit."
            )

        entries.append(
            {
                "path": normalized,
                "op": op,
                "create": create,
                "original_sha256": source_hash,
                "proposed_sha256": proposed_hash,
                "original_content": source_content,
                "proposed_content": proposed_content,
                # Integrity binding beyond CLI-required fields:
                "plan_id": step.plan_id or plan.plan_id,
                "step_fingerprint": step.step_fingerprint,
                "step_order": step.order,
                "evidence": list(step.evidence),
                "root_cause": step.root_cause or "",
                "modification_type": modification_type,
            }
        )

    if not entries:
        raise RepairContentValidationError(
            "Repair plan has no modification steps to propose."
        )

    return {
        "summary": (
            f"Repair plan {plan.plan_id}: "
            f"{len(entries)} file modification(s)"
        ),
        "files": entries,
    }
