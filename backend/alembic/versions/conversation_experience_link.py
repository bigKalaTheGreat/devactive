"""link conversations to engineering experiences (experience_id)

Revision ID: conversation_experience_link
Revises: d4e5f6a7b8c9_add_source_of_truth_candidates
Create Date: 2026-12-06

Adds an optional experience_id foreign key to conversations so that
chat conversations can be scoped to a specific engineering task /
investigation, enabling project-aware conversational engineering.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "conversation_experience_link"
down_revision: Union[str, Sequence[str], None] = "d4e5f6a7b8c9_add_source_of_truth_candidates"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "conversations",
        sa.Column(
            "experience_id",
            sa.Integer(),
            nullable=True,
            index=True,
        ),
    )
    op.create_foreign_key(
        "fk_conversations_experience_id",
        "conversations",
        "engineering_experiences",
        ["experience_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_conversations_experience_id",
        "conversations",
        type_="foreignkey",
    )
    op.drop_column("conversations", "experience_id")
