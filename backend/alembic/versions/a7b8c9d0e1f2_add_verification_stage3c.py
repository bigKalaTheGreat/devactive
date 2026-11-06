"""add verification stage 3c aggregation columns

Revision ID: a7b8c9d0e1f2
Revises: f3a4b5c6d7e8

Stage 3C. Adds ``decision_reason``, ``coverage``, and
``coverage_counts`` to the evaluations table. All columns are
nullable: existing evaluation rows (persisted by Stage 3B with NULL
decision/score) keep their data and are never rewritten by this
migration. No tables or columns are dropped and no data is
backfilled.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a7b8c9d0e1f2"
down_revision: Union[str, Sequence[str], None] = "f3a4b5c6d7e8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "evaluations",
        sa.Column("decision_reason", sa.Text(), nullable=True),
    )
    op.add_column(
        "evaluations",
        sa.Column("coverage", sa.Float(), nullable=True),
    )
    op.add_column(
        "evaluations",
        sa.Column(
            "coverage_counts", postgresql.JSONB(), nullable=True
        ),
    )


def downgrade() -> None:
    op.drop_column("evaluations", "coverage_counts")
    op.drop_column("evaluations", "coverage")
    op.drop_column("evaluations", "decision_reason")
