"""add agent console lifecycle persistence

Revision ID: b1c2d3e4f5a6
Revises: a7b8c9d0e1f2

Agent Console + Autonomous Correction Loop. Adds nullable linkage
columns to engineering_experiences (verification_task_id) and
experience_attempts (attempt_kind, verification_run_id,
evaluation_id, tool_operations_count, error_summary, started_at,
finished_at), and creates work_memos, human_reviews, and
correction_runs. All additions are nullable or defaulted: existing
rows keep their data and behavior. No tables or columns are
dropped and no data is backfilled.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b1c2d3e4f5a6"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "engineering_experiences",
        sa.Column("verification_task_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "engineering_experiences",
        sa.Column("investigation", postgresql.JSONB(), nullable=True),
    )
    op.add_column(
        "engineering_experiences",
        sa.Column("plan", postgresql.JSONB(), nullable=True),
    )
    op.create_foreign_key(
        "fk_experiences_verification_task",
        "engineering_experiences",
        "verification_tasks",
        ["verification_task_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_experiences_verification_task_id",
        "engineering_experiences",
        ["verification_task_id"],
    )

    op.add_column(
        "experience_attempts",
        sa.Column(
            "attempt_kind", sa.String(length=20), nullable=False,
            server_default="initial",
        ),
    )
    op.add_column(
        "experience_attempts",
        sa.Column("verification_run_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_attempts_verification_run",
        "experience_attempts",
        "verification_runs",
        ["verification_run_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "experience_attempts",
        sa.Column("evaluation_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_attempts_evaluation",
        "experience_attempts",
        "evaluations",
        ["evaluation_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "experience_attempts",
        sa.Column(
            "tool_operations_count", sa.Integer(), nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "experience_attempts",
        sa.Column("error_summary", sa.Text(), nullable=True),
    )
    op.add_column(
        "experience_attempts",
        sa.Column(
            "started_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "experience_attempts",
        sa.Column(
            "finished_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.create_index(
        "ix_attempts_verification_run_id",
        "experience_attempts",
        ["verification_run_id"],
    )
    op.create_index(
        "ix_attempts_evaluation_id",
        "experience_attempts",
        ["evaluation_id"],
    )
    op.create_unique_constraint(
        "uq_attempts_experience_number",
        "experience_attempts",
        ["experience_id", "attempt_number"],
    )

    op.create_table(
        "work_memos",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("attempt_id", sa.Integer(), nullable=False),
        sa.Column("experience_id", sa.Integer(), nullable=False),
        sa.Column("task_title", sa.String(length=500), nullable=True),
        sa.Column("investigation_summary", sa.Text(), nullable=True),
        sa.Column("plan_summary", sa.Text(), nullable=True),
        sa.Column(
            "requirements_addressed", postgresql.JSONB(), nullable=True
        ),
        sa.Column(
            "implementation_performed", sa.Text(), nullable=True
        ),
        sa.Column("files_created", postgresql.JSONB(), nullable=True),
        sa.Column("files_modified", postgresql.JSONB(), nullable=True),
        sa.Column("files_deleted", postgresql.JSONB(), nullable=True),
        sa.Column("tests_executed", postgresql.JSONB(), nullable=True),
        sa.Column("test_results", postgresql.JSONB(), nullable=True),
        sa.Column("errors", postgresql.JSONB(), nullable=True),
        sa.Column("known_limitations", sa.Text(), nullable=True),
        sa.Column(
            "outstanding_issues", postgresql.JSONB(), nullable=True
        ),
        sa.Column(
            "verification_summary", postgresql.JSONB(), nullable=True
        ),
        sa.Column(
            "recommended_next_actions", postgresql.JSONB(),
            nullable=True,
        ),
        sa.Column(
            "generated_by", sa.String(length=20), nullable=False,
            server_default="llm",
        ),
        sa.Column(
            "memo_generation_error", sa.Text(), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["attempt_id"], ["experience_attempts.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["engineering_experiences.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_work_memos_attempt_id", "work_memos", ["attempt_id"]
    )
    op.create_index(
        "ix_work_memos_created_at", "work_memos", ["created_at"]
    )

    op.create_table(
        "human_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("experience_id", sa.Integer(), nullable=False),
        sa.Column("evaluation_id", sa.Integer(), nullable=True),
        sa.Column(
            "requested_by_user_id", sa.Integer(), nullable=False
        ),
        sa.Column("reviewer_user_id", sa.Integer(), nullable=True),
        sa.Column(
            "status", sa.String(length=30), nullable=False,
            server_default="pending",
        ),
        sa.Column("decision", sa.String(length=30), nullable=True),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("evidence_refs", postgresql.JSONB(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "decided_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["engineering_experiences.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id"], ["evaluations.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"], ["users.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_user_id"], ["users.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_human_reviews_experience_id",
        "human_reviews",
        ["experience_id"],
    )
    op.create_index(
        "ix_human_reviews_evaluation_id",
        "human_reviews",
        ["evaluation_id"],
    )
    op.create_index(
        "ix_human_reviews_status", "human_reviews", ["status"]
    )

    op.create_table(
        "correction_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("experience_id", sa.Integer(), nullable=False),
        sa.Column("parent_attempt_id", sa.Integer(), nullable=True),
        sa.Column(
            "correction_attempt_id", sa.Integer(), nullable=True
        ),
        sa.Column("evaluation_id", sa.Integer(), nullable=True),
        sa.Column(
            "retry_number", sa.Integer(), nullable=False,
            server_default="1",
        ),
        sa.Column(
            "correction_plan", postgresql.JSONB(), nullable=True
        ),
        sa.Column(
            "stop_reason", sa.String(length=40), nullable=False,
            server_default="in_progress",
        ),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "finished_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["engineering_experiences.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["parent_attempt_id"], ["experience_attempts.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["correction_attempt_id"], ["experience_attempts.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["evaluation_id"], ["evaluations.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_correction_runs_experience_id",
        "correction_runs",
        ["experience_id"],
    )
    op.create_index(
        "ix_correction_runs_parent_attempt_id",
        "correction_runs",
        ["parent_attempt_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_correction_runs_parent_attempt_id",
        table_name="correction_runs",
    )
    op.drop_index(
        "ix_correction_runs_experience_id",
        table_name="correction_runs",
    )
    op.drop_table("correction_runs")
    op.drop_index(
        "ix_human_reviews_status", table_name="human_reviews"
    )
    op.drop_index(
        "ix_human_reviews_evaluation_id",
        table_name="human_reviews",
    )
    op.drop_index(
        "ix_human_reviews_experience_id",
        table_name="human_reviews",
    )
    op.drop_table("human_reviews")
    op.drop_index(
        "ix_work_memos_created_at", table_name="work_memos"
    )
    op.drop_index(
        "ix_work_memos_attempt_id", table_name="work_memos"
    )
    op.drop_table("work_memos")
    op.drop_constraint(
        "uq_attempts_experience_number",
        "experience_attempts",
        type_="unique",
    )
    op.drop_index(
        "ix_attempts_evaluation_id",
        table_name="experience_attempts",
    )
    op.drop_index(
        "ix_attempts_verification_run_id",
        table_name="experience_attempts",
    )
    op.drop_constraint(
        "fk_attempts_evaluation",
        "experience_attempts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_attempts_verification_run",
        "experience_attempts",
        type_="foreignkey",
    )
    op.drop_column("experience_attempts", "finished_at")
    op.drop_column("experience_attempts", "started_at")
    op.drop_column("experience_attempts", "error_summary")
    op.drop_column("experience_attempts", "tool_operations_count")
    op.drop_column("experience_attempts", "evaluation_id")
    op.drop_column("experience_attempts", "verification_run_id")
    op.drop_column("experience_attempts", "attempt_kind")
    op.drop_index(
        "ix_experiences_verification_task_id",
        table_name="engineering_experiences",
    )
    op.drop_constraint(
        "fk_experiences_verification_task",
        "engineering_experiences",
        type_="foreignkey",
    )
    op.drop_column("engineering_experiences", "plan")
    op.drop_column("engineering_experiences", "investigation")
    op.drop_column(
        "engineering_experiences", "verification_task_id"
    )
