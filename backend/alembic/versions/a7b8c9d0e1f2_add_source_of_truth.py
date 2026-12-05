"""add project_source_of_truth table

Revision ID: a7b8c9d0e1f2_add_source_of_truth
Revises: f5a6b7c8d9e0

Project Source of Truth capability. Adds the ``project_source_of_truth``
table recording user-approved authoritative files for a managed project:
normalized path, scope, content hash and snapshot, approval provenance,
version history, and review-required status. No existing tables or
columns are modified and no data is migrated.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a7b8c9d0e1f2_add_source_of_truth"
down_revision: Union[str, Sequence[str], None] = "f5a6b7c8d9e0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "project_source_of_truth",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "project_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column("file_path", sa.String(length=1024), nullable=False),
        sa.Column(
            "normalized_path", sa.String(length=1024), nullable=False
        ),
        sa.Column("scope", sa.String(length=50), nullable=False),
        sa.Column(
            "content_hash", sa.String(length=64), nullable=False
        ),
        sa.Column("content_snapshot", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "version",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
        sa.Column(
            "approved_by_user_id", sa.Integer(), nullable=True
        ),
        sa.Column(
            "approved_by_username", sa.String(length=255), nullable=True
        ),
        sa.Column(
            "approved_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column("approval_basis", sa.Text(), nullable=True),
        sa.Column(
            "superseded_by_id", sa.Integer(), nullable=True
        ),
        sa.Column(
            "review_required",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["managed_projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["approved_by_user_id"],
            ["users.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["superseded_by_id"],
            ["project_source_of_truth.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_source_of_truth_project_id"),
        "project_source_of_truth",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        "ix_source_of_truth_project_path",
        "project_source_of_truth",
        ["project_id", "normalized_path"],
        unique=False,
    )
    op.create_index(
        op.f("ix_source_of_truth_status"),
        "project_source_of_truth",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_source_of_truth_review_required"),
        "project_source_of_truth",
        ["review_required"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_source_of_truth_review_required"),
        table_name="project_source_of_truth",
    )
    op.drop_index(
        op.f("ix_source_of_truth_status"),
        table_name="project_source_of_truth",
    )
    op.drop_index(
        "ix_source_of_truth_project_path",
        table_name="project_source_of_truth",
    )
    op.drop_index(
        op.f("ix_source_of_truth_project_id"),
        table_name="project_source_of_truth",
    )
    op.drop_table("project_source_of_truth")
