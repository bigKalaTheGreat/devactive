"""persist device execution authorization lifecycle (Milestone 3)

Revision ID: 3c4d5e6f7a8b
Revises: 2b3c4d5e6f7a

Additive request lifecycle and report-binding fields. Existing protocol
rows are retained but are not executable without the new canonical
request digest and approval revalidation.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "3c4d5e6f7a8b"
down_revision: Union[str, Sequence[str], None] = "2b3c4d5e6f7a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "execution_protocol_requests",
        sa.Column("delivery_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_execution_protocol_requests_delivery_id",
        "execution_protocol_requests",
        "task_deliveries",
        ["delivery_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_execution_protocol_requests_delivery_id",
        "execution_protocol_requests",
        ["delivery_id"],
    )

    op.add_column(
        "execution_protocol_requests",
        sa.Column("request_digest", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "execution_protocol_requests",
        sa.Column(
            "state",
            sa.String(length=30),
            nullable=False,
            server_default="issued",
        ),
    )
    op.add_column(
        "execution_protocol_requests",
        sa.Column(
            "invalidated_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "execution_protocol_requests",
        sa.Column("terminal_reason", sa.Text(), nullable=True),
    )
    op.execute(
        """
        UPDATE execution_protocol_requests
        SET state = 'interrupted',
            terminal_reason =
                'Legacy request requires fresh review under Milestone 3.'
        """
    )
    op.create_index(
        "ix_execution_protocol_requests_state",
        "execution_protocol_requests",
        ["state"],
    )
    op.create_index(
        "uq_execution_protocol_requests_active_correction",
        "execution_protocol_requests",
        ["correction_run_id"],
        unique=True,
        postgresql_where=sa.text("state IN ('issued', 'executing')"),
        sqlite_where=sa.text("state IN ('issued', 'executing')"),
    )

    op.add_column(
        "execution_protocol_reports",
        sa.Column("nonce", sa.String(length=64), nullable=True),
    )
    op.add_column(
        "execution_protocol_reports",
        sa.Column(
            "execution_attempt_id", sa.Integer(), nullable=True
        ),
    )
    op.add_column(
        "execution_protocol_reports",
        sa.Column("report_digest", sa.String(length=64), nullable=True),
    )
    op.create_foreign_key(
        "fk_execution_protocol_reports_attempt_id",
        "execution_protocol_reports",
        "experience_attempts",
        ["execution_attempt_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_execution_protocol_reports_attempt_id",
        "execution_protocol_reports",
        ["execution_attempt_id"],
    )
    op.create_index(
        "uq_execution_protocol_reports_nonce",
        "execution_protocol_reports",
        ["nonce"],
        unique=True,
        postgresql_where=sa.text("nonce IS NOT NULL"),
        sqlite_where=sa.text("nonce IS NOT NULL"),
    )
    op.execute(
        """
        ALTER TABLE execution_protocol_reports
        ADD CONSTRAINT fk_execution_protocol_reports_request_id
        FOREIGN KEY (request_id)
        REFERENCES execution_protocol_requests (request_id)
        ON DELETE RESTRICT
        NOT VALID
        """
    )


def downgrade() -> None:
    op.execute(
        """
        ALTER TABLE execution_protocol_reports
        DROP CONSTRAINT fk_execution_protocol_reports_request_id
        """
    )
    op.drop_index(
        "uq_execution_protocol_reports_nonce",
        table_name="execution_protocol_reports",
    )
    op.drop_index(
        "ix_execution_protocol_reports_attempt_id",
        table_name="execution_protocol_reports",
    )
    op.drop_constraint(
        "fk_execution_protocol_reports_attempt_id",
        "execution_protocol_reports",
        type_="foreignkey",
    )
    op.drop_column("execution_protocol_reports", "report_digest")
    op.drop_column("execution_protocol_reports", "execution_attempt_id")
    op.drop_column("execution_protocol_reports", "nonce")

    op.drop_index(
        "uq_execution_protocol_requests_active_correction",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_state",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_delivery_id",
        table_name="execution_protocol_requests",
    )
    op.drop_column("execution_protocol_requests", "terminal_reason")
    op.drop_column("execution_protocol_requests", "invalidated_at")
    op.drop_column("execution_protocol_requests", "state")
    op.drop_column("execution_protocol_requests", "request_digest")
    op.drop_constraint(
        "fk_execution_protocol_requests_delivery_id",
        "execution_protocol_requests",
        type_="foreignkey",
    )
    op.drop_column("execution_protocol_requests", "delivery_id")
