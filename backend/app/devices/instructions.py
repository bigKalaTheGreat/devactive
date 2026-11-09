"""Versioned instruction bundles for device deliveries (Stage 3.6E).

Renders a bounded, machine-readable bundle from the existing
console task plan (``EngineeringPlanner`` output stored on
``EngineeringExperience.plan``) and the task requirements stored
on ``EngineeringExperience.investigation``. No AI is invoked here;
the authoritative plan and requirements are preserved untouched.

Only explicitly defined read-only step kinds are supported. Any
malformed, unsupported, oversized, or unsafe content rejects the
whole bundle (status ``unavailable`` with a reason) — steps are
never silently dropped and success is never reported for a
partial bundle. Legacy deliveries without a plan also report
``unavailable`` so old CLI versions and old rows keep working.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator

SCHEMA_VERSION = "1"

STEP_KINDS = (
    "inspect_source",
    "review_structure",
    "inspect_dependency",
    "inspect_migration",
)

MAX_STEPS = 50
MAX_PATH_LEN = 512
MAX_DETAIL_LEN = 500
MAX_OUTCOME_LEN = 500
MAX_OBJECTIVE_LEN = 500
MAX_REQUIREMENTS = 100
MAX_REQUIREMENT_LEN = 500


class InstructionError(ValueError):
    """Plan content that cannot become safe instructions."""


def _validate_path(raw: Any) -> str | None:
    """Lexically validate a planner target as a safe relative path.

    The cloud must never touch the local filesystem, so this check
    is lexical only: relative, bounded, no absolute/drive forms, no
    ``..`` segments, no NUL bytes. Empty or missing targets mean the
    step has no file target and are returned as ``None``.
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if len(text) > MAX_PATH_LEN:
        raise InstructionError("Instruction path exceeds size limit.")
    if "\x00" in text:
        raise InstructionError("Instruction path is invalid.")
    if re.match(r"^[A-Za-z]:", text):
        raise InstructionError("Instruction path must be relative.")
    normalized = text.replace("\\", "/")
    if normalized.startswith("/"):
        raise InstructionError("Instruction path must be relative.")
    if any(part == ".." for part in normalized.split("/")):
        raise InstructionError(
            "Instruction path must not traverse upwards."
        )
    return normalized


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


def _redact(text: str) -> str:
    out = text
    out = _SECRET_PATTERNS[0].sub(
        lambda m: m.group(0).replace(m.group(2), "***"), out
    )
    out = _SECRET_PATTERNS[1].sub("Bearer ***", out)
    out = _SECRET_PATTERNS[2].sub(
        "-----BEGIN PRIVATE KEY----- *** -----END PRIVATE KEY-----",
        out,
    )
    return out


_EXPECTED_OUTCOMES = {
    "inspect_source": "Locate and read the file and report the relevant code.",
    "review_structure": (
        "Review the file structure and report the relevant findings."
    ),
    "inspect_dependency": (
        "Inspect the dependency reference and report the relevant detail."
    ),
    "inspect_migration": (
        "Inspect the migration reference and report the relevant detail."
    ),
}


class InstructionStep(BaseModel):
    id: str = Field(min_length=1, max_length=32)
    order: int = Field(ge=1)
    kind: Literal[
        "inspect_source",
        "review_structure",
        "inspect_dependency",
        "inspect_migration",
    ]
    path: str | None = Field(default=None, max_length=MAX_PATH_LEN)
    detail: str = Field(max_length=MAX_DETAIL_LEN)
    depends_on: list[str] = Field(default_factory=list)
    expected_outcome: str = Field(max_length=MAX_OUTCOME_LEN)

    @field_validator("path")
    @classmethod
    def _check_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_path(value)


class InstructionBundle(BaseModel):
    schema_version: Literal["1"] = SCHEMA_VERSION
    experience_id: int = Field(gt=0)
    objective: str = Field(min_length=1, max_length=MAX_OBJECTIVE_LEN)
    steps: list[InstructionStep] = Field(max_length=MAX_STEPS)
    requirements: list[str] = Field(
        default_factory=list, max_length=MAX_REQUIREMENTS
    )


def _requirement_texts(experience: Any) -> list[str]:
    investigation = getattr(experience, "investigation", None) or {}
    reqs = investigation.get("requirements") or []
    if not isinstance(reqs, list):
        raise InstructionError("Task requirements are malformed.")
    out: list[str] = []
    for entry in reqs:
        if not isinstance(entry, str) or not entry.strip():
            raise InstructionError("Task requirements are malformed.")
        if len(entry) > MAX_REQUIREMENT_LEN:
            raise InstructionError("Task requirement exceeds size limit.")
        out.append(_redact(entry.strip()))
    return out


def render_bundle(experience: Any) -> InstructionBundle:
    """Render validated instructions from the stored task plan."""
    plan = getattr(experience, "plan", None)
    if not isinstance(plan, dict) or not plan:
        raise InstructionError("No task plan is linked to this task.")
    inner = plan.get("plan")
    if not isinstance(inner, dict):
        raise InstructionError("Stored task plan is malformed.")
    raw_steps = inner.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise InstructionError("Stored task plan has no steps.")
    if len(raw_steps) > MAX_STEPS:
        raise InstructionError("Task plan exceeds step limit.")
    objective = plan.get("objective") or getattr(
        experience, "title", ""
    )
    if not isinstance(objective, str) or not objective.strip():
        raise InstructionError("Task objective is missing.")
    if len(objective.strip()) > MAX_OBJECTIVE_LEN:
        raise InstructionError("Task objective exceeds size limit.")

    steps: list[InstructionStep] = []
    for index, raw in enumerate(raw_steps, start=1):
        if not isinstance(raw, dict):
            raise InstructionError("Task plan step is malformed.")
        action = raw.get("action")
        if action not in STEP_KINDS:
            raise InstructionError(
                f"Unsupported plan action {action!r}."
            )
        order = raw.get("order", index)
        if not isinstance(order, int) or order != index:
            raise InstructionError("Task plan steps are not ordered.")
        reason = raw.get("reason", "")
        if not isinstance(reason, str):
            raise InstructionError("Task plan step is malformed.")
        if len(reason) > MAX_DETAIL_LEN:
            raise InstructionError(
                "Task plan step exceeds size limit."
            )
        path = _validate_path(raw.get("target"))
        step_id = f"step-{index}"
        steps.append(
            InstructionStep(
                id=step_id,
                order=index,
                kind=action,
                path=path,
                detail=_redact(reason.strip() or action),
                depends_on=[f"step-{index - 1}"] if index > 1 else [],
                expected_outcome=_EXPECTED_OUTCOMES[action],
            )
        )
    try:
        return InstructionBundle(
            schema_version=SCHEMA_VERSION,
            experience_id=int(getattr(experience, "id")),
            objective=_redact(objective.strip()),
            steps=steps,
            requirements=_requirement_texts(experience),
        )
    except ValidationError as exc:
        raise InstructionError("Task plan failed validation.") from exc


def instruction_envelope(experience: Any) -> dict[str, Any]:
    """Bundle-or-reason envelope for the delivery brief.

    Never raises and never returns partial steps: any problem
    yields ``status == "unavailable"`` with a reason.
    """
    try:
        bundle = render_bundle(experience)
    except InstructionError as exc:
        return {
            "status": "unavailable",
            "bundle": None,
            "reason": str(exc),
        }
    except Exception as exc:  # fail closed on the unexpected
        return {
            "status": "unavailable",
            "bundle": None,
            "reason": f"Instruction rendering failed: {type(exc).__name__}.",
        }
    return {"status": "ready", "bundle": bundle.model_dump()}
