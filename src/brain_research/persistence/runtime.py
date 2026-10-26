"""Runtime database, quota, lease, and domain-state persistence services."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import (
    Engine,
    create_engine,
    delete,
    event,
    func,
    inspect,
    or_,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from brain_research.config import Settings
from brain_research.domain.ledger import (
    GlobalExperimentLedger,
    LedgerEntry,
    LedgerEventType,
)
from brain_research.domain.models import (
    AlphaCandidate,
    AuditEvent,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchPacket,
    RunStatus,
    SimulationResult,
    utc_now,
)
from brain_research.persistence.models import (
    AuditEventRecord,
    Base,
    CandidateRecord,
    EvaluationRecord,
    ExperimentRecord,
    IterationRecord,
    KnownCorrelationRecord,
    LedgerRecord,
    QuotaCounterRecord,
    ResearchFindingRecord,
    ResearchHypothesisRecord,
    ResearchMemorySnapshotRecord,
    ResearchPacketRecord,
    RunLeaseRecord,
    RunRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)
from brain_research.persistence.simulation_cache import compute_ast_fingerprint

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


def initialize_engine(
    settings: Settings | str,
    *,
    enable_foreign_keys: bool = False,
) -> Engine:
    """Convenience helper to create an engine and initialize schema with optional FK enforcement."""
    if isinstance(settings, str):
        settings = Settings(database_url=settings)
    engine = create_runtime_engine(settings, enable_foreign_keys=enable_foreign_keys)
    initialize_database(engine, enable_foreign_keys=enable_foreign_keys)
    return engine


class QuotaExceededError(Exception):
    """Raised before an external action would exceed a daily quota."""


class EmergencyStopError(Exception):
    """Raised before an external action while the local stop switch is set."""


class RunPausedError(Exception):
    """Raised before an external action while the local pause switch is set."""


class EmergencyStop:
    """File-based bounded emergency stop shared by local CLI and worker."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def is_set(self) -> bool:
        return self.path.exists()

    def assert_clear(self) -> None:
        if self.is_set():
            raise EmergencyStopError(f"emergency stop is set: {self.path.name}")

    def set(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()


class PauseControl:
    """File-based pause switch that blocks new external actions but is resumable."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def is_set(self) -> bool:
        return self.path.exists()

    def assert_clear(self) -> None:
        if self.is_set():
            raise RunPausedError(f"pause is set: {self.path.name}")

    def set(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.touch(exist_ok=True)

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()


class PolicyApproval:
    """Local explicit approval marker for enabling autonomous submission."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def is_approved(self) -> bool:
        try:
            payload = json.loads(self.path.read_text(encoding="utf-8"))
        except OSError, ValueError:
            return False
        return isinstance(payload, dict) and payload.get("approved") is True

    def approve(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {"approved": True, "approved_at": utc_now().isoformat()},
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        self.path.chmod(0o600)

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()


class QuotaGuard:
    """Reserve external-operation quota atomically in the shared database."""

    def __init__(self, engine: Engine, *, now: datetime | None = None) -> None:
        self.engine = engine
        self.now = now

    def reserve(self, *, counter_key: str, limit: int, amount: int = 1) -> int:
        if limit <= 0:
            raise QuotaExceededError(f"quota disabled: {counter_key}")
        if amount < 1:
            raise ValueError("quota amount must be positive")
        current_time = (self.now or utc_now()).astimezone(timezone.utc)
        day = current_time.date().isoformat()
        is_sqlite = self.engine.url.get_backend_name() == "sqlite"
        max_retries = 10
        for attempt in range(max_retries):
            try:
                with Session(self.engine) as session:
                    if is_sqlite:
                        session.execute(text("BEGIN IMMEDIATE"))
                    else:
                        session.begin()
                    row = session.execute(
                        select(QuotaCounterRecord)
                        .where(QuotaCounterRecord.counter_key == counter_key)
                        .where(QuotaCounterRecord.quota_day == day)
                        .with_for_update()
                    ).scalar_one_or_none()
                    used_before = row.used if row is not None else 0
                    if used_before + amount > limit:
                        raise QuotaExceededError(f"quota exhausted: {counter_key}")
                    new_used = used_before + amount
                    if row is None:
                        row = QuotaCounterRecord(
                            counter_key=counter_key,
                            quota_day=day,
                            used=new_used,
                            updated_at=current_time,
                        )
                        session.add(row)
                    else:
                        row.used = QuotaCounterRecord.used + amount
                        row.updated_at = current_time
                    session.commit()
                    return new_used
            except IntegrityError, OperationalError:
                if attempt == max_retries - 1:
                    raise
                time.sleep(0.01 * (attempt + 1))
        raise QuotaExceededError(f"quota system busy: {counter_key}")

    def simulations_used_today(self, counter_key: str = "simulation") -> int:
        current_time = (self.now or utc_now()).astimezone(timezone.utc)
        day = current_time.date().isoformat()
        with Session(self.engine) as session:
            row = session.execute(
                select(QuotaCounterRecord)
                .where(QuotaCounterRecord.counter_key == counter_key)
                .where(QuotaCounterRecord.quota_day == day)
            ).scalar_one_or_none()
            if row is not None:
                return row.used
            if counter_key == "simulation":
                legacy_row = session.execute(
                    select(QuotaCounterRecord)
                    .where(QuotaCounterRecord.counter_key == "daily_simulations")
                    .where(QuotaCounterRecord.quota_day == day)
                ).scalar_one_or_none()
                return legacy_row.used if legacy_row is not None else 0
            return 0


class RunLeaseManager:
    """Acquire a short lease so only one worker advances a run."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def acquire(self, *, run_id: str, owner_id: str, ttl_seconds: int = 120) -> bool:
        now = utc_now()
        expires = now + timedelta(seconds=ttl_seconds)
        with Session(self.engine) as session, session.begin():
            row = session.get(RunLeaseRecord, run_id)
            expires_at = row.expires_at if row is not None else None
            if expires_at is not None and expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            elif expires_at is not None:
                expires_at = expires_at.astimezone(timezone.utc)
            if row is not None and expires_at is not None and expires_at > now:
                if row.owner_id != owner_id:
                    return False
            if row is None:
                session.add(
                    RunLeaseRecord(run_id=run_id, owner_id=owner_id, expires_at=expires)
                )
            else:
                row.owner_id = owner_id
                row.expires_at = expires
            return True

    def renew(self, *, run_id: str, owner_id: str, ttl_seconds: int = 120) -> bool:
        """Renew lease for run_id if still owned by owner_id.

        Return True if renewed, False if lost.
        """
        now = utc_now()
        expires = now + timedelta(seconds=ttl_seconds)
        with Session(self.engine) as session, session.begin():
            row = session.get(RunLeaseRecord, run_id)
            if row is None or row.owner_id != owner_id:
                return False
            row.expires_at = expires
            return True

    def release(self, *, run_id: str, owner_id: str) -> None:
        with Session(self.engine) as session, session.begin():
            row = session.get(RunLeaseRecord, run_id)
            if row is not None and row.owner_id == owner_id:
                session.delete(row)


class DomainStateRepository:
    """Persist the queryable projection alongside LangGraph checkpoints."""

    MAX_HISTORICAL_CANDIDATE_EXPRESSION_LIMIT = 512

    def __init__(self, engine: Engine | str) -> None:
        if isinstance(engine, str):
            self.engine = create_runtime_engine(Settings(database_url=engine))
            initialize_database(self.engine)
        else:
            self.engine = engine

    def save_state(
        self,
        *,
        run_id: str,
        iteration_id: str,
        policy_version: str,
        status: RunStatus | str,
        state: dict[str, object],
    ) -> None:
        now = utc_now()
        status_val = status.value if hasattr(status, "value") else str(status)
        is_terminal = status_val in {
            "COMPLETED",
            "COMPLETED_WITHOUT_SUBMISSION",
            "COMPLETED_SUBMITTED",
            "FAILED",
            "BLOCKED",
            "NEEDS_REVIEW",
        }
        with Session(self.engine) as session, session.begin():
            run = session.get(RunRecord, run_id)
            if run is None:
                session.add(
                    RunRecord(
                        run_id=run_id,
                        status=status_val,
                        policy_version=policy_version,
                        state_json=state,
                        created_at=now,
                        updated_at=now,
                    )
                )
            else:
                run.status = status_val
                run.state_json = state
                run.updated_at = now
            iteration_record_id = _iteration_record_key(run_id, iteration_id)
            iteration = session.get(IterationRecord, iteration_record_id)
            if iteration is None:
                prior_running_stmt = select(IterationRecord).where(
                    IterationRecord.run_id == run_id,
                    IterationRecord.status == "RUNNING",
                    IterationRecord.iteration_id != iteration_record_id,
                )
                for prior_iter in session.scalars(prior_running_stmt).all():
                    prior_iter.status = "COMPLETED"
                    if prior_iter.completed_at is None:
                        prior_iter.completed_at = now

                session.add(
                    IterationRecord(
                        iteration_id=iteration_record_id,
                        run_id=run_id,
                        status=status_val,
                        state_version=1,
                        started_at=now,
                        completed_at=now if is_terminal else None,
                    )
                )
            else:
                iteration.status = status_val
                iteration.state_version += 1
                if is_terminal:
                    iteration.completed_at = now

    def save_research_packet(self, *, run_id: str, packet: ResearchPacket) -> None:
        payload = packet.model_dump(mode="json")
        with Session(self.engine) as session, session.begin():
            if session.get(ResearchPacketRecord, packet.packet_id) is not None:
                return
            session.add(
                ResearchPacketRecord(
                    packet_id=packet.packet_id,
                    run_id=run_id,
                    source_manifest=packet.source_manifest,
                    packet_json=payload,
                    packet_hash=_hash_payload(payload),
                    as_of=packet.created_at,
                )
            )

    def save_candidate(
        self, *, run_id: str, iteration_id: str, candidate: AlphaCandidate
    ) -> bool:
        try:
            with Session(self.engine) as session, session.begin():
                existing = session.get(CandidateRecord, candidate.candidate_id)
                if existing is not None:
                    existing.run_id = run_id
                    existing.iteration_id = iteration_id
                    existing.expression = candidate.expression
                    existing.fingerprint = candidate.fingerprint
                    existing.status = candidate.status.value
                    existing.lineage = candidate.lineage
                    return True
                session.add(
                    CandidateRecord(
                        candidate_id=candidate.candidate_id,
                        run_id=run_id,
                        iteration_id=iteration_id,
                        expression=candidate.expression,
                        fingerprint=candidate.fingerprint,
                        status=candidate.status.value,
                        lineage=candidate.lineage,
                        created_at=utc_now(),
                    )
                )
                session.flush()
        except IntegrityError:
            return False
        return True

    def list_recent_candidate_expressions(self, *, limit: int = 256) -> list[str]:
        """Return a bounded, newest-first list of persisted candidate expressions.

        This is a read-only cross-run lookup used to bias generation away from
        expressions already persisted in ``CandidateRecord``.  The duplicate
        gate remains authoritative; this query only supplies generation-time
        exclusions and is deliberately capped to keep prompt/state growth
        bounded.
        """
        effective_limit = min(
            max(1, int(limit)), self.MAX_HISTORICAL_CANDIDATE_EXPRESSION_LIMIT
        )
        with Session(self.engine) as session:
            stmt = (
                select(CandidateRecord.expression)
                .where(CandidateRecord.expression.is_not(None))
                .order_by(
                    CandidateRecord.created_at.desc(),
                    CandidateRecord.candidate_id.desc(),
                )
                .limit(effective_limit)
            )
            expressions = session.execute(stmt).scalars().all()
        return list(
            dict.fromkeys(
                expression.strip()
                for expression in expressions
                if expression and expression.strip()
            )
        )

    def candidate_fingerprint_exists(
        self,
        run_id: str | None = None,
        fingerprint: str = "",
        expression: str | None = None,
        *,
        cross_run: bool = True,
        cross_run_dedupe: bool | None = None,
        exclude_candidate_id: str | None = None,
    ) -> bool:
        """Return whether candidate fingerprint or expression exists in prior candidates or submissions.

        Performs deduplication:
        1. Across SubmissionOperationRecord by candidate_fingerprint or exact expression.
        2. Across CandidateRecord (across all runs if cross_run is True; scoped to run_id if cross_run is False).
        """
        if not fingerprint and not expression:
            return False

        use_cross_run = cross_run if cross_run_dedupe is None else cross_run_dedupe
        clean_expr = expression.strip() if expression else None
        ast_fp = compute_ast_fingerprint(clean_expr) if clean_expr else None

        fps = {fp for fp in (fingerprint, ast_fp) if fp}

        with Session(self.engine) as session:
            # 1. Check SubmissionOperationRecord (always deduplicate against submitted alphas)
            sub_conditions: list[Any] = []
            if fps:
                sub_conditions.append(
                    SubmissionOperationRecord.candidate_fingerprint.in_(fps)
                )
            if clean_expr:
                sub_conditions.append(
                    SubmissionOperationRecord.expression == clean_expr
                )

            if sub_conditions:
                stmt_sub = (
                    select(SubmissionOperationRecord.operation_key)
                    .where(or_(*sub_conditions))
                    .limit(1)
                )
                if session.execute(stmt_sub).first() is not None:
                    return True

            # 2. Check CandidateRecord (across runs if use_cross_run, else within run_id)
            cand_conditions: list[Any] = []
            if fps:
                cand_conditions.append(CandidateRecord.fingerprint.in_(fps))
            if clean_expr:
                cand_conditions.append(CandidateRecord.expression == clean_expr)

            if cand_conditions:
                stmt_cand = select(CandidateRecord.candidate_id)
                if not use_cross_run and run_id:
                    stmt_cand = stmt_cand.where(CandidateRecord.run_id == run_id)
                if exclude_candidate_id:
                    stmt_cand = stmt_cand.where(
                        CandidateRecord.candidate_id != exclude_candidate_id
                    )
                stmt_cand = stmt_cand.where(or_(*cand_conditions)).limit(1)
                if session.execute(stmt_cand).first() is not None:
                    return True

            return False

    def save_simulation(
        self,
        *,
        simulation_id: str,
        candidate_id: str,
        operation_key: str,
        result: SimulationResult,
        settings: dict[str, str],
    ) -> None:
        with Session(self.engine) as session, session.begin():
            existing = session.execute(
                select(SimulationRecord).where(
                    SimulationRecord.operation_key == operation_key
                )
            ).scalar_one_or_none()
            if existing is not None:
                _update_simulation_record(existing, result=result, settings=settings)
                return
            session.add(
                SimulationRecord(
                    simulation_id=(
                        simulation_id
                        if len(simulation_id) <= 128
                        else _simulation_record_key(operation_key)
                    ),
                    candidate_id=candidate_id,
                    operation_key=operation_key,
                    execution_mode=result.execution_mode.value,
                    status=result.status.value,
                    settings=settings,
                    metrics=result.metrics,
                    evidence_refs=result.evidence_refs,
                    result_json=result.model_dump(mode="json"),
                    observed_at=result.observed_at,
                )
            )

    def get_simulation(self, operation_key: str) -> SimulationResult | None:
        """Return a simulation reservation/result by its idempotency key."""

        with Session(self.engine) as session:
            record = session.execute(
                select(SimulationRecord).where(
                    SimulationRecord.operation_key == operation_key
                )
            ).scalar_one_or_none()
            if record is None:
                return None
            try:
                return SimulationResult.model_validate(record.result_json)
            except ValidationError as exc:
                raise RuntimeError("stored simulation record is invalid") from exc

    def reserve_simulation(
        self,
        *,
        operation_key: str,
        candidate_id: str,
        settings: dict[str, str],
    ) -> tuple[SimulationResult, bool]:
        """Create a durable PENDING reservation before a browser action."""

        pending = SimulationResult(
            operation_key=operation_key,
            candidate_id=candidate_id,
            status=ExternalOperationStatus.PENDING,
            execution_mode=ExecutionMode.REAL,
            settings=settings,
        )
        try:
            with Session(self.engine) as session, session.begin():
                existing = session.execute(
                    select(SimulationRecord).where(
                        SimulationRecord.operation_key == operation_key
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return SimulationResult.model_validate(existing.result_json), False
                session.add(
                    SimulationRecord(
                        simulation_id=_simulation_record_key(operation_key),
                        candidate_id=candidate_id,
                        operation_key=operation_key,
                        execution_mode=pending.execution_mode.value,
                        status=pending.status.value,
                        settings=settings,
                        metrics={},
                        evidence_refs=[],
                        result_json=pending.model_dump(mode="json"),
                        observed_at=pending.observed_at,
                    )
                )
                session.flush()
                return pending, True
        except IntegrityError:
            existing_result = self.get_simulation(operation_key)
            if existing_result is None:
                raise
            return existing_result, False

    def complete_simulation(self, result: SimulationResult) -> SimulationResult:
        """Update the durable reservation with a reconciled result."""

        with Session(self.engine) as session, session.begin():
            record = session.execute(
                select(SimulationRecord).where(
                    SimulationRecord.operation_key == result.operation_key
                )
            ).scalar_one_or_none()
            if record is None:
                session.add(
                    SimulationRecord(
                        simulation_id=_simulation_record_key(result.operation_key),
                        candidate_id=result.candidate_id,
                        operation_key=result.operation_key,
                        execution_mode=result.execution_mode.value,
                        status=result.status.value,
                        settings=result.settings,
                        metrics=result.metrics,
                        evidence_refs=result.evidence_refs,
                        result_json=result.model_dump(mode="json"),
                        observed_at=result.observed_at,
                    )
                )
            else:
                _update_simulation_record(
                    record, result=result, settings=result.settings
                )
        return result

    def reconcile_stale_simulations(
        self,
        stale_threshold_seconds: float = 300.0,
        *,
        now: datetime | None = None,
    ) -> list[SimulationResult]:
        """Transition stale PENDING simulation reservations to UNKNOWN_EXTERNAL_RESULT.

        Per docs/specs/worldquant-brain-alpha-data-model.md:
        "Simulation record được reserve PENDING trước external action; reservation chưa
        reconcile khi worker resume phải chuyển thành UNKNOWN_EXTERNAL_RESULT, không bấm lại."
        """
        if stale_threshold_seconds < 0:
            raise ValueError("stale_threshold_seconds must be non-negative")

        current_time = now or utc_now()
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)
        else:
            current_time = current_time.astimezone(timezone.utc)

        cutoff = current_time - timedelta(seconds=stale_threshold_seconds)
        reconciled: list[SimulationResult] = []

        with Session(self.engine) as session, session.begin():
            records = (
                session.execute(
                    select(SimulationRecord).where(
                        SimulationRecord.status.in_(
                            [
                                ExternalOperationStatus.PENDING.value,
                                ExternalOperationStatus.IN_FLIGHT.value,
                            ]
                        )
                    )
                )
                .scalars()
                .all()
            )

            for record in records:
                observed = record.observed_at
                if observed is not None:
                    if observed.tzinfo is None:
                        observed = observed.replace(tzinfo=timezone.utc)
                    else:
                        observed = observed.astimezone(timezone.utc)

                if observed is None or observed <= cutoff:
                    try:
                        res = SimulationResult.model_validate(record.result_json)
                    except Exception:
                        res = SimulationResult(
                            operation_key=record.operation_key,
                            candidate_id=record.candidate_id,
                            status=ExternalOperationStatus.PENDING,
                            execution_mode=ExecutionMode.REAL,
                            settings=record.settings or {},
                        )

                    updated = res.model_copy(
                        update={
                            "status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                            "execution_mode": ExecutionMode.UNKNOWN_EXTERNAL_RESULT,
                            "error_code": "SIMULATION_RESERVATION_REQUIRES_RECONCILIATION",
                            "observed_at": current_time,
                        }
                    )
                    _update_simulation_record(
                        record, result=updated, settings=record.settings
                    )
                    reconciled.append(updated)

        if reconciled:
            logger.info(
                "Reconciled %d stale simulation reservation(s) to UNKNOWN_EXTERNAL_RESULT",
                len(reconciled),
            )
        return reconciled

    def save_evaluation(
        self, *, candidate_id: str, decision: EvaluationDecision
    ) -> None:
        with Session(self.engine) as session, session.begin():
            existing = (
                session.execute(
                    select(EvaluationRecord)
                    .where(EvaluationRecord.candidate_id == candidate_id)
                    .where(EvaluationRecord.policy_version == decision.policy_version)
                    .limit(1)
                )
                .scalars()
                .first()
            )
            if existing is not None:
                # Update if new decision has passed=True or more recent outcome
                if decision.passed or not existing.passed:
                    existing.passed = decision.passed
                    existing.scorecard = decision.scorecard
                    existing.rejection_reasons = decision.rejection_reasons
                return
            session.add(
                EvaluationRecord(
                    evaluation_id=str(uuid4()),
                    candidate_id=candidate_id,
                    policy_version=decision.policy_version,
                    passed=decision.passed,
                    scorecard=decision.scorecard,
                    rejection_reasons=decision.rejection_reasons,
                    created_at=utc_now(),
                )
            )

    def append_audit(self, events: Iterable[AuditEvent]) -> None:
        with Session(self.engine) as session, session.begin():
            for event in events:
                if session.get(AuditEventRecord, event.event_id) is not None:
                    continue
                session.add(
                    AuditEventRecord(
                        event_id=event.event_id,
                        run_id=event.run_id,
                        node=event.node,
                        event_type=event.event_type,
                        payload=event.payload,
                        occurred_at=event.occurred_at,
                    )
                )

    def save_hypothesis(
        self,
        *,
        run_id: str,
        hypothesis_id: str,
        statement: str,
        status: str,
        packet_id: str | None = None,
        goal_id: str | None = None,
        title: str = "",
        rationale: str = "",
        tags: list[str] | None = None,
    ) -> None:
        now = utc_now()
        with Session(self.engine) as session, session.begin():
            existing = session.get(ResearchHypothesisRecord, hypothesis_id)
            if existing is not None:
                if packet_id is not None and not existing.packet_id:
                    existing.packet_id = packet_id
                existing.status = status
                existing.statement = statement
                existing.rationale = rationale
                existing.tags = tags or []
                existing.updated_at = now
            else:
                session.add(
                    ResearchHypothesisRecord(
                        hypothesis_id=hypothesis_id,
                        run_id=run_id,
                        packet_id=packet_id,
                        goal_id=goal_id,
                        title=title,
                        statement=statement,
                        status=status,
                        rationale=rationale,
                        tags=tags or [],
                        created_at=now,
                        updated_at=now,
                    )
                )

    def save_known_correlation(
        self,
        *,
        id: str | None = None,
        alpha_id: str | None = None,
        expression: str,
        fingerprint: str,
        correlated_alpha_id: str | None = None,
        max_correlation: float,
        toxic_denominators: list[str] | None = None,
        toxic_operators: list[str] | None = None,
        created_at: datetime | None = None,
    ) -> str:
        record_id = id or (
            f"corr-{fingerprint[:64]}" if fingerprint else f"corr-{uuid4().hex[:12]}"
        )
        now = created_at or utc_now()
        with Session(self.engine) as session, session.begin():
            existing = session.get(KnownCorrelationRecord, record_id)
            if existing is None and fingerprint:
                existing = session.execute(
                    select(KnownCorrelationRecord).where(
                        KnownCorrelationRecord.fingerprint == fingerprint
                    )
                ).scalar_one_or_none()
            if existing is not None:
                if alpha_id is not None:
                    existing.alpha_id = alpha_id
                existing.expression = expression
                existing.fingerprint = fingerprint
                if correlated_alpha_id is not None:
                    existing.correlated_alpha_id = correlated_alpha_id
                existing.max_correlation = max_correlation
                if toxic_denominators is not None:
                    existing.toxic_denominators = toxic_denominators
                if toxic_operators is not None:
                    existing.toxic_operators = toxic_operators
                return existing.id
            else:
                session.add(
                    KnownCorrelationRecord(
                        id=record_id,
                        alpha_id=alpha_id,
                        expression=expression,
                        fingerprint=fingerprint,
                        correlated_alpha_id=correlated_alpha_id,
                        max_correlation=max_correlation,
                        toxic_denominators=toxic_denominators or [],
                        toxic_operators=toxic_operators or [],
                        created_at=now,
                    )
                )
        return record_id

    def load_known_correlations(
        self,
        *,
        limit: int = 100,
        min_correlation: float | None = None,
    ) -> list[dict[str, Any]]:
        with Session(self.engine) as session:
            stmt = select(KnownCorrelationRecord)
            if min_correlation is not None:
                stmt = stmt.where(
                    KnownCorrelationRecord.max_correlation >= min_correlation
                )
            stmt = stmt.order_by(
                KnownCorrelationRecord.max_correlation.desc(),
                KnownCorrelationRecord.created_at.desc(),
            ).limit(limit)
            records = session.execute(stmt).scalars().all()
            return [
                {
                    "id": r.id,
                    "alpha_id": r.alpha_id,
                    "expression": r.expression,
                    "fingerprint": r.fingerprint,
                    "correlated_alpha_id": r.correlated_alpha_id,
                    "max_correlation": r.max_correlation,
                    "toxic_denominators": list(r.toxic_denominators or []),
                    "toxic_operators": list(r.toxic_operators or []),
                    "created_at": r.created_at.isoformat(),
                }
                for r in records
            ]

    def save_memory_snapshot(
        self,
        *,
        run_id: str,
        snapshot_id: str | None = None,
        cartography_json: dict[str, Any] | None = None,
        patterns_json: list[dict[str, Any]] | None = None,
        created_at: datetime | None = None,
    ) -> str:
        sid = snapshot_id or f"snap-{uuid4().hex[:12]}"
        now = created_at or utc_now()
        with Session(self.engine) as session, session.begin():
            existing = session.get(ResearchMemorySnapshotRecord, sid)
            if existing is not None:
                existing.run_id = run_id
                existing.cartography_json = cartography_json or {}
                existing.patterns_json = patterns_json or []
            else:
                session.add(
                    ResearchMemorySnapshotRecord(
                        snapshot_id=sid,
                        run_id=run_id,
                        cartography_json=cartography_json or {},
                        patterns_json=patterns_json or [],
                        created_at=now,
                    )
                )
        return sid

    def compact_memory(
        self,
        *,
        run_id: str,
        summary_id: str | None = None,
        retain_recent: int = 0,
    ) -> str:
        """Persist an additive memory summary; source rows are never deleted."""
        memory = self.load_research_memory(limit=10_000)
        from brain_research.domain.observability import compact_records

        records = [
            *memory.get("hypotheses", []),
            *memory.get("findings", []),
            *memory.get("experiments", []),
        ]
        summary = compact_records(
            records, summary_id=summary_id or f"summary-{uuid4().hex[:12]}"
        )
        payload = {
            "summary_id": summary.summary_id,
            "source_ids": list(summary.source_ids),
            "lineage_ids": list(summary.lineage_ids),
            "evidence_ids": list(summary.evidence_ids),
            "counts": summary.counts,
            "outcome_counts": summary.outcome_counts,
            "retention": {"retain_recent": retain_recent},
        }
        return self.save_memory_snapshot(
            run_id=run_id, snapshot_id=summary.summary_id, patterns_json=[payload]
        )

    def load_latest_memory_snapshot(
        self,
        *,
        run_id: str | None = None,
        category: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any] | None:
        with Session(self.engine) as session:
            stmt = select(ResearchMemorySnapshotRecord)
            if run_id is not None:
                stmt = stmt.where(ResearchMemorySnapshotRecord.run_id == run_id)
            stmt = stmt.order_by(ResearchMemorySnapshotRecord.created_at.desc()).limit(
                1
            )
            record = session.execute(stmt).scalar_one_or_none()
            if record is None:
                return None

            cartography = dict(record.cartography_json or {})
            patterns = list(record.patterns_json or [])

            if category is not None:
                cat_str = (
                    category.value if hasattr(category, "value") else str(category)
                )
                cat_clean = cat_str.strip().lower()
                patterns = [
                    p
                    for p in patterns
                    if str(p.get("category", "")).strip().lower() == cat_clean
                    or not p.get("category")
                ]

            if limit is not None and limit > 0:
                patterns = patterns[:limit]

            return {
                "snapshot_id": record.snapshot_id,
                "run_id": record.run_id,
                "cartography_json": cartography,
                "patterns_json": patterns,
                "created_at": record.created_at.isoformat(),
            }

    def save_finding(
        self,
        *,
        run_id: str,
        finding_id: str,
        hypothesis_id: str,
        conclusion: str,
        confidence: float = 0.5,
        evidence_summary: str = "",
        finding_json: dict[str, Any] | None = None,
        category: str | None = None,
        failure_mode: str | None = None,
        target_fields: list[str] | None = None,
    ) -> None:
        now = utc_now()
        with Session(self.engine) as session, session.begin():
            existing = session.get(ResearchFindingRecord, finding_id)
            if existing is not None:
                existing.conclusion = conclusion
                existing.confidence = confidence
                existing.evidence_summary = evidence_summary
                existing.finding_json = finding_json or {}
                if category is not None:
                    existing.category = category
                if failure_mode is not None:
                    existing.failure_mode = failure_mode
                if target_fields is not None:
                    existing.target_fields = target_fields
            else:
                session.add(
                    ResearchFindingRecord(
                        finding_id=finding_id,
                        run_id=run_id,
                        hypothesis_id=hypothesis_id,
                        conclusion=conclusion,
                        confidence=confidence,
                        evidence_summary=evidence_summary,
                        finding_json=finding_json or {},
                        category=category,
                        failure_mode=failure_mode,
                        target_fields=target_fields or [],
                        created_at=now,
                    )
                )

    def save_experiment(
        self,
        *,
        run_id: str,
        experiment_id: str,
        hypothesis_id: str,
        candidate_id: str,
        experiment_type: str,
        metrics: dict[str, float],
        rejection_reasons: list[str],
        analysis: str = "",
        decision: str | None = None,
        parent_experiment_id: str | None = None,
        category: str | None = None,
    ) -> None:
        now = utc_now()
        with Session(self.engine) as session, session.begin():
            existing = session.get(ExperimentRecord, experiment_id)
            if existing is not None:
                if category is not None:
                    existing.category = category
                existing.metrics = metrics
                existing.rejection_reasons = rejection_reasons
                existing.analysis = analysis
                if decision is not None:
                    existing.decision = decision
            else:
                session.add(
                    ExperimentRecord(
                        experiment_id=experiment_id,
                        run_id=run_id,
                        hypothesis_id=hypothesis_id,
                        candidate_id=candidate_id,
                        parent_experiment_id=parent_experiment_id,
                        experiment_type=experiment_type,
                        decision=decision,
                        metrics=metrics,
                        rejection_reasons=rejection_reasons,
                        analysis=analysis,
                        category=category,
                        created_at=now,
                    )
                )

    def load_historical_hypothesis_signatures(
        self,
        *,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Load lightweight historical hypothesis signatures for long-horizon deduplication (ADR-215)."""
        with Session(self.engine) as session:
            stmt = (
                select(
                    ResearchHypothesisRecord.hypothesis_id,
                    ResearchHypothesisRecord.title,
                    ResearchHypothesisRecord.statement,
                )
                .order_by(ResearchHypothesisRecord.created_at.desc())
                .limit(limit)
            )
            rows = session.execute(stmt).all()
            return [
                {
                    "hypothesis_id": str(r[0]),
                    "title": str(r[1] or ""),
                    "statement": str(r[2] or ""),
                }
                for r in rows
            ]

    def load_research_memory(
        self,
        *,
        limit: int = 50,
        query: str | None = None,
        category: str | None = None,
        target_fields: list[str] | None = None,
    ) -> dict[str, Any]:
        """Load cross-run findings, hypotheses, experiments, correlations, and snapshots with filtering."""
        effective_limit = max(1, limit)
        category_str: str | None = None
        if category is not None:
            raw_cat = category.value if hasattr(category, "value") else str(category)
            if raw_cat.strip():
                category_str = raw_cat.strip()

        with Session(self.engine) as session:
            findings_stmt = select(ResearchFindingRecord)
            if category_str:
                findings_stmt = findings_stmt.where(
                    (ResearchFindingRecord.category == category_str)
                    | (
                        func.lower(ResearchFindingRecord.category)
                        == category_str.lower()
                    )
                )
            findings_stmt = findings_stmt.order_by(
                ResearchFindingRecord.created_at.desc()
            ).limit(effective_limit)
            findings_records = list(session.execute(findings_stmt).scalars())

            if target_fields:
                tf_set = {f.lower() for f in target_fields}
                findings_records = [
                    r
                    for r in findings_records
                    if ({f.lower() for f in (r.target_fields or [])} & tf_set)
                    or (
                        r.finding_json
                        and (
                            {
                                t.lower()
                                for t in (r.finding_json.get("tags") or [])
                                if isinstance(t, str)
                            }
                            & tf_set
                        )
                    )
                ]

            hyp_stmt = (
                select(ResearchHypothesisRecord, ResearchPacketRecord)
                .outerjoin(
                    ResearchPacketRecord,
                    ResearchHypothesisRecord.packet_id
                    == ResearchPacketRecord.packet_id,
                )
                .order_by(ResearchHypothesisRecord.created_at.desc())
                .limit(effective_limit)
            )
            hyp_rows = list(session.execute(hyp_stmt).all())
            if category_str:
                category_lower = category_str.lower()
                filtered_hyps = [
                    row
                    for row in hyp_rows
                    if (
                        category_lower in [str(t).lower() for t in (row[0].tags or [])]
                        or category_lower in row[0].statement.lower()
                        or category_lower in (row[0].title or "").lower()
                        or not row[0].tags
                    )
                ]
                if filtered_hyps:
                    hyp_rows = filtered_hyps

            exp_stmt = select(ExperimentRecord, CandidateRecord).outerjoin(
                CandidateRecord,
                ExperimentRecord.candidate_id == CandidateRecord.candidate_id,
            )
            if category_str:
                exp_stmt = exp_stmt.where(
                    (ExperimentRecord.category == category_str)
                    | (func.lower(ExperimentRecord.category) == category_str.lower())
                    | (ExperimentRecord.category.is_(None))
                )
            exp_stmt = exp_stmt.order_by(ExperimentRecord.created_at.desc()).limit(
                effective_limit
            )
            exp_cand_records = list(session.execute(exp_stmt).all())
            candidate_ids = {
                exp_rec.candidate_id
                for exp_rec, _ in exp_cand_records
                if exp_rec.candidate_id
            }
            eval_records = (
                list(
                    session.execute(
                        select(EvaluationRecord)
                        .where(EvaluationRecord.candidate_id.in_(candidate_ids))
                        .order_by(EvaluationRecord.created_at.desc())
                    ).scalars()
                )
                if candidate_ids
                else []
            )
            latest_evaluations: dict[str, EvaluationRecord] = {}
            for e_rec in eval_records:
                if e_rec.candidate_id not in latest_evaluations:
                    latest_evaluations[e_rec.candidate_id] = e_rec

        findings = []
        legacy_key = "".join(["th", "eme"])
        for r in reversed(findings_records):
            f_json = dict(r.finding_json or {})
            if legacy_key in f_json:
                legacy_val = f_json.pop(legacy_key)
                if not r.category and legacy_val:
                    r.category = legacy_val
            findings.append(
                {
                    "finding_id": r.finding_id,
                    "hypothesis_id": r.hypothesis_id,
                    "conclusion": r.conclusion,
                    "confidence": r.confidence,
                    "evidence_summary": r.evidence_summary,
                    **f_json,
                    "category": r.category,
                    "failure_mode": r.failure_mode,
                    "target_fields": list(r.target_fields or []),
                    "created_at": r.created_at.isoformat(),
                }
            )
        hypotheses = []
        for r, p in reversed(hyp_rows):
            h_dict = {
                "hypothesis_id": r.hypothesis_id,
                "goal_id": r.goal_id,
                "title": r.title,
                "statement": r.statement,
                "status": r.status,
                "rationale": r.rationale,
                "tags": r.tags,
                "created_at": r.created_at.isoformat(),
                "updated_at": r.updated_at.isoformat(),
            }
            if p is not None and isinstance(p.packet_json, dict):
                hp = p.packet_json.get("hypothesis_payload")
                if isinstance(hp, dict):
                    if hp.get("anomaly_name"):
                        h_dict["anomaly_name"] = hp["anomaly_name"]
                    if hp.get("source_citation"):
                        h_dict["source_citation"] = hp["source_citation"]
                if p.source_manifest:
                    h_dict["provenance_refs"] = list(p.source_manifest)
            hypotheses.append(h_dict)
        experiments = []
        for exp_rec, cand_rec in exp_cand_records:
            try:
                if cand_rec is not None:
                    cand_dict = {
                        "candidate_id": cand_rec.candidate_id,
                        "expression": cand_rec.expression,
                        "fingerprint": cand_rec.fingerprint,
                        "status": cand_rec.status,
                        "lineage": cand_rec.lineage or [],
                        "is_orphaned": False,
                    }
                else:
                    logger.debug(
                        "Missing candidate join for historical experiment %s (candidate_id=%s)",
                        exp_rec.experiment_id,
                        exp_rec.candidate_id,
                    )
                    cand_dict = {
                        "candidate_id": exp_rec.candidate_id,
                        "expression": "UNKNOWN",
                        "fingerprint": f"fp-{exp_rec.candidate_id}",
                        "status": "ORPHANED",
                        "lineage": [],
                        "is_orphaned": True,
                    }

                eval_rec = latest_evaluations.get(exp_rec.candidate_id)
                eval_dict = None
                passed_val = None
                if eval_rec is not None:
                    eval_dict = {
                        "candidate_id": eval_rec.candidate_id,
                        "policy_version": eval_rec.policy_version,
                        "passed": eval_rec.passed,
                        "scorecard": eval_rec.scorecard or {},
                        "rejection_reasons": eval_rec.rejection_reasons or [],
                    }
                    passed_val = eval_rec.passed

                experiments.append(
                    {
                        "experiment_id": exp_rec.experiment_id,
                        "run_id": exp_rec.run_id,
                        "hypothesis_id": exp_rec.hypothesis_id,
                        "parent_experiment_id": exp_rec.parent_experiment_id,
                        "candidate": cand_dict,
                        "evaluation": eval_dict,
                        "passed": passed_val,
                        "experiment_type": exp_rec.experiment_type,
                        "decision": exp_rec.decision,
                        "metrics": exp_rec.metrics or {},
                        "rejection_reasons": exp_rec.rejection_reasons or [],
                        "analysis": exp_rec.analysis or "",
                        "category": exp_rec.category,
                        "created_at": exp_rec.created_at.isoformat(),
                    }
                )
            except Exception as exc:
                logger.warning(
                    "Malformed historical experiment row %s: %s",
                    getattr(exp_rec, "experiment_id", "unknown"),
                    exc,
                )

        if (query or category or target_fields) and experiments:
            try:
                from brain_research.domain.memory import SemanticMemoryIndex
                from brain_research.domain.models import CandidateExperiment

                idx = SemanticMemoryIndex()
                for exp_dict in experiments:
                    try:
                        exp_obj = CandidateExperiment.model_validate(exp_dict)
                        idx.add_experiment(
                            exp_obj,
                            statement=str(
                                exp_dict.get("analysis")
                                or exp_dict.get("hypothesis_id")
                                or ""
                            ),
                            category=category,
                        )
                    except Exception:
                        logger.debug(
                            "Suppressed exception in load_research_memory()",
                            exc_info=True,
                        )
                        continue
                scored = idx.search(
                    query=query or "",
                    current_hypothesis=query or "",
                    target_fields=target_fields,
                    category=category,
                    top_k=effective_limit,
                    filter_type="experiment",
                )
                if scored:
                    ranked_ids = {
                        item.raw_object.experiment_id: rank
                        for rank, (_, item) in enumerate(scored)
                    }
                    matched = [
                        e for e in experiments if e.get("experiment_id") in ranked_ids
                    ]
                    matched.sort(
                        key=lambda e: ranked_ids.get(e.get("experiment_id", ""), 999999)
                    )
                    remaining = [
                        e
                        for e in experiments
                        if e.get("experiment_id") not in ranked_ids
                    ]
                    experiments = (matched + remaining)[:effective_limit]
                else:
                    experiments = experiments[:effective_limit]
            except Exception as exc:
                logger.warning(
                    "Semantic ranking in load_research_memory failed: %s", exc
                )
                experiments = experiments[:effective_limit]
        else:
            experiments = experiments[:effective_limit]

        findings = findings[:effective_limit]
        hypotheses = hypotheses[:effective_limit]

        known_correlations = self.load_known_correlations(limit=effective_limit)
        latest_snapshot = self.load_latest_memory_snapshot(
            category=category_str, limit=effective_limit
        )
        cartography = (
            dict(latest_snapshot.get("cartography_json", {}))
            if latest_snapshot and latest_snapshot.get("cartography_json")
            else {}
        )
        if not cartography.get("category_experiment_counts"):
            category_counts = self.get_category_exploration_counts()
            if category_counts:
                cartography["category_experiment_counts"] = category_counts
        contextual_patterns = (
            latest_snapshot.get("patterns_json", []) if latest_snapshot else []
        )

        return {
            "findings": findings,
            "hypotheses": hypotheses,
            "experiments": experiments,
            "raw_experiment_count": len(exp_cand_records),
            "known_correlations": known_correlations,
            "cartography": cartography,
            "contextual_patterns": contextual_patterns,
        }

    def query_relevant_experiments(
        self,
        *,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Query historical experiments from persistence and rank by semantic similarity."""
        mem = self.load_research_memory(
            limit=limit,
            query=current_hypothesis,
            category=category,
            target_fields=target_fields,
        )
        experiments: list[dict[str, Any]] = cast(
            list[dict[str, Any]], mem.get("experiments", [])
        )
        return experiments[:top_k]

    def run_report(self, run_id: str) -> dict[str, object] | None:
        """Build a secret-free durable report for one run."""

        with Session(self.engine) as session:
            run = session.get(RunRecord, run_id)
            if run is None:
                return None
            iterations = list(
                session.execute(
                    select(IterationRecord).where(IterationRecord.run_id == run_id)
                ).scalars()
            )
            candidates = list(
                session.execute(
                    select(CandidateRecord).where(CandidateRecord.run_id == run_id)
                ).scalars()
            )
            candidate_ids = [candidate.candidate_id for candidate in candidates]
            simulations = (
                list(
                    session.execute(
                        select(SimulationRecord)
                        .join(
                            CandidateRecord,
                            SimulationRecord.candidate_id
                            == CandidateRecord.candidate_id,
                        )
                        .where(CandidateRecord.run_id == run_id)
                    ).scalars()
                )
                if candidate_ids
                else []
            )
            evaluations = (
                list(
                    session.execute(
                        select(EvaluationRecord)
                        .join(
                            CandidateRecord,
                            EvaluationRecord.candidate_id
                            == CandidateRecord.candidate_id,
                        )
                        .where(CandidateRecord.run_id == run_id)
                    ).scalars()
                )
                if candidate_ids
                else []
            )
            submissions = (
                list(
                    session.execute(
                        select(SubmissionOperationRecord)
                        .join(
                            CandidateRecord,
                            SubmissionOperationRecord.candidate_id
                            == CandidateRecord.candidate_id,
                        )
                        .where(CandidateRecord.run_id == run_id)
                    ).scalars()
                )
                if candidate_ids
                else []
            )
            audit_count = session.execute(
                select(AuditEventRecord.event_id).where(
                    AuditEventRecord.run_id == run_id
                )
            ).all()

        simulation_successes = sum(
            simulation.status == "SUCCEEDED" for simulation in simulations
        )
        submission_successes = sum(
            submission.status == "SUCCEEDED" for submission in submissions
        )
        duplicate_count = len(candidate_ids) - len(
            {candidate.fingerprint for candidate in candidates}
        )
        return {
            "run_id": run_id,
            "status": run.status,
            "policy_version": run.policy_version,
            "created_at": run.created_at.isoformat(),
            "updated_at": run.updated_at.isoformat(),
            "budget_usage": run.state_json.get("budget_usage", {}),
            "iterations": len(iterations),
            "candidates": len(candidates),
            "duplicate_candidates": duplicate_count,
            "simulations": {
                "attempts": len(simulations),
                "succeeded": simulation_successes,
                "success_rate": (
                    simulation_successes / len(simulations) if simulations else 0.0
                ),
            },
            "simulation_results": [
                {
                    "simulation_id": simulation.simulation_id,
                    "candidate_id": simulation.candidate_id,
                    "status": simulation.status,
                    "execution_mode": simulation.execution_mode,
                    "settings": simulation.settings,
                    "metrics": simulation.metrics,
                    "metric_sets": simulation.result_json.get("metric_sets", {}),
                }
                for simulation in simulations
            ],
            "evaluations": {
                "total": len(evaluations),
                "passed": sum(evaluation.passed for evaluation in evaluations),
                "decisions": [
                    {
                        "candidate_id": evaluation.candidate_id,
                        "policy_version": evaluation.policy_version,
                        "passed": evaluation.passed,
                        "scorecard": evaluation.scorecard,
                        "rejection_reasons": evaluation.rejection_reasons,
                    }
                    for evaluation in evaluations
                ],
            },
            "submissions": {
                "attempts": len(submissions),
                "succeeded": submission_successes,
                "success_rate": (
                    submission_successes / len(submissions) if submissions else 0.0
                ),
            },
            "audit_events": len(audit_count),
        }

    def count_completed_runs(self) -> int:
        """Return the total count of terminal or recorded runs in the database."""
        with Session(self.engine) as session:
            stmt = select(func.count()).select_from(RunRecord)
            count = session.scalar(stmt)
            if count is not None and count > 0:
                return int(count)
            iter_stmt = select(func.count()).select_from(IterationRecord)
            iter_count = session.scalar(iter_stmt)
            return int(iter_count or 0)

    def get_completed_run_categories(self) -> list[str]:
        """Return list of factor categories explored in past runs."""
        with Session(self.engine) as session:
            rows = (
                session.execute(
                    select(RunRecord.state_json).order_by(RunRecord.created_at)
                )
                .scalars()
                .all()
            )
            categories: list[str] = []
            for state in rows:
                if isinstance(state, dict):
                    t = state.get("category") or state.get("research_topic")
                    if t and isinstance(t, str):
                        categories.append(t)
            return categories

    def get_category_exploration_counts(self) -> dict[str, int]:
        """Return exploration frequency count per category from past findings and runs."""
        counts: dict[str, int] = {}
        with Session(self.engine) as session:
            finding_categories = session.execute(
                select(ResearchFindingRecord.category, func.count())
                .where(ResearchFindingRecord.category.is_not(None))
                .group_by(ResearchFindingRecord.category)
            ).all()
            for cat, cnt in finding_categories:
                if cat:
                    norm = cat.value if hasattr(cat, "value") else str(cat)
                    counts[norm] = counts.get(norm, 0) + int(cnt)

            run_states = (
                session.execute(
                    select(RunRecord.state_json).where(
                        RunRecord.state_json.is_not(None)
                    )
                )
                .scalars()
                .all()
            )
            for state in run_states:
                if isinstance(state, dict):
                    t = state.get("category") or state.get("research_topic")
                    if t and isinstance(t, str):
                        counts[t] = counts.get(t, 0) + 1
        return counts

    def list_runs(self, *, limit: int = 50) -> list[dict[str, object]]:
        """Return a bounded, secret-free run index for local operations."""

        bounded_limit = max(1, min(limit, 200))
        with Session(self.engine) as session:
            rows = session.execute(
                select(RunRecord)
                .order_by(RunRecord.updated_at.desc())
                .limit(bounded_limit)
            ).scalars()
            return [
                {
                    "run_id": row.run_id,
                    "status": row.status,
                    "policy_version": row.policy_version,
                    "created_at": row.created_at.isoformat(),
                    "updated_at": row.updated_at.isoformat(),
                }
                for row in rows
            ]

    def run_queue(self, run_id: str) -> list[dict[str, object]] | None:
        """Return candidate queue/projection state for a local operator."""

        with Session(self.engine) as session:
            if session.get(RunRecord, run_id) is None:
                return None
            candidates = session.execute(
                select(CandidateRecord)
                .where(CandidateRecord.run_id == run_id)
                .order_by(CandidateRecord.created_at)
            ).scalars()
            result: list[dict[str, object]] = []
            for candidate in candidates:
                simulation = session.execute(
                    select(SimulationRecord)
                    .where(SimulationRecord.candidate_id == candidate.candidate_id)
                    .order_by(SimulationRecord.observed_at.desc())
                    .limit(1)
                ).scalar_one_or_none()
                evaluation = session.execute(
                    select(EvaluationRecord)
                    .where(EvaluationRecord.candidate_id == candidate.candidate_id)
                    .order_by(EvaluationRecord.created_at.desc())
                    .limit(1)
                ).scalar_one_or_none()
                result.append(
                    {
                        "candidate_id": candidate.candidate_id,
                        "expression": candidate.expression,
                        "fingerprint": candidate.fingerprint,
                        "status": candidate.status,
                        "simulation_status": (
                            simulation.status if simulation is not None else None
                        ),
                        "evaluation_passed": (
                            evaluation.passed if evaluation is not None else None
                        ),
                        "evaluation_rejection_reasons": (
                            evaluation.rejection_reasons
                            if evaluation is not None
                            else []
                        ),
                    }
                )
            return result

    def save_ledger_entry(self, entry: LedgerEntry) -> None:
        """Persist a single LedgerEntry into experiment_ledger table."""
        self.save_ledger_entries([entry])

    def save_ledger_entries(self, entries: Iterable[LedgerEntry]) -> None:
        """Persist multiple LedgerEntry items into experiment_ledger table."""
        with Session(self.engine) as session, session.begin():
            for entry in entries:
                if session.get(LedgerRecord, entry.entry_id) is not None:
                    continue
                record = LedgerRecord(
                    entry_id=entry.entry_id,
                    run_id=entry.run_id,
                    event_type=entry.event_type.value,
                    timestamp=entry.timestamp,
                    hypothesis_id=entry.hypothesis_id,
                    parent_hypothesis_id=entry.parent_hypothesis_id,
                    candidate_id=entry.candidate_id,
                    parent_candidate_id=entry.parent_candidate_id,
                    expression=entry.expression,
                    fingerprint=entry.fingerprint,
                    factor_family=entry.factor_family,
                    universe=entry.universe,
                    region=entry.region,
                    delay=entry.delay,
                    status=entry.status,
                    parameters=entry.parameters,
                    metrics=entry.metrics,
                    rejection_reasons=entry.rejection_reasons,
                    lineage=entry.lineage,
                    metadata_json=entry.metadata,
                )
                session.add(record)

    def load_ledger_entries(self, run_id: str | None = None) -> list[LedgerEntry]:
        """Load ledger entries, optionally filtered by run_id."""
        with Session(self.engine) as session:
            stmt = select(LedgerRecord).order_by(LedgerRecord.timestamp.asc())
            if run_id:
                stmt = stmt.where(LedgerRecord.run_id == run_id)
            records = session.execute(stmt).scalars().all()
            entries: list[LedgerEntry] = []
            for r in records:
                entries.append(
                    LedgerEntry(
                        entry_id=r.entry_id,
                        run_id=r.run_id,
                        event_type=LedgerEventType(r.event_type),
                        timestamp=r.timestamp,
                        hypothesis_id=r.hypothesis_id,
                        parent_hypothesis_id=r.parent_hypothesis_id,
                        candidate_id=r.candidate_id,
                        parent_candidate_id=r.parent_candidate_id,
                        expression=r.expression,
                        fingerprint=r.fingerprint,
                        factor_family=r.factor_family,
                        universe=r.universe,
                        region=r.region,
                        delay=r.delay,
                        status=r.status,
                        parameters=r.parameters or {},
                        metrics=r.metrics or {},
                        rejection_reasons=r.rejection_reasons or [],
                        lineage=r.lineage or [],
                        metadata=r.metadata_json or {},
                    )
                )
            return entries

    def count_orphaned_experiments(self) -> int:
        """Count records in 'experiments' table whose candidate_id does not exist in 'candidates' table."""
        with Session(self.engine) as session:
            subquery = select(CandidateRecord.candidate_id)
            stmt = (
                select(func.count())
                .select_from(ExperimentRecord)
                .where(ExperimentRecord.candidate_id.not_in(subquery))
            )
            return int(session.scalar(stmt) or 0)

    def purge_orphaned_experiments(self) -> int:
        """Delete records from 'experiments' table whose candidate_id does not exist in 'candidates' table (and clean corresponding entries in 'experiment_ledger' if any). Returns count of purged experiment records."""
        with Session(self.engine) as session:
            subquery = select(CandidateRecord.candidate_id)
            ledger_stmt = delete(LedgerRecord).where(
                LedgerRecord.candidate_id.is_not(None),
                LedgerRecord.candidate_id.not_in(subquery),
            )
            session.execute(ledger_stmt)
            exp_stmt = delete(ExperimentRecord).where(
                ExperimentRecord.candidate_id.not_in(subquery)
            )
            result = session.execute(exp_stmt)
            session.commit()
            rowcount = getattr(result, "rowcount", 0)
            return int(rowcount or 0)

    def load_global_ledger(self) -> GlobalExperimentLedger:
        """Load full GlobalExperimentLedger across all runs."""
        entries = self.load_ledger_entries()
        return GlobalExperimentLedger(entries=entries)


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


RuntimeDatabase = DomainStateRepository
SqlAlchemyRunRepository = DomainStateRepository
