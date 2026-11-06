"""Stage 2 — Evidence-linked check runner (read-only).

The runner independently evaluates each verification check against
the observable state of a project directory and records attributable
evidence per check. It never modifies project files, never executes
project code or agent-supplied commands, and never calls an AI
provider: every evaluation is deterministic and tool-grounded.

Supported (read-only, tool-backed):
* ``file_diff`` — target file existence plus a short excerpt.
* ``static_analysis`` — syntax validation of a target file.

Honestly reported, never passing silently:
* ``test``, ``build``, ``runtime_check``, ``api_check``, ``db_check``
  need execution capabilities the read-only runner withholds
  → ``blocked``.
* ``human_judgment``, ``manual``, ``documentation_check`` need a
  person → ``needs_human_review``.
* Unknown methods → ``blocked`` (unsupported).
* Missing/unusable ``target_ref`` → ``blocked`` (no target).

Result statuses (per check only; no task-level decision or scoring):
``pass`` | ``fail`` | ``blocked`` | ``needs_human_review``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.tools.registry import tool_registry

MAX_EXCERPT_LINES = 50
MAX_EXCERPT_CHARS = 4000

# Best-effort redaction so evidence does not bank secrets.
# Covers assignments, URLs with embedded credentials, bearer tokens,
# JWTs, AWS-style keys, and PEM blocks. Quoted values may contain
# spaces. This is defense in depth, not a guarantee: unusual secret
# formats can still pass through, so evidence excerpts stay short.
_SECRET_PATTERNS = [
    # key = value / key: value; keys and values may be quoted and
    # values may contain spaces ("password": "two words here")
    (
        re.compile(
            r"(?i)([\"']?)(password|passwd|secret|api[_-]?key"
            r"|api[_-]?secret|api[_-]?token|auth[_-]?token"
            r"|access[_-]?token|refresh[_-]?token|private[_-]?key"
            r"|client[_-]?secret|db[_-]?password)"
            r"(\1)(\s*[:=]\s*)"
            r"(\"[^\"]+\"|'[^']+'|[^\s\"',;]+)"
        ),
        r"\1\2\3\4[REDACTED]",
    ),
    # scheme://user:pass@host or scheme://token@host
    (
        re.compile(r"(://)([^/\s\"'@]+)@"),
        r"\1[REDACTED]@",
    ),
    # Bearer tokens and authorization header values
    (
        re.compile(r"(?i)\b(bearer\s+)([A-Za-z0-9\-._~+/=]+)"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(?i)(authorization\s*[:=]\s*)([^\s\"',;]+)"),
        r"\1[REDACTED]",
    ),
    # JWT-shaped values
    (
        re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*\.[A-Za-z0-9_-]+"),
        "[REDACTED_JWT]",
    ),
    # AWS-style access key IDs
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED_AWS_KEY]"),
    # PEM private-key blocks (multiline)
    (
        re.compile(
            r"-----BEGIN [^-]*PRIVATE KEY-----"
            r"[\s\S]*?"
            r"-----END [^-]*PRIVATE KEY-----"
        ),
        "[REDACTED_PEM_BLOCK]",
    ),
]

HUMAN_METHODS = frozenset(
    {"human_judgment", "manual", "documentation_check"}
)

EXECUTION_METHODS = frozenset(
    {"test", "build", "runtime_check", "api_check", "db_check"}
)

VALID_STATUSES = frozenset(
    {"pass", "fail", "blocked", "needs_human_review"}
)


@dataclass
class CheckOutcome:
    """Evaluation of one check: status, message, structured evidence."""

    status: str
    message: str
    evidence: dict[str, Any] = field(default_factory=dict)


def redact_secrets(text: str) -> str:
    """Replace likely secret values in text with placeholders."""
    redacted = text
    for pattern, replacement in _SECRET_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def sanitize_evidence(value: Any) -> Any:
    """Recursively redact secrets in every string of an evidence record.

    Applies to excerpts, diagnostics, tool errors, and structured
    validator output alike — redacting only excerpts would leave the
    same secrets visible in neighboring fields.
    """
    if isinstance(value, str):
        return redact_secrets(value)
    if isinstance(value, dict):
        return {
            key: sanitize_evidence(item) for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [sanitize_evidence(item) for item in value]
    return value


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def validate_target(target_ref: str | None) -> str | None:
    """Return an error message when a target cannot be safely used.

    Returns None when the target is a safe project-relative path.
    Absolute paths, parent-directory escapes, and empty values are
    rejected so the runner can never be steered outside the project
    root or into shell interpretation (targets are never executed).
    """
    if not target_ref or not str(target_ref).strip():
        return "No target specified for this check."
    candidate = Path(str(target_ref).strip())
    if candidate.is_absolute():
        return "Absolute target paths are not allowed."
    if ".." in candidate.parts:
        return "Parent-directory escapes are not allowed."
    return None


def _base_evidence(
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
    evidence_type: str,
    target_ref: str | None = None,
) -> dict[str, Any]:
    evidence: dict[str, Any] = {
        "run_id": run_id,
        "task_id": task_id,
        "criterion_id": criterion_id,
        "check_id": check_id,
        "method": method,
        "evidence_type": evidence_type,
        "evaluated_at": _now_iso(),
    }
    if target_ref is not None:
        evidence["target_ref"] = target_ref
    return evidence


async def _evaluate_file_presence(
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
    target_ref: str,
    project_root: str,
) -> CheckOutcome:
    tool = tool_registry.get("project_read")
    if tool is None:
        return CheckOutcome(
            status="blocked",
            message="project_read tool is not registered.",
            evidence=_base_evidence(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                evidence_type="tool_unavailable",
                target_ref=target_ref,
            ),
        )

    result = await tool.execute(
        path=target_ref,
        root=project_root,
        start_line=1,
        max_lines=MAX_EXCERPT_LINES,
    )
    if not result.success:
        error = result.error or "unknown error"
        if "does not exist" in error:
            return CheckOutcome(
                status="fail",
                message=f"Target file is missing: {target_ref}.",
                evidence={
                    **_base_evidence(
                        run_id=run_id,
                        task_id=task_id,
                        criterion_id=criterion_id,
                        check_id=check_id,
                        method=method,
                        evidence_type="file_missing",
                        target_ref=target_ref,
                    ),
                    "tool": "project_read",
                    "explanation": (
                        "The project was read and the target file "
                        "does not exist under the project root."
                    ),
                },
            )
        return CheckOutcome(
            status="blocked",
            message=(
                "Target file could not be read "
                f"(see evidence): {target_ref}."
            ),
            evidence={
                **_base_evidence(
                    run_id=run_id,
                    task_id=task_id,
                    criterion_id=criterion_id,
                    check_id=check_id,
                    method=method,
                    evidence_type="read_error",
                    target_ref=target_ref,
                ),
                "tool": "project_read",
                "tool_error": error,
                "explanation": (
                    "The check could not be evaluated because the "
                    "target could not be read."
                ),
            },
        )

    data = result.data or {}
    lines = data.get("lines") or []
    excerpt = "\n".join(
        str(item.get("content", "")) for item in lines
    )[:MAX_EXCERPT_CHARS]
    return CheckOutcome(
        status="pass",
        message=f"Target file exists: {data.get('path', target_ref)}.",
        evidence={
            **_base_evidence(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                evidence_type="file_excerpt",
                target_ref=target_ref,
            ),
            "tool": "project_read",
            "path": data.get("path", target_ref),
            "start_line": data.get("start_line", 1),
            "end_line": data.get("end_line", 1),
            "total_lines": data.get("total_lines", len(lines)),
            "excerpt": excerpt,
            "explanation": (
                "The project was read and the target file exists; "
                "the excerpt shows its observed leading content. "
                "This establishes presence only — not that the file "
                "changed or satisfies any expected result."
            ),
        },
    )


async def _evaluate_syntax(
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
    target_ref: str,
    project_root: str,
) -> CheckOutcome:
    tool = tool_registry.get("syntax_validator")
    if tool is None:
        return CheckOutcome(
            status="blocked",
            message="syntax_validator tool is not registered.",
            evidence=_base_evidence(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                evidence_type="tool_unavailable",
                target_ref=target_ref,
            ),
        )

    result = await tool.execute(root=project_root, file=target_ref)
    if not result.success:
        error = result.error or "unknown error"
        if "does not exist" in error or "outside the project" in error:
            return CheckOutcome(
                status="fail",
                message=f"Target file is missing: {target_ref}.",
                evidence={
                    **_base_evidence(
                        run_id=run_id,
                        task_id=task_id,
                        criterion_id=criterion_id,
                        check_id=check_id,
                        method=method,
                        evidence_type="file_missing",
                        target_ref=target_ref,
                    ),
                    "tool": "syntax_validator",
                    "tool_error": error,
                    "explanation": (
                        "Syntax validation could not run because the "
                        "target file does not exist under the "
                        "project root."
                    ),
                },
            )
        return CheckOutcome(
            status="blocked",
            message=(
                "Syntax validation unavailable "
                f"(see evidence): {target_ref}."
            ),
            evidence={
                **_base_evidence(
                    run_id=run_id,
                    task_id=task_id,
                    criterion_id=criterion_id,
                    check_id=check_id,
                    method=method,
                    evidence_type="validator_unavailable",
                    target_ref=target_ref,
                ),
                "tool": "syntax_validator",
                "tool_error": error,
                "explanation": (
                    "The validator cannot evaluate this target "
                    "(unsupported language or missing compiler), so "
                    "the check is blocked rather than passing."
                ),
            },
        )

    data = result.data if isinstance(result.data, dict) else {}
    valid = data.get("valid", True)
    error_detail = data.get("error")
    diagnostics = error_detail if error_detail is not None else []
    # The validator reports an absolute server path under "file"; the
    # project-relative target_ref already identifies the file, so the
    # absolute path is dropped rather than persisted.
    stored_result = {
        key: value for key, value in data.items() if key != "file"
    }
    if valid and not diagnostics:
        return CheckOutcome(
            status="pass",
            message=f"Syntax is valid: {target_ref}.",
            evidence={
                **_base_evidence(
                    run_id=run_id,
                    task_id=task_id,
                    criterion_id=criterion_id,
                    check_id=check_id,
                    method=method,
                    evidence_type="syntax_valid",
                    target_ref=target_ref,
                ),
                "tool": "syntax_validator",
                "validator_result": stored_result,
                "explanation": (
                    "The syntax validator inspected the target file "
                    "and reported no errors."
                ),
            },
        )
    detail = str(diagnostics)[:MAX_EXCERPT_CHARS]
    return CheckOutcome(
        status="fail",
        message=f"Syntax errors found in: {target_ref}.",
        evidence={
            **_base_evidence(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                evidence_type="syntax_errors",
                target_ref=target_ref,
            ),
            "tool": "syntax_validator",
            "validator_result": stored_result,
            "diagnostics_excerpt": detail,
            "explanation": (
                "The syntax validator inspected the target file and "
                "reported errors, so the check is not satisfied."
            ),
        },
    )


def _unsupported_outcome(
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
    target_ref: str | None,
    status: str,
    message: str,
    evidence_type: str,
) -> CheckOutcome:
    return CheckOutcome(
        status=status,
        message=message,
        evidence={
            **_base_evidence(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                evidence_type=evidence_type,
                target_ref=target_ref,
            ),
            "tool": None,
            "explanation": message,
        },
    )


async def _evaluate_check_inner(
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
    target_ref: str | None,
    project_root: str,
) -> CheckOutcome:
    """Evaluate one check deterministically against a project root.

    Never modifies files, never executes project code or shell
    commands, and never calls an AI provider.
    """
    if method in HUMAN_METHODS:
        return _unsupported_outcome(
            run_id=run_id,
            task_id=task_id,
            criterion_id=criterion_id,
            check_id=check_id,
            method=method,
            target_ref=target_ref,
            status="needs_human_review",
            message=(
                f"Method '{method}' requires human judgment and "
                "cannot be evaluated automatically."
            ),
            evidence_type="requires_human",
        )
    if method in EXECUTION_METHODS:
        return _unsupported_outcome(
            run_id=run_id,
            task_id=task_id,
            criterion_id=criterion_id,
            check_id=check_id,
            method=method,
            target_ref=target_ref,
            status="blocked",
            message=(
                f"Method '{method}' requires executing project code "
                "or external systems, which the read-only runner "
                "does not perform."
            ),
            evidence_type="execution_withheld",
        )
    if method in ("file_presence", "file_diff"):
        # "file_diff" is the pre-rename alias; behavior is existence
        # only, reported under the canonical "file_presence" name.
        method = "file_presence"
        target_error = validate_target(target_ref)
        if target_error is not None:
            return _unsupported_outcome(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                target_ref=target_ref,
                status="blocked",
                message=f"Cannot evaluate file target: {target_error}",
                evidence_type="invalid_target",
            )
        assert target_ref is not None
        return await _evaluate_file_presence(
            run_id=run_id,
            task_id=task_id,
            criterion_id=criterion_id,
            check_id=check_id,
            method=method,
            target_ref=str(target_ref).strip(),
            project_root=project_root,
        )
    if method == "static_analysis":
        target_error = validate_target(target_ref)
        if target_error is not None:
            return _unsupported_outcome(
                run_id=run_id,
                task_id=task_id,
                criterion_id=criterion_id,
                check_id=check_id,
                method=method,
                target_ref=target_ref,
                status="blocked",
                message=f"Cannot evaluate syntax target: {target_error}",
                evidence_type="invalid_target",
            )
        assert target_ref is not None
        return await _evaluate_syntax(
            run_id=run_id,
            task_id=task_id,
            criterion_id=criterion_id,
            check_id=check_id,
            method=method,
            target_ref=str(target_ref).strip(),
            project_root=project_root,
        )
    return _unsupported_outcome(
        run_id=run_id,
        task_id=task_id,
        criterion_id=criterion_id,
        check_id=check_id,
        method=method,
        target_ref=target_ref,
        status="blocked",
        message=f"Unsupported check method: '{method}'.",
        evidence_type="unsupported_method",
    )


async def evaluate_check(
    *,
    run_id: int,
    task_id: int,
    criterion_id: int,
    check_id: int,
    method: str,
    target_ref: str | None,
    project_root: str,
) -> CheckOutcome:
    """Evaluate one check and sanitize the outcome before persistence.

    Every string in the outcome — evidence fields and the message —
    passes through secret redaction, so tool errors and structured
    validator output cannot bank credentials that the excerpt
    scrubber missed. Absolute validator ``file`` paths are dropped
    at construction; see ``_evaluate_syntax``.
    """
    outcome = await _evaluate_check_inner(
        run_id=run_id,
        task_id=task_id,
        criterion_id=criterion_id,
        check_id=check_id,
        method=method,
        target_ref=target_ref,
        project_root=project_root,
    )
    outcome.evidence = sanitize_evidence(outcome.evidence)
    outcome.message = redact_secrets(outcome.message)
    return outcome
