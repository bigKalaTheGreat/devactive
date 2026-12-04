"""Merge the execution lifecycle and Analyzer migration heads.

Revision ID: 4a6b8c0d2e1f
Revises: 3c4d5e6f7a8b, b6c7d8e9f0a1
"""

from typing import Sequence, Union

from alembic import op


revision: str = "4a6b8c0d2e1f"
down_revision: Union[str, Sequence[str], None] = (
    "3c4d5e6f7a8b",
    "b6c7d8e9f0a1",
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
