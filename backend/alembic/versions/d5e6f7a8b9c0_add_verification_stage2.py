"""add verification stage2 runner persistence

Revision ID: d5e6f7a8b9c0
Revises: c9d1e2f3a4b5

Stage 2 (evidence-linked check runner). Creates verification_runs and
check_results, and adds the nullable target_ref column to
verification_checks. No existing tables are modified and no data is
migrated. Reruns insert new rows; history is never overwritten.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d5e6f7a8b9c0"
down_revision: Union[str, Sequence[str], None] = "c9d1e2f3a4b5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "verification_checks",
        sa.Column("target_ref", sa.String(length=512), nullable=True),
    )

    op.create_table(
        "verification_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("project_root", sa.String(length=1024), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["task_id"], ["verification_tasks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_verification_runs_id"),
        "verification_runs",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_runs_task_id",
        "verification_runs",
        ["task_id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_runs_user_id",
        "verification_runs",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_runs_started_at",
        "verification_runs",
        ["started_at"],
        unique=False,
    )

    op.create_table(
        "check_results",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("criterion_id", sa.Integer(), nullable=False),
        sa.Column("check_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("evaluated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"], ["verification_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["verification_tasks.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["criterion_id"],
            ["acceptance_criteria.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["check_id"], ["verification_checks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_check_results_id"),
        "check_results",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_check_results_run_id",
        "check_results",
        ["run_id"],
        unique=False,
    )
    op.create_index(
        "ix_check_results_task_id",
        "check_results",
        ["task_id"],
        unique=False,
    )
    op.create_index(
        "ix_check_results_check_id",
        "check_results",
        ["check_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_check_results_check_id", table_name="check_results"
    )
    op.drop_index(
        "ix_check_results_task_id", table_name="check_results"
    )
    op.drop_index(
        "ix_check_results_run_id", table_name="check_results"
    )
    op.drop_index(
        op.f("ix_check_results_id"), table_name="check_results"
    )
    op.drop_table("check_results")

    op.drop_index(
        "ix_verification_runs_started_at",
        table_name="verification_runs",
    )
    op.drop_index(
        "ix_verification_runs_user_id",
        table_name="verification_runs",
    )
    op.drop_index(
        "ix_verification_runs_task_id",
        table_name="verification_runs",
    )
    op.drop_index(
        op.f("ix_verification_runs_id"),
        table_name="verification_runs",
    )
    op.drop_table("verification_runs")

    op.drop_column("verification_checks", "target_ref")
