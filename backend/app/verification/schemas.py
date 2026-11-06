"""Pydantic schemas for Stage 1 verification foundation."""

from datetime import datetime

from pydantic import BaseModel, Field, model_validator


# -------------------------------------------------------------------
# Shared vocabularies (mirrored in service.py validation)
# -------------------------------------------------------------------

SOURCE_TYPES = (
    "user_requirement",
    "acceptance_criteria",
    "contract",
    "spec",
    "test",
    "documentation",
    "implementation_behavior",
    "agent_suggestion",
)

AUTHORITIES = ("authoritative", "supporting", "agent_proposed")

CRITERION_STATUSES = ("proposed", "approved")

CHECK_METHODS = (
    "test",
    "build",
    "static_analysis",
    "runtime_check",
    "api_check",
    "db_check",
    # Canonical name is "file_presence"; the pre-rename "file_diff"
    # alias is still accepted by the service for persisted rows.
    "file_presence",
    "human_judgment",
    "manual",
    "documentation_check",
)


# -------------------------------------------------------------------
# Create inputs
# -------------------------------------------------------------------


class CheckCreate(BaseModel):
    id: int | None = None
    description: str = Field(..., min_length=1)
    method: str = Field(..., max_length=50)
    target_ref: str | None = Field(default=None, max_length=512)
    is_mandatory: bool = True
    weight: float | None = Field(default=None, ge=0)
    expected_result: str | None = None
    evidence_required: str | None = None


class CriterionCreate(BaseModel):
    id: int | None = None
    description: str = Field(..., min_length=1)
    source_type: str = Field(..., max_length=50)
    source_ref: str | None = Field(default=None, max_length=512)
    authority: str = Field(default="supporting", max_length=20)
    is_mandatory: bool = True
    requirement_class: str | None = Field(default=None, max_length=50)
    weight: float | None = Field(default=None, ge=0)
    status: str = Field(default="proposed", max_length=20)
    checks: list[CheckCreate] = Field(default_factory=list)


class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    objective: str | None = None
    constraints: str | None = None
    original_request: str | None = None
    task_type: str = Field(default="general", max_length=50)
    conversation_id: int | None = None
    criteria: list[CriterionCreate] = Field(default_factory=list)


class CheckUpsert(BaseModel):
    """One check within a checklist upsert.

    Carrying an ``id`` updates the existing check (partial fields
    allowed). Without an ``id`` a new check is created and
    ``description``/``method`` are required.
    """

    id: int | None = None
    description: str | None = Field(default=None, min_length=1)
    method: str | None = Field(default=None, max_length=50)
    target_ref: str | None = Field(default=None, max_length=512)
    is_mandatory: bool | None = None
    weight: float | None = Field(default=None, ge=0)
    expected_result: str | None = None
    evidence_required: str | None = None

    @model_validator(mode="after")
    def _require_create_fields(self):
        if self.id is None:
            missing = [
                name
                for name, value in (
                    ("description", self.description),
                    ("method", self.method),
                )
                if not value
            ]
            if missing:
                raise ValueError(
                    "New checks (no id provided) require: "
                    + ", ".join(missing)
                    + "."
                )
        return self


class CriterionUpsert(BaseModel):
    """One criterion within a checklist upsert.

    Carrying an ``id`` updates the existing criterion (partial fields
    allowed). Without an ``id`` a new criterion is created and
    ``description``/``source_type`` are required.
    """

    id: int | None = None
    description: str | None = Field(default=None, min_length=1)
    source_type: str | None = Field(default=None, max_length=50)
    source_ref: str | None = Field(default=None, max_length=512)
    authority: str | None = Field(default=None, max_length=20)
    is_mandatory: bool | None = None
    requirement_class: str | None = Field(default=None, max_length=50)
    weight: float | None = Field(default=None, ge=0)
    status: str | None = Field(default=None, max_length=20)
    checks: list[CheckUpsert] = Field(default_factory=list)

    @model_validator(mode="after")
    def _require_create_fields(self):
        if self.id is None:
            missing = [
                name
                for name, value in (
                    ("description", self.description),
                    ("source_type", self.source_type),
                )
                if not value
            ]
            if missing:
                raise ValueError(
                    "New criteria (no id provided) require: "
                    + ", ".join(missing)
                    + "."
                )
        return self


class ChecklistUpsert(BaseModel):
    """Persist or update the generated checklist for a task.

    Items carrying an ``id`` update the existing row (only when it
    belongs to this task and is not frozen). Items without an ``id``
    are created. Nothing is deleted by omission in Stage 1.
    """

    criteria: list[CriterionUpsert] = Field(..., min_length=1)


