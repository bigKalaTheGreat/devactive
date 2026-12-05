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
from app.database.models import (
    ProjectSourceOfTruth,
    SourceOfTruthCandidate,
)
from app.devices import service as device_service
from app.devices.device_auth import get_current_device
from app.security.dependencies import get_current_user
from app.users.types import BaseUser
from app.verification.service import verification_service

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


# -------------------------------------------------------------------
# Project Source of Truth
# -------------------------------------------------------------------

class SourceOfTruthEntryRequest(BaseModel):
    file_path: str = Field(min_length=1, max_length=1024)
    normalized_path: str = Field(min_length=1, max_length=1024)
    scope: str = Field(min_length=1, max_length=50)
    content_hash: str = Field(min_length=64, max_length=64)
    content_snapshot: str | None = Field(default=None, max_length=10000)


class SourceOfTruthApproveRequest(BaseModel):
    approval_basis: str = Field(min_length=1, max_length=2000)


class SourceOfTruthSubmitRequest(BaseModel):
    """Verified submission of file content for Source of Truth approval.

    ``content`` is the base64-encoded file bytes. The backend
    independently recomputes SHA-256 over the decoded bytes and rejects
    the submission if it does not match ``content_hash``.
    """

    file_path: str = Field(min_length=1, max_length=1024)
    normalized_path: str = Field(min_length=1, max_length=1024)
    scope: str = Field(min_length=1, max_length=50)
    content_hash: str = Field(min_length=64, max_length=64)
    content_snapshot: str | None = Field(default=None, max_length=10000)
    content: str = Field(
        min_length=1,
        description="Base64-encoded file bytes for hash verification.",
    )


class SourceOfTruthSyncItem(BaseModel):
    normalized_path: str
    current_hash: str | None = None
    status: str = Field(
        default="current",
        description="current | missing | unavailable",
    )


class SourceOfTruthSyncRequest(BaseModel):
    items: list[SourceOfTruthSyncItem]


class SourceOfTruthSyncEntry(BaseModel):
    id: int
    normalized_path: str
    previous_status: str
    new_status: str
    reason: str | None


class SourceOfTruthSyncResponse(BaseModel):
    approved_current: int
    review_required: int
    missing: int
    unavailable: int
    not_reported: int
    entries: list[SourceOfTruthSyncEntry]


class SourceOfTruthEntryResponse(BaseModel):
    id: int
    project_id: int
    user_id: int
    file_path: str
    normalized_path: str
    scope: str
    content_hash: str
    content_snapshot: str | None
    status: str
    version: int
    approved_by_user_id: int | None
    approved_by_username: str | None
    approved_at: str | None
    approval_basis: str | None
    superseded_by_id: int | None
    review_required: bool
    changed_at: str | None
    created_at: str
    updated_at: str


def _shape_source_of_truth(entry: ProjectSourceOfTruth) -> dict:
    return {
        "id": entry.id,
        "project_id": entry.project_id,
        "user_id": entry.user_id,
        "file_path": entry.file_path,
        "normalized_path": entry.normalized_path,
        "scope": entry.scope,
        "content_hash": entry.content_hash,
        "content_snapshot": entry.content_snapshot,
        "status": entry.status,
        "version": entry.version,
        "approved_by_user_id": entry.approved_by_user_id,
        "approved_by_username": entry.approved_by_username,
        "approved_at": (
            entry.approved_at.isoformat() if entry.approved_at else None
        ),
        "approval_basis": entry.approval_basis,
        "superseded_by_id": entry.superseded_by_id,
        "review_required": entry.review_required,
        "changed_at": (
            entry.changed_at.isoformat() if entry.changed_at else None
        ),
        "created_at": entry.created_at.isoformat(),
        "updated_at": entry.updated_at.isoformat(),
    }


