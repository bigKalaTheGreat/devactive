"""Supervised local execution and inspection safeguards.

Read-only inspection is limited to validated bundles. Approved repair
operations use confined file primitives, source-hash checks, private
backups, rollback, and a durable journal. This module runs no shell
commands or AI calls; authenticated network orchestration stays in the
CLI/API layer.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from datetime import datetime, timezone

from devactive.config import config_dir

STATES = (
    "validated",
    "awaiting_approval",
    "approved",
    "executing",
    "completed",
    "failed",
    "cancelled",
    "interrupted",
)

TERMINAL = ("completed", "failed", "cancelled", "interrupted")

# Active records that may be superseded by a fresh validation flow
# (nothing has run yet). Approved/executing records block duplicates.
_SUPERSEDABLE = ("validated", "awaiting_approval")

_TRANSITIONS = {
    "validated": ("awaiting_approval", "cancelled"),
    "awaiting_approval": ("approved", "cancelled"),
    "approved": ("executing", "cancelled"),
    "executing": ("completed", "failed", "cancelled", "interrupted"),
    "interrupted": ("validated",),
    "completed": (),
    "failed": ("validated",),
    "cancelled": ("validated",),
}

SNAPSHOT_STEP = "git-status"
_SNAPSHOT_ARGV = ("git", "status", "--short")

DEFAULT_TIMEOUT_S = 30
OUTPUT_LIMIT = 6000


class ExecutionError(Exception):
    """A refused or failed supervised execution step."""


class ExecutionCancelled(ExecutionError):
    """The user cancelled the execution."""


def _utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def journal_dir() -> str:
    """Directory holding execution journal records (created 0700)."""
    path = os.path.join(config_dir(), "exec_journal")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def _record_path(delivery_id: int) -> str:
    return os.path.join(journal_dir(), f"{int(delivery_id)}.json")


_REPORT_DEFAULTS = {
    "report_key": None,
    "reported": False,
    "report_id": None,
    "result": None,
    "steps": [],
    "proposal": None,
    "apply": None,
    "verification_run_id": None,
    "evaluation_id": None,
    "verification_decision": None,
    "execution_request": None,
}


def _blank_record(delivery_id: int, project_id: int) -> dict:
    now = _utcnow()
    return {
        "delivery_id": int(delivery_id),
        "project_id": int(project_id),
        "state": "validated",
        "created_at": now,
        "updated_at": now,
        "reason": None,
        "history": [],
        "report_key": None,
        "reported": False,
        "report_id": None,
        "result": None,
        "steps": [],
        "proposal": None,
        "apply": None,
        "verification_run_id": None,
        "evaluation_id": None,
        "verification_decision": None,
        "execution_request": None,
    }


def _valid_record(data: object) -> bool:
    if not isinstance(data, dict):
        return False
    required = {
        "delivery_id",
        "project_id",
        "state",
        "created_at",
        "updated_at",
        "reason",
        "history",
    }
    if not required.issubset(set(data)):
        return False
    if set(data) - required - set(_REPORT_DEFAULTS):
        return False
    if not isinstance(data["delivery_id"], int):
        return False
    if not isinstance(data["project_id"], int):
        return False
    if data["state"] not in STATES:
        return False
    if not isinstance(data["history"], list):
        return False
    if not isinstance(data.get("reported", False), bool):
        return False
    if "steps" in data and not isinstance(data["steps"], list):
        return False
    return True


def load_record(delivery_id: int) -> dict | None:
    """Load a journal record, quarantining corrupt data (fail safe).

    Corrupt records are renamed with a ``.corrupt-<ts>`` suffix and
    ``None`` is returned so a fresh, fully re-validated flow may
    start. Nothing is ever executed on the basis of quarantined
    data.
    """
    path = _record_path(delivery_id)
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        data = None
    if not _valid_record(data):
        stamp = _utcnow().replace(":", "").replace("+", "")
        try:
            os.rename(path, f"{path}.corrupt-{stamp}")
        except OSError:
            pass
        return None
    for key, default in _REPORT_DEFAULTS.items():
        data.setdefault(key, default)
    return data


def save_record(record: dict) -> None:
    """Persist a journal record atomically with 0600 permissions."""
    path = _record_path(record["delivery_id"])
    directory = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(record, fh, indent=2, sort_keys=True)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def transition(record: dict, to_state: str, reason: str | None = None) -> dict:
    """Move a record to the next state, enforcing legal transitions."""
    if to_state not in _TRANSITIONS.get(record["state"], ()):
        raise ExecutionError(
            f"Illegal transition {record['state']} -> {to_state} "
            f"for delivery #{record['delivery_id']}."
        )
    record["history"].append(
        {
            "from": record["state"],
            "to": to_state,
            "at": _utcnow(),
            "reason": reason,
        }
    )
    record["state"] = to_state
    record["updated_at"] = _utcnow()
    record["reason"] = reason
    return record


def resolve_project_root(
    *, registered_local_path: str, scan_roots: list[str]
) -> str:
    """Resolve and confine the authorized local project root.

    The registered path is re-validated against the live
    filesystem on every call: it must exist now, be a directory,
    and canonicalize inside one of the configured scan roots.
    Symlink escapes, ``..`` traversal, missing paths, and an
    empty scan-root set all fail closed.
    """
    raw = (registered_local_path or "").strip()
    if not raw or not os.path.isabs(raw):
        raise ExecutionError(
            "Registered project path is not an absolute path."
        )
    try:
        resolved = os.path.realpath(raw)
    except OSError as exc:
        raise ExecutionError(
            f"Cannot resolve project path: {exc}"
        ) from exc
    if not os.path.exists(resolved):
        raise ExecutionError(
            "Registered project path no longer exists; refusing "
            "to execute against a stale path."
        )
    if not os.path.isdir(resolved):
        raise ExecutionError("Registered project path is not a directory.")
    roots = []
    for root in scan_roots or []:
        try:
            roots.append(os.path.realpath(str(root)))
        except OSError:
            continue
    if not roots:
        raise ExecutionError(
            "No scan directories configured; cannot authorize "
            "a local project root."
        )
    if not any(
        resolved == root or resolved.startswith(root + os.sep)
        for root in roots
    ):
        raise ExecutionError(
            "Project root escapes the configured scan directories."
        )
    return resolved


def fetch_authorized_project(
    api_url: str, device_uuid: str, secret: str, project_id: int
) -> dict:
    """Recheck project authorization with the backend right now."""
    from devactive.api import ApiError, list_device_projects

    try:
        projects = list_device_projects(api_url, device_uuid, secret)
    except ApiError as exc:
        raise ExecutionError(
            f"Authorization recheck failed: {exc}"
        ) from exc
    for project in projects:
        if int(project.get("id", -1)) == int(project_id):
            if project.get("status") != "authorized":
                raise ExecutionError(
                    f"Project #{project_id} is "
                    f"{project.get('status')}, not authorized."
                )
            return project
    raise ExecutionError(f"Project #{project_id} is not registered.")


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


def redact_secrets(text: str | None) -> str:
    """Best-effort redaction of secret-looking values (CLI mirror)."""
    if not text:
        return ""
    out = str(text)
    out = _SECRET_PATTERNS[0].sub(lambda m: m.group(0).replace(m.group(2), "***"), out)
    out = _SECRET_PATTERNS[1].sub("Bearer ***", out)
    out = _SECRET_PATTERNS[2].sub("-----BEGIN PRIVATE KEY----- *** -----END PRIVATE KEY-----", out)
    return out


def run_confined_step(
    *,
    root: str,
    step: str,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    output_limit: int = OUTPUT_LIMIT,
) -> dict:
    """Run one allowlisted read-only step inside the project root.

    Only :data:`SNAPSHOT_STEP` exists. Anything else — including
    free-form shell strings — is refused. Never uses ``shell=True``.
    """
    if step != SNAPSHOT_STEP:
        raise ExecutionError(
            f"Refusing unknown execution step {step!r}: no structured "
            "safe plan is available for this delivery."
        )
    if not isinstance(timeout_s, (int, float)) or timeout_s <= 0:
        raise ExecutionError("Timeout must be positive.")
    started = time.monotonic()
    try:
        process = subprocess.run(
            list(_SNAPSHOT_ARGV),
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout_s,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExecutionError(
            f"Step {step!r} exceeded the {timeout_s:g}s timeout "
            "and was stopped."
        ) from exc
    except KeyboardInterrupt as exc:
        raise ExecutionCancelled(
            f"Step {step!r} cancelled."
        ) from exc
    output = (process.stdout or "")[: int(output_limit)]
    return {
        "step": step,
        "returncode": process.returncode,
        "output": redact_secrets(output),
        "truncated": len(process.stdout or "") > int(output_limit),
        "duration_s": time.monotonic() - started,
    }


# =========================================================
# Structured instruction bundles (Stage 3.6F)
# =========================================================

INSTRUCTION_KINDS = (
    "inspect_source",
    "review_structure",
    "inspect_dependency",
    "inspect_migration",
)

SCHEMA_VERSION = "1"
MAX_BUNDLE_STEPS = 50
MAX_STEP_PATH_LEN = 512
MAX_FILE_READ_BYTES = 100_000
MAX_DIR_ENTRIES = 200
STEP_OUTPUT_LIMIT = 6000
BUNDLE_TIMEOUT_S = 120

_MANIFEST_BASENAMES = frozenset(
    {
        "package.json",
        "package-lock.json",
        "requirements.txt",
        "requirements-dev.txt",
        "pyproject.toml",
        "setup.cfg",
        "setup.py",
        "Pipfile",
        "poetry.lock",
        "Cargo.toml",
        "Cargo.lock",
        "go.mod",
        "go.sum",
        "Gemfile",
        "Gemfile.lock",
        "composer.json",
        "pom.xml",
        "build.gradle",
        "build.gradle.kts",
    }
)

_MIGRATION_DIR_HINTS = ("migration", "alembic", "versions", "migrate")


def _validate_bundle_path(raw: object) -> str | None:
    """Mirror of the backend lexical path check (relative only)."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    if len(text) > MAX_STEP_PATH_LEN:
        raise ExecutionError("Instruction path exceeds size limit.")
    if "\x00" in text:
        raise ExecutionError("Instruction path is invalid.")
    if re.match(r"^[A-Za-z]:", text):
        raise ExecutionError("Instruction path must be relative.")
    normalized = text.replace("\\", "/")
    if normalized.startswith("/"):
        raise ExecutionError("Instruction path must be relative.")
    if any(part == ".." for part in normalized.split("/")):
        raise ExecutionError(
            "Instruction path must not traverse upwards."
        )
    return normalized


