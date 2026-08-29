"""add conversation updated at

Revision ID: 2dd86a86d155
Revises: 35b48dd941e1
Create Date: 2026-08-08 14:27:25.348947

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.

revision: str = "2dd86a86d155"
down_revision: Union[str, Sequence[str], None] = "35b48dd941e1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add updated_at to conversations."""

    op.add_column(
        "conversations",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    op.alter_column(
        "conversations",
        "updated_at",
        server_default=None,
    )


def downgrade() -> None:
    """Remove updated_at from conversations."""

    op.drop_column(
        "conversations",
        "updated_at",
    )