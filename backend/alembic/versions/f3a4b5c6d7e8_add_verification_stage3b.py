"""add verification stage 3b evaluation foundation

Revision ID: f3a4b5c6d7e8
Revises: e1f2a3b4c5d6

Stage 3B. Adds nullable ``requirement_class`` and ``weight`` columns
to acceptance_criteria, and creates the ``evaluations`` and
``criterion_evaluations`` tables. All added columns are nullable and
no existing rows are modified: legacy approved criteria keep NULL
classification (excluded from authoritative evaluation, never
backfilled). Stage 3B records criterion outcomes only; the
``decision`` and ``score`` columns stay NULL until Stage 3C defines
aggregation. One evaluation per (run_id, policy_version) is enforced
by a unique constraint.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f3a4b5c6d7e8"
down_revision: Union[str, Sequence[str], None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "acceptance_criteria",
        sa.Column("requirement_class", sa.String(length=50), nullable=True),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column("weight", sa.Float(), nullable=True),
    )
    op.create_table(
        "evaluations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("snapshot_id", sa.Integer(), nullable=False),
        sa.Column("policy_version", sa.String(length=50), nullable=False),
        sa.Column("policy_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("decision", sa.String(length=30), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("excluded_criteria", postgresql.JSONB(), nullable=True),
        sa.Column("mandatory_summary", postgresql.JSONB(), nullable=True),
        sa.Column(
            "evaluated_at",
            sa.DateTime(timezone=True),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["verification_tasks.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_id"],
            ["verification_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["snapshot_id"],
            ["run_checklist_snapshots.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_evaluations_task_id", "evaluations", ["task_id"]
    )
    op.create_index("ix_evaluations_run_id", "evaluations", ["run_id"])
    op.create_index(
        "uq_evaluations_run_policy",
        "evaluations",
        ["run_id", "policy_version"],
        unique=True,
    )
    op.create_table(
        "criterion_evaluations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("evaluation_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("criterion_id", sa.Integer(), nullable=False),
        sa.Column(
            "snapshot_definition", postgresql.JSONB(), nullable=False
        ),
        sa.Column(
            "requirement_class_used",
            sa.String(length=50),
            nullable=False,
        ),
        sa.Column("outcome", sa.String(length=30), nullable=False),
        sa.Column("mandatory", sa.Boolean(), nullable=False),
        sa.Column("weight_used", sa.Float(), nullable=True),
        sa.Column("independent_review", sa.Boolean(), nullable=False),
        sa.Column(
            "supporting_check_ids", postgresql.JSONB(), nullable=True
        ),
        sa.Column(
            "contradictory_check_ids", postgresql.JSONB(), nullable=True
        ),
        sa.Column("evidence_refs", postgresql.JSONB(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["evaluation_id"],
            ["evaluations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"],
            ["verification_tasks.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_criterion_evaluations_evaluation_id",
        "criterion_evaluations",
        ["evaluation_id"],
    )
    op.create_index(
        "ix_criterion_evaluations_task_id",
        "criterion_evaluations",
        ["task_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_criterion_evaluations_task_id",
        table_name="criterion_evaluations",
    )
    op.drop_index(
        "ix_criterion_evaluations_evaluation_id",
        table_name="criterion_evaluations",
    )
    op.drop_table("criterion_evaluations")
    op.drop_index(
        "uq_evaluations_run_policy", table_name="evaluations"
    )
    op.drop_index("ix_evaluations_run_id", table_name="evaluations")
    op.drop_index("ix_evaluations_task_id", table_name="evaluations")
    op.drop_table("evaluations")
    op.drop_column("acceptance_criteria", "weight")
    op.drop_column("acceptance_criteria", "requirement_class")
