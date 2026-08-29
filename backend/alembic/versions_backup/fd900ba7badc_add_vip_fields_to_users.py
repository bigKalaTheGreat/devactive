from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "fd900ba7badc"
down_revision: Union[str, Sequence[str], None] = "6d3caf41ff50"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "user_type",
            sa.String(length=20),
            nullable=False,
            server_default="normal",
        ),
    )

    op.add_column(
        "users",
        sa.Column(
            "is_vip",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )

    op.add_column(
        "users",
        sa.Column(
            "vip_expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    op.alter_column(
        "users",
        "user_type",
        server_default=None,
    )

    op.alter_column(
        "users",
        "is_vip",
        server_default=None,
    )


def downgrade() -> None:
    op.drop_column("users", "vip_expires_at")
    op.drop_column("users", "is_vip")
    op.drop_column("users", "user_type")