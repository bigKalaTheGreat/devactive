"""Review-bound, single-use device execution request lifecycle.

This module authorizes a request and records device claims only. It
does not dispatch device operations or perform independent verification.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import exists, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.lifecycle.correction import correction_controller
from app.ai.lifecycle.execution_policy import (
    ACTIVE_REQUEST_STATES,
    REQUEST_EXECUTING,
    REQUEST_EXPIRED,
    REQUEST_INTERRUPTED,
    REQUEST_INVALIDATED,
    REQUEST_ISSUED,
    REQUEST_REPORT_RECEIVED,
    is_single_use_authorized,
    review_is_invalidated,
)
from app.ai.lifecycle.execution_protocol import (
    ExecutionRequest,
    ExecutionReport,
    OperationResult,
    ProtocolOperation,
    canonical_digest,
    new_nonce,
    new_request_id,
    normalize_proposal_operations,
    normalize_target_path,
    operations_from_correction_plan,
    report_digest,
    request_digest,
    validate_sha256,
)
from app.ai.lifecycle.review_proposal import (
    compute_plan_digest,
    compute_proposal_digest,
    compute_source_state_fingerprint,
    proposal_review_service,
)
from app.core.config import settings
from app.database.models import (
    CorrectionRun,
    Device,
    EngineeringExperience,
    ExecutionProtocolReport,
    ExecutionProtocolRequest,
    ExperienceAttempt,
    HumanReview,
    ManagedProject,
    ReviewInvalidation,
    TaskDelivery,
)
from app.devices.reports import _redact

REQUEST_TTL = timedelta(hours=24)
_IDEMPOTENCY_RE = re.compile(r"^[a-f0-9]{32,64}$")
_REPORT_STATES = frozenset({"completed", "failed", "cancelled", "interrupted"})
_ROLLBACK_STATES = frozenset({"none", "rolled_back", "partial"})


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


class ExecutionRequestError(ValueError):
    """Request lifecycle error suitable for an API conflict response."""


class ExecutionRequestNotFound(ExecutionRequestError):
    """Request is unknown or not visible to the authenticated caller."""


class ExecutionRequestExpired(ExecutionRequestError):
    """Request authorization expired and requires fresh review."""


class ExecutionRequestConflict(ExecutionRequestError):
    """Request state or idempotency conflict."""


class ExecutionRequestForbidden(ExecutionRequestError):
    """A required authorization is absent or has been revoked."""


async def _expire_request(
    db: AsyncSession, request: ExecutionProtocolRequest, *, reason: str
) -> None:
    expired_at = _utcnow()
    request.state = REQUEST_EXPIRED
    request.invalidated_at = expired_at
    request.terminal_reason = reason[:2000]
    if request.review_id is not None:
        exists_already = await db.scalar(
            select(ReviewInvalidation.id).where(
                ReviewInvalidation.original_review_id == request.review_id
            )
        )
        if not exists_already:
            db.add(
                ReviewInvalidation(
                    original_review_id=request.review_id,
                    reason="Execution request expired; fresh review required.",
                    created_at=expired_at,
                )
            )
    if request.execution_attempt_id is not None:
        attempt = await db.get(ExperienceAttempt, request.execution_attempt_id)
        if attempt is not None and attempt.finished_at is None:
            evidence = dict(attempt.evidence or {})
            evidence["request_state"] = REQUEST_EXPIRED
            execution_started = attempt.started_at is not None or (
                request.is_executed
            )
            evidence["execution_outcome"] = (
                "unknown_after_expiry" if execution_started else "not_started"
            )
            evidence["execution_expired_at"] = expired_at.isoformat()
            attempt.evidence = evidence
            # This closes the server-side attempt record; it does not prove
            # that an already-started device process stopped or completed.
            attempt.finished_at = expired_at


async def _reconcile_revoked_attempt(
    db: AsyncSession,
    request: ExecutionProtocolRequest,
    *,
    request_state: str,
    revoked_at: datetime,
) -> None:
    if request.execution_attempt_id is None:
        return
    attempt = await db.get(
        ExperienceAttempt,
        request.execution_attempt_id,
        with_for_update=True,
    )
    if attempt is None:
        return

    evidence = dict(attempt.evidence or {})
    evidence["request_state"] = request_state
    evidence["request_revoked_at"] = revoked_at.isoformat()
    evidence["execution_outcome"] = (
        "not_started"
        if request_state == REQUEST_INVALIDATED
        else "unknown_after_interruption"
    )
    attempt.evidence = evidence
    # This closes the server-side attempt record; it does not attest that
    # an already-running process stopped on the device.
    if attempt.finished_at is None:
        attempt.finished_at = revoked_at


def _request_contract(row: ExecutionProtocolRequest) -> ExecutionRequest:
    if not isinstance(row.operations, list) or not row.operations:
        raise ExecutionRequestError("Execution request operations are invalid.")
    operations = []
    for item in row.operations:
        if not isinstance(item, dict):
            raise ExecutionRequestError(
                "Execution request operation snapshot is invalid."
            )
        try:
            operations.append(
                ProtocolOperation(
                    order=item["order"],
                    op=item["op"],
                    target=item["target"],
                    source_hash=item["source_hash"],
                    proposed_hash=item["proposed_hash"],
                    proposed_content=item["proposed_content"],
                    mode=item["mode"],
                )
            )
        except (KeyError, TypeError) as exc:
            raise ExecutionRequestError(
                "Execution request operation snapshot is incomplete."
            ) from exc
    try:
        normalized, source_hashes, proposed_hashes = (
            normalize_proposal_operations({"operations": row.operations})
        )
    except (TypeError, ValueError) as exc:
        raise ExecutionRequestError(
            "Execution request operation snapshot is invalid."
        ) from exc
    if (
        canonical_digest(normalized) != canonical_digest(row.operations)
        or source_hashes != row.source_hashes
        or proposed_hashes != row.proposed_hashes
        or list(row.target_paths or [])
        != [operation["target"] for operation in normalized]
        or row.request_digest is None
    ):
        raise ExecutionRequestError(
            "Execution request operation snapshot is inconsistent."
        )
    return ExecutionRequest(
        request_id=row.request_id,
        nonce=row.nonce,
        correction_run_id=row.correction_run_id,
        execution_attempt_id=row.execution_attempt_id,
        user_id=row.user_id,
        device_id=row.device_id,
        managed_project_id=row.managed_project_id,
        review_id=row.review_id,
        reviewer_user_id=row.reviewer_user_id,
        plan_digest=row.plan_digest,
        proposal_digest=row.proposal_digest,
        source_state_fingerprint=row.source_state_fingerprint,
        operations=operations,
        allowed_operation_types=list(row.allowed_operation_types or []),
        source_hashes=dict(row.source_hashes or {}),
        proposed_hashes=dict(row.proposed_hashes or {}),
        verification_criteria_snapshot=row.verification_criteria_snapshot,
        created_at=_aware(row.created_at),
        expires_at=_aware(row.expires_at),
        execution_budget_seconds=row.execution_budget_seconds,
        publish_disabled=row.publish_disabled,
    )


async def _load_review(
    db: AsyncSession, *, request: ExecutionProtocolRequest
) -> HumanReview:
    review = await db.get(HumanReview, request.review_id)
    if (
        review is None
        or review.status != "approved"
        or review.decision != "approved"
        or review.reviewer_user_id != request.reviewer_user_id
        or review.reviewer_user_id == request.user_id
        or review.requested_by_user_id != request.user_id
    ):
        raise ExecutionRequestForbidden("The approving review is no longer valid.")
    if review.expires_at is not None and _utcnow() >= _aware(review.expires_at):
        raise ExecutionRequestExpired("The approving review has expired.")
    if await review_is_invalidated(db, review.id):
        raise ExecutionRequestForbidden("The approving review was invalidated.")

    refs = review.evidence_refs or {}
    if not isinstance(refs, dict) or refs.get("review_type") != "execution_proposal":
        raise ExecutionRequestForbidden("Review is not an execution proposal.")
    proposal = refs.get("proposal")
    if not isinstance(proposal, dict):
        raise ExecutionRequestForbidden("The approved proposal is unavailable.")
    try:
        operations, source_hashes, proposed_hashes = (
            normalize_proposal_operations(proposal)
        )
        proposal_digest_value = compute_proposal_digest(proposal)
        source_fingerprint = compute_source_state_fingerprint(source_hashes)
    except (TypeError, ValueError) as exc:
        raise ExecutionRequestForbidden(
            "The approved proposal failed canonical validation."
        ) from exc
    correction_run = await db.get(CorrectionRun, request.correction_run_id)
    if (
        correction_run is None
        or correction_run.experience_id != review.experience_id
        or not isinstance(correction_run.correction_plan, dict)
    ):
        raise ExecutionRequestForbidden("The correction run is unavailable.")
    plan = correction_run.correction_plan
    try:
        expected = operations_from_correction_plan(plan)
    except (TypeError, ValueError) as exc:
        raise ExecutionRequestForbidden(
            "The correction plan failed canonical validation."
        ) from exc
    plan_digest_value = compute_plan_digest(plan)
    if canonical_digest(operations) != canonical_digest(expected):
        raise ExecutionRequestForbidden(
            "The approved operations do not match the correction plan."
        )
    if (
        refs.get("correction_run_id") != correction_run.id
        or refs.get("plan_digest") != plan_digest_value
        or refs.get("proposal_digest") != proposal_digest_value
        or refs.get("source_state_fingerprint") != source_fingerprint
        or request.plan_digest != plan_digest_value
        or request.proposal_digest != proposal_digest_value
        or request.source_state_fingerprint != source_fingerprint
        or request.source_hashes != source_hashes
        or request.proposed_hashes != proposed_hashes
    ):
        raise ExecutionRequestForbidden(
            "Approved proposal or source-state fingerprints changed."
        )
    experience = await db.get(EngineeringExperience, review.experience_id)
    if experience is None:
        raise ExecutionRequestForbidden("The reviewed task is unavailable.")
    try:
        current_criteria = await proposal_review_service._verification_criteria_snapshot(
            db, experience=experience
        )
    except ValueError as exc:
        raise ExecutionRequestForbidden(
            "Current verification criteria are unavailable."
        ) from exc
    if canonical_digest(current_criteria) != canonical_digest(
        proposal.get("verification_criteria_snapshot")
    ):
        raise ExecutionRequestForbidden(
            "Verification criteria changed after approval."
        )
    return review


async def _validate_authorization(
    db: AsyncSession,
    *,
    request: ExecutionProtocolRequest,
    authenticated_device: Device,
    lock: bool = False,
    validate_review: bool = True,
    allow_finalized: bool = False,
) -> tuple[ManagedProject, TaskDelivery, CorrectionRun, ExperienceAttempt]:
    if (
        authenticated_device.id != request.device_id
        or authenticated_device.user_id != request.user_id
    ):
        raise ExecutionRequestForbidden("Request belongs to another device.")
    device_stmt = select(Device).where(Device.id == request.device_id)
    project_stmt = select(ManagedProject).where(
        ManagedProject.id == request.managed_project_id
    )
    delivery_stmt = select(TaskDelivery).where(
        TaskDelivery.id == request.delivery_id
    )
    run_stmt = select(CorrectionRun).where(
        CorrectionRun.id == request.correction_run_id
    )
    attempt_stmt = select(ExperienceAttempt).where(
        ExperienceAttempt.id == request.execution_attempt_id
    )
    if lock:
        device_stmt = device_stmt.with_for_update()
        project_stmt = project_stmt.with_for_update()
        delivery_stmt = delivery_stmt.with_for_update()
        run_stmt = run_stmt.with_for_update()
        attempt_stmt = attempt_stmt.with_for_update()
    device = (await db.execute(device_stmt)).scalar_one_or_none()
    project = (await db.execute(project_stmt)).scalar_one_or_none()
    delivery = (await db.execute(delivery_stmt)).scalar_one_or_none()
    run = (await db.execute(run_stmt)).scalar_one_or_none()
    attempt = (await db.execute(attempt_stmt)).scalar_one_or_none()
    if device is None or device.status != "active" or device.user_id != request.user_id:
        raise ExecutionRequestForbidden("Device authorization was revoked.")
    if (
        project is None
        or project.status != "authorized"
        or project.user_id != request.user_id
        or project.device_id != request.device_id
    ):
        raise ExecutionRequestForbidden("Project authorization was revoked.")
    if (
        delivery is None
        or delivery.status != "delivered"
        or delivery.device_id != request.device_id
        or delivery.user_id != request.user_id
        or delivery.managed_project_id != request.managed_project_id
    ):
        raise ExecutionRequestForbidden(
            "The existing delivery is not valid for this request."
        )
    run_is_open = (
        run is not None
        and run.stop_reason == "approval_required"
        and run.correction_attempt_id is None
    )
    run_is_finalized_for_attempt = (
        allow_finalized
        and run is not None
        and attempt is not None
        and run.correction_attempt_id == attempt.id
        and run.stop_reason in ("verified", "completed_unresolved")
    )
    if (
        run is None
        or run.experience_id != delivery.experience_id
        or not (run_is_open or run_is_finalized_for_attempt)
    ):
        raise ExecutionRequestForbidden("Correction run is no longer eligible.")
    if (
        attempt is None
        or attempt.experience_id != run.experience_id
        or attempt.attempt_kind != "correction"
        or (attempt.evidence or {}).get("execution_request_id")
        != request.request_id
    ):
        raise ExecutionRequestForbidden("Execution attempt binding is invalid.")
    if validate_review:
        await _load_review(db, request=request)
    return project, delivery, run, attempt


def request_response(row: ExecutionProtocolRequest) -> dict[str, Any]:
    return {
        "request_id": row.request_id,
        "nonce": row.nonce,
        "state": row.state,
        "correction_run_id": row.correction_run_id,
        "execution_attempt_id": row.execution_attempt_id,
        "user_id": row.user_id,
        "device_id": row.device_id,
        "managed_project_id": row.managed_project_id,
        "delivery_id": row.delivery_id,
        "review_id": row.review_id,
        "reviewer_user_id": row.reviewer_user_id,
        "plan_digest": row.plan_digest,
        "proposal_digest": row.proposal_digest,
        "source_state_fingerprint": row.source_state_fingerprint,
        "operations": row.operations,
        "target_paths": row.target_paths,
        "allowed_operation_types": row.allowed_operation_types,
        "source_hashes": row.source_hashes,
        "proposed_hashes": row.proposed_hashes,
        "verification_criteria_snapshot": row.verification_criteria_snapshot,
        "request_digest": row.request_digest,
        "created_at": _aware(row.created_at).isoformat(),
        "expires_at": _aware(row.expires_at).isoformat(),
        "executed_at": (
            _aware(row.executed_at).isoformat()
            if row.executed_at is not None
            else None
        ),
        "invalidated_at": (
            _aware(row.invalidated_at).isoformat()
            if row.invalidated_at is not None
            else None
        ),
        "terminal_reason": row.terminal_reason,
        "execution_budget_seconds": row.execution_budget_seconds,
        "publish_disabled": row.publish_disabled,
    }


async def issue_request(
    db: AsyncSession,
    *,
    user_id: int,
    task_id: int,
    correction_run_id: int,
    review_id: int,
    delivery_id: int,
) -> ExecutionProtocolRequest:
    """Issue a request only for a matching approved proposal and delivery."""
    now = _utcnow()
    try:
        experience = (
            await db.execute(
                select(EngineeringExperience)
                .where(
                    EngineeringExperience.id == task_id,
                    EngineeringExperience.user_id == user_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        run = (
            await db.execute(
                select(CorrectionRun)
                .where(
                    CorrectionRun.id == correction_run_id,
                    CorrectionRun.experience_id == task_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        review = (
            await db.execute(
                select(HumanReview)
                .where(
                    HumanReview.id == review_id,
                    HumanReview.experience_id == task_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        delivery = (
            await db.execute(
                select(TaskDelivery)
                .where(
                    TaskDelivery.id == delivery_id,
                    TaskDelivery.experience_id == task_id,
                    TaskDelivery.user_id == user_id,
                    TaskDelivery.status == "delivered",
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if experience is None or run is None:
            raise ExecutionRequestNotFound("Task or correction run not found.")
        if (
            not isinstance(experience.evidence, dict)
            or experience.evidence.get("execution_mode") != "device"
            or experience.evidence.get("managed_project_id")
            != (delivery.managed_project_id if delivery else None)
        ):
            raise ExecutionRequestForbidden(
                "Task is not bound to this device-managed project."
            )
        if (
            delivery is None
            or run.stop_reason != "approval_required"
            or run.correction_attempt_id is not None
            or not isinstance(run.correction_plan, dict)
        ):
            raise ExecutionRequestForbidden(
                "Delivery or correction run is not eligible."
            )
        previous_requests = (
            await db.execute(
                select(ExecutionProtocolRequest)
                .where(
                    ExecutionProtocolRequest.correction_run_id == run.id
                )
                .with_for_update()
            )
        ).scalars().all()
        if any(
            previous.state
            in {
                REQUEST_EXECUTING,
                REQUEST_REPORT_RECEIVED,
                REQUEST_INTERRUPTED,
            }
            for previous in previous_requests
        ):
            raise ExecutionRequestConflict(
                "This correction run already has a consumed or uncertain request."
            )
        expired_previous = False
        for previous in previous_requests:
            if (
                previous.state == REQUEST_ISSUED
                and _aware(previous.expires_at) <= now
            ):
                expired_previous = True
                await _expire_request(
                    db,
                    previous,
                    reason="Execution request expired before use.",
                )
        if expired_previous:
            await db.commit()
            raise ExecutionRequestExpired(
                "An earlier execution request expired; request a fresh review."
            )
        if any(
            previous.review_id == review.id
            for previous in previous_requests
        ):
            raise ExecutionRequestConflict(
                "This approval already authorized an execution request; "
                "a fresh human review is required."
            )
        project = (
            await db.execute(
                select(ManagedProject)
                .where(ManagedProject.id == delivery.managed_project_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        device = (
            await db.execute(
                select(Device)
                .where(Device.id == delivery.device_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if (
            project is None
            or project.status != "authorized"
            or project.user_id != user_id
            or project.device_id != delivery.device_id
            or device is None
            or device.status != "active"
            or device.user_id != user_id
        ):
            raise ExecutionRequestForbidden(
                "Device or project authorization is not active."
            )
        if (
            review is None
            or review.status != "approved"
            or review.decision != "approved"
            or review.requested_by_user_id != user_id
            or review.reviewer_user_id is None
            or review.reviewer_user_id == user_id
        ):
            raise ExecutionRequestForbidden(
                "A valid independent human approval is required."
            )
        if review.expires_at is not None and now >= _aware(review.expires_at):
            raise ExecutionRequestExpired("The review has expired.")
        if await review_is_invalidated(db, review.id):
            raise ExecutionRequestForbidden("The review was invalidated.")
        refs = review.evidence_refs or {}
        proposal = refs.get("proposal") if isinstance(refs, dict) else None
        if (
            not isinstance(refs, dict)
            or refs.get("review_type") != "execution_proposal"
            or refs.get("correction_run_id") != run.id
            or not isinstance(proposal, dict)
        ):
            raise ExecutionRequestForbidden(
                "Review is not bound to this correction proposal."
            )
        try:
            current_criteria = (
                await proposal_review_service._verification_criteria_snapshot(
                    db, experience=experience
                )
            )
        except ValueError as exc:
            raise ExecutionRequestForbidden(
                "Approved verification criteria are unavailable."
            ) from exc
        if canonical_digest(current_criteria) != canonical_digest(
            proposal.get("verification_criteria_snapshot")
        ):
            raise ExecutionRequestForbidden(
                "Verification criteria changed after proposal review."
            )
        try:
            operations, source_hashes, proposed_hashes = (
                normalize_proposal_operations(proposal)
            )
            expected_operations = operations_from_correction_plan(
                run.correction_plan
            )
            plan_digest_value = compute_plan_digest(run.correction_plan)
            proposal_digest_value = compute_proposal_digest(proposal)
            source_fingerprint = compute_source_state_fingerprint(
                source_hashes
            )
        except (TypeError, ValueError) as exc:
            raise ExecutionRequestForbidden(
                "Approved proposal failed canonical validation."
            ) from exc
        if canonical_digest(operations) != canonical_digest(expected_operations):
            raise ExecutionRequestForbidden(
                "Approved operations differ from the correction plan."
            )
        if (
            refs.get("plan_digest") != plan_digest_value
            or refs.get("proposal_digest") != proposal_digest_value
            or refs.get("source_state_fingerprint") != source_fingerprint
        ):
            raise ExecutionRequestForbidden(
                "Approved fingerprints do not match the correction plan."
            )
        if await db.scalar(
            select(exists().where(
                ExecutionProtocolRequest.correction_run_id == run.id,
                ExecutionProtocolRequest.state.in_(ACTIVE_REQUEST_STATES),
            ))
        ):
            raise ExecutionRequestConflict(
                "An active execution request already exists for this run."
            )
        nonce = new_nonce()
        request_id = new_request_id()
        attempt = await correction_controller.reserve_device_attempt(
            db,
            experience=experience,
            correction_run=run,
            request_id=request_id,
        )
        criteria_snapshot = proposal.get("verification_criteria_snapshot")
        if (
            not isinstance(criteria_snapshot, dict)
            or criteria_snapshot.get("task_id")
            != experience.verification_task_id
            or not isinstance(criteria_snapshot.get("criteria"), list)
            or not criteria_snapshot["criteria"]
        ):
            raise ExecutionRequestForbidden(
                "Approved verification criteria snapshot is missing."
            )
        created_at = now
        expires_at = created_at + REQUEST_TTL
        budget_seconds = int(settings.agent_correction_budget_seconds)
        if budget_seconds <= 0:
            raise ExecutionRequestForbidden(
                "Device execution budget is not configured."
            )
        canonical_request = ExecutionRequest(
            request_id=request_id,
            nonce=nonce,
            correction_run_id=run.id,
            execution_attempt_id=attempt.id,
            user_id=user_id,
            device_id=device.id,
            managed_project_id=project.id,
            review_id=review.id,
            reviewer_user_id=review.reviewer_user_id,
            plan_digest=plan_digest_value,
            proposal_digest=proposal_digest_value,
            source_state_fingerprint=source_fingerprint,
            operations=[
                ProtocolOperation(
                    order=item["order"],
                    op=item["op"],
                    target=item["target"],
                    source_hash=item["source_hash"],
                    proposed_hash=item["proposed_hash"],
                    proposed_content=item["proposed_content"],
                    mode=item["mode"],
                )
                for item in operations
            ],
            allowed_operation_types=sorted(
                {item["op"] for item in operations}
            ),
            source_hashes=source_hashes,
            proposed_hashes=proposed_hashes,
            verification_criteria_snapshot=criteria_snapshot,
            created_at=created_at,
            expires_at=expires_at,
            execution_budget_seconds=budget_seconds,
            publish_disabled=True,
        )
        row = ExecutionProtocolRequest(
            request_id=request_id,
            nonce=nonce,
            correction_run_id=run.id,
            execution_attempt_id=attempt.id,
            user_id=user_id,
            device_id=device.id,
            managed_project_id=project.id,
            delivery_id=delivery.id,
            review_id=review.id,
            reviewer_user_id=review.reviewer_user_id,
            plan_digest=plan_digest_value,
            proposal_digest=proposal_digest_value,
            source_state_fingerprint=source_fingerprint,
            request_digest=request_digest(canonical_request),
            operations=[item for item in operations],
            target_paths=[item["target"] for item in operations],
            allowed_operation_types=sorted(
                {item["op"] for item in operations}
            ),
            source_hashes=source_hashes,
            proposed_hashes=proposed_hashes,
            verification_criteria_snapshot=criteria_snapshot,
            created_at=created_at,
            expires_at=expires_at,
            state=REQUEST_ISSUED,
            execution_budget_seconds=budget_seconds,
            publish_disabled=True,
        )
        db.add(row)
        await db.flush()
        await db.commit()
        await db.refresh(row)
        return row
    except IntegrityError as exc:
        await db.rollback()
        raise ExecutionRequestConflict(
            "A concurrent request already exists for this correction run."
        ) from exc
    except Exception:
        await db.rollback()
        raise


async def get_request_for_delivery(
    db: AsyncSession,
    *,
    device: Device,
    delivery_id: int,
    include_status: bool = False,
) -> ExecutionProtocolRequest | None:
    result = await db.execute(
        select(ExecutionProtocolRequest)
        .where(
            ExecutionProtocolRequest.delivery_id == delivery_id,
        )
        .order_by(ExecutionProtocolRequest.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    request = result.scalar_one_or_none()
    if request is None:
        return None
    if (
        request.device_id != device.id
        or request.user_id != device.user_id
    ):
        raise ExecutionRequestForbidden(
            "Execution request belongs to another device."
        )
    if (
        request.state == REQUEST_ISSUED
        and _aware(request.expires_at) <= _utcnow()
    ):
        await _expire_request(
            db, request, reason="Execution request expired before retrieval."
        )
        await db.commit()
    if request.state != REQUEST_ISSUED and not include_status:
        return None
    return request


async def get_request_for_verification(
    db: AsyncSession,
    *,
    device: Device,
    delivery_id: int,
    request_id: str,
) -> tuple[
    ExecutionProtocolRequest,
    ManagedProject,
    TaskDelivery,
    CorrectionRun,
    ExperienceAttempt,
]:
    """Load a reported request and its exact reserved attempt for verification."""
    row = (
        await db.execute(
            select(ExecutionProtocolRequest)
            .where(
                ExecutionProtocolRequest.request_id == request_id,
                ExecutionProtocolRequest.delivery_id == delivery_id,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None or row.device_id != device.id:
        raise ExecutionRequestNotFound("Execution request not found.")
    if row.execution_attempt_id is None or not row.is_executed:
        raise ExecutionRequestConflict(
            "Execution request has not been started."
        )
    if row.request_digest is None or request_digest(
        _request_contract(row)
    ) != row.request_digest:
        raise ExecutionRequestForbidden(
            "Execution request snapshot digest is invalid."
        )
    if row.state not in (
        REQUEST_REPORT_RECEIVED,
        REQUEST_EXPIRED,
        REQUEST_INTERRUPTED,
    ):
        raise ExecutionRequestConflict(
            "A device report is required before verification."
        )
    report_result = await db.execute(
        select(ExecutionProtocolReport).where(
            ExecutionProtocolReport.request_id == row.request_id
        )
    )
    report = report_result.scalar_one_or_none()
    if report is None:
        raise ExecutionRequestConflict(
            "A device report is required before verification."
        )
    if (
        report.execution_attempt_id != row.execution_attempt_id
        or report.device_id != row.device_id
        or report.managed_project_id != row.managed_project_id
        or report.plan_digest != row.plan_digest
        or report.proposal_digest != row.proposal_digest
    ):
        raise ExecutionRequestForbidden(
            "Stored device report does not match the execution request."
        )
    project, delivery, correction_run, attempt = await _validate_authorization(
        db,
        request=row,
        authenticated_device=device,
        lock=True,
        validate_review=False,
        allow_finalized=True,
    )
    return row, project, delivery, correction_run, attempt


async def start_request(
    db: AsyncSession,
    *,
    device: Device,
    request_id: str,
) -> tuple[ExecutionProtocolRequest, bool]:
    """Atomically consume the request-level authorization.

    Milestone 4 must add a guarded revalidation before each local
    operation; this endpoint deliberately does not dispatch operations.
    """
    now = _utcnow()
    try:
        row = (
            await db.execute(
                select(ExecutionProtocolRequest)
                .where(ExecutionProtocolRequest.request_id == request_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.device_id != device.id:
            raise ExecutionRequestNotFound("Execution request not found.")
        if row.state == REQUEST_EXECUTING and row.is_executed:
            raise ExecutionRequestConflict(
                "Request authorization was already consumed; reconcile before retrying."
            )
        if row.state != REQUEST_ISSUED or row.is_executed:
            raise ExecutionRequestConflict(
                f"Execution request is already {row.state}."
            )
        if _aware(row.expires_at) <= now:
            await _expire_request(
                db, row, reason="Execution request expired."
            )
            await db.commit()
            raise ExecutionRequestExpired(
                "Execution request expired; a fresh review is required."
            )
        if row.request_digest is None or request_digest(
            _request_contract(row)
        ) != row.request_digest:
            raise ExecutionRequestForbidden(
                "Execution request snapshot digest is invalid."
            )
        if not is_single_use_authorized(row):
            raise ExecutionRequestConflict(
                "Execution request is not available for execution."
            )
        _, _, _, attempt = await _validate_authorization(
            db, request=row, authenticated_device=device, lock=True
        )

        device_active = exists(
            select(Device.id).where(
                Device.id == row.device_id,
                Device.user_id == row.user_id,
                Device.status == "active",
            )
        )
        project_authorized = exists(
            select(ManagedProject.id).where(
                ManagedProject.id == row.managed_project_id,
                ManagedProject.user_id == row.user_id,
                ManagedProject.device_id == row.device_id,
                ManagedProject.status == "authorized",
            )
        )
        review_valid = exists(
            select(HumanReview.id).where(
                HumanReview.id == row.review_id,
                HumanReview.experience_id
                == select(CorrectionRun.experience_id)
                .where(CorrectionRun.id == row.correction_run_id)
                .scalar_subquery(),
                HumanReview.requested_by_user_id == row.user_id,
                HumanReview.reviewer_user_id == row.reviewer_user_id,
                HumanReview.status == "approved",
                HumanReview.decision == "approved",
                HumanReview.reviewer_user_id != row.user_id,
            )
        )
        run_valid = exists(
            select(CorrectionRun.id).where(
                CorrectionRun.id == row.correction_run_id,
                CorrectionRun.experience_id
                == select(TaskDelivery.experience_id)
                .where(TaskDelivery.id == row.delivery_id)
                .scalar_subquery(),
                CorrectionRun.stop_reason == "approval_required",
                CorrectionRun.correction_attempt_id.is_(None),
            )
        )
        not_invalidated = ~exists(
            select(1).where(
                ReviewInvalidation.original_review_id == row.review_id
            )
        )
        review_not_expired = exists(
            select(HumanReview.id).where(
                HumanReview.id == row.review_id,
                (HumanReview.expires_at.is_(None))
                | (HumanReview.expires_at > now),
            )
        )
        delivery_valid = exists(
            select(TaskDelivery.id).where(
                TaskDelivery.id == row.delivery_id,
                TaskDelivery.experience_id
                == select(CorrectionRun.experience_id)
                .where(CorrectionRun.id == row.correction_run_id)
                .scalar_subquery(),
                TaskDelivery.managed_project_id == row.managed_project_id,
                TaskDelivery.device_id == row.device_id,
                TaskDelivery.user_id == row.user_id,
                TaskDelivery.status == "delivered",
            )
        )
        result = await db.execute(
            update(ExecutionProtocolRequest)
            .where(
                ExecutionProtocolRequest.id == row.id,
                ExecutionProtocolRequest.state == REQUEST_ISSUED,
                ExecutionProtocolRequest.is_executed.is_(False),
                ExecutionProtocolRequest.expires_at > now,
                device_active,
                project_authorized,
                review_valid,
                run_valid,
                review_not_expired,
                not_invalidated,
                delivery_valid,
            )
            .values(
                state=REQUEST_EXECUTING,
                is_executed=True,
                executed_at=now,
            )
        )
        if result.rowcount != 1:
            await db.rollback()
            current = await db.get(ExecutionProtocolRequest, row.id)
            if current is not None and current.state == REQUEST_EXECUTING:
                raise ExecutionRequestConflict(
                    "Request authorization was consumed concurrently."
                )
            raise ExecutionRequestForbidden(
                "Authorization changed before execution could start."
            )
        attempt.started_at = now
        attempt_evidence = dict(attempt.evidence or {})
        attempt_evidence["request_state"] = REQUEST_EXECUTING
        attempt.evidence = attempt_evidence
        await db.flush()
        await db.commit()
        await db.refresh(row)
        return row, True
    except Exception:
        if db.in_transaction():
            await db.rollback()
        raise


def _validate_report_payload(
    payload: dict[str, Any], row: ExecutionProtocolRequest
) -> tuple[ExecutionReport, dict[str, Any]]:
    if not isinstance(payload, dict):
        raise ExecutionRequestError("Execution report must be an object.")
    if set(payload) - {
        "nonce",
        "execution_attempt_id",
        "managed_project_id",
        "plan_digest",
        "proposal_digest",
        "idempotency_key",
        "operation_results",
        "before_hashes",
        "after_hashes",
        "backup_reference",
        "backup_hash",
        "rollback_state",
        "redacted_error",
        "started_at",
        "completed_at",
        "state",
    }:
        raise ExecutionRequestError("Execution report has unknown fields.")
    if payload.get("nonce") != row.nonce:
        raise ExecutionRequestForbidden("Execution report nonce mismatch.")
    if payload.get("execution_attempt_id") != row.execution_attempt_id:
        raise ExecutionRequestForbidden(
            "Execution report attempt mismatch."
        )
    if payload.get("managed_project_id") != row.managed_project_id:
        raise ExecutionRequestForbidden(
            "Execution report project mismatch."
        )
    if payload.get("plan_digest") != row.plan_digest or payload.get(
        "proposal_digest"
    ) != row.proposal_digest:
        raise ExecutionRequestForbidden(
            "Execution report fingerprints do not match the request."
        )
    idempotency_key = payload.get("idempotency_key")
    if not isinstance(idempotency_key, str) or not _IDEMPOTENCY_RE.fullmatch(
        idempotency_key
    ):
        raise ExecutionRequestError("Invalid idempotency key.")
    state = payload.get("state")
    if not isinstance(state, str) or state not in _REPORT_STATES:
        raise ExecutionRequestError("Invalid execution report state.")
    rollback_state = payload.get("rollback_state")
    if rollback_state is not None and (
        not isinstance(rollback_state, str)
        or rollback_state not in _ROLLBACK_STATES
    ):
        raise ExecutionRequestError("Invalid rollback state.")
    raw_results = payload.get("operation_results")
    operations = row.operations
    if not isinstance(raw_results, list) or len(raw_results) != len(operations):
        raise ExecutionRequestError(
            "Execution report must include every approved operation."
        )
    results: list[OperationResult] = []
    for index, (reported, approved) in enumerate(
        zip(raw_results, operations)
    ):
        result_fields = {
            "order",
            "op",
            "target",
            "ok",
            "before_hash",
            "after_hash",
            "error",
        }
        required_result_fields = {"order", "op", "target", "ok"}
        if (
            not isinstance(reported, dict)
            or required_result_fields - set(reported)
            or set(reported) - result_fields
        ):
            raise ExecutionRequestError(
                f"Operation result {index} is malformed."
            )
        target = normalize_target_path(reported.get("target"))
        if (
            isinstance(reported.get("order"), bool)
            or not isinstance(reported.get("order"), int)
            or reported.get("order") != approved["order"]
            or reported.get("op") != approved["op"]
            or target != approved["target"]
            or not isinstance(reported.get("ok"), bool)
        ):
            raise ExecutionRequestForbidden(
                "Reported operation does not match the approved sequence."
            )
        before_hash = reported.get("before_hash")
        after_hash = reported.get("after_hash")
        if before_hash is not None:
            before_hash = validate_sha256(
                before_hash, field_name="before_hash"
            )
        if after_hash is not None:
            after_hash = validate_sha256(after_hash, field_name="after_hash")
        if reported["ok"]:
            if before_hash != approved["source_hash"]:
                raise ExecutionRequestForbidden(
                    "Successful operation source hash does not match "
                    "the approved request."
                )
            if approved["op"] == "delete":
                if after_hash is not None:
                    raise ExecutionRequestForbidden(
                        "A successful delete must not report an after hash."
                    )
            elif after_hash != approved["proposed_hash"]:
                raise ExecutionRequestForbidden(
                    "Successful operation after hash does not match "
                    "the approved request."
                )
        error = reported.get("error")
        if error is not None and (
            not isinstance(error, str) or len(error) > 2000
        ):
            raise ExecutionRequestError("Operation error is invalid.")
        results.append(
            OperationResult(
                order=approved["order"],
                op=approved["op"],
                target=approved["target"],
                ok=reported["ok"],
                before_hash=before_hash,
                after_hash=after_hash,
                error=_redact(error),
            )
        )
    if state == "completed" and not all(item.ok for item in results):
        raise ExecutionRequestError(
            "A completed report must claim every operation succeeded."
        )

    def validate_hash_map(name: str) -> dict[str, str] | None:
        raw = payload.get(name)
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ExecutionRequestError(f"{name} must be an object.")
        approved_paths = {operation["target"] for operation in operations}
        if set(raw) - approved_paths:
            raise ExecutionRequestForbidden(
                f"{name} contains unapproved paths."
            )
        return {
            normalize_target_path(path): validate_sha256(
                digest, field_name=name
            )
            for path, digest in raw.items()
        }

    before_hashes = validate_hash_map("before_hashes")
    after_hashes = validate_hash_map("after_hashes")
    backup_hash = payload.get("backup_hash")
    if backup_hash is not None:
        backup_hash = validate_sha256(backup_hash, field_name="backup_hash")
    backup_reference = payload.get("backup_reference")
    if backup_reference is not None and (
        not isinstance(backup_reference, str)
        or len(backup_reference) > 512
        or "\x00" in backup_reference
    ):
        raise ExecutionRequestError("Invalid backup reference.")
    backup_reference = _redact(backup_reference)
    redacted_error = payload.get("redacted_error")
    if redacted_error is not None and (
        not isinstance(redacted_error, str) or len(redacted_error) > 2000
    ):
        raise ExecutionRequestError("Invalid execution error.")
    started_at = payload.get("started_at")
    completed_at = payload.get("completed_at")
    for field_name, value in (
        ("started_at", started_at),
        ("completed_at", completed_at),
    ):
        if value is not None:
            if not isinstance(value, str):
                raise ExecutionRequestError(
                    f"{field_name} must be an ISO-8601 string."
                )
            try:
                parsed = datetime.fromisoformat(value)
            except ValueError as exc:
                raise ExecutionRequestError(
                    f"{field_name} must be an ISO-8601 string."
                ) from exc
            if parsed.tzinfo is None:
                raise ExecutionRequestError(
                    f"{field_name} must include a timezone."
                )
    if row.execution_attempt_id is None:
        raise ExecutionRequestForbidden(
            "Execution request has no bound attempt identity."
        )
    report = ExecutionReport(
        request_id=row.request_id,
        nonce=row.nonce,
        execution_attempt_id=row.execution_attempt_id,
        user_id=row.user_id,
        device_id=row.device_id,
        managed_project_id=row.managed_project_id,
        plan_digest=row.plan_digest,
        proposal_digest=row.proposal_digest,
        idempotency_key=idempotency_key,
        operation_results=results,
        before_hashes=before_hashes,
        after_hashes=after_hashes,
        backup_reference=backup_reference,
        backup_hash=backup_hash,
        rollback_state=rollback_state,
        redacted_error=_redact(redacted_error),
        started_at=(
            datetime.fromisoformat(started_at) if started_at else None
        ),
        completed_at=(
            datetime.fromisoformat(completed_at) if completed_at else None
        ),
        state=state,
    )
    return report, {
        "operation_results": [result.to_dict() for result in results],
        "before_hashes": before_hashes,
        "after_hashes": after_hashes,
        "backup_reference": backup_reference,
        "backup_hash": backup_hash,
        "rollback_state": rollback_state,
        "redacted_error": _redact(redacted_error),
        "started_at": report.started_at,
        "completed_at": report.completed_at,
        "state": state,
    }


async def receive_report(
    db: AsyncSession,
    *,
    device: Device,
    request_id: str,
    payload: dict[str, Any],
) -> tuple[ExecutionProtocolReport, bool]:
    try:
        row = (
            await db.execute(
                select(ExecutionProtocolRequest)
                .where(ExecutionProtocolRequest.request_id == request_id)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None or row.device_id != device.id:
            raise ExecutionRequestNotFound("Execution request not found.")
        now = _utcnow()
        expired_now = _aware(row.expires_at) <= now
        interrupted = row.state == REQUEST_INTERRUPTED
        started = row.is_executed
        expired_started = row.state == REQUEST_EXPIRED and started
        expiring_started = (
            row.state == REQUEST_EXECUTING and expired_now and started
        )

        async def persist_expiry() -> None:
            await _expire_request(
                db,
                row,
                reason="Execution request expired before report.",
            )
            await db.commit()

        if row.state not in {
            REQUEST_EXECUTING,
            REQUEST_REPORT_RECEIVED,
            REQUEST_INTERRUPTED,
        } and not expired_started:
            raise ExecutionRequestConflict(
                f"Execution request is {row.state}, not reportable."
            )
        if interrupted and not row.is_executed:
            raise ExecutionRequestConflict(
                "An interrupted request without a recorded start cannot "
                "receive a late report."
            )
        if row.state == REQUEST_EXECUTING and expired_now and not started:
            await persist_expiry()
            raise ExecutionRequestExpired(
                "Execution request expired before report receipt."
            )
        if interrupted and expired_now:
            raise ExecutionRequestExpired(
                "Execution request expired before report receipt."
            )
        if row.request_digest is None or request_digest(
            _request_contract(row)
        ) != row.request_digest:
            raise ExecutionRequestForbidden(
                "Execution request snapshot digest is invalid."
            )
        _, _, _, attempt = await _validate_authorization(
            db,
            request=row,
            authenticated_device=device,
            lock=True,
            validate_review=not (
                expired_started
                or expiring_started
                or (
                    row.state == REQUEST_REPORT_RECEIVED and expired_now
                )
            ),
        )
        try:
            report, fields = _validate_report_payload(payload, row)
        except ExecutionRequestError:
            if expiring_started:
                await persist_expiry()
            raise
        except (TypeError, ValueError) as exc:
            if expiring_started:
                await persist_expiry()
            raise ExecutionRequestError(
                f"Malformed execution report: {exc}"
            ) from exc
        existing = (
            await db.execute(
                select(ExecutionProtocolReport).where(
                    ExecutionProtocolReport.request_id == request_id
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            if (
                existing.idempotency_key == report.idempotency_key
                and existing.report_digest == report_digest(report)
            ):
                if expiring_started:
                    await persist_expiry()
                return existing, False
            if expiring_started:
                await persist_expiry()
            raise ExecutionRequestConflict(
                "A conflicting report already exists for this request."
            )
        if (
            not interrupted
            and not expired_started
            and not expiring_started
            and (row.state != REQUEST_EXECUTING or not row.is_executed)
        ):
            raise ExecutionRequestConflict(
                f"Execution request is {row.state}, not executing."
            )
        if expiring_started:
            await _expire_request(
                db,
                row,
                reason="Execution request expired before report.",
            )
            expired_started = True
        report_hash = report_digest(report)
        stored = ExecutionProtocolReport(
            request_id=row.request_id,
            nonce=row.nonce,
            execution_attempt_id=row.execution_attempt_id,
            user_id=row.user_id,
            device_id=row.device_id,
            managed_project_id=row.managed_project_id,
            plan_digest=row.plan_digest,
            proposal_digest=row.proposal_digest,
            report_digest=report_hash,
            idempotency_key=report.idempotency_key,
            **fields,
        )
        db.add(stored)
        attempt_evidence = dict(attempt.evidence or {})
        received_at = _utcnow()
        attempt_evidence["device_report_claim_received_at"] = (
            received_at.isoformat()
        )
        attempt_evidence["device_report_claim_digest"] = report_hash
        attempt_evidence["device_report_claim_state"] = report.state
        if interrupted or expired_started:
            attempt_evidence[
                (
                    "device_report_claim_received_after_expiry"
                    if expired_started
                    else "device_report_claim_received_after_interruption"
                )
            ] = True
            if expired_started:
                attempt_evidence["execution_outcome"] = (
                    "unknown_after_expiry"
                )
            if attempt.finished_at is None:
                attempt.finished_at = received_at
        else:
            row.state = REQUEST_REPORT_RECEIVED
            attempt.finished_at = received_at
        attempt.evidence = attempt_evidence
        # A device report is a claim only. Do not mark the correction
        # successful or attach independent-verification evidence here.
        # A late claim leaves interrupted/expired request state unchanged.
        await db.flush()
        await db.commit()
        await db.refresh(stored)
        return stored, True
    except IntegrityError as exc:
        await db.rollback()
        raise ExecutionRequestConflict(
            "A report nonce or idempotency key was already used."
        ) from exc
    except Exception:
        if db.in_transaction():
            await db.rollback()
        raise


async def invalidate_requests(
    db: AsyncSession,
    *,
    device_id: int | None = None,
    project_id: int | None = None,
    review_id: int | None = None,
    reason: str,
) -> int:
    """Persist request interruption/invalidation after an authorization revoke."""
    predicates = [
        ExecutionProtocolRequest.state.in_(ACTIVE_REQUEST_STATES)
    ]
    if device_id is not None:
        predicates.append(ExecutionProtocolRequest.device_id == device_id)
    if project_id is not None:
        predicates.append(
            ExecutionProtocolRequest.managed_project_id == project_id
        )
    if review_id is not None:
        predicates.append(ExecutionProtocolRequest.review_id == review_id)
    result = await db.execute(
        select(ExecutionProtocolRequest)
        .where(*predicates)
        .order_by(ExecutionProtocolRequest.id.asc())
        .with_for_update()
    )
    rows = result.scalars().all()
    for row in rows:
        revoked_at = _utcnow()
        row.state = (
            REQUEST_INVALIDATED
            if row.state == REQUEST_ISSUED
            else REQUEST_INTERRUPTED
        )
        row.invalidated_at = revoked_at
        row.terminal_reason = reason[:2000]
        await _reconcile_revoked_attempt(
            db,
            row,
            request_state=row.state,
            revoked_at=revoked_at,
        )
    return len(rows)


async def invalidate_request(
    db: AsyncSession,
    *,
    user_id: int,
    task_id: int,
    request_id: str,
    reason: str | None,
) -> ExecutionProtocolRequest:
    """Owner-revoke an unstarted request or interrupt an active one."""
    try:
        row = (
            await db.execute(
                select(ExecutionProtocolRequest)
                .join(
                    CorrectionRun,
                    CorrectionRun.id
                    == ExecutionProtocolRequest.correction_run_id,
                )
                .join(
                    EngineeringExperience,
                    EngineeringExperience.id == CorrectionRun.experience_id,
                )
                .where(
                    ExecutionProtocolRequest.request_id == request_id,
                    ExecutionProtocolRequest.user_id == user_id,
                    EngineeringExperience.id == task_id,
                    EngineeringExperience.user_id == user_id,
                )
                .with_for_update()
            )
        ).scalar_one_or_none()
        if row is None:
            raise ExecutionRequestNotFound("Execution request not found.")
        if row.state not in ACTIVE_REQUEST_STATES:
            raise ExecutionRequestConflict(
                f"Execution request is already {row.state}."
            )
        row.state = (
            REQUEST_INVALIDATED
            if row.state == REQUEST_ISSUED
            else REQUEST_INTERRUPTED
        )
        revoked_at = _utcnow()
        row.invalidated_at = revoked_at
        row.terminal_reason = (
            (reason or "").strip()[:2000]
            or "Execution request revoked by the task owner."
        )
        await _reconcile_revoked_attempt(
            db,
            row,
            request_state=row.state,
            revoked_at=revoked_at,
        )
        await db.commit()
        await db.refresh(row)
        return row
    except Exception:
        if db.in_transaction():
            await db.rollback()
        raise

