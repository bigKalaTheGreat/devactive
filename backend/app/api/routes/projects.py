"""Managed-project registry API (thin handlers).

Metadata registration only — no source code is accepted or
returned here. ``local_path`` is an opaque client-reported label:
it is never resolved, never existence-checked, and
``VERIFICATION_PROJECT_ROOTS`` is never applied to it. Discovery
creates ``discovered`` rows; only an explicit owner action
authorizes a project, and every authorization change is recorded
in append-only history.
"""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_database
from app.devices import service as device_service
from app.devices.device_auth import get_current_device
from app.security.dependencies import get_current_user
from app.users.types import BaseUser

router = APIRouter(prefix="/projects", tags=["Managed Projects"])


class ProjectRegisterRequest(BaseModel):
    device_uuid: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    local_path: str = Field(min_length=1, max_length=1024)
    technologies: list[str] | None = None
    markers: list[str] | None = None


class ProjectSyncRequest(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    local_path: str = Field(min_length=1, max_length=1024)
    technologies: list[str] | None = None
    markers: list[str] | None = None


class AuthorizationRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=2000)


class ProjectResponse(BaseModel):
    id: int
    name: str
    local_path: str
    technologies: list[str] | None
    markers: list[str] | None
    status: str
    device_active: bool
    authorized_at: str | None
    revoked_at: str | None
    created_at: str


class AuthorizationRecordResponse(BaseModel):
    id: int
    project_id: int
    action: str
    reason: str | None
    created_at: str


async def _device_active(db, device_id: int) -> bool:
    from sqlalchemy import select

    from app.database.models import Device

    device = (
        await db.execute(select(Device).where(Device.id == device_id))
    ).scalar_one_or_none()
    return (
        device is not None
        and device.status == device_service.DEVICE_ACTIVE
    )


async def _shape_owned(db, project) -> dict:
    """Project shape plus the reporting device's live status."""
    base = _shape(project)
    base["device_active"] = await _device_active(db, project.device_id)
    return base


def _shape(project) -> dict:
    return {
        "id": project.id,
        "name": project.name,
        "local_path": project.local_path,
        "technologies": project.technologies,
        "markers": project.markers,
        "status": project.status,
        "authorized_at": (
            project.authorized_at.isoformat()
            if project.authorized_at
            else None
        ),
        "revoked_at": (
            project.revoked_at.isoformat()
            if project.revoked_at
            else None
        ),
        "created_at": project.created_at.isoformat(),
    }


def _shape_record(record) -> dict:
    return {
        "id": record.id,
        "project_id": record.project_id,
        "action": record.action,
        "reason": record.reason,
        "created_at": record.created_at.isoformat(),
    }


async def _owned_project(db, user_id: int, project_id: int):
    project = await device_service.get_owned_project(
        db, user_id=user_id, project_id=project_id
    )
    if project is None:
        raise HTTPException(
            status_code=404, detail="Project not found"
        )
    return project


@router.post("", response_model=ProjectResponse, status_code=201)
async def register_project(
    payload: ProjectRegisterRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    try:
        project = await device_service.register_project(
            db,
            user_id=current_user.id,
            device_uuid=payload.device_uuid,
            name=payload.name,
            local_path=payload.local_path,
            technologies=payload.technologies,
            markers=payload.markers,
        )
    except device_service.DeviceForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except device_service.ProjectError as exc:
        message = str(exc)
        status = (
            409
            if "already registered" in message
            else 400
        )
        raise HTTPException(status_code=status, detail=message) from exc
    return await _shape_owned(db, project)


@router.get("", response_model=list[ProjectResponse])
async def list_projects(
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    projects = await device_service.list_projects(
        db, user_id=current_user.id
    )
    return [await _shape_owned(db, project) for project in projects]


@router.post("/sync", response_model=ProjectResponse, status_code=201)
async def sync_project(
    payload: ProjectSyncRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Register discovered metadata as the authenticated device.

    Identity derives from the verified device credential; the
    client supplies no UUID. Always creates ``discovered`` rows.
    """
    try:
        project = await device_service.register_project_for_device(
            db,
            device=device,
            name=payload.name,
            local_path=payload.local_path,
            technologies=payload.technologies,
            markers=payload.markers,
        )
    except device_service.DeviceForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except device_service.ProjectError as exc:
        message = str(exc)
        status = (
            409
            if "already registered" in message
            else 400
        )
        raise HTTPException(status_code=status, detail=message) from exc
    return await _shape_owned(db, project)


@router.get("/{project_id}", response_model=ProjectResponse)
async def get_project(
    project_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    project = await _owned_project(db, current_user.id, project_id)
    return await _shape_owned(db, project)


@router.post(
    "/{project_id}/authorize", response_model=ProjectResponse
)
async def authorize_project(
    project_id: int,
    payload: AuthorizationRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    project = await _owned_project(db, current_user.id, project_id)
    try:
        project, _ = await device_service.authorize_project(
            db,
            user_id=current_user.id,
            project=project,
            reason=payload.reason,
        )
    except device_service.DeviceForbidden as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except device_service.ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _shape_owned(db, project)


@router.post("/{project_id}/revoke", response_model=ProjectResponse)
async def revoke_project(
    project_id: int,
    payload: AuthorizationRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    project = await _owned_project(db, current_user.id, project_id)
    try:
        project, _ = await device_service.revoke_project_authorization(
            db,
            user_id=current_user.id,
            project=project,
            reason=payload.reason,
        )
    except device_service.ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _shape_owned(db, project)


@router.get(
    "/{project_id}/authorizations",
    response_model=list[AuthorizationRecordResponse],
)
async def project_authorization_history(
    project_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    project = await _owned_project(db, current_user.id, project_id)
    records = await device_service.authorization_history(
        db, project_id=project.id
    )
    return [_shape_record(record) for record in records]
