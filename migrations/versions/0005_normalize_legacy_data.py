"""Normalise legacy rows so stored data matches current domain contracts.

Revision ID: 0005_normalize_legacy_data
Revises: 0004_rename_theme_to_category
Create Date: 2026-10-24

Steps (all idempotent, data-preserving):
1. JSON payloads: rename legacy ``theme`` key to ``category`` (research_packets,
   research_findings, research_memory_snapshots).
2. experiments.decision: stringified evaluation dicts become ACCEPT / REJECT.
3. submission_operations: drop ``date_submitted`` from rows that never reached OS;
   rewrite offset-bearing timestamps as canonical naive UTC.
4. submission_operations.candidate_id becomes nullable (model contract) and the JSON
   columns NOT NULL (SQLite only; PostgreSQL already matches).
5. known_os_daily_pnl table is created when missing.
"""

from __future__ import annotations

import ast
import json
from datetime import datetime, timezone
from typing import Any, Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_normalize_legacy_data"
down_revision: Union[str, None] = "0004_rename_theme_to_category"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

LEGACY_KEY = "".join(["th", "eme"])
CANONICAL_TS = "%Y-%m-%d %H:%M:%S.%f"
DATETIME_COLUMNS = (
    ("submission_operations", "operation_key", "date_submitted"),
    ("submission_operations", "operation_key", "created_at"),
    ("submission_operations", "operation_key", "updated_at"),
    ("candidates", "candidate_id", "created_at"),
)


def _loads(value: Any) -> Any:
    return json.loads(value) if isinstance(value, str) else value


def _rename_key(obj: Any) -> tuple[Any, bool]:
    if not isinstance(obj, dict) or LEGACY_KEY not in obj:
        return obj, False
    out = dict(obj)
    legacy = out.pop(LEGACY_KEY)
    if not out.get("category") and legacy:
        out["category"] = legacy
    return out, True


def _normalize_json_column(conn: sa.Connection, table: str, pk: str, col: str) -> None:
    rows = conn.execute(
        sa.text(f"SELECT {pk}, {col} FROM {table} WHERE CAST({col} AS TEXT) LIKE :p"),
        {"p": f"%{LEGACY_KEY}%"},
    ).fetchall()
    for key, raw in rows:
        data = _loads(raw)
        if isinstance(data, list):
            pairs = [_rename_key(item) for item in data]
            changed, new = any(c for _, c in pairs), [item for item, _ in pairs]
        else:
            new, changed = _rename_key(data)
        if changed:
            value_sql = ":v" if conn.dialect.name == "sqlite" else "CAST(:v AS JSON)"
            conn.execute(
                sa.text(f"UPDATE {table} SET {col} = {value_sql} WHERE {pk} = :k"),
                {"v": json.dumps(new), "k": key},
            )


def _decision_from_repr(text: str) -> str | None:
    try:
        parsed = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return None
    if isinstance(parsed, dict) and isinstance(parsed.get("passed"), bool):
        return "ACCEPT" if parsed["passed"] else "REJECT"
    return None


def _normalize_decisions(conn: sa.Connection) -> None:
    rows = conn.execute(
        sa.text("SELECT experiment_id, decision FROM experiments WHERE decision LIKE '{%'")
    ).fetchall()
    for exp_id, text in rows:
        verdict = _decision_from_repr(text)
        if verdict is not None:
            conn.execute(
                sa.text("UPDATE experiments SET decision = :d WHERE experiment_id = :k"),
                {"d": verdict, "k": exp_id},
            )


def _canonical_utc(value: Any) -> str | None:
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.strftime(CANONICAL_TS)


def _normalize_datetimes(conn: sa.Connection) -> None:
    for table, pk, col in DATETIME_COLUMNS:
        rows = conn.execute(
            sa.text(f"SELECT {pk}, {col} FROM {table} WHERE {col} LIKE '%T%'")
        ).fetchall()
        for key, value in rows:
            fixed = _canonical_utc(value)
            if fixed is not None and fixed != value:
                conn.execute(
                    sa.text(f"UPDATE {table} SET {col} = :v WHERE {pk} = :k"),
                    {"v": fixed, "k": key},
                )


