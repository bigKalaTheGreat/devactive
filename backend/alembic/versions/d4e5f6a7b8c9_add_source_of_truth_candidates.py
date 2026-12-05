"""add source_of_truth_candidates table

Revision ID: d4e5f6a7b8c9_add_source_of_truth_candidates
Revises: c3d4e5f6a7b8_add_source_of_truth_basis_column

Source of Truth candidate discovery. Adds the
``source_of_truth_candidates`` table recording files discovered inside an
authorized project by the CLI. Candidates are proposals only: they become
authoritative only after explicit owner approval through the
``project_source_of_truth`` approval flow. No existing tables or columns
are modified and no data is migrated.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d4e5f6a7b8c9_add_source_of_truth_candidates"
down_revision: Union[str, Sequence[str], None] = (
    "c3d4e5f6a7b8_add_source_of_truth_basis_column"
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "source_of_truth_candidates",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "project_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "device_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "normalized_path", sa.String(length=1024), nullable=False
        ),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column(
            "content_sha256", sa.String(length=64), nullable=True
        ),
        sa.Column("file_type", sa.String(length=50), nullable=True),
        sa.Column("mtime", sa.String(length=64), nullable=True),
        sa.Column(
            "discovery_timestamp", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "sensitive", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column(
            "oversized", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column(
            "binary", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
            server_default="discovered",
        ),
        sa.Column(
            "expires_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["device_id"],
            ["devices.id"],
            ondelete="CASCADE",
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
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_sot_candidate_project_id"),
        "source_of_truth_candidates",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_sot_candidate_device_id"),
        "source_of_truth_candidates",
        ["device_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_sot_candidate_status"),
        "source_of_truth_candidates",
        ["status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_sot_candidate_expires_at"),
        "source_of_truth_candidates",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_sot_candidate_expires_at"),
        table_name="source_of_truth_candidates",
    )
    op.drop_index(
        op.f("ix_sot_candidate_status"),
        table_name="source_of_truth_candidates",
    )
    op.drop_index(
        op.f("ix_sot_candidate_device_id"),
        table_name="source_of_truth_candidates",
    )
    op.drop_index(
        op.f("ix_sot_candidate_project_id"),
        table_name="source_of_truth_candidates",
    )
    op.drop_table("source_of_truth_candidates")