# -------------------------------------------------------------------
# Responses
# -------------------------------------------------------------------


class CheckResponse(BaseModel):
    id: int
    task_id: int
    criterion_id: int
    description: str
    method: str
    target_ref: str | None
    is_mandatory: bool
    weight: float | None
    expected_result: str | None
    evidence_required: str | None
    approved_by_user_id: int | None = None
    approved_by_username: str | None = None
    approved_at: datetime | None = None
    approval_basis: str | None = None
    provenance_complete: bool = False
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class CriterionResponse(BaseModel):
    id: int
    task_id: int
    description: str
    source_type: str
    source_ref: str | None
    authority: str
    is_mandatory: bool
    requirement_class: str | None = None
    weight: float | None = None
    status: str
    approved_by_user_id: int | None = None
    approved_by_username: str | None = None
    approved_at: datetime | None = None
    approval_basis: str | None = None
    provenance_complete: bool = False
    independent_review: bool = False
    superseded_by_criterion_id: int | None = None
    superseded_by_user_id: int | None = None
    superseded_by_username: str | None = None
    superseded_at: datetime | None = None
    supersede_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    checks: list[CheckResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class ApproveCriterionRequest(BaseModel):
    """Explicitly approve a proposed criterion and its checks."""

    basis: str = Field(..., min_length=1, max_length=2000)


class SupersedeCriterionRequest(BaseModel):
    """Replace an approved criterion while preserving history."""

    replacement: CriterionCreate
    reason: str = Field(..., min_length=1, max_length=2000)


class TaskResponse(BaseModel):
    id: int
    user_id: int
    conversation_id: int | None
    title: str
    objective: str | None
    constraints: str | None
    original_request: str | None
    task_type: str
    status: str
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class TaskDetailResponse(TaskResponse):
    criteria: list[CriterionResponse] = Field(default_factory=list)


# -------------------------------------------------------------------
# Runs (Stage 2)
# -------------------------------------------------------------------


class RunCreate(BaseModel):
    """Start a verification run over a task's checklist.

    ``project_root`` is the directory the checks are evaluated
    against. When omitted, the runner uses the server's working
    directory. Only existing directories are accepted.
    """

    project_root: str | None = Field(default=None, max_length=1024)


class CheckResultResponse(BaseModel):
    id: int
    run_id: int
    task_id: int
    criterion_id: int
    check_id: int
    status: str
    message: str | None
    evidence: dict | None
    evaluated_at: datetime

    model_config = {"from_attributes": True}


class RunResponse(BaseModel):
    id: int
    task_id: int
    user_id: int
    project_root: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    total_checks: int = 0
    passed_checks: int = 0
    failed_checks: int = 0
    blocked_checks: int = 0
    needs_human_review_checks: int = 0

    model_config = {"from_attributes": True}


class ChecklistSnapshotResponse(BaseModel):
    id: int
    run_id: int
    task_id: int
    policy_version: str
    snapshot: dict
    created_at: datetime

    model_config = {"from_attributes": True}


# -------------------------------------------------------------------
# Evaluations (Stage 3C/3D)
# -------------------------------------------------------------------


class EvaluationCreate(BaseModel):
    """Request an evaluation of a run under a registered policy.

    ``policy_version`` is optional; when omitted the documented
    default registered policy is used. Only registered immutable
    policy versions are accepted — thresholds, weights, and rules
    are never client-editable.
    """

    policy_version: str | None = Field(default=None, max_length=50)


class CriterionEvaluationResponse(BaseModel):
    id: int
    evaluation_id: int
    task_id: int
    criterion_id: int
    snapshot_definition: dict
    requirement_class_used: str
    outcome: str
    mandatory: bool
    weight_used: float | None
    independent_review: bool
    supporting_check_ids: list[int] | None
    contradictory_check_ids: list[int] | None
    evidence_refs: list[dict] | None
    reason: str | None

    model_config = {"from_attributes": True}


class EvaluationResponse(BaseModel):
    id: int
    task_id: int
    run_id: int
    snapshot_id: int
    policy_version: str
    policy_snapshot: dict
    decision: str | None
    decision_reason: str | None
    score: float | None
    coverage: float | None
    coverage_counts: dict | None
    excluded_criteria: list[dict] | None
    mandatory_summary: dict | None
    evaluated_at: datetime

    model_config = {"from_attributes": True}


class EvaluationDetailResponse(EvaluationResponse):
    criterion_evaluations: list[CriterionEvaluationResponse] = (
        Field(default_factory=list)
    )


class RunDetailResponse(RunResponse):
    results: list[CheckResultResponse] = Field(default_factory=list)
    snapshot: ChecklistSnapshotResponse | None = None
    snapshot_available: bool = False
