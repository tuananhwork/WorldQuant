"""Shared helpers for the runtime split modules."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

from sqlalchemy import (
    Engine,
    create_engine,
    event,
    inspect,
    text,
)

from brain_research.config import Settings
from brain_research.domain.models_execution import SimulationResult
from brain_research.persistence.models import (
    Base,
    SimulationRecord,
)

logger = logging.getLogger(__name__)


def enable_sqlite_foreign_keys(engine: Engine) -> None:
    """Enable SQLite foreign key constraint enforcement on connection."""
    if engine.url.get_backend_name() == "sqlite":
        if getattr(engine, "_sqlite_foreign_keys_enabled", False):
            return
        setattr(engine, "_sqlite_foreign_keys_enabled", True)

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: Any, connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()


def create_runtime_engine(
    settings: Settings,
    *,
    enable_foreign_keys: bool | None = None,
) -> Engine:
    """Create an engine and local parent directory without logging the URL."""

    if (
        "PYTEST_CURRENT_TEST" in os.environ
        and ("brain-research.db" in settings.database_url)
        and os.environ.get("ALLOW_PROD_DB_IN_TEST", "").lower() not in ("true", "1")
    ):
        raise RuntimeError(
            "Safety Guard: Pytest is attempting to connect to production/local database (data/brain-research.db)! Use an in-memory or temporary database fixture instead."
        )

    if settings.database_url.startswith("sqlite:///"):
        database_path = settings.database_url.removeprefix("sqlite:///")
        if database_path != ":memory:":
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
    connect_args = {}
    if settings.database_url.startswith("sqlite"):
        connect_args["timeout"] = 60.0
    engine = create_engine(
        settings.database_url, pool_pre_ping=True, connect_args=connect_args
    )
    should_enable = (
        enable_foreign_keys
        if enable_foreign_keys is not None
        else getattr(settings, "enable_sqlite_foreign_keys", False)
    )
    if should_enable and engine.url.get_backend_name() == "sqlite":
        enable_sqlite_foreign_keys(engine)
    if settings.database_url == "sqlite:///:memory:":
        Base.metadata.create_all(engine)
    return engine


def _auto_migrate_missing_columns(engine: Engine) -> None:
    """Ensure missing columns and indexes from newer migrations are automatically added to existing tables."""
    try:
        inspector = inspect(engine)
        existing_tables = set(inspector.get_table_names())
    except Exception as exc:
        logger.warning("Could not inspect database schema: %s", exc)
        return

    with engine.begin() as conn:
        # 1. Add missing columns across all registered Base tables
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue
            try:
                existing_cols = {
                    col["name"] for col in inspector.get_columns(table_name)
                }
            except Exception:
                logger.debug(
                    "Suppressed exception in _auto_migrate_missing_columns()",
                    exc_info=True,
                )
                continue

            for col in table.columns:
                if col.name not in existing_cols:
                    col_type = col.type.compile(engine.dialect)
                    default_clause = ""
                    if col.server_default is not None and hasattr(
                        col.server_default, "arg"
                    ):
                        default_clause = f" DEFAULT {col.server_default.arg}"
                    elif col.default is not None and getattr(
                        col.default, "is_scalar", False
                    ):
                        val = getattr(col.default, "arg", None)
                        if val is not None:
                            default_clause = (
                                f" DEFAULT '{val}'"
                                if isinstance(val, str)
                                else f" DEFAULT {val}"
                            )

                    alter_stmt = f"ALTER TABLE {table_name} ADD COLUMN {col.name} {col_type}{default_clause}"
                    try:
                        conn.execute(text(alter_stmt))
                        logger.info(
                            "Auto-migrated missing column: %s.%s (%s)",
                            table_name,
                            col.name,
                            col_type,
                        )
                    except Exception as exc:
                        logger.warning(
                            "Failed to auto-add column %s.%s: %s",
                            table_name,
                            col.name,
                            exc,
                        )

        # 2. Add missing indexes (SQLite & PostgreSQL support CREATE INDEX IF NOT EXISTS)
        for table_name, table in Base.metadata.tables.items():
            if table_name not in existing_tables:
                continue
            try:
                existing_indexes = {
                    idx["name"] for idx in inspector.get_indexes(table_name)
                }
            except Exception:
                logger.debug(
                    "Suppressed exception in _auto_migrate_missing_columns()",
                    exc_info=True,
                )
                continue

            for index in table.indexes:
                if index.name and index.name not in existing_indexes:
                    cols_csv = ", ".join(c.name for c in index.columns)
                    create_idx_stmt = f"CREATE INDEX IF NOT EXISTS {index.name} ON {table_name} ({cols_csv})"
                    try:
                        conn.execute(text(create_idx_stmt))
                        logger.info(
                            "Auto-created missing index: %s on %s",
                            index.name,
                            table_name,
                        )
                    except Exception as exc:
                        logger.debug(
                            "Index creation skipped for %s: %s", index.name, exc
                        )


def initialize_database(
    engine: Engine,
    *,
    enable_foreign_keys: bool = False,
) -> None:
    """Initialize SQLite/PostgreSQL schema, creating tables and auto-migrating missing columns."""

    try:
        Base.metadata.create_all(engine)
    except Exception as exc:
        if "already exists" not in str(exc).lower():
            raise
    _auto_migrate_missing_columns(engine)
    if enable_foreign_keys and engine.url.get_backend_name() == "sqlite":
        enable_sqlite_foreign_keys(engine)


def _hash_payload(payload: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _iteration_record_key(run_id: str, iteration_id: str) -> str:
    """Scope the projection primary key so ``iteration-1`` can repeat per run."""

    raw = f"{run_id}:{iteration_id}"
    if len(raw) <= 128:
        return raw
    return f"iteration:{hashlib.sha256(raw.encode()).hexdigest()}"


def _simulation_record_key(operation_key: str) -> str:
    """Return a stable primary key within the database column bound."""

    if len(operation_key) <= 128:
        return operation_key
    return f"simulation:{hashlib.sha256(operation_key.encode()).hexdigest()}"


def _update_simulation_record(
    record: SimulationRecord,
    *,
    result: SimulationResult,
    settings: dict[str, str],
) -> None:
    record.execution_mode = result.execution_mode.value
    record.status = result.status.value
    record.settings = settings
    record.metrics = result.metrics
    record.evidence_refs = result.evidence_refs
    record.result_json = result.model_dump(mode="json")
    record.observed_at = result.observed_at