def _clear_phantom_submission_dates(conn: sa.Connection) -> None:
    conn.execute(
        sa.text(
            "UPDATE submission_operations SET date_submitted = NULL "
            "WHERE date_submitted IS NOT NULL AND status != 'SUCCEEDED' "
            "AND COALESCE(stage, '') != 'OS'"
        )
    )


def _relax_submission_schema_sqlite(conn: sa.Connection) -> None:
    cols = {r[1]: r[3] for r in conn.execute(sa.text("PRAGMA table_info(submission_operations)"))}
    if cols.get("candidate_id") == 0 and all(
        cols.get(c) == 1 for c in ("checks_json", "settings_json", "raw_payload")
    ):
        return
    op.execute(sa.text("UPDATE submission_operations SET checks_json='[]' WHERE checks_json IS NULL"))
    op.execute(sa.text("UPDATE submission_operations SET settings_json='{}' WHERE settings_json IS NULL"))
    op.execute(sa.text("UPDATE submission_operations SET raw_payload='{}' WHERE raw_payload IS NULL"))
    with op.batch_alter_table("submission_operations", recreate="always") as batch:
        batch.alter_column("candidate_id", existing_type=sa.String(128), nullable=True)
        batch.alter_column("checks_json", existing_type=sa.JSON(), nullable=False)
        batch.alter_column("settings_json", existing_type=sa.JSON(), nullable=False)
        batch.alter_column("raw_payload", existing_type=sa.JSON(), nullable=False)


def _create_pnl_table_if_missing(conn: sa.Connection) -> None:
    if "known_os_daily_pnl" in sa.inspect(conn).get_table_names():
        return
    op.create_table(
        "known_os_daily_pnl",
        sa.Column("alpha_id", sa.String(64), primary_key=True),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("expression", sa.Text(), nullable=True),
        sa.Column("date_submitted", sa.DateTime(timezone=True), nullable=True),
        sa.Column("region", sa.String(32), nullable=False, server_default="USA"),
        sa.Column("universe", sa.String(32), nullable=False, server_default="TOP3000"),
        sa.Column("sharpe", sa.Float(), nullable=True),
        sa.Column("fitness", sa.Float(), nullable=True),
        sa.Column("turnover", sa.Float(), nullable=True),
        sa.Column("returns", sa.Float(), nullable=True),
        sa.Column("self_correlation", sa.Float(), nullable=True),
        sa.Column("daily_pnl_json", sa.JSON(), nullable=False),
        sa.Column("trading_days_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_known_os_daily_pnl_date_submitted", "known_os_daily_pnl", ["date_submitted"])
    op.create_index("ix_known_os_daily_pnl_region", "known_os_daily_pnl", ["region"])
    op.create_index("ix_known_os_daily_pnl_universe", "known_os_daily_pnl", ["universe"])


def upgrade() -> None:
    conn = op.get_bind()
    _normalize_json_column(conn, "research_packets", "packet_id", "packet_json")
    _normalize_json_column(conn, "research_findings", "finding_id", "finding_json")
    _normalize_json_column(conn, "research_memory_snapshots", "snapshot_id", "patterns_json")
    _normalize_decisions(conn)
    _clear_phantom_submission_dates(conn)
    if conn.dialect.name == "sqlite":
        # SQLite stores datetimes as text; PostgreSQL columns are native
        # timestamps that cannot carry ISO "T" strings and must not be LIKE-scanned.
        _normalize_datetimes(conn)
        _relax_submission_schema_sqlite(conn)
    else:
        op.alter_column("submission_operations", "candidate_id", existing_type=sa.String(128), nullable=True)
    _create_pnl_table_if_missing(conn)


def downgrade() -> None:
    """Data normalisation is intentionally not reversed; restore from backup if needed."""
