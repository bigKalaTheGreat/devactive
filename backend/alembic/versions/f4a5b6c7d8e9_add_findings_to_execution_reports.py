"""add findings column to execution_reports

Revision ID: f4a5b6c7d8e9
Revises: e3f3a4b5c6d8

Additive only: one new nullable JSONB column (findings) on the
execution_reports table, storing device-reported structured
investigation findings. Findings are device-reported evidence,
never verification proof. Existing rows remain valid with a NULL
findings value, preserving backward compatibility for CLI clients
that submit reports without findings.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f4a5b6c7d8e9"
down_revision: Union[str, Sequence[str], None] = "e3f3a4b5c6d8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "execution_reports",
        sa.Column(
            "findings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("execution_reports", "findings")
