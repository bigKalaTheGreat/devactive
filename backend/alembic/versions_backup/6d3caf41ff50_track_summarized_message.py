"""track summarized message

Revision ID: 6d3caf41ff50
Revises: 7af35e88ed29
Create Date: 2026-08-16 04:57:08.054634

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "6d3caf41ff50"
down_revision: Union[str, Sequence[str], None] = "7af35e88ed29"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    op.add_column(
        "conversations",
        sa.Column(
            "summary_message_id",
            sa.Integer(),
            nullable=True,
        ),
    )

    op.create_index(
        op.f("ix_conversations_summary_message_id"),
        "conversations",
        ["summary_message_id"],
        unique=False,
    )

    op.create_foreign_key(
        "fk_conversations_summary_message_id_messages",
        "conversations",
        "messages",
        ["summary_message_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_constraint(
        "fk_conversations_summary_message_id_messages",
        "conversations",
        type_="foreignkey",
    )

    op.drop_index(
        op.f("ix_conversations_summary_message_id"),
        table_name="conversations",
    )

    op.drop_column(
        "conversations",
        "summary_message_id",
    )