"""add email auth tokens

Revision ID: 9c1e4a7f2b5d
Revises: e7ade611699f

Stage 2: dedicated single-use email verification / password-reset token
records plus user verification and auth-version fields. Existing users are
backfilled as verified so their accounts keep working; new users default
to unverified via model defaults.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9c1e4a7f2b5d"
down_revision: Union[str, Sequence[str], None] = "e7ade611699f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "email_verified",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    op.add_column(
        "users",
        sa.Column(
            "email_verified_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.add_column(
        "users",
        sa.Column(
            "auth_version",
            sa.Integer(),
            nullable=False,
            server_default="1",
        ),
    )

    # Preserve access for accounts created before verification existed.
    op.execute(
        sa.text(
            "UPDATE users SET email_verified = true, "
            "email_verified_at = NOW() "
            "WHERE email_verified = false"
        )
    )

    op.alter_column(
        "users",
        "email_verified",
        server_default=None,
    )

    op.alter_column(
        "users",
        "auth_version",
        server_default=None,
    )

    op.create_table(
        "email_auth_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("token_hash", sa.String(length=128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("last_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )

    op.create_index(
        op.f("ix_email_auth_tokens_id"), "email_auth_tokens", ["id"], unique=False
    )
    op.create_index(
        op.f("ix_email_auth_tokens_user_id"),
        "email_auth_tokens",
        ["user_id"],
        unique=False,
    )
    op.create_index(
        "ix_email_auth_tokens_user_purpose",
        "email_auth_tokens",
        ["user_id", "purpose"],
        unique=False,
    )
    op.create_index(
        "ix_email_auth_tokens_created_at",
        "email_auth_tokens",
        ["created_at"],
        unique=False,
    )
    op.create_index(
        "ix_email_auth_tokens_expires_at",
        "email_auth_tokens",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_email_auth_tokens_expires_at", table_name="email_auth_tokens"
    )
    op.drop_index(
        "ix_email_auth_tokens_created_at", table_name="email_auth_tokens"
    )
    op.drop_index(
        "ix_email_auth_tokens_user_purpose", table_name="email_auth_tokens"
    )
    op.drop_index(
        op.f("ix_email_auth_tokens_user_id"), table_name="email_auth_tokens"
    )
    op.drop_index(op.f("ix_email_auth_tokens_id"), table_name="email_auth_tokens")
    op.drop_table("email_auth_tokens")

    op.drop_column("users", "auth_version")
    op.drop_column("users", "email_verified_at")
    op.drop_column("users", "email_verified")
