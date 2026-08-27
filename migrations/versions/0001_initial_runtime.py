"""Create runtime domain tables.

Revision ID: 0001_initial_runtime
Revises:
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_runtime"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "runs",
        sa.Column("run_id", sa.String(128), primary_key=True),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("policy_version", sa.String(128), nullable=False),
        sa.Column("state_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_runs_status", "runs", ["status"])
    op.create_table(
        "iterations",
        sa.Column("iteration_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("state_version", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_iterations_run_id", "iterations", ["run_id"])
    op.create_index("ix_iterations_status", "iterations", ["status"])
    op.create_table(
        "research_packets",
        sa.Column("packet_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("source_manifest", sa.JSON(), nullable=False),
        sa.Column("packet_json", sa.JSON(), nullable=False),
        sa.Column("packet_hash", sa.String(128), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_research_packets_run_id", "research_packets", ["run_id"])
    op.create_index(
        "ix_research_packets_packet_hash", "research_packets", ["packet_hash"]
    )
    op.create_table(
        "candidates",
        sa.Column("candidate_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("iteration_id", sa.String(128), nullable=False),
        sa.Column("expression", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(128), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("lineage", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "run_id", "fingerprint", name="uq_candidate_run_fingerprint"
        ),
    )
    for name, column in (
        ("run_id", "run_id"),
        ("iteration_id", "iteration_id"),
        ("fingerprint", "fingerprint"),
        ("status", "status"),
    ):
        op.create_index(f"ix_candidates_{name}", "candidates", [column])
    op.create_table(
        "simulations",
        sa.Column("simulation_id", sa.String(128), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(128),
            sa.ForeignKey("candidates.candidate_id"),
            nullable=False,
        ),
        sa.Column("operation_key", sa.String(256), nullable=False, unique=True),
        sa.Column("execution_mode", sa.String(64), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("evidence_refs", sa.JSON(), nullable=False),
        sa.Column("result_json", sa.JSON(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_simulations_candidate_id", "simulations", ["candidate_id"])
    op.create_index("ix_simulations_status", "simulations", ["status"])
    op.create_table(
        "evaluations",
        sa.Column("evaluation_id", sa.String(128), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(128),
            sa.ForeignKey("candidates.candidate_id"),
            nullable=False,
        ),
        sa.Column("policy_version", sa.String(128), nullable=False),
        sa.Column("passed", sa.Boolean(), nullable=False),
        sa.Column("scorecard", sa.JSON(), nullable=False),
        sa.Column("rejection_reasons", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_evaluations_candidate_id", "evaluations", ["candidate_id"])
    op.create_table(
        "submission_operations",
        sa.Column("operation_key", sa.String(256), primary_key=True),
        sa.Column(
            "candidate_id",
            sa.String(128),
            sa.ForeignKey("candidates.candidate_id"),
            nullable=False,
        ),
        sa.Column("candidate_fingerprint", sa.String(128), nullable=False),
        sa.Column("request_hash", sa.String(128), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("external_id", sa.String(256)),
        sa.Column("evidence_refs", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_submission_operations_candidate_id",
        "submission_operations",
        ["candidate_id"],
    )
    op.create_index(
        "ix_submission_operations_status", "submission_operations", ["status"]
    )
    op.create_table(
        "audit_events",
        sa.Column("event_id", sa.String(256), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("node", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(128), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_audit_events_run_id", "audit_events", ["run_id"])
    op.create_index("ix_audit_events_occurred_at", "audit_events", ["occurred_at"])
    op.create_table(
        "quota_counters",
        sa.Column("counter_key", sa.String(128), primary_key=True),
        sa.Column("quota_day", sa.String(10), primary_key=True),
        sa.Column("used", sa.Integer(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "run_leases",
        sa.Column("run_id", sa.String(128), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_run_leases_expires_at", "run_leases", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_run_leases_expires_at", table_name="run_leases")
    op.drop_table("run_leases")
    op.drop_table("quota_counters")
    op.drop_index("ix_audit_events_occurred_at", table_name="audit_events")
    op.drop_index("ix_audit_events_run_id", table_name="audit_events")
    op.drop_table("audit_events")
    op.drop_index("ix_submission_operations_status", table_name="submission_operations")
    op.drop_index(
        "ix_submission_operations_candidate_id", table_name="submission_operations"
    )
    op.drop_table("submission_operations")
    op.drop_index("ix_evaluations_candidate_id", table_name="evaluations")
    op.drop_table("evaluations")
    op.drop_index("ix_simulations_status", table_name="simulations")
    op.drop_index("ix_simulations_candidate_id", table_name="simulations")
    op.drop_table("simulations")
    for name in ("status", "fingerprint", "iteration_id", "run_id"):
        op.drop_index(f"ix_candidates_{name}", table_name="candidates")
    op.drop_table("candidates")
    op.drop_index("ix_research_packets_packet_hash", table_name="research_packets")
    op.drop_index("ix_research_packets_run_id", table_name="research_packets")
    op.drop_table("research_packets")
    op.drop_index("ix_iterations_status", table_name="iterations")
    op.drop_index("ix_iterations_run_id", table_name="iterations")
    op.drop_table("iterations")
    op.drop_index("ix_runs_status", table_name="runs")
    op.drop_table("runs")
