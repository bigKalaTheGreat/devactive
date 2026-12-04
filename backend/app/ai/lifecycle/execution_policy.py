"""Execution policy primitives (Milestone 1B / 1C).

Policy checks that can be tested without enabling any local write:

* 24-hour request expiry — expired requests cannot be treated as
  executable; a fresh review is required.
* Single-use execution authorization — once ``is_executed`` is set,
  the request cannot be re-executed.
* Append-only review invalidation — approval binds to a canonical
  plan/proposal fingerprint; any content change invalidates prior
  approval, and the original review row is preserved.
* Device and project authorization checks.
* Authorization revalidation before each operation.
* Fail-closed behavior.
* Idempotent report submission keying.

This module performs no writes to the local filesystem and issues no
executable requests. It only evaluates policy against persisted state.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Device,
    ExecutionProtocolRequest,
    HumanReview,
    ManagedProject,
    ReviewInvalidation,
)

REQUEST_ISSUED = "issued"
REQUEST_EXECUTING = "executing"
REQUEST_REPORT_RECEIVED = "report_received"
REQUEST_VERIFICATION_PENDING = "verification_pending"
REQUEST_TERMINAL = "terminal"
REQUEST_EXPIRED = "expired"
REQUEST_INVALIDATED = "invalidated"
REQUEST_INTERRUPTED = "interrupted"
REQUEST_EXECUTION_FAILED = "execution_failed"
REQUEST_NEEDS_HUMAN_REVIEW = "needs_human_review"

ACTIVE_REQUEST_STATES = (REQUEST_ISSUED, REQUEST_EXECUTING)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ----------------------------------------------------------------------
# Request expiry (24-hour policy)
# ----------------------------------------------------------------------


def request_expired(
    request: ExecutionProtocolRequest, *, now: datetime | None = None
) -> bool:
    """True when the request's 24-hour expiry has passed.

    Expired requests cannot be treated as executable; callers must
    obtain a fresh review before a new execution authorization.
    """
    now = now or _utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    expires_at = request.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return now >= expires_at


def time_remaining_seconds(
    request: ExecutionProtocolRequest, *, now: datetime | None = None
) -> float:
    """Seconds until expiry (negative when already expired)."""
    now = now or _utcnow()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    expires_at = request.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    return (expires_at - now).total_seconds()


# ----------------------------------------------------------------------
# Single-use execution authorization
# ----------------------------------------------------------------------


def is_single_use_authorized(request: ExecutionProtocolRequest) -> bool:
    """True when the request is still authorized to execute.

    Requires: not expired, not already executed, publish disabled.
    Fail closed: any missing or inconsistent state refuses.
    """
    if getattr(request, "is_executed", False):
        return False
    if getattr(request, "state", REQUEST_ISSUED) != REQUEST_ISSUED:
        return False
    if request_expired(request):
        return False
    if not request.publish_disabled:
        return False
    return True


# ----------------------------------------------------------------------
# Approval / fingerprint binding (append-only invalidation)
# ----------------------------------------------------------------------


def approval_binds_to_request(
    request: ExecutionProtocolRequest,
    plan_digest: str,
    proposal_digest: str,
    source_state_fingerprint: str,
) -> bool:
    """True when the supplied digests exactly match the approved request.

    Any change to plan content, proposal content, or source state
    changes a digest and therefore invalidates prior approval. This is
    the append-only invalidation mechanism: the original review row is
    never overwritten; a new fingerprint simply fails to match.
    """
    return (
        request.plan_digest == plan_digest
        and request.proposal_digest == proposal_digest
        and request.source_state_fingerprint == source_state_fingerprint
    )


async def get_valid_approval_for_experience(
    db: AsyncSession,
    *,
    experience_id: int,
    requester_id: int,
    plan_fingerprint: str | None = None,
    proposal_digest: str | None = None,
    source_state_fingerprint: str | None = None,
) -> HumanReview | None:
    """Return an approved HumanReview binding the supplied fingerprints.

    The approving reviewer must differ from the requester. Only
    ``status == "approved"`` and ``decision == "approved"`` count.
    Stale, mismatched, revoked, expired, or invalidated reviews never
    satisfy.

    Any supplied fingerprint must exactly match the value recorded in
    the review's ``evidence_refs``; a material change to the proposal,
    source state, or plan invalidates prior execution authorization.
    """
    result = await db.execute(
        select(HumanReview).where(
            HumanReview.experience_id == experience_id,
            HumanReview.status == "approved",
            HumanReview.decision == "approved",
        )
    )
    for review in result.scalars().all():
        # Reviewer/requester separation: the reviewer must differ from
        # the requester (the person who requested this review).
        if review.reviewer_user_id == requester_id:
            continue
        refs = review.evidence_refs or {}
        if not isinstance(refs, dict):
            continue
        if plan_fingerprint is not None:
            approved_plan = refs.get(
                "plan_digest", refs.get("plan_fingerprint")
            )
            if approved_plan != plan_fingerprint:
                continue
        if proposal_digest is not None:
            if refs.get("proposal_digest") != proposal_digest:
                continue
        if source_state_fingerprint is not None:
            if refs.get("source_state_fingerprint") != source_state_fingerprint:
                continue
        # Expiry check: an expired approval requires fresh review.
        expires_at = review.expires_at
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if _utcnow() >= expires_at:
                continue
        # Invalidation check: an invalidated approval cannot authorize.
        if await _is_review_invalidated(db, review.id):
            continue
        return review
    return None


async def _is_review_invalidated(
    db: AsyncSession, review_id: int
) -> bool:
    """True when an immutable ReviewInvalidation record exists for the
    review. Duplicate invalidation records behave deterministically
    (existence check only).
    """
    result = await db.execute(
        select(ReviewInvalidation.id).where(
            ReviewInvalidation.original_review_id == review_id
        )
    )
    return result.scalar_one_or_none() is not None


async def review_is_invalidated(db: AsyncSession, review_id: int) -> bool:
    """Public append-only invalidation check for execution requests."""
    return await _is_review_invalidated(db, review_id)


# ----------------------------------------------------------------------
# Device and project authorization
# ----------------------------------------------------------------------


async def get_active_device(
    db: AsyncSession, *, device_id: int
) -> Device | None:
    result = await db.execute(select(Device).where(Device.id == device_id))
    device = result.scalar_one_or_none()
    if device is None or device.status != "active":
        return None
    return device


async def get_authorized_project(
    db: AsyncSession, *, project_id: int
) -> ManagedProject | None:
    result = await db.execute(
        select(ManagedProject).where(ManagedProject.id == project_id)
    )
    project = result.scalar_one_or_none()
    if project is None or project.status != "authorized":
        return None
    return project


async def device_owns_project(
    db: AsyncSession, *, device_id: int, project_id: int
) -> bool:
    project = await get_authorized_project(db, project_id=project_id)
    if project is None:
        return False
    device = await get_active_device(db, device_id=device_id)
    return (
        device is not None
        and project.device_id == device.id
        and project.user_id == device.user_id
    )


# ----------------------------------------------------------------------
# Revalidation before each operation
# ----------------------------------------------------------------------


def validate_operation_types(
    requested: list[str], allowed: list[str]
) -> list[str]:
    """Return the subset of requested operation types that are allowed.

    Fail closed: unknown or disallowed operations are excluded, never
    silently added.
    """
    allowed_set = set(allowed)
    return [op for op in requested if op in allowed_set]


# ----------------------------------------------------------------------
# Idempotency
# ----------------------------------------------------------------------


def is_duplicate_report_submission(
    existing_idempotency_keys: set[str], idempotency_key: str
) -> bool:
    """True when a report with this idempotency key was already submitted.

    Retries sharing a key are de-duplicated; the original report is
    never overwritten.
    """
    return idempotency_key in existing_idempotency_keys