def validate_bundle(
    envelope: object, *, delivery_id: int, experience_id: int
) -> dict:
    """Validate an instruction envelope for this exact delivery.

    Rejects missing, unavailable, versioned-wrong, cross-task, or
    malformed bundles. Never silently drops steps.
    """
    if not isinstance(envelope, dict):
        raise ExecutionError("No instruction bundle is available.")
    if envelope.get("status") != "ready":
        raise ExecutionError(
            "No executable instruction bundle: "
            f"{envelope.get('reason') or 'unavailable'}."
        )
    bundle = envelope.get("bundle")
    if not isinstance(bundle, dict):
        raise ExecutionError("Instruction bundle is malformed.")
    if bundle.get("schema_version") != SCHEMA_VERSION:
        raise ExecutionError(
            "Unsupported instruction schema "
            f"{bundle.get('schema_version')!r}."
        )
    if bundle.get("experience_id") != experience_id:
        raise ExecutionError(
            "Instruction bundle belongs to another task; refusing "
            f"delivery #{delivery_id}."
        )
    steps = bundle.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ExecutionError("Instruction bundle has no steps.")
    if len(steps) > MAX_BUNDLE_STEPS:
        raise ExecutionError("Instruction bundle exceeds step limit.")
    seen: list[str] = []
    for index, step in enumerate(steps, start=1):
        if not isinstance(step, dict):
            raise ExecutionError("Instruction step is malformed.")
        if not isinstance(step.get("id"), str) or not step["id"]:
            raise ExecutionError("Instruction step id is invalid.")
        if step.get("order") != index:
            raise ExecutionError("Instruction steps are not ordered.")
        if step.get("kind") not in INSTRUCTION_KINDS:
            raise ExecutionError(
                f"Unsupported instruction kind {step.get('kind')!r}."
            )
        _validate_bundle_path(step.get("path"))
        detail = step.get("detail", "")
        outcome = step.get("expected_outcome", "")
        if not isinstance(detail, str) or not isinstance(outcome, str):
            raise ExecutionError("Instruction step is malformed.")
        deps = step.get("depends_on", [])
        if not isinstance(deps, list) or any(
            not isinstance(d, str) for d in deps
        ):
            raise ExecutionError("Instruction dependencies are invalid.")
        for dep in deps:
            if dep not in seen:
                raise ExecutionError(
                    f"Unsatisfied instruction dependency {dep!r}."
                )
        seen.append(step["id"])
    return bundle


def _resolve_step_target(root: str, path: str | None) -> str:
    """Resolve a step target inside the root (fail closed)."""
    if path is None:
        return root
    joined = os.path.realpath(os.path.join(root, path))
    if joined != root and not joined.startswith(root + os.sep):
        raise ExecutionError(
            f"Step target {path!r} escapes the project root."
        )
    if not os.path.exists(joined):
        raise ExecutionError(f"Step target {path!r} does not exist.")
    return joined


