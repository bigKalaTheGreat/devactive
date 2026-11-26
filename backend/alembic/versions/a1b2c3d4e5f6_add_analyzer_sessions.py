"""add analyzer_sessions table

Revision ID: a1b2c3d4e5f6
Revises: f4a5b6c7d8e9

Adds analyzer_sessions for persistent Analyzer history owned by the
authenticated user. Additive only: no existing tables or columns are
modified. History is retained indefinitely (no automatic deletion limit).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "f4a5b6c7d8e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "analyzer_sessions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("engine", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("language", sa.String(length=50), nullable=False),
        sa.Column("instruction", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=True),
        sa.Column("model_name", sa.String(length=100), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column(
            "parent_session_id",
            sa.Integer(),
            sa.ForeignKey("analyzer_sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_analyzer_sessions_user_id", "analyzer_sessions", ["user_id"]
    )
    op.create_index(
        "ix_analyzer_sessions_parent_session_id",
        "analyzer_sessions",
        ["parent_session_id"],
    )
    op.create_index(
        "ix_analyzer_sessions_created_at",
        "analyzer_sessions",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_analyzer_sessions_created_at", table_name="analyzer_sessions"
    )
    op.drop_index(
        "ix_analyzer_sessions_parent_session_id", table_name="analyzer_sessions"
    )
    op.drop_index("ix_analyzer_sessions_user_id", table_name="analyzer_sessions")
    op.drop_table("analyzer_sessions")