@router.get(
    "/{project_id}/source-of-truth",
    response_model=list[SourceOfTruthEntryResponse],
)
async def list_source_of_truth(
    project_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """List Source of Truth entries for an owned project."""
    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    entries = await verification_service.list_source_of_truth(
        db, project_id=project_id, user_id=current_user.id
    )
    return [_shape_source_of_truth(e) for e in entries]


@router.post(
    "/{project_id}/source-of-truth",
    response_model=SourceOfTruthEntryResponse,
    status_code=201,
)
async def create_source_of_truth_entry(
    project_id: int,
    payload: SourceOfTruthEntryRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Request a file be tracked as a pending Source of Truth entry.

    The entry is not authoritative until explicitly approved.
    """
    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        entry = await verification_service.create_source_of_truth_entry(
            db,
            project_id=project_id,
            user_id=current_user.id,
            file_path=payload.file_path,
            normalized_path=payload.normalized_path,
            scope=payload.scope,
            content_hash=payload.content_hash,
            content_snapshot=payload.content_snapshot,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _shape_source_of_truth(entry)


@router.post(
    "/{project_id}/source-of-truth/{entry_id}/approve",
    response_model=SourceOfTruthEntryResponse,
)
async def approve_source_of_truth_entry(
    project_id: int,
    entry_id: int,
    payload: SourceOfTruthApproveRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Explicitly approve a pending Source of Truth entry.

    Only the project owner may approve. Revokes the previously approved
    version for the same path.
    """
    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        entry = await verification_service.approve_source_of_truth_entry(
            db,
            entry_id=entry_id,
            user_id=current_user.id,
            approver_user_id=current_user.id,
            approver_username=current_user.username,
            approval_basis=payload.approval_basis,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(
            status_code=404, detail="Source of Truth entry not found"
        )
    return _shape_source_of_truth(entry)


@router.post(
    "/{project_id}/source-of-truth/{entry_id}/revoke",
    response_model=SourceOfTruthEntryResponse,
)
async def revoke_source_of_truth_entry(
    project_id: int,
    entry_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Revoke an approved Source of Truth entry (owner only)."""
    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        entry = await verification_service.revoke_source_of_truth_entry(
            db, entry_id=entry_id, user_id=current_user.id
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if entry is None:
        raise HTTPException(
            status_code=404, detail="Source of Truth entry not found"
        )
    return _shape_source_of_truth(entry)


@router.get(
    "/{project_id}/source-of-truth/approved",
    response_model=list[SourceOfTruthEntryResponse],
)
async def get_approved_source_of_truth(
    project_id: int,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Return all currently approved Source of Truth entries for a
    project (ground truth for the Verification Engine)."""
    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    entries = await verification_service.get_approved_source_of_truth(
        db, project_id=project_id
    )
    return [_shape_source_of_truth(e) for e in entries]


@router.post(
    "/{project_id}/source-of-truth/submit",
    response_model=SourceOfTruthEntryResponse,
    status_code=201,
)
async def submit_source_of_truth_entry(
    project_id: int,
    payload: SourceOfTruthSubmitRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Submit file content for Source of Truth approval with verification.

    The backend independently recomputes SHA-256 over the submitted
    content bytes and rejects the submission if it does not match the
    declared ``content_hash``. The entry is created as ``pending`` and
    is not authoritative until explicitly approved.
    """
    import base64

    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        content_bytes = base64.b64decode(payload.content, validate=True)
    except (ValueError, Exception):
        raise HTTPException(
            status_code=400, detail="Content is not valid base64."
        ) from None
    try:
        entry = await verification_service.submit_source_of_truth_entry(
            db,
            project_id=project_id,
            user_id=current_user.id,
            file_path=payload.file_path,
            normalized_path=payload.normalized_path,
            scope=payload.scope,
            content_hash=payload.content_hash,
            content_snapshot=payload.content_snapshot,
            content=content_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _shape_source_of_truth(entry)


@router.post(
    "/{project_id}/source-of-truth/sync",
    response_model=SourceOfTruthSyncResponse,
)
async def sync_source_of_truth(
    project_id: int,
    payload: SourceOfTruthSyncRequest,
    current_user: BaseUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_database),
):
    """Synchronize current file hashes for change detection.

    Compares reported current hashes against approved Source of Truth
    versions. Only entries whose hash differs are marked
    ``review_required``. Missing files are recorded distinctly;
    unavailable files produce an explicit unknown result.
    """
    project = await _owned_project(db, current_user.id, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    reported_hashes: dict[str, str] = {}
    reported_missing: list[str] = []
    reported_unavailable: list[str] = []
    for item in payload.items:
        if item.status == "missing":
            reported_missing.append(item.normalized_path)
        elif item.status == "unavailable":
            reported_unavailable.append(item.normalized_path)
        elif item.current_hash is not None:
            reported_hashes[item.normalized_path] = item.current_hash
    try:
        summary = await verification_service.sync_source_of_truth_change_detection(
            db,
            project_id=project_id,
            user_id=current_user.id,
            reported_hashes=reported_hashes,
            reported_missing=reported_missing,
            reported_unavailable=reported_unavailable,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SourceOfTruthSyncResponse(
        approved_current=summary["approved_current"],
        review_required=summary["review_required"],
        missing=summary["missing"],
        unavailable=summary["unavailable"],
        not_reported=summary["not_reported"],
        entries=[
            SourceOfTruthSyncEntry(
                id=e["id"],
                normalized_path=e["normalized_path"],
                previous_status=e["previous_status"],
                new_status=e["new_status"],
                reason=e["reason"],
            )
            for e in summary["entries"]
        ],
    )


class SourceOfTruthCandidateItem(BaseModel):
    normalized_path: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)
    content_sha256: str | None = Field(default=None, max_length=64)
    type: str | None = Field(default=None, max_length=50)
    mtime: str | None = Field(default=None, max_length=64)
    discovery_timestamp: str | None = Field(default=None, max_length=64)
    sensitive: bool = False
    oversized: bool = False
    binary: bool = False


class SourceOfTruthDiscoverCandidatesRequest(BaseModel):
    candidates: list[SourceOfTruthCandidateItem]


class SourceOfTruthCandidateResponse(BaseModel):
    id: int
    project_id: int
    device_id: int
    user_id: int
    normalized_path: str
    size: int
    content_sha256: str | None
    file_type: str | None
    mtime: str | None
    discovery_timestamp: str
    sensitive: bool
    oversized: bool
    binary: bool
    status: str
    expires_at: str | None
    created_at: str


def _shape_sot_candidate(entry: SourceOfTruthCandidate) -> dict:
    return {
        "id": entry.id,
        "project_id": entry.project_id,
        "device_id": entry.device_id,
        "user_id": entry.user_id,
        "normalized_path": entry.normalized_path,
        "size": entry.size,
        "content_sha256": entry.content_sha256,
        "file_type": entry.file_type,
        "mtime": entry.mtime,
        "discovery_timestamp": entry.discovery_timestamp,
        "sensitive": entry.sensitive,
        "oversized": entry.oversized,
        "binary": entry.binary,
        "status": entry.status,
        "expires_at": (
            entry.expires_at.isoformat() if entry.expires_at else None
        ),
        "created_at": entry.created_at.isoformat(),
    }


@router.post(
    "/{project_id}/source-of-truth/discover-candidates",
    response_model=list[SourceOfTruthCandidateResponse],
    status_code=201,
)
async def report_discovered_candidates(
    project_id: int,
    payload: SourceOfTruthDiscoverCandidatesRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Report candidate files discovered in an authorized local project.

    Device-authenticated. The backend validates the reported paths and
    stores them as short-lived, non-authoritative candidates. They become
    authoritative only through explicit owner approval.
    """
    try:
        entries = await verification_service.report_discovered_candidates(
            db,
            project_id=project_id,
            user_id=device.user_id,
            device_id=device.id,
            candidates=[
                item.model_dump() for item in payload.candidates
            ],
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return [_shape_sot_candidate(e) for e in entries]


@router.get(
    "/{project_id}/source-of-truth/discover-candidates",
    response_model=list[SourceOfTruthCandidateResponse],
)
async def list_discovered_candidates(
    project_id: int,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """List discovered (non-authoritative) candidates for a project."""
    entries = await verification_service.list_discovered_candidates(
        db,
        project_id=project_id,
        user_id=device.user_id,
        device_id=device.id,
    )
    return [_shape_sot_candidate(e) for e in entries]


@router.post(
    "/{project_id}/source-of-truth/submit-verified",
    response_model=SourceOfTruthEntryResponse,
    status_code=201,
)
async def submit_source_of_truth_verified(
    project_id: int,
    payload: SourceOfTruthSubmitRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Submit file content for Source of Truth approval with verification.

    Device-authenticated. The backend independently recomputes SHA-256
    over the submitted content bytes and rejects the submission if it
    does not match the declared ``content_hash``. Sensitive files are
    rejected outright. The entry is created as ``pending`` and is not
    authoritative until explicitly approved.
    """
    import base64

    try:
        content_bytes = base64.b64decode(payload.content, validate=True)
    except (ValueError, Exception):
        raise HTTPException(
            status_code=400, detail="Content is not valid base64."
        ) from None
    try:
        entry = await verification_service.submit_source_of_truth_entry(
            db,
            project_id=project_id,
            user_id=device.user_id,
            file_path=payload.file_path,
            normalized_path=payload.normalized_path,
            scope=payload.scope,
            content_hash=payload.content_hash,
            content_snapshot=payload.content_snapshot,
            content=content_bytes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _shape_source_of_truth(entry)


@router.post(
    "/{project_id}/source-of-truth/sync-verified",
    response_model=SourceOfTruthSyncResponse,
)
async def sync_source_of_truth_verified(
    project_id: int,
    payload: SourceOfTruthSyncRequest,
    device=Depends(get_current_device),
    db: AsyncSession = Depends(get_database),
):
    """Synchronize current file hashes for change detection.

    Device-authenticated. Compares reported current hashes against
    approved Source of Truth versions. Only entries whose hash differs
    are marked ``review_required``. Missing files are recorded
    distinctly; unavailable files produce an explicit unknown result.
    """
    reported_hashes: dict[str, str] = {}
    reported_missing: list[str] = []
    reported_unavailable: list[str] = []
    for item in payload.items:
        if item.status == "missing":
            reported_missing.append(item.normalized_path)
        elif item.status == "unavailable":
            reported_unavailable.append(item.normalized_path)
        elif item.current_hash is not None:
            reported_hashes[item.normalized_path] = item.current_hash
    try:
        summary = await verification_service.sync_source_of_truth_change_detection(
            db,
            project_id=project_id,
            user_id=device.user_id,
            reported_hashes=reported_hashes,
            reported_missing=reported_missing,
            reported_unavailable=reported_unavailable,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return SourceOfTruthSyncResponse(
        approved_current=summary["approved_current"],
        review_required=summary["review_required"],
        missing=summary["missing"],
        unavailable=summary["unavailable"],
        not_reported=summary["not_reported"],
        entries=[
            SourceOfTruthSyncEntry(
                id=e["id"],
                normalized_path=e["normalized_path"],
                previous_status=e["previous_status"],
                new_status=e["new_status"],
                reason=e["reason"],
            )
            for e in summary["entries"]
        ],
    )