def _read_text_file(path: str) -> tuple[str, bool]:
    """Read a bounded preview; binary content is withheld.

    Reads through a bound, no-symlink file descriptor so a path-swap or
    symlink substitution between validation and the read cannot redirect
    the read through a sensitive path. Reads are bounded and non-regular
    files are rejected.
    """
    try:
        raw = _read_regular_nosymlink_via_parent(path, MAX_FILE_READ_BYTES)
    except ExecutionError:
        raise
    if len(raw) > MAX_FILE_READ_BYTES:
        raise ExecutionError(
            f"File exceeds {MAX_FILE_READ_BYTES} bytes; refusing."
        )
    if b"\x00" in raw[:8192]:
        return f"<binary file, {len(raw)} bytes, content withheld>", True
    return raw.decode("utf-8", errors="replace"), False


def _summarize(kind: str, label: str, body: str) -> str:
    text = f"[{kind}] {label}\n{body}".strip()
    if len(text) > STEP_OUTPUT_LIMIT:
        return text[:STEP_OUTPUT_LIMIT] + "\n…(truncated)"
    return text


def _run_inspect_source(root: str, step: dict) -> dict:
    target = _resolve_step_target(root, step.get("path"))
    if not os.path.isfile(target) or os.path.isdir(target):
        raise ExecutionError(
            f"inspect_source target {step.get('path')!r} is not a file."
        )
    body, binary = _read_text_file(target)
    if binary:
        return {"summary": body, "preview": None, "truncated": False}
    preview = body[:STEP_OUTPUT_LIMIT]
    return {
        "summary": f"read {os.path.relpath(target, root)}",
        "preview": preview,
        "truncated": len(body) > STEP_OUTPUT_LIMIT,
    }


def _run_review_structure(root: str, step: dict) -> dict:
    target = _resolve_step_target(root, step.get("path"))
    if not os.path.isdir(target):
        raise ExecutionError(
            f"review_structure target {step.get('path')!r} "
            "is not a directory."
        )
    with os.scandir(target) as entries:
        names = sorted(
            (e.name + ("/" if e.is_dir(follow_symlinks=False) else ""))
            for e in entries
        )
    shown = names[:MAX_DIR_ENTRIES]
    return {
        "summary": (
            f"{len(names)} entries in "
            f"{os.path.relpath(target, root) or '.'}"
        ),
        "preview": "\n".join(shown),
        "truncated": len(names) > MAX_DIR_ENTRIES,
    }


def _run_inspect_dependency(root: str, step: dict) -> dict:
    target = _resolve_step_target(root, step.get("path"))
    if os.path.isfile(target):
        if os.path.basename(target) not in _MANIFEST_BASENAMES:
            raise ExecutionError(
                "inspect_dependency target is not a supported manifest."
            )
        manifests = [target]
    elif os.path.isdir(target):
        with os.scandir(target) as entries:
            manifests = sorted(
                os.path.join(target, e.name)
                for e in entries
                if e.is_file(follow_symlinks=False)
                and e.name in _MANIFEST_BASENAMES
            )
        if not manifests:
            return {
                "summary": "no supported dependency manifests found",
                "preview": None,
                "truncated": False,
            }
    else:
        raise ExecutionError("inspect_dependency target is not usable.")
    parts = []
    for manifest in manifests[:MAX_DIR_ENTRIES]:
        body, binary = _read_text_file(manifest)
        label = os.path.relpath(manifest, root)
        parts.append(
            f"== {label} ==" if binary
            else f"== {label} ==\n{body[:STEP_OUTPUT_LIMIT]}"
        )
    return {
        "summary": f"{len(manifests)} manifest(s) inspected, none installed",
        "preview": "\n".join(parts)[:STEP_OUTPUT_LIMIT],
        "truncated": len(manifests) > MAX_DIR_ENTRIES,
    }


def _run_inspect_migration(root: str, step: dict) -> dict:
    target = _resolve_step_target(root, step.get("path"))
    if os.path.isfile(target):
        if not target.endswith(".sql"):
            raise ExecutionError(
                "inspect_migration target is not a migration file."
            )
        body, binary = _read_text_file(target)
        label = os.path.relpath(target, root)
        return {
            "summary": f"migration file {label} inspected, not executed",
            "preview": None if binary else body[:STEP_OUTPUT_LIMIT],
            "truncated": False if binary else len(body) > STEP_OUTPUT_LIMIT,
        }
    if not os.path.isdir(target):
        raise ExecutionError("inspect_migration target is not usable.")
    lowered = os.path.relpath(target, root).lower()
    if target != root and not any(h in lowered for h in _MIGRATION_DIR_HINTS):
        raise ExecutionError(
            "inspect_migration target is not a migration directory."
        )
    with os.scandir(target) as entries:
        names = sorted(e.name for e in entries)
    shown = [
        n for n in names
        if n.endswith(".sql") or n.endswith(".py")
    ][:MAX_DIR_ENTRIES]
    return {
        "summary": (
            f"{len(shown)} migration file(s) listed, none executed"
        ),
        "preview": "\n".join(shown),
        "truncated": len(names) > MAX_DIR_ENTRIES,
    }


_STEP_RUNNERS = {
    "inspect_source": _run_inspect_source,
    "review_structure": _run_review_structure,
    "inspect_dependency": _run_inspect_dependency,
    "inspect_migration": _run_inspect_migration,
}


def run_bundle(*, root: str, bundle: dict, record: dict) -> dict:
    """Execute validated bundle steps, journaling each step result.

    Stops at the first failure without skipping. ``detail`` and
    ``expected_outcome`` are descriptive only and never interpreted.
    Returns a terminal outcome dict for the execution report.
    """
    deadline = time.monotonic() + BUNDLE_TIMEOUT_S
    completed: set[str] = set()
    outputs: list[str] = []
    for step in bundle["steps"]:
        if time.monotonic() > deadline:
            record.setdefault("steps", []).append(
                {"id": step["id"], "state": "failed",
                 "reason": "bundle time budget exceeded"}
            )
            save_record(record)
            return {
                "status": "failed",
                "reason": "Bundle time budget exceeded.",
                "output": "\n".join(outputs),
                "changed_files": [],
            }
        missing = [
            d for d in step.get("depends_on", []) if d not in completed
        ]
        if missing:
            record.setdefault("steps", []).append(
                {"id": step["id"], "state": "failed",
                 "reason": f"unsatisfied dependency {missing[0]!r}"}
            )
            save_record(record)
            return {
                "status": "failed",
                "reason": f"Unsatisfied dependency {missing[0]!r}.",
                "output": "\n".join(outputs),
                "changed_files": [],
            }
        runner = _STEP_RUNNERS[step["kind"]]
        try:
            detail = runner(root, step)
        except ExecutionError as exc:
            record.setdefault("steps", []).append(
                {"id": step["id"], "kind": step["kind"],
                 "state": "failed", "reason": str(exc)}
            )
            save_record(record)
            return {
                "status": "failed",
                "reason": str(exc),
                "output": "\n".join(outputs),
                "changed_files": [],
            }
        except OSError as exc:
            record.setdefault("steps", []).append(
                {"id": step["id"], "kind": step["kind"],
                 "state": "failed", "reason": f"filesystem error: {exc}"}
            )
            save_record(record)
            return {
                "status": "failed",
                "reason": f"Filesystem error on step {step['id']}.",
                "output": "\n".join(outputs),
                "changed_files": [],
            }
        completed.add(step["id"])
        body = detail.get("summary", "")
        if detail.get("preview"):
            body = body + "\n" + detail["preview"]
        outputs.append(redact_secrets(_summarize(step["kind"], step["id"], body)))
        record.setdefault("steps", []).append(
            {
                "id": step["id"],
                "kind": step["kind"],
                "state": "completed",
                "summary": detail.get("summary"),
                "truncated": bool(detail.get("truncated")),
            }
        )
        save_record(record)
    return {
        "status": "completed",
        "output": "\n".join(outputs)[:STEP_OUTPUT_LIMIT],
        "changed_files": [],
    }


