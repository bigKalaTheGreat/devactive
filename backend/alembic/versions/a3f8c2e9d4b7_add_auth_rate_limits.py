"""add auth rate limit buckets

Revision ID: a3f8c2e9d4b7
Revises: 9c1e4a7f2b5d

Stage 4: PostgreSQL-backed IP rate-limit buckets shared across backend
workers. Only SHA-256 bucket hashes are stored; raw IPs are never
persisted. No existing data is modified.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a3f8c2e9d4b7"
down_revision: Union[str, Sequence[str], None] = "9c1e4a7f2b5d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "email_auth_rate_limits",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("bucket_hash", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.String(length=32), nullable=False),
        sa.Column(
            "window_started_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("bucket_hash"),
    )

    op.create_index(
        op.f("ix_email_auth_rate_limits_id"),
        "email_auth_rate_limits",
        ["id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_email_auth_rate_limits_bucket_hash"),
        "email_auth_rate_limits",
        ["bucket_hash"],
        unique=False,
    )
    op.create_index(
        "ix_auth_rate_limits_window",
        "email_auth_rate_limits",
        ["window_started_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_auth_rate_limits_window", table_name="email_auth_rate_limits"
    )
    op.drop_index(
        op.f("ix_email_auth_rate_limits_bucket_hash"),
        table_name="email_auth_rate_limits",
    )
    op.drop_index(
        op.f("ix_email_auth_rate_limits_id"),
        table_name="email_auth_rate_limits",
    )
    op.drop_table("email_auth_rate_limits")
