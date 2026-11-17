"""Task delivery API (thin handlers).

Owner side (JWT): assign console tasks to authorized projects and
cancel deliveries. Device side (device credentials): poll, claim,
acknowledge, and inspect deliveries assigned to the authenticated
device only. No execution happens here.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.devices import delivery as delivery_service
from app.devices import proposals as proposals_service
from app.devices import reports as reports_service
from app.devices.device_auth import get_current_device
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(tags=["Task Delivery"])


class DeliveryCreateRequest(BaseModel):
    experience_id: int = Field(gt=0)
    ttl_hours: float = Field(
        default=delivery_service.DELIVERY_TTL_HOURS, gt=0, le=720
    )


class DeliveryCancelRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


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