# =========================================================
# Standalone investigation (Stage 1)
# =========================================================

INVESTIGATION_MAX_ITERATIONS = 10
INVESTIGATION_MAX_PROVIDER_CALLS = 10


def collect_initial_evidence(root: str) -> list[dict]:
    """Collect generic, read-only initial evidence from the project root.

    Runs ``review_structure`` at ``.`` and ``inspect_dependency`` at ``.``.
    Returns evidence dicts with relative paths, bounded excerpts, and
    provenance. Never modifies the filesystem.
    """
    evidence: list[dict] = []
    evidence_id = 1

    steps = [
        {
            "id": "step-1",
            "kind": "review_structure",
            "path": ".",
            "depends_on": [],
        },
        {
            "id": "step-2",
            "kind": "inspect_dependency",
            "path": ".",
            "depends_on": ["step-1"],
        },
    ]

    for step in steps:
        try:
            detail = _STEP_RUNNERS[step["kind"]](root, step)
        except ExecutionError as exc:
            evidence.append(
                {
                    "id": str(evidence_id),
                    "action": step["kind"],
                    "path": step.get("path") or ".",
                    "method": f"{step['kind']}_inspection",
                    "excerpt": "",
                    "collected_at": __import__("datetime").datetime.now(
                        __import__("datetime").timezone.utc
                    ).isoformat(),
                    "truncated": False,
                    "redacted": False,
                    "status": "failed",
                    "failure_reason": str(exc),
                }
            )
            evidence_id += 1
            continue

        body = detail.get("summary", "")
        if detail.get("preview"):
            body = body + "\n" + detail["preview"]
        redacted_body = redact_secrets(body)
        truncated = bool(detail.get("truncated"))

        evidence.append(
            {
                "id": str(evidence_id),
                "action": step["kind"],
                "path": step.get("path") or ".",
                "method": f"{step['kind']}_inspection",
                "excerpt": redacted_body[:STEP_OUTPUT_LIMIT],
                "collected_at": __import__("datetime").datetime.now(
                    __import__("datetime").timezone.utc
                ).isoformat(),
                "truncated": truncated,
                "redacted": "***" in redacted_body,
                "status": "success",
            }
        )
        evidence_id += 1

    return evidence


def _is_safe_relative_path(raw: object) -> bool:
    """Return True if ``raw`` is a safe relative path (no traversal)."""
    if raw is None:
        return True
    text = str(raw).strip()
    if not text:
        return True
    if len(text) > MAX_STEP_PATH_LEN:
        return False
    if "\x00" in text:
        return False
    if re.match(r"^[A-Za-z]:", text):
        return False
    normalized = text.replace("\\", "/")
    if normalized.startswith("/"):
        return False
    if any(part == ".." for part in normalized.split("/")):
        return False
    return True


def validate_inspection_request(
    request: dict,
    collected_ids: set[str],
    root: str,
    scan_roots: list[str],
    remaining_budget: float,
) -> tuple[bool, str | None]:
    """Validate a backend-requested inspection before local execution.

    Returns ``(permitted, reason)``. When ``permitted`` is False,
    ``reason`` explains why.
    """
    kind = request.get("kind")
    if kind not in INSTRUCTION_KINDS:
        return False, f"unsupported inspection kind: {kind!r}"

    path = request.get("path")
    if not _is_safe_relative_path(path):
        return False, f"unsafe inspection path: {path!r}"

    # Confinement: resolve inside root
    if path is not None:
        try:
            resolved = os.path.realpath(os.path.join(root, str(path)))
        except OSError:
            return False, f"cannot resolve inspection path: {path!r}"
        if resolved != root and not resolved.startswith(root + os.sep):
            return False, f"inspection path escapes project root: {path!r}"

    # Dependencies must reference collected evidence
    depends_on = request.get("depends_on", [])
    if not isinstance(depends_on, list):
        return False, "depends_on must be a list"
    for dep in depends_on:
        if not isinstance(dep, str) or dep not in collected_ids:
            return False, f"unsatisfied or unknown dependency: {dep!r}"

    # Budget
    cost = request.get("cost", {})
    if not isinstance(cost, dict):
        return False, "cost must be an object"
    time_s = cost.get("time_s", 0)
    max_bytes = cost.get("max_bytes", MAX_FILE_READ_BYTES)
    if not isinstance(time_s, (int, float)) or time_s <= 0:
        return False, "cost.time_s must be positive"
    if time_s > remaining_budget:
        return False, "insufficient time budget remaining"
    if not isinstance(max_bytes, (int, float)) or max_bytes <= 0:
        return False, "cost.max_bytes must be positive"
    if max_bytes > MAX_FILE_READ_BYTES:
        return False, f"max_bytes exceeds {MAX_FILE_READ_BYTES}"

    # Scan-root confinement (root already validated, but double-check)
    try:
        resolve_project_root(
            registered_local_path=root, scan_roots=scan_roots
        )
    except ExecutionError:
        return False, "project root is not within configured scan roots"

    return True, None


def execute_inspection_request(
    request: dict, root: str
) -> tuple[dict | None, str | None]:
    """Execute one validated inspection request locally.

    Returns ``(evidence_dict, None)`` on success, or
    ``(None, error_reason)`` on failure. Failed inspections are
    never converted into successful observations.
    """
    kind = request.get("kind")
    path = request.get("path")
    evidence_id = request.get("evidence_id", "0")

    try:
        step = {
            "id": str(evidence_id),
            "kind": kind,
            "path": path,
            "depends_on": request.get("depends_on", []),
        }
        detail = _STEP_RUNNERS[kind](root, step)
    except ExecutionError as exc:
        return None, str(exc)
    except KeyError:
        return None, f"no runner for inspection kind: {kind!r}"
    except OSError as exc:
        return None, f"filesystem error: {exc}"

    body = detail.get("summary", "")
    if detail.get("preview"):
        body = body + "\n" + detail["preview"]
    redacted_body = redact_secrets(body)
    truncated = bool(detail.get("truncated"))

    evidence = {
        "id": str(evidence_id),
        "action": kind,
        "path": path or ".",
        "method": f"{kind}_inspection",
        "excerpt": redacted_body[:STEP_OUTPUT_LIMIT],
        "collected_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc
        ).isoformat(),
        "truncated": truncated,
        "redacted": "***" in redacted_body,
        "status": "success",
    }
    return evidence, None


