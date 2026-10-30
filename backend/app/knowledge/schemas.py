"""Pydantic schemas for Phase 1 knowledge."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# -------------------------------------------------------------------
# Common
# -------------------------------------------------------------------


class ExperienceCreate(BaseModel):
    project_name: str | None = None
    repository_url: str | None = None
    branch: str | None = None
    commit_hash: str | None = None
    project_root: str | None = None
    task_type: str = Field(default="general", max_length=50)
    title: str = Field(..., max_length=500)
    description: str | None = None
    technologies: list[str] | None = None
    languages: list[str] | None = None
    frameworks: list[str] | None = None
    investigation_summary: str | None = None
    root_cause: str | None = None
    proposed_solution: str | None = None
    implementation_details: str | None = None
    files_affected: list[str] | None = None
    commands_executed: list[str] | None = None
    tests_results: dict | None = None
    validation_results: dict | None = None
    evidence: dict | None = None
    conversation_id: int | None = None


class ExperienceUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    description: str | None = None
    project_name: str | None = None
    repository_url: str | None = None
    branch: str | None = None
    commit_hash: str | None = None
    project_root: str | None = None
    task_type: str | None = Field(default=None, max_length=50)
    technologies: list[str] | None = None
    languages: list[str] | None = None
    frameworks: list[str] | None = None
    investigation_summary: str | None = None
    root_cause: str | None = None
    proposed_solution: str | None = None
    implementation_details: str | None = None
    files_affected: list[str] | None = None
    commands_executed: list[str] | None = None
    tests_results: dict | None = None
    validation_results: dict | None = None
    evidence: dict | None = None


class ExperienceStatusUpdate(BaseModel):
    status: str = Field(..., description="Target status")
    evidence: dict | None = None
    verified_at: datetime | None = None


class ExperienceResponse(BaseModel):
    id: int
    user_id: int | None
    conversation_id: int | None
    project_name: str | None
    repository_url: str | None
    branch: str | None
    commit_hash: str | None
    project_root: str | None
    task_type: str
    title: str
    description: str | None
    technologies: list[str] | None
    languages: list[str] | None
    frameworks: list[str] | None
    investigation_summary: str | None
    root_cause: str | None
    proposed_solution: str | None
    implementation_details: str | None
    files_affected: list[str] | None
    commands_executed: list[str] | None
    tests_results: dict | None
    validation_results: dict | None
    evidence: dict | None
    status: str
    attempts_count: int
    created_at: datetime
    updated_at: datetime
    verified_at: datetime | None

    model_config = {"from_attributes": True}


class AttemptCreate(BaseModel):
    description: str | None = None
    outcome: str = Field(default="attempted", max_length=20)
    details: dict | None = None
    files_changed: list[str] | None = None
    commands: list[str] | None = None
    evidence: dict | None = None


class AttemptResponse(BaseModel):
    id: int
    experience_id: int
    attempt_number: int
    description: str | None
    outcome: str
    details: dict | None
    files_changed: list[str] | None
    commands: list[str] | None
    evidence: dict | None
    created_at: datetime

    model_config = {"from_attributes": True}


# -------------------------------------------------------------------
# Knowledge
# -------------------------------------------------------------------


class KnowledgeCreate(BaseModel):
    title: str = Field(..., max_length=500)
    category: str = Field(..., max_length=50)
    summary: str | None = None
    description: str | None = None
    problem_pattern: str | None = None
    solution_pattern: str | None = None
    technologies: list[str] | None = None
    languages: list[str] | None = None
    frameworks: list[str] | None = None
    code_example: str | None = None
    evidence: dict | None = None
    source_experience_id: int | None = None
    verification_criteria: str | None = None
    tags: list[str] | None = None


class KnowledgeUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    category: str | None = Field(default=None, max_length=50)
    summary: str | None = None
    description: str | None = None
    problem_pattern: str | None = None
    solution_pattern: str | None = None
    technologies: list[str] | None = None
    languages: list[str] | None = None
    frameworks: list[str] | None = None
    code_example: str | None = None
    evidence: dict | None = None
    verification_criteria: str | None = None
    tags: list[str] | None = None
    is_active: bool | None = None


class KnowledgeStatusUpdate(BaseModel):
    status: str = Field(..., description="Target status")
    evidence: dict | None = None


class KnowledgeResponse(BaseModel):
    id: int
    title: str
    category: str
    summary: str | None
    description: str | None
    problem_pattern: str | None
    solution_pattern: str | None
    technologies: list[str] | None
    languages: list[str] | None
    frameworks: list[str] | None
    code_example: str | None
    evidence: dict | None
    source_experience_id: int | None
    status: str
    verification_criteria: str | None
    tags: list[str] | None
    usage_count: int
    created_by_user_id: int | None
    created_at: datetime
    updated_at: datetime
    verified_at: datetime | None
    is_active: bool

    model_config = {"from_attributes": True}
