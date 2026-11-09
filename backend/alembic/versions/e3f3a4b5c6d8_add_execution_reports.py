"""record device-reported local execution outcomes

Revision ID: e3f3a4b5c6d8
Revises: e2f3a4b5c6d7

Additive only: one new table (execution_reports) linked to the
existing task delivery, device, project and user rows. Reports
are claims about local runs, never verification proof. Retries
sharing an idempotency key are de-duplicated per delivery via a
unique constraint; history rows are never updated. Do NOT run
against a live database without an approved maintenance window.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e3f3a4b5c6d8"
down_revision: Union[str, Sequence[str], None] = "e2f3a4b5c6d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "execution_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("delivery_id", sa.Integer(), nullable=False),
        sa.Column("managed_project_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "completed_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("duration_s", sa.Float(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column(
            "changed_files",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("output_excerpt", sa.Text(), nullable=True),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.Column(
            "idempotency_key", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["delivery_id"], ["task_deliveries.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["managed_project_id"], ["managed_projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "delivery_id",
            "idempotency_key",
            name="uq_execution_reports_delivery_key",
        ),
    )
    op.create_index(
        "ix_execution_reports_delivery_id",
        "execution_reports",
        ["delivery_id"],
    )
    op.create_index(
        "ix_execution_reports_project_id",
        "execution_reports",
        ["managed_project_id"],
    )
    op.create_index(
        "ix_execution_reports_device_id",
        "execution_reports",
        ["device_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_execution_reports_device_id",
        table_name="execution_reports",
    )
    op.drop_index(
        "ix_execution_reports_project_id",
        table_name="execution_reports",
    )
    op.drop_index(
        "ix_execution_reports_delivery_id",
        table_name="execution_reports",
    )
    op.drop_table("execution_reports")