# =========================================================
# Confined source application (Stage 3.6H)
# =========================================================

APPLY_MAX_FILE_BYTES = 100_000
APPLY_MAX_TOTAL_BYTES = 300_000
APPLY_OUTPUT_LIMIT = 6000


def hash_bytes(data: bytes) -> str:
    """SHA-256 hex of in-memory bytes."""
    return hashlib.sha256(data).hexdigest()


def locate_apply_target(root: str, path: str | None) -> dict:
    """Locate an apply target inside the root without touching content.

    Checks: lexical path and containment only — the target may or
    may not exist yet. Used for interrupted-apply reconciliation,
    where created files can legitimately be absent.

    The returned target keeps the lexical final component. The
    resolved path is used only for the containment check, so that
    symlink checks on the named object (and not its target) decide
    whether the proposal acts on the file the user approved.
    """
    _validate_bundle_path(path)
    joined = os.path.normpath(os.path.join(root, path))
    if joined != root and not joined.startswith(root + os.sep):
        raise ExecutionError(
            f"Apply target {path!r} escapes the project root."
        )
    resolved = os.path.realpath(joined)
    if resolved != root and not resolved.startswith(root + os.sep):
        raise ExecutionError(
            f"Apply target {path!r} escapes the project root."
        )
    real_parent = os.path.realpath(os.path.dirname(resolved))
    if real_parent != root and not real_parent.startswith(root + os.sep):
        raise ExecutionError(
            f"Parent of {path!r} escapes the project root."
        )
    return {"path": path, "target": joined}


def resolve_apply_target(root: str, path: str | None) -> dict:
    """Resolve one apply target inside the root without hashing.

    Checks: lexical path, containment, existence, regular file
    (never a symlink, directory, or special file). Used for
    interrupted-apply reconciliation, where the current bytes may
    legitimately match the proposed content already.
    """
    located = locate_apply_target(root, path)
    joined = located["target"]
    if os.path.islink(joined):
        raise ExecutionError(
            f"Apply target {path!r} is a symlink; refusing."
        )
    if not os.path.isfile(joined) or os.path.isdir(joined):
        raise ExecutionError(
            f"Apply target {path!r} is not a regular file."
        )
    return {
        "path": path,
        "target": joined,
        "mode": os.stat(joined).st_mode & 0o777,
    }


def verify_apply_target(root: str, entry: dict) -> dict:
    """Verify one proposed file write without writing anything.

    Checks: lexical path, containment, existence, regular file
    (never a symlink, directory, or special file), and that the
    current bytes still match the proposal's original SHA-256.
    Returns the resolved target plus original bytes and mode for
    rollback. Raises :class:`ExecutionError` on any mismatch.
    """
    if not isinstance(entry, dict):
        raise ExecutionError("Proposal entry is malformed.")
    path = entry.get("path")
    _validate_bundle_path(path)
    if not isinstance(entry.get("original_content"), str):
        raise ExecutionError(
            f"Proposal for {path!r} has no appliable original content; "
            "request a fresh proposal."
        )
    if not isinstance(entry.get("proposed_content"), str):
        raise ExecutionError(
            f"Proposal for {path!r} has no appliable proposed content; "
            "request a fresh proposal."
        )
    original = entry["original_content"].encode("utf-8")
    proposed = entry["proposed_content"].encode("utf-8")
    if len(original) > APPLY_MAX_FILE_BYTES:
        raise ExecutionError(f"Proposal file {path!r} exceeds size limit.")
    if len(proposed) > APPLY_MAX_FILE_BYTES:
        raise ExecutionError(f"Proposal file {path!r} exceeds size limit.")
    if hash_bytes(original) != entry.get("original_sha256"):
        raise ExecutionError(
            f"Stored original for {path!r} does not match its hash."
        )
    resolved = resolve_apply_target(root, path)
    joined = resolved["target"]
    with open(joined, "rb") as fh:
        current = fh.read(APPLY_MAX_FILE_BYTES + 1)
    if len(current) > APPLY_MAX_FILE_BYTES:
        raise ExecutionError(f"Apply target {path!r} is too large.")
    if hash_bytes(current) != entry.get("original_sha256"):
        raise ExecutionError(
            f"Apply target {path!r} changed since the proposal; refusing."
        )
    return {
        "path": path,
        "target": joined,
        "mode": resolved["mode"],
        "original": current,
        "proposed": proposed,
    }


def entry_op(entry: dict) -> str:
    """Canonical operation for a proposal entry (legacy-safe)."""
    op = entry.get("op")
    if op in ("write", "create", "delete", "replace"):
        return op
    return "create" if entry.get("create") else "write"


def proposal_digest(files: list) -> str:
    """Short binding hash over the complete proposal file set."""
    canonical = sorted(
        (
            {
                "path": f.get("path"),
                "op": entry_op(f),
                "original_sha256": f.get("original_sha256"),
                "proposed_sha256": f.get("proposed_sha256"),
            }
            for f in files
            if isinstance(f, dict)
        ),
        key=lambda d: str(d.get("path")),
    )
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True).encode("utf-8")
    ).hexdigest()[:12]


