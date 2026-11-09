"""add task delivery queue for authorized projects

Revision ID: d1e2f3a4b5c6
Revises: c7d8e9f0a1b2

New table only (task_deliveries); no existing table is altered.
Links a console task (engineering_experiences) to the authorized
managed project and device it is assigned to. Polling/claim
lifecycle only — no execution.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "d1e2f3a4b5c6"
down_revision: Union[str, Sequence[str], None] = "c7d8e9f0a1b2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "task_deliveries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("experience_id", sa.Integer(), nullable=False),
        sa.Column("managed_project_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column(
            "status", sa.String(length=20), nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "expires_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "claimed_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "delivered_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "claim_count", sa.Integer(), nullable=False,
            server_default="0",
        ),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"], ["engineering_experiences.id"],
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
    )
    op.create_index(
        "ix_task_deliveries_device_status",
        "task_deliveries",
        ["device_id", "status"],
    )
    op.create_index(
        "ix_task_deliveries_experience_id",
        "task_deliveries",
        ["experience_id"],
    )
    op.create_index(
        "ix_task_deliveries_status", "task_deliveries", ["status"]
    )


def downgrade() -> None:
    op.drop_index(
        "ix_task_deliveries_status", table_name="task_deliveries"
    )
    op.drop_index(
        "ix_task_deliveries_experience_id",
        table_name="task_deliveries",
    )
    op.drop_index(
        "ix_task_deliveries_device_status",
        table_name="task_deliveries",
    )
    op.drop_table("task_deliveries")
