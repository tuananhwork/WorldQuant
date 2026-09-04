"""Add self-improving memory tables.

Revision ID: 0003_add_self_improving_memory_tables
Revises: 0002_add_research_and_ledger_tables
Create Date: 2026-09-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_add_self_improving_memory_tables"
down_revision: Union[str, None] = "0002_add_research_and_ledger_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. New tables
    op.create_table(
        "known_correlations",
        sa.Column("id", sa.String(128), primary_key=True),
        sa.Column("alpha_id", sa.String(256), nullable=True),
        sa.Column("expression", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.String(128), nullable=False),
        sa.Column("correlated_alpha_id", sa.String(256), nullable=True),
        sa.Column("max_correlation", sa.Float(), nullable=False),
        sa.Column(
            "toxic_denominators",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column(
            "toxic_operators",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_known_correlations_fingerprint", "known_correlations", ["fingerprint"]
    )
    op.create_index(
        "ix_known_correlations_max_correlation", "known_correlations", ["max_correlation"]
    )

    op.create_table(
        "research_memory_snapshots",
        sa.Column("snapshot_id", sa.String(128), primary_key=True),
        sa.Column(
            "run_id", sa.String(128), sa.ForeignKey("runs.run_id"), nullable=False
        ),
        sa.Column(
            "cartography_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'{}'"),
        ),
        sa.Column(
            "patterns_json",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_research_memory_snapshots_run_id", "research_memory_snapshots", ["run_id"]
    )
    op.create_index(
        "ix_research_memory_snapshots_created_at", "research_memory_snapshots", ["created_at"]
    )

    # 2. Existing tables alterations (SQLite batch-mode compatible)
    with op.batch_alter_table("experiments") as batch_op:
        batch_op.add_column(sa.Column("theme", sa.String(64), nullable=True))
        batch_op.create_index("ix_experiments_theme", ["theme"])

    with op.batch_alter_table("research_findings") as batch_op:
        batch_op.add_column(sa.Column("theme", sa.String(64), nullable=True))
        batch_op.add_column(sa.Column("failure_mode", sa.String(64), nullable=True))
        batch_op.add_column(
            sa.Column(
                "target_fields",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )
        batch_op.create_index("ix_research_findings_theme", ["theme"])
        batch_op.create_index("ix_research_findings_failure_mode", ["failure_mode"])

    with op.batch_alter_table("submission_operations") as batch_op:
        batch_op.add_column(
            sa.Column(
                "pnl_series",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'[]'"),
            )
        )


def downgrade() -> None:
    # 1. Revert existing tables alterations
    with op.batch_alter_table("submission_operations") as batch_op:
        batch_op.drop_column("pnl_series")

    with op.batch_alter_table("research_findings") as batch_op:
        batch_op.drop_index("ix_research_findings_failure_mode")
        batch_op.drop_index("ix_research_findings_theme")
        batch_op.drop_column("target_fields")
        batch_op.drop_column("failure_mode")
        batch_op.drop_column("theme")

    with op.batch_alter_table("experiments") as batch_op:
        batch_op.drop_index("ix_experiments_theme")
        batch_op.drop_column("theme")

    # 2. Drop new tables
    op.drop_index(
        "ix_research_memory_snapshots_created_at",
        table_name="research_memory_snapshots",
    )
    op.drop_index(
        "ix_research_memory_snapshots_run_id",
        table_name="research_memory_snapshots",
    )
    op.drop_table("research_memory_snapshots")

    op.drop_index(
        "ix_known_correlations_max_correlation",
        table_name="known_correlations",
    )
    op.drop_index(
        "ix_known_correlations_fingerprint",
        table_name="known_correlations",
    )
    op.drop_table("known_correlations")
