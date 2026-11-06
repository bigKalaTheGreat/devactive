"""add verification stage1 foundation

Revision ID: c9d1e2f3a4b5
Revises: a3f8c2e9d4b7

Stage 1 (task + ground-truth + checklist foundation). Creates
verification_tasks, acceptance_criteria, and verification_checks.
No existing tables are modified and no data is migrated.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c9d1e2f3a4b5"
down_revision: Union[str, Sequence[str], None] = "a3f8c2e9d4b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "verification_tasks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=500), nullable=False),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("constraints", sa.Text(), nullable=True),
        sa.Column("original_request", sa.Text(), nullable=True),
        sa.Column("task_type", sa.String(length=50), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["conversation_id"], ["conversations.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_verification_tasks_id"),
        "verification_tasks",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_tasks_user_id",
        "verification_tasks",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_tasks_status",
        "verification_tasks",
        ["status"],
        unique=False,
    )
    op.create_index(
        "ix_verification_tasks_created_at",
        "verification_tasks",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "acceptance_criteria",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("source_type", sa.String(length=50), nullable=False),
        sa.Column("source_ref", sa.String(length=512), nullable=True),
        sa.Column("authority", sa.String(length=20), nullable=False),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"], ["verification_tasks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_acceptance_criteria_id"),
        "acceptance_criteria",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_acceptance_criteria_task_id",
        "acceptance_criteria",
        ["task_id"],
        unique=False,
    )
    op.create_index(
        "ix_acceptance_criteria_status",
        "acceptance_criteria",
        ["status"],
        unique=False,
    )

    op.create_table(
        "verification_checks",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=False),
        sa.Column("criterion_id", sa.Integer(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("method", sa.String(length=50), nullable=False),
        sa.Column("is_mandatory", sa.Boolean(), nullable=False),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("expected_result", sa.Text(), nullable=True),
        sa.Column("evidence_required", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["criterion_id"],
            ["acceptance_criteria.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["verification_tasks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_verification_checks_id"),
        "verification_checks",
        ["id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_checks_task_id",
        "verification_checks",
        ["task_id"],
        unique=False,
    )
    op.create_index(
        "ix_verification_checks_criterion_id",
        "verification_checks",
        ["criterion_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_verification_checks_criterion_id",
        table_name="verification_checks",
    )
    op.drop_index(
        "ix_verification_checks_task_id",
        table_name="verification_checks",
    )
    op.drop_index(
        op.f("ix_verification_checks_id"),
        table_name="verification_checks",
    )
    op.drop_table("verification_checks")

    op.drop_index(
        "ix_acceptance_criteria_status",
        table_name="acceptance_criteria",
    )
    op.drop_index(
        "ix_acceptance_criteria_task_id",
        table_name="acceptance_criteria",
    )
    op.drop_index(
        op.f("ix_acceptance_criteria_id"),
        table_name="acceptance_criteria",
    )
    op.drop_table("acceptance_criteria")

    op.drop_index(
        "ix_verification_tasks_created_at",
        table_name="verification_tasks",
    )
    op.drop_index(
        "ix_verification_tasks_status", table_name="verification_tasks"
    )
    op.drop_index(
        "ix_verification_tasks_user_id",
        table_name="verification_tasks",
    )
    op.drop_index(
        op.f("ix_verification_tasks_id"),
        table_name="verification_tasks",
    )
    op.drop_table("verification_tasks")
