"""add verification approval provenance and snapshots

Revision ID: e1f2a3b4c5d6
Revises: d5e6f7a8b9c0

Stage 2.5B. Adds approval-provenance and supersede-linkage columns
to acceptance_criteria and verification_checks, and creates the
run_checklist_snapshots table. All columns are nullable: existing
rows keep their data and NULL provenance marks pre-provenance
records (never fabricated). No tables or columns are dropped and no
data is migrated.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e1f2a3b4c5d6"
down_revision: Union[str, Sequence[str], None] = "d5e6f7a8b9c0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "acceptance_criteria",
        sa.Column("approved_by_user_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column(
            "approved_by_username", sa.String(length=255), nullable=True
        ),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column(
            "approved_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column("approval_basis", sa.Text(), nullable=True),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column(
            "superseded_by_criterion_id", sa.Integer(), nullable=True
        ),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column(
            "superseded_by_user_id", sa.Integer(), nullable=True
        ),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column(
            "superseded_by_username",
            sa.String(length=255),
            nullable=True,
        ),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column(
            "superseded_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "acceptance_criteria",
        sa.Column("supersede_reason", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "fk_acceptance_criteria_superseded_by",
        "acceptance_criteria",
        "acceptance_criteria",
        ["superseded_by_criterion_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.add_column(
        "verification_checks",
        sa.Column("approved_by_user_id", sa.Integer(), nullable=True),
    )
    op.add_column(
        "verification_checks",
        sa.Column(
            "approved_by_username", sa.String(length=255), nullable=True
        ),
    )
    op.add_column(
        "verification_checks",
        sa.Column(
            "approved_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "verification_checks",
        sa.Column("approval_basis", sa.Text(), nullable=True),
    )

    op.create_table(
        "run_checklist_snapshots",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column(
            "policy_version", sa.String(length=50), nullable=False
        ),
        sa.Column(
            "snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["verification_runs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["verification_tasks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_run_checklist_snapshots_id"),
        "run_checklist_snapshots",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_run_checklist_snapshots_run_id",
        "run_checklist_snapshots",
        ["run_id"],
        unique=True,
    )
    op.create_index(
        "ix_run_checklist_snapshots_task_id",
        "run_checklist_snapshots",
        ["task_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_run_checklist_snapshots_task_id",
        table_name="run_checklist_snapshots",
    )
    op.drop_index(
        "ix_run_checklist_snapshots_run_id",
        table_name="run_checklist_snapshots",
    )
    op.drop_index(
        op.f("ix_run_checklist_snapshots_id"),
        table_name="run_checklist_snapshots",
    )
    op.drop_table("run_checklist_snapshots")

    op.drop_column("verification_checks", "approval_basis")
    op.drop_column("verification_checks", "approved_at")
    op.drop_column("verification_checks", "approved_by_username")
    op.drop_column("verification_checks", "approved_by_user_id")

    op.drop_constraint(
        "fk_acceptance_criteria_superseded_by",
        "acceptance_criteria",
        type_="foreignkey",
    )
    op.drop_column("acceptance_criteria", "supersede_reason")
    op.drop_column("acceptance_criteria", "superseded_at")
    op.drop_column("acceptance_criteria", "superseded_by_username")
    op.drop_column("acceptance_criteria", "superseded_by_user_id")
    op.drop_column(
        "acceptance_criteria", "superseded_by_criterion_id"
    )
    op.drop_column("acceptance_criteria", "approval_basis")
    op.drop_column("acceptance_criteria", "approved_at")
    op.drop_column("acceptance_criteria", "approved_by_username")
    op.drop_column("acceptance_criteria", "approved_by_user_id")
