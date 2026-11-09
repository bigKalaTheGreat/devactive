"""add device management and managed project registry

Revision ID: c7d8e9f0a1b2
Revises: b1c2d3e4f5a6

Device registration, discovered-project metadata registry, and
append-only project authorization history for the DevActive Cloud
+ future CLI stage. All tables are new; no existing table is
altered and no data is backfilled.

Security notes:
- devices.credential_hash stores only the SHA-256 hex of the
  device secret; the raw secret is never persisted.
- managed_projects.local_path is an opaque client-reported label:
  the cloud never resolves it or checks its existence.
- Discovery creates rows with status "discovered" only;
  authorization requires an explicit owner action that appends a
  project_authorizations row.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c7d8e9f0a1b2"
down_revision: Union[str, Sequence[str], None] = "b1c2d3e4f5a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "devices",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_uuid", sa.String(length=64), nullable=False),
        sa.Column("platform", sa.String(length=50), nullable=True),
        sa.Column(
            "hostname_label", sa.String(length=255), nullable=True
        ),
        sa.Column(
            "credential_hash", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "credential_version", sa.Integer(), nullable=False,
            server_default="1",
        ),
        sa.Column(
            "status", sa.String(length=20), nullable=False,
            server_default="active",
        ),
        sa.Column(
            "last_seen_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("device_uuid"),
        sa.UniqueConstraint("credential_hash"),
    )
    op.create_index(
        "ix_devices_user_id", "devices", ["user_id"]
    )
    op.create_index("ix_devices_status", "devices", ["status"])

    op.create_table(
        "managed_projects",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column(
            "local_path", sa.String(length=1024), nullable=False
        ),
        sa.Column("technologies", postgresql.JSONB(), nullable=True),
        sa.Column("markers", postgresql.JSONB(), nullable=True),
        sa.Column(
            "status", sa.String(length=30), nullable=False,
            server_default="discovered",
        ),
        sa.Column(
            "authorized_at", sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "revoked_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "device_id",
            "local_path",
            name="uq_managed_projects_device_path",
        ),
    )
    op.create_index(
        "ix_managed_projects_user_id", "managed_projects", ["user_id"]
    )
    op.create_index(
        "ix_managed_projects_device_id",
        "managed_projects",
        ["device_id"],
    )
    op.create_index(
        "ix_managed_projects_status", "managed_projects", ["status"]
    )

    op.create_table(
        "project_authorizations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=20), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["project_id"], ["managed_projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_project_authorizations_project_id",
        "project_authorizations",
        ["project_id"],
    )
    op.create_index(
        "ix_project_authorizations_created_at",
        "project_authorizations",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_project_authorizations_created_at",
        table_name="project_authorizations",
    )
    op.drop_index(
        "ix_project_authorizations_project_id",
        table_name="project_authorizations",
    )
    op.drop_table("project_authorizations")
    op.drop_index(
        "ix_managed_projects_status", table_name="managed_projects"
    )
    op.drop_index(
        "ix_managed_projects_device_id",
        table_name="managed_projects",
    )
    op.drop_index(
        "ix_managed_projects_user_id", table_name="managed_projects"
    )
    op.drop_table("managed_projects")
    op.drop_index("ix_devices_status", table_name="devices")
    op.drop_index("ix_devices_user_id", table_name="devices")
    op.drop_table("devices")
