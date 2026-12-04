"""durable device investigation evidence and execution protocol contracts

Revision ID: 1a2b3c4d5e6f
Revises: b6c7d8e9f0a1

Additive only: four new tables plus one new nullable column on
human_reviews.

* device_investigation_rounds — durable investigation-round identity
  linked to user, active device, authorized managed project, and the
  existing experience / correction-run lifecycle.
* device_investigation_evidence — append-only evidence records with
  provenance, success/failure/truncation, bounded excerpts, and
  content hashes. Failed and truncated observations are preserved.
* execution_protocol_requests — canonical, immutable execution
  requests binding an approval to exact plan/proposal digests and a
  source-state fingerprint. Single-use, 24-hour expiry.
* execution_protocol_reports — structured execution reports with
  idempotent submission, ordered operation results, before/after
  hashes, backup/rollback state, redacted errors.
* human_reviews.expires_at — approval expiry (24-hour policy);
  NULL for legacy rows.

No existing rows are modified or deleted. No destructive migration.
Upgrade and downgrade paths are provided. Do NOT run against a live
database without an approved maintenance window.
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "1a2b3c4d5e6f"
down_revision: Union[str, Sequence[str], None] = "fd900ba7badc"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = "d1e2f3a4b5c6"


def upgrade() -> None:
    # ------------------------------------------------------------------
    # human_reviews.expires_at (approval expiry, 24-hour policy)
    # ------------------------------------------------------------------
    op.add_column(
        "human_reviews",
        sa.Column(
            "expires_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
    )

    # ------------------------------------------------------------------
    # device_investigation_rounds
    # ------------------------------------------------------------------
    op.create_table(
        "device_investigation_rounds",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("managed_project_id", sa.Integer(), nullable=False),
        sa.Column("experience_id", sa.Integer(), nullable=True),
        sa.Column("correction_run_id", sa.Integer(), nullable=True),
        sa.Column("iteration", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "investigation_engine",
            sa.String(length=20),
            nullable=False,
            server_default="llm",
        ),
        sa.Column("objective", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
            server_default="collecting",
        ),
        sa.Column("outcome", sa.String(length=30), nullable=True),
        sa.Column(
            "evidence_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "successful_evidence_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["correction_run_id"],
            ["correction_runs.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["experience_id"],
            ["engineering_experiences.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["managed_project_id"],
            ["managed_projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_device_investigation_rounds_user_id",
        "device_investigation_rounds",
        ["user_id"],
    )
    op.create_index(
        "ix_device_investigation_rounds_device_id",
        "device_investigation_rounds",
        ["device_id"],
    )
    op.create_index(
        "ix_device_investigation_rounds_project_id",
        "device_investigation_rounds",
        ["managed_project_id"],
    )
    op.create_index(
        "ix_device_investigation_rounds_experience_id",
        "device_investigation_rounds",
        ["experience_id"],
    )
    op.create_index(
        "ix_device_investigation_rounds_correction_run_id",
        "device_investigation_rounds",
        ["correction_run_id"],
    )
    op.create_index(
        "ix_device_investigation_rounds_created_at",
        "device_investigation_rounds",
        ["created_at"],
    )
    op.create_index(
        "ix_device_investigation_rounds_status",
        "device_investigation_rounds",
        ["status"],
    )

    # ------------------------------------------------------------------
    # device_investigation_evidence
    # ------------------------------------------------------------------
    op.create_table(
        "device_investigation_evidence",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "investigation_round_id", sa.Integer(), nullable=False
        ),
        sa.Column("evidence_id", sa.String(length=64), nullable=False),
        sa.Column("action", sa.String(length=40), nullable=False),
        sa.Column("path", sa.String(length=512), nullable=True),
        sa.Column("method", sa.String(length=60), nullable=False),
        sa.Column(
            "success", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column(
            "status",
            sa.String(length=30),
            nullable=False,
            server_default="failed",
        ),
        sa.Column(
            "truncated", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column(
            "redacted", sa.Boolean(), nullable=False, server_default="false"
        ),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column(
            "collected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("failure_reason", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["investigation_round_id"],
            ["device_investigation_rounds.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_device_investigation_evidence_round_id",
        "device_investigation_evidence",
        ["investigation_round_id"],
    )
    op.create_index(
        "ix_device_investigation_evidence_status",
        "device_investigation_evidence",
        ["status"],
    )
    op.create_index(
        "ix_device_investigation_evidence_action",
        "device_investigation_evidence",
        ["action"],
    )
    op.create_index(
        "ix_device_investigation_evidence_collected_at",
        "device_investigation_evidence",
        ["collected_at"],
    )

    # ------------------------------------------------------------------
    # execution_protocol_requests
    # ------------------------------------------------------------------
    op.create_table(
        "execution_protocol_requests",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("nonce", sa.String(length=64), nullable=False),
        sa.Column("correction_run_id", sa.Integer(), nullable=False),
        sa.Column("execution_attempt_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("managed_project_id", sa.Integer(), nullable=False),
        sa.Column("review_id", sa.Integer(), nullable=True),
        sa.Column("reviewer_user_id", sa.Integer(), nullable=True),
        sa.Column("plan_digest", sa.String(length=64), nullable=False),
        sa.Column("proposal_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "source_state_fingerprint", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "operations",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "target_paths",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "allowed_operation_types",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "source_hashes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "proposed_hashes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "verification_criteria_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "is_executed",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("execution_budget_seconds", sa.Integer(), nullable=True),
        sa.Column(
            "publish_disabled",
            sa.Boolean(),
            nullable=False,
            server_default="true",
        ),
        sa.ForeignKeyConstraint(
            ["correction_run_id"],
            ["correction_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["execution_attempt_id"],
            ["experience_attempts.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["managed_project_id"],
            ["managed_projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["review_id"], ["human_reviews.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_user_id"], ["users.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("request_id", name="uq_execution_protocol_requests_request_id"),
        sa.UniqueConstraint("nonce", name="uq_execution_protocol_requests_nonce"),
    )
    op.create_index(
        "ix_execution_protocol_requests_user_id",
        "execution_protocol_requests",
        ["user_id"],
    )
    op.create_index(
        "ix_execution_protocol_requests_device_id",
        "execution_protocol_requests",
        ["device_id"],
    )
    op.create_index(
        "ix_execution_protocol_requests_project_id",
        "execution_protocol_requests",
        ["managed_project_id"],
    )
    op.create_index(
        "ix_execution_protocol_requests_correction_run_id",
        "execution_protocol_requests",
        ["correction_run_id"],
    )
    op.create_index(
        "ix_execution_protocol_requests_expires_at",
        "execution_protocol_requests",
        ["expires_at"],
    )
    op.create_index(
        "ix_execution_protocol_requests_created_at",
        "execution_protocol_requests",
        ["created_at"],
    )
    op.create_index(
        "ix_execution_protocol_requests_is_executed",
        "execution_protocol_requests",
        ["is_executed"],
    )

    # ------------------------------------------------------------------
    # execution_protocol_reports
    # ------------------------------------------------------------------
    op.create_table(
        "execution_protocol_reports",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("attempt_id", sa.String(length=64), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("device_id", sa.Integer(), nullable=False),
        sa.Column("managed_project_id", sa.Integer(), nullable=False),
        sa.Column("plan_digest", sa.String(length=64), nullable=False),
        sa.Column("proposal_digest", sa.String(length=64), nullable=False),
        sa.Column(
            "idempotency_key", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "operation_results",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "before_hashes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column(
            "after_hashes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("backup_reference", sa.String(length=512), nullable=True),
        sa.Column("backup_hash", sa.String(length=64), nullable=True),
        sa.Column("rollback_state", sa.String(length=30), nullable=True),
        sa.Column("redacted_error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "state",
            sa.String(length=30),
            nullable=False,
            server_default="pending",
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.ForeignKeyConstraint(
            ["device_id"], ["devices.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["managed_project_id"],
            ["managed_projects.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "idempotency_key",
            name="uq_execution_protocol_reports_idempotency_key",
        ),
    )
    op.create_index(
        "ix_execution_protocol_reports_request_id",
        "execution_protocol_reports",
        ["request_id"],
    )
    op.create_index(
        "ix_execution_protocol_reports_device_id",
        "execution_protocol_reports",
        ["device_id"],
    )
    op.create_index(
        "ix_execution_protocol_reports_project_id",
        "execution_protocol_reports",
        ["managed_project_id"],
    )
    op.create_index(
        "ix_execution_protocol_reports_user_id",
        "execution_protocol_reports",
        ["user_id"],
    )
    op.create_index(
        "ix_execution_protocol_reports_created_at",
        "execution_protocol_reports",
        ["created_at"],
    )
    op.create_index(
        "ix_execution_protocol_reports_state",
        "execution_protocol_reports",
        ["state"],
    )


def downgrade() -> None:
    # Reverse order of creation, then drop the human_reviews column.
    op.drop_index(
        "ix_execution_protocol_reports_state",
        table_name="execution_protocol_reports",
    )
    op.drop_index(
        "ix_execution_protocol_reports_created_at",
        table_name="execution_protocol_reports",
    )
    op.drop_index(
        "ix_execution_protocol_reports_user_id",
        table_name="execution_protocol_reports",
    )
    op.drop_index(
        "ix_execution_protocol_reports_project_id",
        table_name="execution_protocol_reports",
    )
    op.drop_index(
        "ix_execution_protocol_reports_device_id",
        table_name="execution_protocol_reports",
    )
    op.drop_index(
        "ix_execution_protocol_reports_request_id",
        table_name="execution_protocol_reports",
    )
    op.drop_table("execution_protocol_reports")

    op.drop_index(
        "ix_execution_protocol_requests_is_executed",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_created_at",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_expires_at",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_correction_run_id",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_project_id",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_device_id",
        table_name="execution_protocol_requests",
    )
    op.drop_index(
        "ix_execution_protocol_requests_user_id",
        table_name="execution_protocol_requests",
    )
    op.drop_table("execution_protocol_requests")

    op.drop_index(
        "ix_device_investigation_evidence_collected_at",
        table_name="device_investigation_evidence",
    )
    op.drop_index(
        "ix_device_investigation_evidence_action",
        table_name="device_investigation_evidence",
    )
    op.drop_index(
        "ix_device_investigation_evidence_status",
        table_name="device_investigation_evidence",
    )
    op.drop_index(
        "ix_device_investigation_evidence_round_id",
        table_name="device_investigation_evidence",
    )
    op.drop_table("device_investigation_evidence")

    op.drop_index(
        "ix_device_investigation_rounds_status",
        table_name="device_investigation_rounds",
    )
    op.drop_index(
        "ix_device_investigation_rounds_created_at",
        table_name="device_investigation_rounds",
    )
    op.drop_index(
        "ix_device_investigation_rounds_correction_run_id",
        table_name="device_investigation_rounds",
    )
    op.drop_index(
        "ix_device_investigation_rounds_experience_id",
        table_name="device_investigation_rounds",
    )
    op.drop_index(
        "ix_device_investigation_rounds_project_id",
        table_name="device_investigation_rounds",
    )
    op.drop_index(
        "ix_device_investigation_rounds_device_id",
        table_name="device_investigation_rounds",
    )
    op.drop_index(
        "ix_device_investigation_rounds_user_id",
        table_name="device_investigation_rounds",
    )
    op.drop_table("device_investigation_rounds")

    op.drop_column("human_reviews", "expires_at")
