"""add source_of_truth_entry_ids to evaluations

Revision ID: b9c0d1e2f3a4_add_sot_to_evaluations
Revises: a7b8c9d0e1f2_add_source_of_truth

Evaluation historical binding. Adds a nullable JSONB
``source_of_truth_entry_ids`` column to ``evaluations`` recording which
Source of Truth entry IDs were currently approved for the task's project
at evaluation time. No existing columns are modified and no data is
migrated; NULL means the binding could not be resolved.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "b9c0d1e2f3a4_add_sot_to_evaluations"
down_revision: Union[str, Sequence[str], None] = "a7b8c9d0e1f2_add_source_of_truth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "evaluations",
        sa.Column(
            "source_of_truth_entry_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("evaluations", "source_of_truth_entry_ids")
