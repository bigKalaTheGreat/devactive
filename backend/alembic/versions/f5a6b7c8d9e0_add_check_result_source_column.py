"""add evidence provenance source column to check_results

Revision ID: f5a6b7c8d9e0
Revises: 4a6b8c0d2e1f

Stage 3C evidence-provenance hardening. Adds a nullable ``source``
column to ``check_results`` so each persisted check result records
whether it was independently observed by the trusted Verification
Engine runner (``backend_observed``) or submitted as an untrusted
claim by the connected CLI/device (``device_submitted``). ``None``
marks legacy pre-provenance records. No existing rows are backfilled
and no data is migrated; NULL provenance is treated conservatively
(it never establishes an independent PASS).
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "f5a6b7c8d9e0"
down_revision: Union[str, Sequence[str], None] = "4a6b8c0d2e1f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "check_results",
        sa.Column("source", sa.String(length=30), nullable=True, index=True),
    )


def downgrade() -> None:
    op.drop_column("check_results", "source")
