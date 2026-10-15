"""Rename theme column to category in experiments and research_findings tables.

Revision ID: 0004_rename_theme_to_category
Revises: 0003_add_self_improving_memory_tables
Create Date: 2026-10-15
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_rename_theme_to_category"
down_revision: Union[str, None] = "0003_add_self_improving_memory_tables"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DROP INDEX IF EXISTS ix_experiments_theme"))
    conn.execute(sa.text("ALTER TABLE experiments RENAME COLUMN theme TO category"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_experiments_category ON experiments (category)"))

    conn.execute(sa.text("DROP INDEX IF EXISTS ix_research_findings_theme"))
    conn.execute(sa.text("ALTER TABLE research_findings RENAME COLUMN theme TO category"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_research_findings_category ON research_findings (category)"))


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DROP INDEX IF EXISTS ix_experiments_category"))
    conn.execute(sa.text("ALTER TABLE experiments RENAME COLUMN category TO theme"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_experiments_theme ON experiments (theme)"))

    conn.execute(sa.text("DROP INDEX IF EXISTS ix_research_findings_category"))
    conn.execute(sa.text("ALTER TABLE research_findings RENAME COLUMN category TO theme"))
    conn.execute(sa.text("CREATE INDEX IF NOT EXISTS ix_research_findings_theme ON research_findings (theme)"))
