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

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Index, String, Text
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

    # proposed | approved (approved == frozen, immutable)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="proposed", index=True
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

    is_mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    weight: Mapped[float | None] = mapped_column(Float, nullable=True)

    expected_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_required: Mapped[str | None] = mapped_column(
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
]
