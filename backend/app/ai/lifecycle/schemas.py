"""Pydantic schemas for the Agent Console lifecycle API."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# -------------------------------------------------------------------
# Task submission
# -------------------------------------------------------------------


class ConsoleCriterionCreate(BaseModel):
    description: str = Field(..., min_length=1)
    source_type: str = Field(..., max_length=50)
    source_ref: str | None = Field(default=None, max_length=512)
    authority: str = Field(default="authoritative", max_length=20)
    is_mandatory: bool = True
    requirement_class: str | None = Field(default=None, max_length=50)
    weight: float | None = Field(default=None, ge=0)
    checks: list[dict] = Field(default_factory=list)


class AgentTaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=500)
    description: str | None = None
    project_root: str = Field(..., min_length=1, max_length=1024)
    requirements: list[ConsoleCriterionCreate] = Field(..., min_length=1)
    constraints: str | None = None
    expected_deliverables: str | None = None
    # When set, the task executes on a connected CLI device that owns an
    # active, owner-authorized managed project. The project_root is that
    # project's opaque client-reported local_path label: the cloud never
    # resolves or existence-checks it and never validates it against
    # VERIFICATION_PROJECT_ROOTS.
    managed_project_id: int | None = None


# -------------------------------------------------------------------
# Execution / correction inputs
# -------------------------------------------------------------------


class AttemptCreate(BaseModel):
    kind: str = Field(default="initial", max_length=20)
    instruction: str | None = Field(default=None, max_length=8000)
    timeout_s: float | None = Field(default=None, gt=0, le=3600)


class CorrectionCreate(BaseModel):
    instruction: str | None = Field(default=None, max_length=8000)
    max_attempts: int | None = Field(default=None, ge=1, le=20)
    # Zero is allowed and meaningful: no execution budget remains,
    # so correction stops immediately as budget_exhausted.
    budget_s: float | None = Field(default=None, ge=0, le=86400)


class ReviewRequestCreate(BaseModel):
    evaluation_id: int | None = None
    comment: str | None = Field(default=None, max_length=4000)


class ReviewDecision(BaseModel):
    decision: str = Field(..., max_length=30)
    comment: str | None = Field(default=None, max_length=4000)
    # When approving an execution proposal, the client submits the
    # fingerprints it reviewed so the backend can bind the approval to
    # the exact proposal state and reject stale submissions.
    plan_digest: str | None = Field(default=None, max_length=64)
    proposal_digest: str | None = Field(default=None, max_length=64)
    source_state_fingerprint: str | None = Field(
        default=None, max_length=64
    )


class ProposalReviewSubmit(BaseModel):
    """Submit an execution proposal for human review.

    The proposal payload is stored verbatim so a reviewer can inspect
    the exact proposal before approving it. Canonical digests are
    computed server-side and bound to the review.
    """

    correction_run_id: int | None = None
    proposal: dict[str, Any] = Field(default_factory=dict)


# -------------------------------------------------------------------
# Responses
# -------------------------------------------------------------------


class AttemptResponse(BaseModel):
    id: int
    experience_id: int
    attempt_number: int
    attempt_kind: str
    outcome: str
    description: str | None
    files_changed: list[str] | None
    error_summary: str | None
    tool_operations_count: int
    started_at: datetime | None
    finished_at: datetime | None
    verification_run_id: int | None
    evaluation_id: int | None
    created_at: datetime

    model_config = {"from_attributes": True}


class MemoResponse(BaseModel):
    id: int
    attempt_id: int
    experience_id: int
    task_title: str | None
    investigation_summary: str | None
    plan_summary: str | None
    requirements_addressed: list | None
    implementation_performed: str | None
    files_created: list | None
    files_modified: list | None
    files_deleted: list | None
    tests_executed: list | None
    test_results: dict | None
    errors: list | None
    known_limitations: str | None
    outstanding_issues: list | None
    verification_summary: dict | None
    recommended_next_actions: list | None
    generated_by: str
    memo_generation_error: str | None
    created_at: datetime

    model_config = {"from_attributes": True}


class CorrectionResponse(BaseModel):
    id: int
    experience_id: int
    parent_attempt_id: int | None
    correction_attempt_id: int | None
    evaluation_id: int | None
    retry_number: int
    correction_plan: dict | None
    stop_reason: str
    detail: str | None
    created_at: datetime
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class ReviewResponse(BaseModel):
    id: int
    experience_id: int
    evaluation_id: int | None
    requested_by_user_id: int
    reviewer_user_id: int | None
    status: str
    decision: str | None
    comment: str | None
    evidence_refs: dict | list | None
    created_at: datetime
    decided_at: datetime | None

    model_config = {"from_attributes": True}


class PendingReviewResponse(BaseModel):
    id: int
    task_title: str | None
    evaluation_decision: str | None
    evaluation_score: float | None
    evaluation_coverage: float | None
    comment: str | None
    created_at: datetime


class AgentTaskResponse(BaseModel):
    id: int
    user_id: int | None
    title: str
    description: str | None
    project_root: str | None
    verification_task_id: int | None
    status: str
    attempts_count: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