def execution_request_digest(request: dict) -> str:
    """Recompute the backend's canonical immutable request digest."""
    operations = request.get("operations")
    if not isinstance(operations, list) or not operations:
        raise ExecutionError("Execution request has no operations.")
    if any(not isinstance(item, dict) for item in operations):
        raise ExecutionError("Execution request operation is malformed.")
    ordered = sorted(operations, key=lambda operation: operation.get("order", -1))
    canonical_operations = [
        {
            "order": operation.get("order"),
            "op": operation.get("op"),
            "target": operation.get("target"),
            "source_hash": operation.get("source_hash"),
            "proposed_hash": operation.get("proposed_hash"),
            "mode": operation.get("mode"),
        }
        for operation in ordered
    ]
    contract = {
        "request_id": request.get("request_id"),
        "nonce": request.get("nonce"),
        "correction_run_id": request.get("correction_run_id"),
        "execution_attempt_id": request.get("execution_attempt_id"),
        "user_id": request.get("user_id"),
        "device_id": request.get("device_id"),
        "managed_project_id": request.get("managed_project_id"),
        "review_id": request.get("review_id"),
        "reviewer_user_id": request.get("reviewer_user_id"),
        "plan_digest": request.get("plan_digest"),
        "proposal_digest": request.get("proposal_digest"),
        "source_state_fingerprint": request.get("source_state_fingerprint"),
        "operations": canonical_operations,
        "target_paths": [operation.get("target") for operation in ordered],
        "allowed_operation_types": request.get("allowed_operation_types"),
        "source_hashes": request.get("source_hashes"),
        "proposed_hashes": request.get("proposed_hashes"),
        "verification_criteria_snapshot": request.get(
            "verification_criteria_snapshot"
        ),
        "created_at": request.get("created_at"),
        "expires_at": request.get("expires_at"),
        "execution_budget_seconds": request.get("execution_budget_seconds"),
        "publish_disabled": request.get("publish_disabled"),
    }
    return hashlib.sha256(
        json.dumps(
            contract,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()


class CheckoutLock:
    """Non-blocking per-checkout lock shared by cooperating CLI processes."""

    def __init__(self, root: str):
        canonical_root = os.path.realpath(root)
        digest = hashlib.sha256(canonical_root.encode("utf-8")).hexdigest()
        directory = os.path.join(config_dir(), "exec_locks")
        os.makedirs(directory, mode=0o700, exist_ok=True)
        self.path = os.path.join(directory, f"{digest}.lock")
        self.fd: int | None = None

    def __enter__(self):
        try:
            self.fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
            if os.name == "nt":
                import msvcrt

                os.write(self.fd, b"\0")
                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            os.chmod(self.path, 0o600)
        except (ImportError, OSError) as exc:
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
            raise ExecutionError(
                f"Could not acquire checkout execution lock: {exc}"
            ) from exc
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if self.fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt

                os.lseek(self.fd, 0, os.SEEK_SET)
                msvcrt.locking(self.fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)
            self.fd = None


def checkout_lock(root: str) -> CheckoutLock:
    """Return a fail-closed advisory lock for one canonical checkout."""
    return CheckoutLock(root)


def verify_create_target(root: str, entry: dict) -> dict:
    """Verify a new-file creation without writing anything.

    Requires an explicitly proposed relative path whose parent
    directory already exists inside the root. Rejects traversal,
    absolute paths, symlinks, directories, and existing names.
    The stored original hash must bind empty content.
    """
    if not isinstance(entry, dict):
        raise ExecutionError("Proposal entry is malformed.")
    path = entry.get("path")
    _validate_bundle_path(path)
    if not isinstance(entry.get("proposed_content"), str):
        raise ExecutionError(
            f"Proposal for {path!r} has no appliable proposed content; "
            "request a fresh proposal."
        )
    if entry.get("original_sha256") != hash_bytes(b""):
        raise ExecutionError(
            f"Proposal for {path!r} is not a clean creation."
        )
    proposed = entry["proposed_content"].encode("utf-8")
    if len(proposed) > APPLY_MAX_FILE_BYTES:
        raise ExecutionError(f"Proposal file {path!r} exceeds size limit.")
    located = locate_apply_target(root, path)
    joined = located["target"]
    if os.path.islink(joined) or os.path.lexists(joined):
        raise ExecutionError(
            f"Apply target {path!r} already exists; refusing."
        )
    real_parent = os.path.realpath(os.path.dirname(joined))
    if not os.path.isdir(real_parent):
        raise ExecutionError(
            f"Parent directory of {path!r} does not exist; "
            "directories are never created automatically."
        )
    return {
        "path": path,
        "target": joined,
        "mode": 0o644,
        "original": b"",
        "proposed": proposed,
        "create": True,
    }


def verify_delete_target(root: str, entry: dict) -> dict:
    """Verify a file deletion without deleting anything.

    Requires an explicitly proposed relative path to an existing
    regular file (never a symlink, directory, or special file)
    whose current bytes still match the proposal's original hash.
    Returns the resolved target, current bytes, and mode for
    quarantine backup and rollback.
    """
    if not isinstance(entry, dict):
        raise ExecutionError("Proposal entry is malformed.")
    path = entry.get("path")
    _validate_bundle_path(path)
    if not isinstance(entry.get("original_content"), str):
        raise ExecutionError(
            f"Proposal for {path!r} has no appliable original content; "
            "request a fresh proposal."
        )
    original = entry["original_content"].encode("utf-8")
    if hash_bytes(original) != entry.get("original_sha256"):
        raise ExecutionError(
            f"Stored original for {path!r} does not match its hash."
        )
    located = locate_apply_target(root, path)
    joined = located["target"]
    if os.path.islink(joined):
        raise ExecutionError(
            f"Apply target {path!r} is a symlink; refusing."
        )
    if not os.path.isfile(joined) or os.path.isdir(joined):
        raise ExecutionError(
            f"Apply target {path!r} is not a regular file."
        )
    with open(joined, "rb") as fh:
        current = fh.read(APPLY_MAX_FILE_BYTES + 1)
    if len(current) > APPLY_MAX_FILE_BYTES:
        raise ExecutionError(f"Apply target {path!r} is too large.")
    if hash_bytes(current) != entry.get("original_sha256"):
        raise ExecutionError(
            f"Apply target {path!r} changed since the proposal; refusing."
        )
    return {
        "path": path,
        "target": joined,
        "mode": os.stat(joined).st_mode & 0o777,
        "original": current,
        "proposed": b"",
        "op": "delete",
    }


def quarantine_dir(delivery_id: int) -> str:
    """Backup directory for one delivery's destructive operations."""
    path = os.path.join(
        journal_dir(), "quarantine", str(int(delivery_id))
    )
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def request_quarantine_dir(delivery_id: int, request_id: str) -> str:
    """Create a private backup directory unique to an execution request."""
    if not re.fullmatch(r"[a-fA-F0-9]{16,64}", request_id or ""):
        raise ExecutionError("Execution request id is malformed.")
    path = os.path.join(
        journal_dir(), "quarantine", str(int(delivery_id)), request_id
    )
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


def backup_to_quarantine(
    quarantine: str, index: int, data: bytes
) -> str:
    """Store recoverable bytes; returns the backup path."""
    backup = os.path.join(quarantine, f"{index:03d}.bak")
    fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(backup, 0o600)
    return backup


def restore_from_backup(
    target: str, backup: str, mode: int, expected: bytes
) -> None:
    """Restore quarantined bytes and verify the result."""
    with open(backup, "rb") as fh:
        data = fh.read(APPLY_MAX_FILE_BYTES + 1)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(target, mode)
    with open(target, "rb") as fh:
        check = fh.read(APPLY_MAX_FILE_BYTES + 1)
    if hash_bytes(check) != hash_bytes(expected):
        raise ExecutionError(
            f"Restoration of {target!r} could not be verified."
        )


def remove_created_file(target: str, proposed: bytes) -> None:
    """Remove a file this application created, verifying first.

    Refuses to remove anything whose current bytes are not exactly
    what this run wrote — never removes externally modified files.
    """
    with open(target, "rb") as fh:
        current = fh.read(APPLY_MAX_FILE_BYTES + 1)
    if hash_bytes(current) != hash_bytes(proposed):
        raise ExecutionError(
            f"Created file changed externally; refusing to remove {target!r}."
        )
    os.unlink(target)
    if os.path.lexists(target):
        raise ExecutionError(f"Removal of {target!r} could not be verified.")


def render_apply_diff(path: str, original: bytes, proposed: bytes) -> str:
    """Bounded unified diff for display (never executed)."""
    old = original.decode("utf-8", errors="replace").splitlines()
    new = proposed.decode("utf-8", errors="replace").splitlines()
    diff = "\n".join(
        difflib.unified_diff(
            old, new, fromfile=f"a/{path}", tofile=f"b/{path}",
            lineterm="",
        )
    )
    if len(diff) > APPLY_OUTPUT_LIMIT:
        return diff[:APPLY_OUTPUT_LIMIT] + "\n…(truncated)"
    return diff


def create_file_confined(target: str, data: bytes, mode: int) -> None:
    """Create a new file exclusively. Fails if the name exists.

    ``O_CREAT | O_EXCL`` guarantees no accidental overwrite; pure
    filesystem calls only — no shell, no subprocess.
    """
    fd = os.open(
        target,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600,
    )
    try:
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
        os.fsync(fd)
    finally:
        os.close(fd)
    os.chmod(target, mode)


def write_file_confined(target: str, data: bytes, mode: int) -> None:
    """Write bytes with pure filesystem calls. No shell, no subprocess.

    ``O_NOFOLLOW`` refuses to follow a symlink substituted at the target,
    and the opened object is confirmed to be a regular file before any
    byte is written. Fail closed on any error.
    """
    fd = os.open(target, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        st = os.fstat(fd)
    except OSError as exc:
        os.close(fd)
        raise ExecutionError(
            f"Cannot stat write target {target!r}: {exc}"
        ) from exc
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise ExecutionError(
            f"Write target {target!r} is not a regular file."
        )
    try:
        _write_via_fd(fd, data, mode)
    finally:
        os.close(fd)


def _open_regular_nosymlink(target: str, *, write: bool) -> int:
    """Open ``target`` rejecting symlinks and non-regular files.

    ``O_NOFOLLOW`` binds the returned fd to the exact inode named at
    open time; a later path swap cannot redirect a mutation through
    this fd. Fail closed on any error.
    """
    flags = os.O_NOFOLLOW | (os.O_RDWR if write else os.O_RDONLY)
    try:
        fd = os.open(target, flags, 0o600)
    except OSError as exc:
        raise ExecutionError(
            f"Cannot open apply target {target!r}: {exc}"
        ) from exc
    try:
        st = os.fstat(fd)
    except OSError as exc:
        os.close(fd)
        raise ExecutionError(
            f"Cannot stat apply target {target!r}: {exc}"
        ) from exc
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        raise ExecutionError(
            f"Apply target {target!r} is not a regular file."
        )
    return fd


def _open_regular_nosymlink_via_parent(
    target: str, *, write: bool
) -> tuple[int, int]:
    """Open ``target`` via its parent directory file descriptor.

    The parent directory is opened once with ``O_DIRECTORY | O_NOFOLLOW``
    so a symlink substituted for any parent component is rejected before
    the target is opened. The target is then opened relative to the
    validated parent descriptor with ``O_NOFOLLOW``, binding the
    returned fd to the exact inode named at open time. Returns
    ``(parent_fd, target_fd)``; the caller closes both. Fail closed on
    any error.
    """
    parent = os.path.dirname(target) or "."
    name = os.path.basename(target)
    try:
        parent_fd = os.open(
            parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, 0o600
        )
    except OSError as exc:
        raise ExecutionError(
            f"Cannot open parent directory of {target!r}: {exc}"
        ) from exc
    try:
        try:
            fd = os.open(
                name,
                os.O_NOFOLLOW | (os.O_RDWR if write else os.O_RDONLY),
                0o600,
                dir_fd=parent_fd,
            )
        except OSError as exc:
            raise ExecutionError(
                f"Cannot open apply target {target!r}: {exc}"
            ) from exc
    except OSError:
        os.close(parent_fd)
        raise
    try:
        st = os.fstat(fd)
    except OSError as exc:
        os.close(fd)
        os.close(parent_fd)
        raise ExecutionError(
            f"Cannot stat apply target {target!r}: {exc}"
        ) from exc
    if not stat.S_ISREG(st.st_mode):
        os.close(fd)
        os.close(parent_fd)
        raise ExecutionError(
            f"Apply target {target!r} is not a regular file."
        )
    return parent_fd, fd


def _read_regular_nosymlink_via_parent(target: str, limit: int) -> bytes:
    """Read up to ``limit`` bytes from ``target`` through a bound fd.

    Opens the parent directory with ``O_DIRECTORY | O_NOFOLLOW`` and the
    target relative to that validated parent descriptor with
    ``O_NOFOLLOW | O_RDONLY``, so a symlink substituted for any path
    component between lexical validation and the open is rejected.
    ``fstat`` confirms the live inode is a regular file; reads are
    bounded to ``limit`` bytes. Returns at most ``limit + 1`` bytes (the
    extra byte signals an over-limit file). Fail closed on any error.
    """
    parent = os.path.dirname(target) or "."
    name = os.path.basename(target)
    try:
        parent_fd = os.open(
            parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, 0o600
        )
    except OSError as exc:
        raise ExecutionError(
            f"Cannot open parent directory of {target!r}: {exc}"
        ) from exc
    try:
        try:
            fd = os.open(
                name, os.O_NOFOLLOW | os.O_RDONLY, 0o600, dir_fd=parent_fd
            )
        except OSError as exc:
            raise ExecutionError(f"Cannot open {target!r}: {exc}") from exc
    except OSError:
        os.close(parent_fd)
        raise
    try:
        try:
            st = os.fstat(fd)
        except OSError as exc:
            raise ExecutionError(f"Cannot stat {target!r}: {exc}") from exc
        if not stat.S_ISREG(st.st_mode):
            raise ExecutionError(f"{target!r} is not a regular file.")
        data = b""
        remaining = limit + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            data += chunk
            remaining -= len(chunk)
        return data
    finally:
        os.close(fd)
        os.close(parent_fd)


def _fd_sha256(fd: int, limit: int) -> str:
    """SHA-256 of up to ``limit`` bytes from an already-opened fd."""
    digest = hashlib.sha256()
    os.lseek(fd, 0, os.SEEK_SET)
    remaining = limit
    while remaining > 0:
        chunk = os.read(fd, min(65536, remaining))
        if not chunk:
            break
        digest.update(chunk)
        remaining -= len(chunk)
    return digest.hexdigest()


def _write_via_fd(fd: int, data: bytes, mode: int) -> None:
    """Truncate and write ``data`` through an already-open fd, then fsync.

    Used by both ``write_file_confined`` (backward-compatible path-based
    wrapper) and ``write_verified_target`` (single-descriptor validated
    write). Writing through an existing descriptor avoids any re-open
    by path, so no check-to-write race can redirect the mutation.
    """
    os.ftruncate(fd, 0)
    os.lseek(fd, 0, os.SEEK_SET)
    view = memoryview(data)
    while view:
        written = os.write(fd, view)
        view = view[written:]
    os.fsync(fd)
    os.fchmod(fd, mode)


def write_verified_target(target: str, entry: dict) -> None:
    """Write ``entry`` to ``target`` through a single bound file descriptor.

    The parent directory is opened with ``O_DIRECTORY | O_NOFOLLOW`` and
    the target is opened relative to that validated parent descriptor,
    so a parent-directory symlink substitution between lexical validation
    and ``os.open`` cannot redirect the write. Validation and mutation
    share one fd bound to the exact inode; there is no re-open by path,
    so no check-to-write race can redirect or corrupt the mutation. The
    live inode's bytes are revalidated against the approved source hash
    before writing, the write happens through the same descriptor, and a
    post-write read-back hash verifies the approved proposed hash. Fail
    closed on any mismatch.
    """
    parent_fd, fd = _open_regular_nosymlink_via_parent(target, write=True)
    try:
        if _fd_sha256(fd, APPLY_MAX_FILE_BYTES + 1) != entry["original_sha256"]:
            raise ExecutionError(
                f"Apply target {target!r} changed since preflight; "
                "refusing write."
            )
        data = entry["proposed_content"].encode("utf-8")
        _write_via_fd(fd, data, entry["mode"])
        os.lseek(fd, 0, os.SEEK_SET)
        after = b""
        remaining = APPLY_MAX_FILE_BYTES + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            after += chunk
            remaining -= len(chunk)
        if len(after) > APPLY_MAX_FILE_BYTES:
            raise ExecutionError(
                f"Apply target {target!r} is too large after write."
            )
        if hash_bytes(after) != entry["proposed_sha256"]:
            raise ExecutionError(f"Post-write hash mismatch for {target!r}.")
    finally:
        os.close(fd)
        os.close(parent_fd)


def delete_verified_target(target: str, original_sha256: str) -> None:
    """Delete ``target`` with directory-descriptor binding.

    Opens the parent directory and the target through it with
    ``O_NOFOLLOW`` so validation binds to the exact directory entry and
    inode. Revalidates the live bytes against the approved source hash,
    then unlinks the directory entry via the parent descriptor (atomic
    with respect to the entry name, not a fresh path resolution).
    Finally verifies the entry no longer resolves. Fail closed on any
    mismatch or if the entry reappears under the same path.
    """
    parent = os.path.dirname(target) or "."
    name = os.path.basename(target)
    try:
        parent_fd = os.open(
            parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, 0o600
        )
    except OSError as exc:
        raise ExecutionError(
            f"Cannot open parent directory of {target!r}: {exc}"
        ) from exc
    try:
        try:
            fd = os.open(
                name, os.O_RDONLY | os.O_NOFOLLOW, 0o600, dir_fd=parent_fd
            )
        except OSError as exc:
            raise ExecutionError(
                f"Cannot open delete target {target!r}: {exc}"
            ) from exc
        try:
            st = os.fstat(fd)
        except OSError as exc:
            os.close(fd)
            raise ExecutionError(
                f"Cannot stat delete target {target!r}: {exc}"
            ) from exc
        if not stat.S_ISREG(st.st_mode):
            os.close(fd)
            raise ExecutionError(
                f"Delete target {target!r} is not a regular file."
            )
        validated_ino = st.st_ino
        validated_dev = st.st_dev
        if _fd_sha256(fd, APPLY_MAX_FILE_BYTES + 1) != original_sha256:
            os.close(fd)
            raise ExecutionError(
                f"Delete target {target!r} changed since preflight; "
                "refusing delete."
            )
        os.close(fd)
        try:
            os.unlink(name, dir_fd=parent_fd)
        except OSError as exc:
            raise ExecutionError(
                f"Cannot unlink delete target {target!r}: {exc}"
            ) from exc
        # Confirm the directory entry no longer resolves. If it does,
        # a replacement was created after our unlink: fail closed.
        try:
            replacement = os.stat(
                name, dir_fd=parent_fd, follow_symlinks=False
            )
        except FileNotFoundError:
            replacement = None
        except OSError as exc:
            raise ExecutionError(
                f"Cannot verify deletion of {target!r}: {exc}"
            ) from exc
        if replacement is not None:
            same_inode = (
                replacement.st_ino == validated_ino
                and replacement.st_dev == validated_dev
            )
            raise ExecutionError(
                f"Delete target {target!r} was replaced after unlink "
                f"(same_inode={same_inode}); refusing."
            )
    finally:
        try:
            os.close(parent_fd)
        except OSError:
            pass


# -------------------------------------------------------------------
# Repair proposal journal storage (Stage 7C.3)
# -------------------------------------------------------------------


def store_repair_proposal(
    delivery_id: int,
    project_id: int,
    proposal: dict,
) -> dict:
    """Store a backend-generated repair proposal in the journal as accepted.

    The proposal must already be validated (via
    ``repair_plan_to_proposal``). This function wraps it in the journal
    record with ``accepted=True`` so that ``cmd_tasks_apply`` can
    process it through the existing supervised apply flow — including
    preflight, source-hash checks, backup, rollback, and post-write
    validation.

    No files are written here. Approval is recorded in the journal; the
    actual apply happens separately via ``devactive tasks apply``.

    Args:
        delivery_id: The delivery this proposal belongs to.
        project_id: The managed project ID.
        proposal: A proposal dict from ``repair_plan_to_proposal``
            (``summary`` + ``files`` keys).

    Returns:
        The updated journal record.
    """
    record = load_record(delivery_id) or _blank_record(delivery_id, project_id)
    record["proposal"] = {
        "summary": proposal.get("summary", ""),
        "files": proposal.get("files", []),
        "accepted": True,
    }
    save_record(record)
    return record


def store_verification_result(
    delivery_id: int,
    project_id: int,
    run_id: int,
    evaluation_id: int | None,
    decision: str | None,
) -> dict:
    """Persist verification run and evaluation ids on the journal record.

    Links a completed verification run to the delivery's journal
    record without touching the proposal or apply state. Existing
    records keep their current fields; only the verification fields
    are added or updated.
    """
    record = load_record(delivery_id) or _blank_record(delivery_id, project_id)
    record["verification_run_id"] = int(run_id)
    record["evaluation_id"] = (
        int(evaluation_id) if evaluation_id is not None else None
    )
    record["verification_decision"] = decision
    save_record(record)
    return record
