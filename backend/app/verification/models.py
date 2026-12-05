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

    # Requirement classification (Stage 3B). One of the policy-owned
    # REQUIREMENT_TAXONOMY values; NULL means unclassified. Set while
    # the criterion is proposed, immutable after approval, and
    # mandatory before approval. Legacy approved rows keep NULL and
    # are excluded from authoritative evaluation — never backfilled.
    requirement_class: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )

    # Criterion-level weight for future scoring (Stage 3C). NULL means
    # the evaluation-policy default; zero is allowed; negative values
    # are rejected. Frozen after approval. Independent of check-level
    # weights, which never influence criterion standing.
    weight: Mapped[float | None] = mapped_column(Float, nullable=True)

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
    "Evaluation",
    "CriterionEvaluation",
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

    # Evidence provenance: ``backend_observed`` = independently evaluated
    # by the trusted Verification Engine runner; ``device_submitted`` =
    # an untrusted claim from the connected CLI/device; ``None`` =
    # legacy (pre-provenance). Device-submitted results can never
    # establish an independent PASS.
    source: Mapped[str | None] = mapped_column(
        String(30), nullable=True, index=True
    )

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


class Evaluation(Base):
    """One evaluation of a verification run (Stages 3B/3C).

    Evaluates each eligible snapshot criterion against that run's
    CheckResults using an immutable, versioned evaluation policy,
    then aggregates an overall decision, weighted score, and
    coverage. Rows are immutable history — one evaluation per (run,
    policy version); reruns and policy changes create new rows,
    never rewrites.
    """

    __tablename__ = "evaluations"
    __table_args__ = (
        Index("ix_evaluations_task_id", "task_id"),
        Index("ix_evaluations_run_id", "run_id"),
        Index(
            "uq_evaluations_run_policy",
            "run_id",
            "policy_version",
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    run_id: Mapped[int] = mapped_column(
        ForeignKey("verification_runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    snapshot_id: Mapped[int] = mapped_column(
        ForeignKey("run_checklist_snapshots.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Evaluation policy version (e.g. "eval-1"), distinct from the
    # Stage 2.5B runner snapshot context version.
    policy_version: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    # Full immutable copy of the evaluation policy used, so history
    # stays reproducible after the registry evolves.
    policy_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)

    # Overall decision (Stage 3C): one of VERIFIED,
    # PARTIALLY VERIFIED, UNVERIFIED, FAILED. Decided by the
    # versioned policy's mandatory gates, coverage, and threshold —
    # never by the implementation agent or by request input.
    decision: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )

    # Machine-readable reason for the overall decision (Stage 3C),
    # e.g. threshold_satisfied, below_threshold, incomplete_coverage,
    # no_eligible_criteria, score_unavailable_zero_total_weight,
    # mandatory_criterion_failed, mandatory_criterion_unresolved.
    decision_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    # Weighted score (Stage 3C): sum(weight * outcome_score) /
    # sum(weight) over decided eligible criteria (pass=1, fail=0).
    # NULL when there are no decided criteria or the decided weight
    # total is zero. Never computed from unresolved or excluded rows.
    score: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Coverage (Stage 3C): decided eligible criteria / total
    # eligible criteria. NULL when nothing is eligible. Excluded
    # rows never enter the denominator.
    coverage: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    # Coverage counters (Stage 3C): total_eligible, decided, passed,
    # failed, blocked, needs_human_review, incomplete, excluded.
    coverage_counts: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )

    # Snapshot criteria excluded from authoritative evaluation, as a
    # list of {"criterion_id": int, "reason": str}. Excluded criteria
    # are never scored or passed.
    excluded_criteria: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    # Per-outcome counts over mandatory snapshot criteria, for Stage
    # 3C mandatory-gate aggregation. Read from the snapshot, never
    # from live rows.
    mandatory_summary: Mapped[dict | None] = mapped_column(
        JSONB, nullable=True
    )

    # IDs of the Source of Truth entries that were currently approved
    # for the task's project at evaluation time. Historical binding:
    # records which authoritative source snapshots were in effect when
    # this evaluation was decided. Empty list when no project/Source
    # Of Truth chain could be resolved, or when none were approved.
    source_of_truth_entry_ids: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    # Immutable historical snapshot of the exact Source of Truth basis
    # used to decide this evaluation: versions, paths, scopes, content
    # hashes, snapshots, and approval provenance. Preserved so the
    # evaluation remains interpretable even if the underlying entries
    # are later changed, superseded, or revoked.
    source_of_truth_basis: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class CriterionEvaluation(Base):
    """The outcome of one snapshot criterion within one evaluation.

    ``criterion_id`` is a plain integer pointing at the snapshot
    definition, deliberately not a foreign key to the mutable live
    criterion: history must stay interpretable even after the live
    checklist changes. ``snapshot_definition`` carries the exact
    frozen criterion dict used.
    """

    __tablename__ = "criterion_evaluations"
    __table_args__ = (
        Index(
            "ix_criterion_evaluations_evaluation_id",
            "evaluation_id",
        ),
        Index("ix_criterion_evaluations_task_id", "task_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    evaluation_id: Mapped[int] = mapped_column(
        ForeignKey("evaluations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    task_id: Mapped[int] = mapped_column(
        ForeignKey("verification_tasks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Snapshot criterion id — plain integer, not a live-row FK.
    criterion_id: Mapped[int] = mapped_column(Integer, nullable=False)

    snapshot_definition: Mapped[dict] = mapped_column(
        JSONB, nullable=False
    )

    requirement_class_used: Mapped[str] = mapped_column(
        String(50), nullable=False
    )

    # pass | fail | blocked | needs_human_review | incomplete.
    # Criterion-level only; distinct from overall decisions.
    outcome: Mapped[str] = mapped_column(String(30), nullable=False)

    mandatory: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )

    # Criterion weight at evaluation time, preserved for Stage 3C
    # fidelity. Never used to calculate scores in Stage 3B.
    weight_used: Mapped[float | None] = mapped_column(
        Float, nullable=True
    )

    # True when the approving actor differs from the task owner.
    # Self-approval is recorded accurately, never upgraded to
    # independent review.
    independent_review: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    supporting_check_ids: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )
    contradictory_check_ids: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    # CheckResult references backing the outcome, as a list of
    # {"result_id": int, "check_id": int, "method": str,
    #  "status": str}.
    evidence_refs: Mapped[list | None] = mapped_column(
        JSONB, nullable=True
    )

    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
