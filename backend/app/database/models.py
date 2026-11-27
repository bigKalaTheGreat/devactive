from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        index=True,
        nullable=False,
    )

    username: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
    )

    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # normal or vip
    user_type: Mapped[str] = mapped_column(
        String(20),
        default="normal",
        nullable=False,
    )

    # True when the user has an active VIP status
    is_vip: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    # Will later be controlled by the payment system
    vip_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Email verification (Stage 2). Existing rows are backfilled as
    # verified by migration; new rows default to unverified.
    email_verified: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        nullable=False,
    )

    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Incremented after a successful password reset so existing JWTs can
    # be rejected in a later stage. No invalidation logic in Stage 2.
    auth_version: Mapped[int] = mapped_column(
        Integer,
        default=1,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class EmailAuthToken(Base):
    """Single-use email verification or password-reset token (Stage 2).

    Only the token hash is stored. Raw tokens live in email links
    (URL fragment) and are submitted through POST JSON; they are never
    stored or logged.
    """

    __tablename__ = "email_auth_tokens"
    __table_args__ = (
        Index("ix_email_auth_tokens_user_purpose", "user_id", "purpose"),
        Index("ix_email_auth_tokens_created_at", "created_at"),
        Index("ix_email_auth_tokens_expires_at", "expires_at"),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # email_verification or password_reset
    purpose: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    token_hash: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    consumed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )

    # Verification attempts against this token; supports the approved
    # PostgreSQL-backed rate-limit records in later stages.
    attempt_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    last_attempt_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class AuthRateLimit(Base):
    """PostgreSQL-backed rate-limit bucket (Stage 4).

    The bucket key is a SHA-256 hash of the scope and identifier (for
    example a client IP); raw IPs are never stored. Buckets are shared
    across backend workers, unlike the former process-local counters.
    """

    __tablename__ = "email_auth_rate_limits"
    __table_args__ = (
        Index("ix_auth_rate_limits_window", "window_started_at"),
    )

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    bucket_hash: Mapped[str] = mapped_column(
        String(128),
        unique=True,
        nullable=False,
    )

    # Rate-limit scope, for example "auth_ip".
    scope: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    window_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )

    attempt_count: Mapped[int] = mapped_column(
        Integer,
        default=0,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    title: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    # Long-term compressed memory of the conversation.
    summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    # ID of the last message included in the summary.
    # This prevents us from summarizing the same messages repeatedly.
    summary_message_id: Mapped[int | None] = mapped_column(
        ForeignKey("messages.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class AnalyzerSession(Base):
    """A single analyzer run (analysis or assistance), owned by a user.

    Kept separate from Conversation/Message so analyzer workspaces do
    not pollute the chat orchestrator's schema. History is retained
    indefinitely (no automatic deletion limit).
    """

    __tablename__ = "analyzer_sessions"
    __table_args__ = (
        Index("ix_analyzer_sessions_user_id", "user_id"),
        Index("ix_analyzer_sessions_parent_session_id", "parent_session_id"),
        Index("ix_analyzer_sessions_created_at", "created_at"),
        Index("ix_analyzer_sessions_inference_source", "inference_source"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    engine: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # "backend" | "firebase"
    title: Mapped[str | None] = mapped_column(String(255), nullable=True)

    code: Mapped[str] = mapped_column(Text, nullable=False)
    language: Mapped[str] = mapped_column(String(50), nullable=False)
    instruction: Mapped[str] = mapped_column(Text, nullable=False)

    result: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str | None] = mapped_column(String(100), nullable=True)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Genuine Firebase inference source: ON_DEVICE, IN_CLOUD, or UNCONFIRMED.
    # Null for backend-engine sessions.
    inference_source: Mapped[str | None] = mapped_column(
        String(20), nullable=True
    )

    # Links a follow-up / correction session to the session it responds to.
    parent_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("analyzer_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


# -------------------------------------------------------------------
# Phase 1 — Persistent Engineering Knowledge
# -------------------------------------------------------------------
# Two distinct concepts:
#   * EngineeringExperience — task-specific, evidence-rich record of
#     what was attempted, how it was validated, and what succeeded/failed.
#   * ReusableKnowledge — curated, verified lesson that can be reused
#     across projects. Never auto-created from AI output; requires evidence.


class EngineeringExperience(Base):
    """Task-specific engineering experience."""

    __tablename__ = "engineering_experiences"
    __table_args__ = (
        Index("ix_experiences_user_id", "user_id"),
        Index("ix_experiences_conversation_id", "conversation_id"),
        Index("ix_experiences_status", "status"),
        Index("ix_experiences_project_name", "project_name"),
        Index("ix_experiences_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    # Ownership (nullable for system-wide experiences)
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Project / repository context
    project_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    repository_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    branch: Mapped[str | None] = mapped_column(String(255), nullable=True)
    commit_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    project_root: Mapped[str | None] = mapped_column(String(512), nullable=True)

    # Task description
    task_type: Mapped[str] = mapped_column(String(50), nullable=False, default="general")
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Agent Console linkage: the verification task carrying this
    # experience's approved requirements (nullable; set when the
    # lifecycle creates verification ground truth for the task).
    verification_task_id: Mapped[int | None] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Agent Console lifecycle bundles (structured, task-scoped).
    investigation: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )
    plan: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Technologies involved (JSON arrays)
    technologies: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    languages: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    frameworks: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    # Engineering work
    investigation_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    proposed_solution: Mapped[str | None] = mapped_column(Text, nullable=True)
    implementation_details: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Artefacts (JSON)
    files_affected: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    commands_executed: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    tests_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    validation_results: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Lifecycle — must never auto-promote to verified
    # Valid: proposed → attempted → validated → verified
    #        proposed/attempted → failed → rejected
    #        any → rejected
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="proposed", index=True
    )

    attempts_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class ExperienceAttempt(Base):
    """Single attempt record linked to an experience."""

    __tablename__ = "experience_attempts"
    __table_args__ = (
        Index("ix_attempts_experience_id", "experience_id"),
        Index("ix_attempts_created_at", "created_at"),
        UniqueConstraint(
            "experience_id",
            "attempt_number",
            name="uq_attempts_experience_number",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    experience_id: Mapped[int] = mapped_column(
        ForeignKey("engineering_experiences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False)

    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    # failed | success | attempted
    outcome: Mapped[str] = mapped_column(String(20), nullable=False, default="attempted")

    # Agent Console lifecycle metadata. initial = first execution,
    # correction = evidence-driven retry. Verification links point at
    # the run/evaluation this attempt was checked against, if any.
    attempt_kind: Mapped[str] = mapped_column(
        String(20), nullable=False, default="initial"
    )
    verification_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("verification_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    evaluation_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    tool_operations_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    error_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    details: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    files_changed: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    commands: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ReusableKnowledge(Base):
    """Curated, reusable engineering lesson."""

    __tablename__ = "reusable_knowledge"
    __table_args__ = (
        Index("ix_knowledge_status", "status"),
        Index("ix_knowledge_category", "category"),
        Index("ix_knowledge_created_at", "created_at"),
        Index("ix_knowledge_created_by", "created_by_user_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    category: Mapped[str] = mapped_column(String(50), nullable=False)

    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)

    problem_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)
    solution_pattern: Mapped[str | None] = mapped_column(Text, nullable=True)

    technologies: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    languages: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    frameworks: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    code_example: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    # Provenance — which experience produced this knowledge (optional)
    source_experience_id: Mapped[int | None] = mapped_column(
        ForeignKey("engineering_experiences.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Lifecycle — subset of experience states; verified requires evidence
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="proposed", index=True
    )

    verification_criteria: Mapped[str | None] = mapped_column(Text, nullable=True)

    tags: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    usage_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class WorkMemo(Base):
    """Immutable structured summary of one execution attempt.

    Facts are sourced from the persisted attempt, tool results, and
    verification evaluation. Rows are never updated: a revised memo
    is a new row. The latest memo per attempt is the highest id.
    """

    __tablename__ = "work_memos"
    __table_args__ = (
        Index("ix_work_memos_attempt_id", "attempt_id"),
        Index("ix_work_memos_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("experience_attempts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    experience_id: Mapped[int] = mapped_column(
        ForeignKey("engineering_experiences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    task_title: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    investigation_summary: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    plan_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    requirements_addressed: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    implementation_performed: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    files_created: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    files_modified: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    files_deleted: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    tests_executed: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    test_results: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )
    errors: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    known_limitations: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    outstanding_issues: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    # Snapshot of the linked evaluation's decision/score/coverage at
    # memo time — a copy, never a live reinterpretation.
    verification_summary: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )
    recommended_next_actions: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    # llm = organized by AIService from recorded facts; fallback =
    # deterministic rendering when generation fails. Never invented.
    generated_by: Mapped[str] = mapped_column(
        String(20), nullable=False, default="llm"
    )
    memo_generation_error: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class HumanReview(Base):
    """Append-only human review of a verification evaluation.

    The reviewer must differ from the requester (enforced in the
    service layer). A review references evaluation evidence but never
    rewrites it; machine decisions stay untouched.
    """

    __tablename__ = "human_reviews"
    __table_args__ = (
        Index("ix_human_reviews_experience_id", "experience_id"),
        Index("ix_human_reviews_evaluation_id", "evaluation_id"),
        Index("ix_human_reviews_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    experience_id: Mapped[int] = mapped_column(
        ForeignKey("engineering_experiences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    evaluation_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    requested_by_user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    reviewer_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    # pending | approved | rejected | corrections_requested
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="pending", index=True
    )
    # Terminal decisions: approved | rejected | corrections_requested.
    decision: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_refs: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    decided_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class Device(Base):
    """A user-owned computer registered for future CLI management.

    Identity is server-assigned (``device_uuid``); a client-supplied
    identifier is never proof of identity. The raw device secret is
    returned once at registration and only its SHA-256 hash is
    stored. Devices are revoked, never deleted, so project
    provenance survives.
    """

    __tablename__ = "devices"
    __table_args__ = (
        Index("ix_devices_user_id", "user_id"),
        Index("ix_devices_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Server-assigned stable identifier (uuid4 hex).
    device_uuid: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )

    # Self-reported OS/platform and hostname labels only.
    platform: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    hostname_label: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )

    # SHA-256 hex of the device secret. The raw secret is never
    # stored, logged, or returned after registration.
    credential_hash: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False
    )
    credential_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )

    # active | revoked
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="active", index=True
    )

    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ManagedProject(Base):
    """Project metadata reported by a registered device.

    Metadata only: ``local_path`` is an opaque client-reported
    label. The cloud MUST NOT resolve it, check its existence, or
    apply VERIFICATION_PROJECT_ROOTS to it. Local validation is a
    future CLI responsibility. Discovery never authorizes: new rows
    are ``discovered`` and only explicit owner authorization flips
    them to ``authorized``.
    """

    __tablename__ = "managed_projects"
    __table_args__ = (
        Index("ix_managed_projects_user_id", "user_id"),
        Index("ix_managed_projects_device_id", "device_id"),
        Index("ix_managed_projects_status", "status"),
        UniqueConstraint(
            "device_id",
            "local_path",
            name="uq_managed_projects_device_path",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Opaque client-reported path label (may be Windows-style or
    # point nowhere on the cloud host). Stripped of surrounding
    # whitespace and trailing separators only — never resolved.
    local_path: Mapped[str] = mapped_column(
        String(1024), nullable=False
    )

    technologies: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    markers: Mapped[list | None] = mapped_column(JSONB, nullable=True)

    # discovered | authorized | revoked
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="discovered", index=True
    )

    authorized_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ProjectAuthorization(Base):
    """Append-only authorization history for a managed project.

    Each explicit owner grant or revocation is a new row; rows are
    never updated. Current validity is derived from the latest row
    and mirrored on ``ManagedProject.status`` for cheap reads.
    """

    __tablename__ = "project_authorizations"
    __table_args__ = (
        Index("ix_project_authorizations_project_id", "project_id"),
        Index(
            "ix_project_authorizations_created_at", "created_at"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    project_id: Mapped[int] = mapped_column(
        ForeignKey("managed_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # granted | revoked
    action: Mapped[str] = mapped_column(
        String(20), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class TaskDelivery(Base):
    """Delivery of an owned task to the device of its project.

    Links an ``EngineeringExperience`` (the console task) to the
    authorized ``ManagedProject`` (and hence device) it should run
    on. Polling only — this stage never executes. Status flow:
    pending -> claimed -> delivered, with cancelled/expired as
    terminal states. Claims are applied atomically (see service).
    """

    __tablename__ = "task_deliveries"
    __table_args__ = (
        Index("ix_task_deliveries_device_status", "device_id", "status"),
        Index("ix_task_deliveries_experience_id", "experience_id"),
        Index("ix_task_deliveries_status", "status"),
        # Defense-in-depth: at most one live (pending/claimed) row per
        # task/project pair. The service pre-check reports duplicates
        # first; this index closes the concurrent-insert race.
        Index(
            "uq_task_deliveries_live_pair",
            "experience_id",
            "managed_project_id",
            unique=True,
            postgresql_where=text(
                "status IN ('pending', 'claimed')"
            ),
            sqlite_where=text("status IN ('pending', 'claimed')"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    experience_id: Mapped[int] = mapped_column(
        ForeignKey("engineering_experiences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    managed_project_id: Mapped[int] = mapped_column(
        ForeignKey("managed_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # pending | claimed | delivered | cancelled | expired
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )

    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    claim_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    cancel_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class ExecutionReport(Base):
    """Local execution outcome reported by a device (Stage 3.6C).

    A claim about what the CLI did locally — never verification
    proof. One delivery may have many reports (history is
    preserved); retries share an ``idempotency_key`` scoped to the
    delivery. Only redacted metadata is stored: summaries, bounded
    output excerpts, and changed-file names. Secrets, credentials,
    and environment variables must never reach this table.
    """

    __tablename__ = "execution_reports"
    __table_args__ = (
        Index("ix_execution_reports_delivery_id", "delivery_id"),
        Index(
            "ix_execution_reports_project_id", "managed_project_id"
        ),
        Index("ix_execution_reports_device_id", "device_id"),
        UniqueConstraint(
            "delivery_id",
            "idempotency_key",
            name="uq_execution_reports_delivery_key",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    delivery_id: Mapped[int] = mapped_column(
        ForeignKey("task_deliveries.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    managed_project_id: Mapped[int] = mapped_column(
        ForeignKey("managed_projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    device_id: Mapped[int] = mapped_column(
        ForeignKey("devices.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # completed | failed | cancelled | interrupted
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, index=True
    )

    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    exit_code: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    duration_s: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_files: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    output_excerpt: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    failure_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    idempotency_key: Mapped[str] = mapped_column(
        String(64), nullable=False
    )

    # Optional device-reported structured investigation findings
    # (Stage 3.6I). Device-reported evidence, never verification
    # proof. Backward compatible: NULL for reports submitted before
    # this column existed or by clients that do not send findings.
    findings: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class CorrectionRun(Base):
    """One bounded correction cycle within an agent task lifecycle.

    Links the parent attempt to its correction attempt, records the
    evidence-driven plan and the terminal stop reason. Attempt rows
    carry the execution history; this row carries the loop control.
    """

    __tablename__ = "correction_runs"
    __table_args__ = (
        Index("ix_correction_runs_experience_id", "experience_id"),
        Index(
            "ix_correction_runs_parent_attempt_id",
            "parent_attempt_id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    experience_id: Mapped[int] = mapped_column(
        ForeignKey("engineering_experiences.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Nullable only for precondition stops (no attempt to correct
    # yet); real cycles always reference the corrected attempt.
    parent_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("experience_attempts.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    correction_attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("experience_attempts.id", ondelete="SET NULL"),
        nullable=True,
    )
    evaluation_id: Mapped[int | None] = mapped_column(
        ForeignKey("evaluations.id", ondelete="SET NULL"),
        nullable=True,
    )

    retry_number: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    correction_plan: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )
    # Terminal stop reasons: verified | retry_limit_reached |
    # budget_exhausted | human_review_required | cannot_proceed |
    # execution_failed | in_progress.
    stop_reason: Mapped[str] = mapped_column(
        String(40), nullable=False, default="in_progress"
    )
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )