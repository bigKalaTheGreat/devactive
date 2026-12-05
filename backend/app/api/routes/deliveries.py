"""Task delivery API (thin handlers).

Owner side (JWT): assign console tasks to authorized projects and
cancel deliveries. Device side (device credentials): poll, claim,
acknowledge, and inspect deliveries assigned to the authenticated
device only. No execution happens here.
Milestone 3 adds a separate review-bound authorization transition;
this router does not dispatch local operations.

Repair proposals (Stage 7C.3): device-authenticated endpoints that
convert a validated evidence-grounded repair plan into a CLI-compatible
supervised proposal. No file writing happens here — only proposal
generation. The CLI's supervised apply flow (`devactive tasks apply`)
performs all authorization, preflight, backup, write, rollback, and
outcome reporting.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.planning.models import EngineeringPlan, PlanStep
from app.ai.planning.planner import RepairContentValidationError
from app.ai.lifecycle.controller import (
    LifecycleError,
    lifecycle_controller,
)
from app.ai.lifecycle.correction import correction_controller
from app.ai.lifecycle import execution_requests as execution_request_service
from app.ai.lifecycle.execution_requests import (
    ExecutionRequestConflict,
    ExecutionRequestError,
    ExecutionRequestExpired,
    ExecutionRequestForbidden,
    ExecutionRequestNotFound,
)
from app.database.connection import get_database
from app.database.models import EngineeringExperience, ManagedProject
from app.devices import delivery as delivery_service
from app.devices import proposals as proposals_service
from app.devices import reports as reports_service
from app.devices.device_auth import get_current_device
from app.devices.delivery import (
    _fresh_device_status,
    _fresh_project_status,
)
from app.devices.service import DEVICE_ACTIVE, PROJECT_AUTHORIZED
from app.devices.proposals import repair_plan_to_proposal
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.verification.service import verification_service
from app.verification.evaluation import (
    DuplicateEvaluationError,
    EvidenceIntegrityError,
    MissingSnapshotError,
    UnknownPolicyError,
    evaluate_run,
)

router = APIRouter(tags=["Task Delivery"])


class DeliveryCreateRequest(BaseModel):
    experience_id: int = Field(gt=0)
    ttl_hours: float = Field(
        default=delivery_service.DELIVERY_TTL_HOURS, gt=0, le=720
    )


class DeliveryCancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class RepairProposalRequest(BaseModel):
    """Request to convert a validated repair plan into a supervised
    proposal.

    The plan is serialized ``EngineeringPlan`` output from
    ``EngineeringPlanner.plan_repair()`` →
    ``generate_repair_content()`` → ``RepairContentValidator``.
    """

    plan: dict
    investigation_findings: list[dict] = Field(default_factory=list)
    evidence_items: list[dict] = Field(default_factory=list)


def _shape(delivery, brief: dict) -> dict:
    return {
        "id": delivery.id,
        "experience_id": delivery.experience_id,
        "managed_project_id": delivery.managed_project_id,
        "device_id": delivery.device_id,
        "status": delivery.status,
        "cancel_reason": delivery.cancel_reason,
        "title": brief.get("title"),
        "description": brief.get("description"),
        "instructions": brief.get("instructions"),
        "expires_at": delivery.expires_at.isoformat(),
        "claimed_at": (
            delivery.claimed_at.isoformat()
            if delivery.claimed_at
            else None
        ),
        "delivered_at": (
            delivery.delivered_at.isoformat()
            if delivery.delivered_at
            else None
        ),
        "claim_count": delivery.claim_count,
        "created_at": delivery.created_at.isoformat(),
    }


async def _with_brief(db, delivery) -> dict:
    brief = await delivery_service.experience_brief(
        db, experience_id=delivery.experience_id
    )
    return _shape(delivery, brief)


def _delivery_error(exc: Exception) -> HTTPException:
    message = str(exc) or "Delivery request failed."
    if isinstance(exc, delivery_service.DeviceForbidden):
        return HTTPException(status_code=403, detail=message)
    if isinstance(exc, delivery_service.DeliveryNotFound):
        return HTTPException(status_code=404, detail=message)
    if isinstance(exc, delivery_service.DeliveryConflict):
        return HTTPException(status_code=409, detail=message)
    return HTTPException(status_code=400, detail=message)


def _execution_request_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ExecutionRequestNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, ExecutionRequestExpired):
        return HTTPException(status_code=410, detail=str(exc))
    if isinstance(exc, ExecutionRequestForbidden):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ExecutionRequestConflict):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, ExecutionRequestError):
        return HTTPException(status_code=400, detail=str(exc))
    raise exc


@router.post(
    "/projects/{project_id}/deliveries", response_model=dict,
    status_code=201,
)
async def create_delivery(
    project_id: int,
    payload: DeliveryCreateRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        delivery = await delivery_service.create_delivery(
            db,
            user_id=current_user.id,
            project_id=project_id,
            experience_id=payload.experience_id,
            ttl_hours=payload.ttl_hours,
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    return await _with_brief(db, delivery)


@router.get("/projects/{project_id}/deliveries", response_model=list[dict])
async def list_project_deliveries(
    project_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    from sqlalchemy import select

    from app.database.models import ManagedProject, TaskDelivery

    result = await db.execute(
        select(ManagedProject).where(ManagedProject.id == project_id)
    )
    project = result.scalar_one_or_none()
    if project is None or project.user_id != current_user.id:
        raise HTTPException(status_code=404, detail="Project not found")
    result = await db.execute(
        select(TaskDelivery)
        .where(TaskDelivery.managed_project_id == project_id)
        .order_by(TaskDelivery.created_at.desc())
        .limit(100)
    )
    out = []
    for delivery in result.scalars().all():
        out.append(await _with_brief(db, delivery))
    return out


@router.post(
    "/projects/{project_id}/deliveries/{delivery_id}/cancel",
    response_model=dict,
)
async def cancel_delivery(
    project_id: int,
    delivery_id: int,
    payload: DeliveryCancelRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        delivery = await delivery_service.cancel_delivery(
            db,
            user_id=current_user.id,
            delivery_id=delivery_id,
            reason=payload.reason,
            project_id=project_id,
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    return await _with_brief(db, delivery)


@router.get("/devices/me/deliveries", response_model=list[dict])
async def list_my_deliveries(
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    deliveries = await delivery_service.list_device_deliveries(
        db, device=device
    )
    return [await _with_brief(db, item) for item in deliveries]


@router.get("/devices/me/deliveries/{delivery_id}", response_model=dict)
async def get_my_delivery(
    delivery_id: int,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    delivery = await delivery_service.get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise HTTPException(
            status_code=404, detail="Delivery not found"
        )
    return await _with_brief(db, delivery)


@router.post(
    "/devices/me/deliveries/{delivery_id}/claim", response_model=dict
)
async def claim_my_delivery(
    delivery_id: int,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    try:
        delivery = await delivery_service.claim_delivery(
            db, device=device, delivery_id=delivery_id
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    return await _with_brief(db, delivery)


@router.post(
    "/devices/me/deliveries/{delivery_id}/delivered",
    response_model=dict,
)
async def ack_my_delivery(
    delivery_id: int,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    try:
        delivery = await delivery_service.ack_delivered(
            db, device=device, delivery_id=delivery_id
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    return await _with_brief(db, delivery)


@router.get(
    "/devices/me/deliveries/{delivery_id}/execution-request",
    response_model=dict,
)
async def get_my_execution_request(
    delivery_id: int,
    include_status: bool = False,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Fetch the request assigned to this authenticated device delivery."""
    row = await execution_request_service.get_request_for_delivery(
        db,
        device=device,
        delivery_id=delivery_id,
        include_status=include_status,
    )
    if row is None:
        raise HTTPException(
            status_code=404, detail="Execution request not found."
        )
    if include_status and row.state != "issued":
        return {
            "request_id": row.request_id,
            "state": row.state,
            "expires_at": row.expires_at.isoformat(),
            "is_executed": row.is_executed,
            "executed_at": (
                row.executed_at.isoformat()
                if row.executed_at is not None
                else None
            ),
            "terminal_reason": row.terminal_reason,
        }
    return execution_request_service.request_response(row)


