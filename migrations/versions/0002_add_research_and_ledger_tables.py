"""Add research and ledger tables.

Revision ID: 0002_add_research_and_ledger_tables
Revises: 0001_initial_runtime
Create Date: 2026-09-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_add_research_and_ledger_tables"
down_revision: Union[str, None] = "0001_initial_runtime"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. New tables
    op.create_table(
        "research_hypotheses",
        sa.Column("hypothesis_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("goal_id", sa.String(128), nullable=True),
        sa.Column("title", sa.String(256), nullable=False, server_default=""),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("status", sa.String(64), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_research_hypotheses_run_id", "research_hypotheses", ["run_id"]
    )
    op.create_index(
        "ix_research_hypotheses_status", "research_hypotheses", ["status"]
    )

    op.create_table(
        "research_findings",
        sa.Column("finding_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("hypothesis_id", sa.String(128), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.5"),
        sa.Column(
            "evidence_summary", sa.Text(), nullable=False, server_default=""
        ),
        sa.Column(
            "finding_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_research_findings_run_id", "research_findings", ["run_id"])
    op.create_index(
        "ix_research_findings_hypothesis_id", "research_findings", ["hypothesis_id"]
    )
    op.create_index(
        "ix_research_findings_created_at", "research_findings", ["created_at"]
    )

    op.create_table(
        "experiments",
        sa.Column("experiment_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column("hypothesis_id", sa.String(128), nullable=False),
        sa.Column(
            "candidate_id",
            sa.String(128),
            sa.ForeignKey("candidates.candidate_id"),
            nullable=False,
        ),
        sa.Column("parent_experiment_id", sa.String(128), nullable=True),
        sa.Column("experiment_type", sa.String(64), nullable=False),
        sa.Column("decision", sa.String(64), nullable=True),
        sa.Column("metrics", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "rejection_reasons",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column("analysis", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_experiments_run_id", "experiments", ["run_id"])
    op.create_index(
        "ix_experiments_hypothesis_id", "experiments", ["hypothesis_id"]
    )
    op.create_index("ix_experiments_candidate_id", "experiments", ["candidate_id"])

    op.create_table(
        "experiment_ledger",
        sa.Column("entry_id", sa.String(128), primary_key=True),
        sa.Column("run_id", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("hypothesis_id", sa.String(128), nullable=True),
        sa.Column("parent_hypothesis_id", sa.String(128), nullable=True),
        sa.Column("candidate_id", sa.String(128), nullable=True),
        sa.Column("parent_candidate_id", sa.String(128), nullable=True),
        sa.Column("expression", sa.Text(), nullable=True),
        sa.Column("fingerprint", sa.String(128), nullable=True),
        sa.Column("factor_family", sa.String(64), nullable=True),
        sa.Column("universe", sa.String(32), nullable=False, server_default="TOP3000"),
        sa.Column("region", sa.String(32), nullable=False, server_default="USA"),
        sa.Column("delay", sa.String(8), nullable=False, server_default="1"),
        sa.Column("status", sa.String(64), nullable=False, server_default="RECORDED"),
        sa.Column(
            "parameters", sa.JSON(), nullable=False, server_default=sa.text("'{}'")
        ),
        sa.Column("metrics", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column(
            "rejection_reasons",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column("lineage", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        sa.Column(
            "metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")
        ),
    )
    for col in (
        "run_id",
        "event_type",
        "timestamp",
        "hypothesis_id",
        "candidate_id",
        "fingerprint",
        "factor_family",
    ):
        op.create_index(f"ix_experiment_ledger_{col}", "experiment_ledger", [col])
    op.create_index(
        "idx_ledger_run_event", "experiment_ledger", ["run_id", "event_type"]
    )
    op.create_index(
        "idx_ledger_cand_event", "experiment_ledger", ["candidate_id", "event_type"]
    )

    # 2. Existing tables alterations
    with op.batch_alter_table("simulations") as batch_op:
        batch_op.add_column(
            sa.Column("ast_fingerprint", sa.String(128), nullable=True)
        )
        batch_op.add_column(sa.Column("settings_hash", sa.String(128), nullable=True))
        batch_op.create_index(
            "ix_simulations_ast_fingerprint", ["ast_fingerprint"]
        )
        batch_op.create_index("ix_simulations_settings_hash", ["settings_hash"])

    with op.batch_alter_table("submission_operations") as batch_op:
        batch_op.alter_column(
            "candidate_id", existing_type=sa.String(128), nullable=True
        )
        batch_op.add_column(sa.Column("alpha_id", sa.String(256), nullable=True))
        batch_op.add_column(sa.Column("stage", sa.String(32), nullable=True))
        batch_op.add_column(
            sa.Column("date_submitted", sa.DateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("sharpe", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("fitness", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("turnover", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("returns", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("expression", sa.Text(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "checks_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch_op.add_column(
            sa.Column("self_correlation", sa.Float(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "settings_json",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )
        batch_op.add_column(
            sa.Column(
                "raw_payload",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )


def downgrade() -> None:
    # 1. Revert submission_operations
    with op.batch_alter_table("submission_operations") as batch_op:
        batch_op.drop_column("raw_payload")
        batch_op.drop_column("settings_json")
        batch_op.drop_column("self_correlation")
        batch_op.drop_column("checks_json")
        batch_op.drop_column("expression")
        batch_op.drop_column("returns")
        batch_op.drop_column("turnover")
        batch_op.drop_column("fitness")
        batch_op.drop_column("sharpe")
        batch_op.drop_column("date_submitted")
        batch_op.drop_column("stage")
        batch_op.drop_column("alpha_id")
        batch_op.alter_column(
            "candidate_id", existing_type=sa.String(128), nullable=False
        )

    # 2. Revert simulations
    with op.batch_alter_table("simulations") as batch_op:
        batch_op.drop_index("ix_simulations_settings_hash")
        batch_op.drop_index("ix_simulations_ast_fingerprint")
        batch_op.drop_column("settings_hash")
        batch_op.drop_column("ast_fingerprint")

    # 3. Drop new tables
    op.drop_index("idx_ledger_cand_event", table_name="experiment_ledger")
    op.drop_index("idx_ledger_run_event", table_name="experiment_ledger")
    for col in (
        "factor_family",
        "fingerprint",
        "candidate_id",
        "hypothesis_id",
        "timestamp",
        "event_type",
        "run_id",
    ):
        op.drop_index(f"ix_experiment_ledger_{col}", table_name="experiment_ledger")
    op.drop_table("experiment_ledger")

    op.drop_index("ix_experiments_candidate_id", table_name="experiments")
    op.drop_index("ix_experiments_hypothesis_id", table_name="experiments")
    op.drop_index("ix_experiments_run_id", table_name="experiments")
    op.drop_table("experiments")

    op.drop_index("ix_research_findings_created_at", table_name="research_findings")
    op.drop_index("ix_research_findings_hypothesis_id", table_name="research_findings")
    op.drop_index("ix_research_findings_run_id", table_name="research_findings")
    op.drop_table("research_findings")

    op.drop_index("ix_research_hypotheses_status", table_name="research_hypotheses")
    op.drop_index("ix_research_hypotheses_run_id", table_name="research_hypotheses")
    op.drop_table("research_hypotheses")
