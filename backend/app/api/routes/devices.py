"""Registered-device API (thin handlers).

All rules live in ``app.devices.service``; routes do
authentication, ownership, validation, and response shaping.
Device secrets are never returned except once at registration,
and credential hashes never leave the server.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.devices import service as device_service
from app.devices.device_auth import get_current_device
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/devices", tags=["Devices"])


class DeviceRegisterRequest(BaseModel):
    platform: str | None = Field(default=None, max_length=50)
    hostname_label: str | None = Field(default=None, max_length=255)


class DeviceResponse(BaseModel):
    device_uuid: str
    platform: str | None
    hostname_label: str | None
    status: str
    credential_version: int
    last_seen_at: str | None
    created_at: str


class DeviceRegisterResponse(DeviceResponse):
    device_secret: str


def _shape(device) -> dict:
    return {
        "device_uuid": device.device_uuid,
        "platform": device.platform,
        "hostname_label": device.hostname_label,
        "status": device.status,
        "credential_version": device.credential_version,
        "last_seen_at": (
            device.last_seen_at.isoformat()
            if device.last_seen_at
            else None
        ),
        "created_at": device.created_at.isoformat(),
    }


async def _owned_device(db, user_id: int, device_uuid: str):
    device = await device_service.get_owned_device(
        db, user_id=user_id, device_uuid=device_uuid
    )
    if device is None:
        raise HTTPException(
            status_code=404, detail="Device not found"
        )
    return device


@router.post("", response_model=DeviceRegisterResponse, status_code=201)
async def register_device(
    payload: DeviceRegisterRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        device, raw_secret = await device_service.register_device(
            db,
            user_id=current_user.id,
            platform=payload.platform,
            hostname_label=payload.hostname_label,
        )
    except device_service.DeviceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    body = _shape(device)
    body["device_secret"] = raw_secret
    return body


@router.get("", response_model=list[DeviceResponse])
async def list_devices(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    devices = await device_service.list_devices(
        db, user_id=current_user.id
    )
    return [_shape(device) for device in devices]


@router.post(
    "/{device_uuid}/heartbeat", response_model=DeviceResponse
)
async def heartbeat_device(
    device_uuid: str,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    device = await _owned_device(db, current_user.id, device_uuid)
    try:
        device = await device_service.heartbeat(db, device=device)
    except device_service.DeviceForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return _shape(device)


@router.get("/me/projects", response_model=list[dict])
async def device_projects(
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Projects reported by the authenticated device, with status.

    Read-only metadata the device itself reported. Authorization
    state is included; granting or revoking stays owner-only.
    """
    projects = await device_service.list_device_projects(
        db, device_id=device.id
    )
    return [
        {
            "id": project.id,
            "name": project.name,
            "device_uuid": device.device_uuid,
            "local_path": project.local_path,
            "status": project.status,
        }
        for project in projects
    ]


@router.get("/me", response_model=DeviceResponse)
async def device_self(
    device=Depends(get_current_device),
):
    """Device-authenticated self info. Proves the credential works."""
    return _shape(device)


@router.post("/me/revoke", response_model=DeviceResponse)
async def device_self_revoke(
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Let a device revoke itself (used by CLI logout)."""
    device = await device_service.revoke_device(db, device=device)
    return _shape(device)


@router.post("/{device_uuid}/revoke", response_model=DeviceResponse)
async def revoke_device(
    device_uuid: str,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    device = await _owned_device(db, current_user.id, device_uuid)
    device = await device_service.revoke_device(db, device=device)
    return _shape(device)


@router.post(
    "/{device_uuid}/rotate",
    response_model=DeviceRegisterResponse,
)
async def rotate_device(
    device_uuid: str,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Issue a fresh secret for an owned device (owner JWT only)."""
    device = await _owned_device(db, current_user.id, device_uuid)
    try:
        device, raw_secret = (
            await device_service.rotate_device_secret(
                db, device=device
            )
        )
    except device_service.DeviceForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    body = _shape(device)
    body["device_secret"] = raw_secret
    return body


class InvestigateReasonRequest(BaseModel):
    managed_project_id: int = Field(gt=0)
    objective: str = Field(min_length=1, max_length=2000)
    evidence: list[dict] = Field(default_factory=list, max_length=100)
    iteration: int = Field(default=0, ge=0)


@router.post("/me/investigate", response_model=dict)
async def device_investigate_reason(
    payload: InvestigateReasonRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Reason over bounded local evidence for a standalone investigation.

    Device-authenticated. Binds the request to the authenticated device
    and the specified managed project. Verifies the device is active and
    the project is authorized. Never accesses the CLI machine's
    filesystem; reasons only over the evidence submitted by the CLI.
    """
    try:
        result = await device_service.investigate_reason(
            db,
            device=device,
            managed_project_id=payload.managed_project_id,
            objective=payload.objective,
            evidence=payload.evidence,
            iteration=payload.iteration,
        )
    except device_service.DeviceForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except device_service.InvestigationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result
