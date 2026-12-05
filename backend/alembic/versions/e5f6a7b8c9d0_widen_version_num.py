"""widen alembic version_num column

Revision ID: e5f6a7b8c9d0
Revises: 45f58e4222b7
Create Date: 2026-12-05 00:00:00.000000

Alembic creates the ``alembic_version`` table with a ``version_num``
column of ``VARCHAR(32)``. Several DevActive revision identifiers exceed
32 characters (the longest is 45), so ``alembic upgrade head`` fails
with ``value too long for type character varying(32)`` once an
over-length identifier is written.

This revision widens ``alembic_version.version_num`` to ``VARCHAR(255)``
immediately after the base revision, while the column is still narrow
and this revision's own 26-character identifier still fits.
"""

from typing import Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e5f6a7b8c9d0_widen_version_num'
down_revision: Union[str, None] = '45f58e4222b7'
branch_labels: Union[None, str] = None
depends_on: Union[None, str] = None


def upgrade() -> None:
    op.alter_column(
        "alembic_version",
        "version_num",
        type_=sa.String(length=255),
        existing_type=sa.String(length=32),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "alembic_version",
        "version_num",
        type_=sa.String(length=32),
        existing_type=sa.String(length=255),
        existing_nullable=False,
    )
