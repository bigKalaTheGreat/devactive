"""Canonical execution protocol contracts (Milestone 1B).

Deterministic, typed representations for the future supervised device
execution protocol. These are protocol foundations only:

* No executable requests are issued here.
* No local writes are authorized here.
* The same logical proposal produces the same canonical digest across
  backend and CLI implementations.

Canonicalization rules (documented and tested):

* Field ordering: JSON object keys sorted recursively.
* Unicode: ``ensure_ascii=False``, encoded UTF-8.
* Path normalization: POSIX separators, relative only, no traversal,
  no drive letters, no NUL bytes.
* Null / optional fields: omitted or ``null`` consistently — never
  silently dropped or coerced.
* Operation ordering: by ``order`` field, ascending.
* Content encoding: UTF-8.
* Hash format: SHA-256 lowercase hex.

No separate fingerprint algorithm is invented for the CLI vs backend;
both import :func:`canonical_digest` / :func:`canonical_json`.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------
# Canonical serialization
# ----------------------------------------------------------------------


def canonical_json(obj: Any) -> str:
    """Deterministic canonical JSON serialization.

    Keys are sorted recursively; separators are compact; non-ASCII
    characters are preserved (not escaped) so the same logical value
    serializes identically regardless of JSON encoder escaping choices.
    """
    return json.dumps(
        obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )


def canonical_digest(obj: Any) -> str:
    """SHA-256 lowercase hex of the canonical serialization of ``obj``."""
    return hashlib.sha256(
        canonical_json(obj).encode("utf-8")
    ).hexdigest()


# ----------------------------------------------------------------------
# Path normalization (shared by backend and CLI)
# ----------------------------------------------------------------------


_NORMALIZE_ERROR = "invalid target path"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_OPERATION_TYPES = frozenset({"create", "write", "replace", "delete"})
MAX_OPERATION_CONTENT_BYTES = 100_000
MAX_TOTAL_OPERATION_CONTENT_BYTES = 300_000


def normalize_target_path(path: str) -> str:
    """Normalize a relative target path for canonical digests.

    Rejects NUL bytes, drive letters, absolute paths, and ``..``
    traversal. Returns a POSIX-style relative path with empty segments
    removed. Fail closed.
    """
    if not isinstance(path, str):
        raise ValueError(f"{_NORMALIZE_ERROR}: not a string")
    if "\x00" in path:
        raise ValueError(f"{_NORMALIZE_ERROR}: NUL byte")
    if re.match(r"^[A-Za-z]:", path):
        raise ValueError(f"{_NORMALIZE_ERROR}: drive letter")
    normalized = path.replace("\\", "/")
    if normalized.startswith("/"):
        raise ValueError(f"{_NORMALIZE_ERROR}: absolute path")
    parts = normalized.split("/")
    if any(part == ".." for part in parts):
        raise ValueError(f"{_NORMALIZE_ERROR}: traversal")
    cleaned = [part for part in parts if part and part != "."]
    normalized_path = "/".join(cleaned)
    if not normalized_path:
        raise ValueError(f"{_NORMALIZE_ERROR}: empty path")
    return normalized_path


def validate_sha256(value: Any, *, field_name: str) -> str:
    """Return a normalized SHA-256 digest or fail closed."""
    if not isinstance(value, str) or not _SHA256_RE.fullmatch(value):
        raise ValueError(f"{field_name} must be a lowercase SHA-256 digest.")
    return value


def normalize_proposal_operations(
    proposal: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, str], dict[str, str]]:
    """Validate proposal operations and return their canonical snapshots.

    The existing CLI-compatible proposal shape uses ``files`` while
    lifecycle proposals may use ``operations``. Both are normalized into
    the Milestone 1 operation contract; no operation is inferred from an
    unrecognized shape.
    """
    supplied_operations = proposal.get("operations")
    supplied_files = proposal.get("files")
    if supplied_operations is not None and supplied_files is not None:
        operations_snapshot = normalize_proposal_operations(
            {"operations": supplied_operations}
        )[0]
        files_snapshot = normalize_proposal_operations(
            {"files": supplied_files}
        )[0]
        if canonical_digest(operations_snapshot) != canonical_digest(
            files_snapshot
        ):
            raise ValueError(
                "Proposal operations and files contain conflicting changes."
            )

    raw_operations = supplied_operations
    if raw_operations is None:
        raw_operations = proposal.get("files")
    if not isinstance(raw_operations, list) or not raw_operations:
        raise ValueError("An approved proposal must contain operations.")
    if len(raw_operations) > 200:
        raise ValueError("A proposal cannot contain more than 200 operations.")

    normalized: list[dict[str, Any]] = []
    seen_targets: set[str] = set()
    seen_orders: set[int] = set()
    source_hashes: dict[str, str] = {}
    proposed_hashes: dict[str, str] = {}
    total_content_bytes = 0

    for index, item in enumerate(raw_operations):
        if not isinstance(item, dict):
            raise ValueError("Every proposal operation must be an object.")
        raw_target = item.get("target") or item.get("path")
        target = normalize_target_path(raw_target)
        if target in seen_targets:
            raise ValueError(f"Duplicate proposal target: {target}.")
        seen_targets.add(target)

        operation = item.get("op") or item.get("operation")
        if operation not in _OPERATION_TYPES:
            raise ValueError(f"Unsupported proposal operation: {operation!r}.")

        order_value = item.get("order", item.get("step_order", index))
        if order_value is None:
            order_value = index
        if isinstance(order_value, bool) or not isinstance(order_value, int):
            raise ValueError("Proposal operation order must be an integer.")
        if order_value < 0 or order_value in seen_orders:
            raise ValueError("Proposal operation orders must be unique and non-negative.")
        seen_orders.add(order_value)

        source_hash = item.get("source_hash", item.get("original_sha256"))
        if source_hash is None and operation == "create":
            source_hash = _EMPTY_SHA256
        source_hash = validate_sha256(source_hash, field_name="source_hash")
        if operation == "create" and source_hash != _EMPTY_SHA256:
            raise ValueError("Create operations must bind the empty source hash.")

        proposed_content = item.get("proposed_content")
        if operation == "delete" and proposed_content is None:
            proposed_content = ""
        if not isinstance(proposed_content, str):
            raise ValueError("Proposal content must be text.")
        content_bytes = proposed_content.encode("utf-8")
        if len(content_bytes) > MAX_OPERATION_CONTENT_BYTES:
            raise ValueError(f"Proposed content for {target} is too large.")
        total_content_bytes += len(content_bytes)
        if total_content_bytes > MAX_TOTAL_OPERATION_CONTENT_BYTES:
            raise ValueError("Total proposed content exceeds the protocol limit.")

        proposed_hash = item.get(
            "proposed_hash", item.get("proposed_sha256")
        )
        if proposed_hash is None:
            proposed_hash = hashlib.sha256(content_bytes).hexdigest()
        proposed_hash = validate_sha256(
            proposed_hash, field_name="proposed_hash"
        )
        if hashlib.sha256(content_bytes).hexdigest() != proposed_hash:
            raise ValueError(
                f"Proposed content hash does not match {target}."
            )

        mode = item.get("mode", 0o644)
        if (
            isinstance(mode, bool)
            or not isinstance(mode, int)
            or mode < 0
            or mode > 0o777
        ):
            raise ValueError("Operation mode must be a permission-only mode.")

        normalized.append(
            {
                "order": order_value,
                "op": operation,
                "target": target,
                "source_hash": source_hash,
                "proposed_hash": proposed_hash,
                "proposed_content": proposed_content,
                "mode": mode,
            }
        )
        source_hashes[target] = source_hash
        proposed_hashes[target] = proposed_hash

    normalized.sort(key=lambda operation: operation["order"])
    supplied_sources = proposal.get("source_hashes")
    supplied_proposed = proposal.get("proposed_hashes")
    if supplied_sources is not None and supplied_sources != source_hashes:
        raise ValueError("Proposal source hashes do not match its operations.")
    if supplied_proposed is not None and supplied_proposed != proposed_hashes:
        raise ValueError(
            "Proposal content hashes do not match its operations."
        )
    return normalized, source_hashes, proposed_hashes


def operations_from_correction_plan(
    correction_plan: dict[str, Any],
) -> list[dict[str, Any]]:
    """Derive exact executable operation snapshots from a stored plan."""
    steps = correction_plan.get("structured_steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError(
            "The correction run has no validated structured repair steps."
        )

    raw_operations: list[dict[str, Any]] = []
    for step in steps:
        if not isinstance(step, dict):
            raise ValueError("Every structured repair step must be an object.")
        modification_type = step.get("modification_type")
        source_hash = step.get("source_content_hash")
        if modification_type == "replace":
            operation = "replace"
            if source_hash is None:
                raise ValueError("Replace steps require a source hash.")
        elif modification_type == "write":
            if source_hash:
                operation = "write"
            else:
                operation = "create"
                source_hash = _EMPTY_SHA256
        elif modification_type == "delete":
            operation = "delete"
            if source_hash is None:
                raise ValueError("Delete steps require a source hash.")
        else:
            raise ValueError(
                f"Unsupported correction-plan operation: "
                f"{modification_type!r}."
            )
        raw_operations.append(
            {
                "order": step.get("order", len(raw_operations)),
                "op": operation,
                "target": step.get("target"),
                "source_hash": source_hash,
                "proposed_content": step.get("proposed_content", ""),
            }
        )

    normalized, _, _ = normalize_proposal_operations(
        {"operations": raw_operations}
    )
    return normalized


# ----------------------------------------------------------------------
# Nonce generation
# ----------------------------------------------------------------------


def new_nonce() -> str:
    """Cryptographically secure one-time nonce."""
    return secrets.token_hex(24)


# ----------------------------------------------------------------------
# Typed contracts
# ----------------------------------------------------------------------


@dataclass
class ProtocolOperation:
    """One ordered file operation in an execution request."""

    order: int
    op: str  # "write" | "replace" | "delete" | "create"
    target: str  # normalized relative path
    source_hash: str | None = None  # SHA-256 of approved source
    proposed_hash: str | None = None  # SHA-256 of proposed content
    proposed_content: str | None = None  # full proposed content
    mode: int = 0o644

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "op": self.op,
            "target": normalize_target_path(self.target),
            "source_hash": self.source_hash,
            "proposed_hash": self.proposed_hash,
            "mode": self.mode,
        }


@dataclass
class ExecutionRequest:
    """Canonical, immutable execution protocol request.

    Not persisted here — this is the in-memory contract that the
    backend and CLI both serialize identically via
    :func:`request_to_canonical` / :func:`request_digest`.
    """

    request_id: str
    nonce: str
    correction_run_id: int
    execution_attempt_id: int | None
    user_id: int
    device_id: int
    managed_project_id: int
    review_id: int | None
    reviewer_user_id: int | None
    plan_digest: str
    proposal_digest: str
    source_state_fingerprint: str
    operations: list[ProtocolOperation]
    allowed_operation_types: list[str]
    source_hashes: dict[str, str]  # path -> SHA-256
    proposed_hashes: dict[str, str]  # path -> SHA-256
    verification_criteria_snapshot: dict[str, Any] | None
    created_at: datetime
    expires_at: datetime  # 24 hours from creation
    execution_budget_seconds: int | None
    publish_disabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        ordered_operations = sorted(
            self.operations, key=lambda operation: operation.order
        )
        return {
            "request_id": self.request_id,
            "nonce": self.nonce,
            "correction_run_id": self.correction_run_id,
            "execution_attempt_id": self.execution_attempt_id,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "managed_project_id": self.managed_project_id,
            "review_id": self.review_id,
            "reviewer_user_id": self.reviewer_user_id,
            "plan_digest": self.plan_digest,
            "proposal_digest": self.proposal_digest,
            "source_state_fingerprint": self.source_state_fingerprint,
            "operations": [op.to_dict() for op in ordered_operations],
            "target_paths": [
                normalize_target_path(op.target)
                for op in ordered_operations
            ],
            "allowed_operation_types": self.allowed_operation_types,
            "source_hashes": self.source_hashes,
            "proposed_hashes": self.proposed_hashes,
            "verification_criteria_snapshot": (
                self.verification_criteria_snapshot
            ),
            "created_at": self.created_at.isoformat(),
            "expires_at": self.expires_at.isoformat(),
            "execution_budget_seconds": self.execution_budget_seconds,
            "publish_disabled": self.publish_disabled,
        }


@dataclass
class OperationResult:
    """Result of one ordered operation."""

    order: int
    op: str
    target: str
    ok: bool
    before_hash: str | None
    after_hash: str | None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": self.order,
            "op": self.op,
            "target": self.target,
            "ok": self.ok,
            "before_hash": self.before_hash,
            "after_hash": self.after_hash,
            "error": self.error,
        }


@dataclass
class ExecutionReport:
    """Structured execution report (claim, not verification proof)."""

    request_id: str
    nonce: str
    execution_attempt_id: int
    user_id: int
    device_id: int
    managed_project_id: int
    plan_digest: str
    proposal_digest: str
    idempotency_key: str
    operation_results: list[OperationResult]
    before_hashes: dict[str, str] | None
    after_hashes: dict[str, str] | None
    backup_reference: str | None
    backup_hash: str | None
    rollback_state: str | None  # "none" | "rolled_back" | "partial"
    redacted_error: str | None
    started_at: datetime | None
    completed_at: datetime | None
    state: str  # "pending" | "completed" | "failed" | "cancelled" | "interrupted"

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "nonce": self.nonce,
            "execution_attempt_id": self.execution_attempt_id,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "managed_project_id": self.managed_project_id,
            "plan_digest": self.plan_digest,
            "proposal_digest": self.proposal_digest,
            "idempotency_key": self.idempotency_key,
            "operation_results": [r.to_dict() for r in self.operation_results],
            "before_hashes": self.before_hashes,
            "after_hashes": self.after_hashes,
            "backup_reference": self.backup_reference,
            "backup_hash": self.backup_hash,
            "rollback_state": self.rollback_state,
            "redacted_error": self.redacted_error,
            "started_at": (
                self.started_at.isoformat() if self.started_at else None
            ),
            "completed_at": (
                self.completed_at.isoformat() if self.completed_at else None
            ),
            "state": self.state,
        }


# ----------------------------------------------------------------------
# Request/report digest helpers
# ----------------------------------------------------------------------


def request_digest(request: ExecutionRequest) -> str:
    """Canonical SHA-256 digest of an execution request.

    Bind this digest to an approval so any change to operations,
    targets, hashes, or digests invalidates prior approval.
    """
    return canonical_digest(request.to_dict())


def report_digest(report: ExecutionReport) -> str:
    """Canonical SHA-256 digest of an execution report."""
    return canonical_digest(report.to_dict())


def new_request_id() -> str:
    return secrets.token_hex(24)


def new_idempotency_key() -> str:
    return secrets.token_hex(24)
