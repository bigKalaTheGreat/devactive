"""Stage 1 verification models.

Three entities only:

* VerificationTask — the user's task and its objective/constraints.
* AcceptanceCriterion — one ground-truth requirement with provenance.
  Describes *what* must be achieved.
* VerificationCheck — one evaluable check under a criterion.
  Describes *how* the criterion can be evaluated. Checks are never
  executed in Stage 1.

Later stages (attempts, check results, memos, human reviews) reuse
``EngineeringExperience``/``ExperienceAttempt`` for execution history
and must not duplicate them here.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.database.models import Base


class VerificationTask(Base):
    """A task submitted for ground-truth verification."""

    __tablename__ = "verification_tasks"
    __table_args__ = (
        Index("ix_verification_tasks_user_id", "user_id"),
        Index("ix_verification_tasks_status", "status"),
        Index("ix_verification_tasks_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    conversation_id: Mapped[int | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    objective: Mapped[str | None] = mapped_column(Text, nullable=True)
    constraints: Mapped[str | None] = mapped_column(Text, nullable=True)
    original_request: Mapped[str | None] = mapped_column(Text, nullable=True)

    task_type: Mapped[str] = mapped_column(
        String(50), nullable=False, default="general"
    )

    # Stage 1 keeps a single lifecycle value. Later stages introduce
    # attempt/score/review states without redefining this column.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="draft", index=True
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


class AcceptanceCriterion(Base):
    """One ground-truth acceptance criterion with provenance.

    A criterion describes *what* must hold. Immutability rule: once
    ``status`` is ``approved`` (frozen), the row and its checks must
    not change. Enforced in the service layer, not the database.
    """

    __tablename__ = "acceptance_criteria"
    __table_args__ = (
        Index("ix_acceptance_criteria_task_id", "task_id"),
        Index("ix_acceptance_criteria_status", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    description: Mapped[str] = mapped_column(Text, nullable=False)

    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_ref: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )

    authority: Mapped[str] = mapped_column(String(20), nullable=False)

    is_mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    # proposed | approved | superseded. approved and superseded rows
    # are immutable; superseded rows are additionally excluded from
    # future runs in favor of their replacement.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="proposed", index=True
    )

    # Approval provenance (Stage 2.5B). NULL means the approval was
    # recorded before provenance existed (legacy) or the row was
    # never approved — never fabricate these values. The actor may
    # be the task owner (self-approval); that is recorded accurately
    # and is not represented as independent review.
    approved_by_user_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    approved_by_username: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approval_basis: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    # Supersede linkage (Stage 2.5B). Set only by the controlled
    # supersede operation; the original row is never rewritten.
    superseded_by_criterion_id: Mapped[int | None] = mapped_column(
        ForeignKey("acceptance_criteria.id", ondelete="SET NULL"),
        nullable=True,
    )
    superseded_by_user_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    superseded_by_username: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    superseded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    supersede_reason: Mapped[str | None] = mapped_column(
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


class VerificationCheck(Base):
    """One evaluable check under an acceptance criterion.

    A check describes *how* its criterion is evaluated. Stage 1 stores
    checks only; no execution, scoring, or evidence collection.
    """

    __tablename__ = "verification_checks"
    __table_args__ = (
        Index("ix_verification_checks_task_id", "task_id"),
        Index("ix_verification_checks_criterion_id", "criterion_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    criterion_id: Mapped[int] = mapped_column(
        ForeignKey("acceptance_criteria.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    description: Mapped[str] = mapped_column(Text, nullable=False)

    method: Mapped[str] = mapped_column(String(50), nullable=False)

    # Optional project-relative target the method evaluates, e.g. a
    # file path for file_diff/static_analysis. Interpretation depends
    # on the method; never an absolute path or shell command.
    target_ref: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )

    is_mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    weight: Mapped[float | None] = mapped_column(Float, nullable=True)

    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_required: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    # Approval provenance (Stage 2.5B). Stamped together with the
    # parent criterion by the explicit approval operation; NULL
    # means legacy or never approved. See AcceptanceCriterion.
    approved_by_user_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    approved_by_username: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    approved_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    approval_basis: Mapped[str | None] = mapped_column(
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


__all__ = [
    "VerificationTask",
    "AcceptanceCriterion",
    "VerificationCheck",
    "VerificationRun",
    "CheckResult",
    "RunChecklistSnapshot",
]


class VerificationRun(Base):
    """One evidence-linked evaluation pass over a task's checklist.

    The run id is the execution/attempt identifier: every rerun
    creates a new row and new check results, so previous evaluation
    evidence is never overwritten. No task-level decision or score is
    stored here; aggregation belongs to a later stage.
    """

    __tablename__ = "verification_runs"
    __table_args__ = (
        Index("ix_verification_runs_task_id", "task_id"),
        Index("ix_verification_runs_user_id", "user_id"),
        Index("ix_verification_runs_started_at", "started_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    project_root: Mapped[str] = mapped_column(
        String(1024), nullable=False
    )

    # Stage 2 runs evaluate synchronously; the column exists so later
    # stages can represent queued/running executions.
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="completed", index=True
    )

    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class CheckResult(Base):
    """The outcome of one check within one verification run.

    ``evidence`` is a structured JSON record describing what was
    observed (tool used, file/line references, short excerpts,
    validator output) and what it establishes. Rows are immutable
    history: reruns insert new rows under a new run id.
    """

    __tablename__ = "check_results"
    __table_args__ = (
        Index("ix_check_results_run_id", "run_id"),
        Index("ix_check_results_task_id", "task_id"),
        Index("ix_check_results_check_id", "check_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    run_id: Mapped[int] = mapped_column(
        ForeignKey("verification_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    criterion_id: Mapped[int] = mapped_column(
        ForeignKey("acceptance_criteria.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    check_id: Mapped[int] = mapped_column(
        ForeignKey("verification_checks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # pass | fail | blocked | needs_human_review
    status: Mapped[str] = mapped_column(String(30), nullable=False)

    message: Mapped[str | None] = mapped_column(Text, nullable=True)

    evidence: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class RunChecklistSnapshot(Base):
    """Immutable snapshot of the exact checklist a run evaluated.

    Written once, in the same transaction flow as run creation,
    before any check is evaluated. Updated checklist rows never touch
    existing snapshots: history is interpreted from the snapshot,
    never reconstructed from live relationships alone. There are no
    update or delete paths for snapshots.
    """

    __tablename__ = "run_checklist_snapshots"
    __table_args__ = (
        Index("ix_run_checklist_snapshots_run_id", "run_id", unique=True),
        Index("ix_run_checklist_snapshots_task_id", "task_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    run_id: Mapped[int] = mapped_column(
        ForeignKey("verification_runs.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    policy_version: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
