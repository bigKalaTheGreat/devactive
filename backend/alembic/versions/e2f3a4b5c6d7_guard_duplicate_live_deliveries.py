"""guard duplicate live task deliveries with a partial unique index

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6

Additive only: one partial unique index on task_deliveries for
live rows (pending/claimed). Backs the service-level live-pair
check against concurrent inserts. Do NOT run against a live
database without an approved maintenance window; concurrent
duplicate live rows (should none exist) would fail the upgrade.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e2f3a4b5c6d7"
down_revision: Union[str, Sequence[str], None] = "d1e2f3a4b5c6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "uq_task_deliveries_live_pair",
        "task_deliveries",
        ["experience_id", "managed_project_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('pending', 'claimed')"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_task_deliveries_live_pair",
        table_name="task_deliveries",
    )
