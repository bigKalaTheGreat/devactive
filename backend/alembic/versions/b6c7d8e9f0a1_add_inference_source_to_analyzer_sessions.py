"""add inference_source column to analyzer_sessions

Revision ID: b6c7d8e9f0a1
Revises: a1b2c3d4e5f6

Adds a nullable inference_source column to analyzer_sessions to record the
genuine Firebase inference origin (ON_DEVICE, IN_CLOUD, or UNCONFIRMED)
for Firebase Hybrid sessions. Null for backend-engine sessions. Additive
only: no existing tables or columns are modified.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b6c7d8e9f0a1"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "analyzer_sessions",
        sa.Column("inference_source", sa.String(length=20), nullable=True),
    )
    op.create_index(
        "ix_analyzer_sessions_inference_source",
        "analyzer_sessions",
        ["inference_source"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_analyzer_sessions_inference_source", table_name="analyzer_sessions"
    )
    op.drop_column("analyzer_sessions", "inference_source")
