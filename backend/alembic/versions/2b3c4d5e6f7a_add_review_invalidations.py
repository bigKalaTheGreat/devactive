"""append-only review invalidation records (Milestone 2)

Revision ID: 2b3c4d5e6f7a
Revises: 1a2b3c4d5e6f

Additive only: one new table (review_invalidations) that records when
an approved HumanReview is invalidated because the underlying proposal
changed. The original HumanReview row is never modified or erased;
each invalidation is a separate immutable row carrying the reason,
invalidating actor, and timestamp.

No existing rows are modified or deleted. No destructive migration.
Upgrade and downgrade paths are provided. Do NOT run against a live
database without an approved maintenance window.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "2b3c4d5e6f7a"
down_revision: Union[str, Sequence[str], None] = "1a2b3c4d5e6f"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "review_invalidations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "original_review_id",
            sa.Integer(),
            nullable=False,
        ),
        sa.Column(
            "invalidating_review_id",
            sa.Integer(),
            nullable=True,
        ),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "invalidated_by_user_id",
            sa.Integer(),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["invalidating_review_id"],
            ["human_reviews.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["invalidated_by_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["original_review_id"],
            ["human_reviews.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_review_invalidations_created_at",
        "review_invalidations",
        ["created_at"],
    )
    op.create_index(
        "ix_review_invalidations_invalidated_by_user_id",
        "review_invalidations",
        ["invalidated_by_user_id"],
    )
    op.create_index(
        "ix_review_invalidations_invalidating_review_id",
        "review_invalidations",
        ["invalidating_review_id"],
    )
    op.create_index(
        "ix_review_invalidations_original_review_id",
        "review_invalidations",
        ["original_review_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_review_invalidations_original_review_id",
        table_name="review_invalidations",
    )
    op.drop_index(
        "ix_review_invalidations_invalidating_review_id",
        table_name="review_invalidations",
    )
    op.drop_index(
        "ix_review_invalidations_invalidated_by_user_id",
        table_name="review_invalidations",
    )
    op.drop_index(
        "ix_review_invalidations_created_at",
        table_name="review_invalidations",
    )
    op.drop_table("review_invalidations")
