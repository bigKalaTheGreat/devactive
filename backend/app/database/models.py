from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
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

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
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