@router.post(
    "/devices/me/execution-requests/{request_id}/start",
    response_model=dict,
)
async def start_my_execution_request(
    request_id: str,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Atomically consume the single-use authorization for one request."""
    try:
        row, created = await execution_request_service.start_request(
            db, device=device, request_id=request_id
        )
    except Exception as exc:
        raise _execution_request_error(exc) from exc
    return {
        **execution_request_service.request_response(row),
        "duplicate": not created,
    }


@router.post(
    "/devices/me/execution-requests/{request_id}/report",
    response_model=dict,
)
async def report_my_execution_request(
    request_id: str,
    payload: dict,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Persist an authenticated device report as a claim, not proof."""
    try:
        report, created = await execution_request_service.receive_report(
            db,
            device=device,
            request_id=request_id,
            payload=payload,
        )
    except Exception as exc:
        raise _execution_request_error(exc) from exc
    return {
        "id": report.id,
        "request_id": report.request_id,
        "state": report.state,
        "idempotency_key": report.idempotency_key,
        "report_digest": report.report_digest,
        "created_at": report.created_at.isoformat(),
        "duplicate": not created,
    }


def _report_shape(report) -> dict:
    return {
        "id": report.id,
        "delivery_id": report.delivery_id,
        "managed_project_id": report.managed_project_id,
        "device_id": report.device_id,
        "status": report.status,
        "started_at": (
            report.started_at.isoformat()
            if report.started_at
            else None
        ),
        "completed_at": (
            report.completed_at.isoformat()
            if report.completed_at
            else None
        ),
        "exit_code": report.exit_code,
        "duration_s": report.duration_s,
        "summary": report.summary,
        "changed_files": list(report.changed_files or []),
        "output_excerpt": report.output_excerpt,
        "failure_reason": report.failure_reason,
        "idempotency_key": report.idempotency_key,
        "findings": report.findings,
        "created_at": report.created_at.isoformat(),
    }


@router.post(
    "/devices/me/deliveries/{delivery_id}/executions",
    response_model=dict,
)
async def submit_my_execution(
    delivery_id: int,
    payload: dict,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Report a local execution outcome for the device's delivery."""
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400, detail="Invalid execution report."
        )
    try:
        report, created = await reports_service.submit_report(
            db, device=device, delivery_id=delivery_id, payload=payload
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=201 if created else 200,
        content={**_report_shape(report), "duplicate": not created},
    )


@router.post(
    "/devices/me/deliveries/{delivery_id}/proposal",
    response_model=dict,
)
async def request_execution_proposal(
    delivery_id: int,
    payload: dict,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Preview-only fix proposal for the device's delivery.

    Accepts explicitly selected source files (bounded), returns
    validated diffs. Writes nothing, stores nothing.
    """
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400, detail="Invalid proposal request."
        )
    try:
        return await proposals_service.request_proposal(
            db, device=device, delivery_id=delivery_id, payload=payload
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc


def _reconstruct_plan(raw: dict) -> EngineeringPlan:
    """Rebuild an ``EngineeringPlan`` from its serialized dict form.

    The plan travels over HTTP as JSON; this restores the typed
    dataclass structure (including nested ``PlanStep`` objects) so
    ``repair_plan_to_proposal`` can validate and convert it.
    """
    if not isinstance(raw, dict):
        raise HTTPException(
            status_code=400, detail="Plan must be a JSON object."
        )

    steps_raw = raw.get("steps", [])
    if not isinstance(steps_raw, list):
        raise HTTPException(
            status_code=400, detail="Plan steps must be a list."
        )

    steps: list[PlanStep] = []
    for idx, step_raw in enumerate(steps_raw):
        if not isinstance(step_raw, dict):
            raise HTTPException(
                status_code=400,
                detail=f"Plan step {idx} must be a JSON object.",
            )
        steps.append(PlanStep(**step_raw))

    return EngineeringPlan(
        project_root=raw.get("project_root", ""),
        objective=raw.get("objective", ""),
        priority=raw.get("priority", "medium"),
        steps=steps,
        warnings=list(raw.get("warnings", [])),
        confirmed_problem=raw.get("confirmed_problem"),
        root_cause=raw.get("root_cause"),
        verification_requirements=list(
            raw.get("verification_requirements", [])
        ),
        requires_human_approval=raw.get("requires_human_approval", True),
        plan_id=raw.get("plan_id"),
    )


@router.post(
    "/devices/me/deliveries/{delivery_id}/repair-proposal",
    response_model=dict,
)
async def request_repair_proposal(
    delivery_id: int,
    payload: RepairProposalRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
) -> dict:
    """Convert a validated repair plan into a supervised proposal.

    Device-authenticated. Enforces device activation and project
    authorization before converting. Returns a CLI-compatible proposal
    dict (``summary`` + ``files``) that can be stored in the CLI
    execution journal and applied via ``devactive tasks apply``.

    No files are written here — only proposal generation. All file
    modification, backup, rollback, and post-write validation are
    performed by the CLI's supervised apply flow.
    """
    delivery = await delivery_service.get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    if await _fresh_device_status(db, device_id=device.id) != DEVICE_ACTIVE:
        raise HTTPException(status_code=403, detail="Device is revoked.")
    project_status = await _fresh_project_status(
        db, project_id=delivery.managed_project_id
    )
    if project_status != PROJECT_AUTHORIZED:
        raise HTTPException(
            status_code=400, detail="Project is not authorized."
        )

    try:
        plan = _reconstruct_plan(payload.plan)
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=400, detail=f"Invalid plan: {exc}"
        ) from exc

    try:
        proposal = repair_plan_to_proposal(
            plan,
            payload.investigation_findings,
            payload.evidence_items,
        )
    except RepairContentValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "delivery_id": delivery.id,
        "summary": proposal.get("summary", ""),
        "files": proposal.get("files", []),
    }


class VerifyRunRequest(BaseModel):
    request_id: str | None = Field(default=None, min_length=1, max_length=64)


class VerifyResultsRequest(BaseModel):
    """CLI-submitted check results for one verification run.

    Each result binds a snapshot check to an observed outcome plus
    structured evidence. Evidence must carry run_id, task_id,
    criterion_id, check_id, and method matching the immutable snapshot.
    """

    run_id: int = Field(gt=0)
    results: list[dict] = Field(default_factory=list)
    request_id: str | None = Field(default=None, min_length=1, max_length=64)


def _shape_check_for_client(check) -> dict:
    value = (
        check.get
        if isinstance(check, dict)
        else lambda key, default=None: getattr(check, key, default)
    )
    return {
        "id": value("id"),
        "criterion_id": value("criterion_id"),
        "description": value("description"),
        "method": value("method"),
        "target_ref": value("target_ref"),
        "is_mandatory": value("is_mandatory"),
        "weight": value("weight"),
        "expected_result": value("expected_result"),
        "evidence_required": value("evidence_required"),
    }


def _shape_verification_criteria(criteria: list, checks: list) -> list[dict]:
    return [
        {
            "id": criterion.get("id"),
            "description": criterion.get("description"),
            "source_type": criterion.get("source_type"),
            "source_ref": criterion.get("source_ref"),
            "authority": criterion.get("authority"),
            "is_mandatory": criterion.get("is_mandatory"),
            "requirement_class": criterion.get("requirement_class"),
            "weight": criterion.get("weight"),
            "status": criterion.get("status"),
            "checks": [
                _shape_check_for_client(check)
                for check in checks
                if check.get("criterion_id") == criterion.get("id")
            ],
        }
        for criterion in criteria
    ]


@router.post(
    "/devices/me/deliveries/{delivery_id}/verify",
    response_model=dict,
    status_code=201,
)
async def create_delivery_verification_run(
    delivery_id: int,
    payload: VerifyRunRequest | None = None,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
) -> dict:
    """Create a verification run and immutable snapshot for a delivery.

    Device-authenticated. Does not auto-evaluate checks: the CLI
    collects read-only local evidence and submits results separately,
    then triggers evaluation. The backend never inspects the local
    filesystem for device-mode runs; ``project_root`` is stored as a
    provenance label only.
    """
    delivery = await delivery_service.get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")
    if await _fresh_device_status(db, device_id=device.id) != DEVICE_ACTIVE:
        raise HTTPException(status_code=403, detail="Device is revoked.")
    project_status = await _fresh_project_status(
        db, project_id=delivery.managed_project_id
    )
    if project_status != PROJECT_AUTHORIZED:
        raise HTTPException(
            status_code=400, detail="Project is not authorized."
        )

    result = await db.execute(
        select(EngineeringExperience).where(
            EngineeringExperience.id == delivery.experience_id
        )
    )
    experience = result.scalar_one_or_none()
    if experience is None:
        raise HTTPException(status_code=404, detail="Task not found.")
    if experience.verification_task_id is None:
        raise HTTPException(
            status_code=400,
            detail="This task has no verification ground truth.",
        )

    verification_context = None
    if payload is not None and payload.request_id is not None:
        try:
            verification_context = (
                await execution_request_service.get_request_for_verification(
                    db,
                    device=device,
                    delivery_id=delivery_id,
                    request_id=payload.request_id,
                )
            )
        except Exception as exc:
            raise _execution_request_error(exc) from exc
        request, _, context_delivery, correction_run, attempt = (
            verification_context
        )
        if context_delivery.experience_id != experience.id:
            raise HTTPException(
                status_code=403,
                detail="Execution request belongs to another task.",
            )
        if attempt.verification_run_id is not None:
            if (
                (attempt.evidence or {}).get("verification_request_id")
                != request.request_id
            ):
                raise HTTPException(
                    status_code=403,
                    detail=(
                        "Attempt verification is bound to another request."
                    ),
                )
            existing_run = await verification_service.get_run(
                db,
                experience.verification_task_id,
                attempt.verification_run_id,
            )
            existing_snapshot = await verification_service.get_snapshot(
                db,
                experience.verification_task_id,
                attempt.verification_run_id,
            )
            if existing_run is None or existing_snapshot is None:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "The attempt's verification run is incomplete."
                    ),
                )
            snapshot = existing_snapshot.snapshot
            return {
                "delivery_id": delivery.id,
                "verification_task_id": experience.verification_task_id,
                "run_id": existing_run.id,
                "project_root": existing_run.project_root,
                "request_id": request.request_id,
                "execution_attempt_id": attempt.id,
                "evidence_provenance": "device_submitted_claims",
                "criteria": _shape_verification_criteria(
                    snapshot.get("criteria", []),
                    snapshot.get("checks", []),
                ),
            }

    task = await verification_service.get_task(
        db, experience.verification_task_id
    )
    if task is None:
        raise HTTPException(
            status_code=404, detail="Verification task not found."
        )

    project_result = await db.execute(
        select(ManagedProject).where(
            ManagedProject.id == delivery.managed_project_id
        )
    )
    project = project_result.scalar_one_or_none()
    project_root = str(project.local_path) if project else ""

    all_criteria = await verification_service.get_criteria(
        db, task.id
    )
    criteria = [
        c for c in all_criteria if c.status != "superseded"
    ]
    checks = await verification_service.get_checks_for_run(db, task.id)

    run = await verification_service.create_run_with_snapshot(
        db,
        task=task,
        project_root=project_root,
        criteria=criteria,
        checks=checks,
    )
    if verification_context is not None:
        request, _, _, _, attempt = verification_context
        try:
            await lifecycle_controller.associate_device_verification_run(
                db,
                experience=experience,
                attempt=attempt,
                request=request,
                run_id=run.id,
            )
        except LifecycleError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    return {
        "delivery_id": delivery.id,
        "verification_task_id": task.id,
        "run_id": run.id,
        **(
            {
                "request_id": payload.request_id,
                "execution_attempt_id": attempt.id,
                "evidence_provenance": "device_submitted_claims",
            }
            if verification_context is not None
            else {}
        ),
        "project_root": run.project_root,
        "criteria": _shape_verification_criteria(
            [
                {
                    "id": c.id,
                    "description": c.description,
                    "source_type": c.source_type,
                    "source_ref": c.source_ref,
                    "authority": c.authority,
                    "is_mandatory": c.is_mandatory,
                    "requirement_class": c.requirement_class,
                    "weight": c.weight,
                    "status": c.status,
                }
                for c in criteria
            ],
            [
                {
                    "id": ch.id,
                    "criterion_id": ch.criterion_id,
                    "description": ch.description,
                    "method": ch.method,
                    "target_ref": ch.target_ref,
                    "is_mandatory": ch.is_mandatory,
                    "weight": ch.weight,
                    "expected_result": ch.expected_result,
                    "evidence_required": ch.evidence_required,
                }
                for ch in checks
            ],
        ),
    }


@router.post(
    "/devices/me/deliveries/{delivery_id}/verify/results",
    response_model=dict,
)
async def submit_delivery_verification_results(
    delivery_id: int,
    payload: VerifyResultsRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
) -> dict:
    """Submit CLI-collected check results for a verification run.

    Device-authenticated. Validates every result against the run's
    immutable snapshot (check IDs, criterion IDs, methods, statuses,
    evidence associations). Fail closed: any integrity violation
    rejects the whole batch and persists nothing.
    """
    delivery = await delivery_service.get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")

    result = await db.execute(
        select(EngineeringExperience).where(
            EngineeringExperience.id == delivery.experience_id
        )
    )
    experience = result.scalar_one_or_none()
    if experience is None or experience.verification_task_id is None:
        raise HTTPException(
            status_code=404, detail="Verification task not found."
        )

    verification_context = None
    if payload.request_id is not None:
        try:
            verification_context = (
                await execution_request_service.get_request_for_verification(
                    db,
                    device=device,
                    delivery_id=delivery_id,
                    request_id=payload.request_id,
                )
            )
        except Exception as exc:
            raise _execution_request_error(exc) from exc
        request, _, context_delivery, _, attempt = verification_context
        if (
            context_delivery.experience_id != experience.id
            or attempt.verification_run_id != payload.run_id
            or (attempt.evidence or {}).get("verification_request_id")
            != request.request_id
        ):
            raise HTTPException(
                status_code=403,
                detail=(
                    "Verification run is not linked to this execution attempt."
                ),
            )

    task = await verification_service.get_task(
        db, experience.verification_task_id
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Verification task not found.")

    run = await verification_service.get_run(db, task.id, payload.run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Verification run not found.")

    snapshot_row = await verification_service.get_snapshot(
        db, task.id, run.id
    )
    if snapshot_row is None:
        raise HTTPException(
            status_code=422, detail="Run has no checklist snapshot."
        )

    try:
        saved = await verification_service.save_validated_results(
            db,
            run=run,
            task=task,
            snapshot=snapshot_row.snapshot,
            results=payload.results,
        )
    except (ValueError, EvidenceIntegrityError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return {
        "run_id": run.id,
        "results_saved": len(saved),
    }


class VerifyEvaluateRequest(BaseModel):
    """Request to evaluate a verification run."""

    run_id: int = Field(gt=0)
    request_id: str | None = Field(default=None, min_length=1, max_length=64)


@router.post(
    "/devices/me/deliveries/{delivery_id}/verify/evaluate",
    response_model=dict,
)
async def evaluate_delivery_verification(
    delivery_id: int,
    payload: VerifyEvaluateRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
) -> dict:
    """Trigger the existing evaluation engine for a delivery's run.

    Device-authenticated. Evaluates the run against its immutable
    snapshot using the versioned eval-1 policy. Returns the overall
    decision and per-criterion outcomes.
    """
    delivery = await delivery_service.get_device_delivery(
        db, device=device, delivery_id=delivery_id
    )
    if delivery is None:
        raise HTTPException(status_code=404, detail="Delivery not found.")

    result = await db.execute(
        select(EngineeringExperience).where(
            EngineeringExperience.id == delivery.experience_id
        )
    )
    experience = result.scalar_one_or_none()
    if experience is None or experience.verification_task_id is None:
        raise HTTPException(
            status_code=404, detail="Verification task not found."
        )

    verification_context = None
    if payload.request_id is not None:
        try:
            verification_context = (
                await execution_request_service.get_request_for_verification(
                    db,
                    device=device,
                    delivery_id=delivery_id,
                    request_id=payload.request_id,
                )
            )
        except Exception as exc:
            raise _execution_request_error(exc) from exc
        request, _, context_delivery, correction_run, attempt = (
            verification_context
        )
        if (
            context_delivery.experience_id != experience.id
            or attempt.verification_run_id != payload.run_id
            or (attempt.evidence or {}).get("verification_request_id")
            != request.request_id
        ):
            raise HTTPException(
                status_code=403,
                detail=(
                    "Verification run is not linked to this execution attempt."
                ),
            )

    task = await verification_service.get_task(
        db, experience.verification_task_id
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Verification task not found.")

    run_id = payload.run_id
    run = await verification_service.get_run(db, task.id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Verification run not found.")

    try:
        if verification_context is not None:
            request, _, _, correction_run, attempt = verification_context
            report = await lifecycle_controller.evaluate_device_attempt(
                db,
                experience=experience,
                attempt=attempt,
                request=request,
                run_id=run.id,
            )
            await correction_controller.finalize_device_attempt(
                db,
                experience=experience,
                correction_run=correction_run,
                attempt=attempt,
                request=request,
            )
        else:
            report = await evaluate_run(
                db, task=task, run_id=run.id
            )
    except MissingSnapshotError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except UnknownPolicyError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except DuplicateEvaluationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LifecycleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except EvidenceIntegrityError as exc:
        raise HTTPException(
            status_code=500,
            detail=(
                "Evaluation failed due to inconsistent verification "
                "data. No evaluation was recorded."
            ),
        ) from exc

    evaluation = report["evaluation"]
    return {
        "run_id": evaluation.run_id,
        "evaluation_id": evaluation.id,
        "decision": evaluation.decision,
        "decision_reason": evaluation.decision_reason,
        "score": evaluation.score,
        "coverage": evaluation.coverage,
        **(
            {
                "request_id": payload.request_id,
                "execution_attempt_id": attempt.id,
                "correction_run_id": correction_run.id,
                "evidence_provenance": "device_submitted_claims",
            }
            if verification_context is not None
            else {}
        ),
        "criterion_evaluations": [
            {
                "id": ce.id,
                "criterion_id": ce.criterion_id,
                "outcome": ce.outcome,
                "reason": ce.reason,
                "mandatory": ce.mandatory,
                "weight_used": ce.weight_used,
                "independent_review": ce.independent_review,
                "supporting_check_ids": ce.supporting_check_ids,
                "contradictory_check_ids": ce.contradictory_check_ids,
                "evidence_refs": ce.evidence_refs,
            }
            for ce in report["criterion_evaluations"]
        ],
    }


@router.get(
    "/projects/{project_id}/executions", response_model=list[dict]
)
async def list_project_executions(
    project_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Owner execution history for an authorized project."""
    try:
        reports = await reports_service.list_project_reports(
            db, user_id=current_user.id, project_id=project_id
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    return [_report_shape(report) for report in reports]


@router.get(
    "/projects/{project_id}/deliveries/{delivery_id}/executions",
    response_model=list[dict],
)
async def list_delivery_executions(
    project_id: int,
    delivery_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Owner execution history for one delivery."""
    try:
        reports = await reports_service.list_delivery_reports(
            db,
            user_id=current_user.id,
            project_id=project_id,
            delivery_id=delivery_id,
        )
    except Exception as exc:
        raise _delivery_error(exc) from exc
    return [_report_shape(report) for report in reports]
