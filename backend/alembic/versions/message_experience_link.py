"""link messages to engineering experiences (experience_id)

Revision ID: message_experience_link
Revises: conversation_experience_link
Create Date: 2026-12-06

Adds an optional experience_id foreign key to messages so that
individual chat messages can be explicitly scoped to a specific
engineering task / investigation.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "message_experience_link"
down_revision: Union[str, Sequence[str], None] = "conversation_experience_link"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "messages",
        sa.Column(
            "experience_id",
            sa.Integer(),
            nullable=True,
            index=True,
        ),
    )
    op.create_foreign_key(
        "fk_messages_experience_id",
        "messages",
        "engineering_experiences",
        ["experience_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_messages_experience_id",
        "messages",
        type_="foreignkey",
    )
    op.drop_column("messages", "experience_id")
