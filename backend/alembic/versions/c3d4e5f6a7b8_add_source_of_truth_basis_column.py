"""add source_of_truth_basis to evaluations

Revision ID: c3d4e5f6a7b8_add_source_of_truth_basis_column
Revises: b9c0d1e2f3a4_add_sot_to_evaluations

Evaluation historical binding. Adds a nullable JSONB
``source_of_truth_basis`` column to ``evaluations`` recording the exact
Source of Truth basis (entry ids, versions, paths, scopes, content
hashes, snapshots, approval provenance) used to decide each
evaluation. Historical evaluations remain interpretable even if the
underlying entries are later changed, superseded, or revoked. No
existing columns are modified and no data is migrated; NULL means the
basis could not be resolved.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "c3d4e5f6a7b8_add_source_of_truth_basis_column"
down_revision: Union[str, Sequence[str], None] = (
    "b9c0d1e2f3a4_add_sot_to_evaluations"
)
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "evaluations",
        sa.Column(
            "source_of_truth_basis",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("evaluations", "source_of_truth_basis")
