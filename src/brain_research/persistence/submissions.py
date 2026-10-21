"""SQLAlchemy-backed submission idempotency repository."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from brain_research.application.contracts import SubmissionStore
from brain_research.domain.models import SubmissionRecord, SubmissionStatus, utc_now
from brain_research.persistence.models import SubmissionOperationRecord

logger = logging.getLogger(__name__)


class SqlAlchemySubmissionStore(SubmissionStore):
    """Durable operation store used by workers sharing a database."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    @staticmethod
    def _to_domain(row: SubmissionOperationRecord) -> SubmissionRecord:
        def utc_aware(value: datetime) -> datetime:
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)

        return SubmissionRecord(
            operation_key=row.operation_key,
            candidate_id=row.candidate_id,
            candidate_fingerprint=row.candidate_fingerprint,
            request_hash=row.request_hash,
            status=SubmissionStatus(row.status),
            external_id=row.external_id,
            evidence_refs=row.evidence_refs,
            alpha_id=row.alpha_id or row.external_id,
            stage=row.stage,
            date_submitted=utc_aware(row.date_submitted)
            if row.date_submitted
            else None,
            sharpe=row.sharpe,
            fitness=row.fitness,
            turnover=row.turnover,
            returns=row.returns,
            expression=row.expression,
            checks=list(row.checks_json)
            if hasattr(row, "checks_json") and row.checks_json
            else [],
            self_correlation=row.self_correlation
            if hasattr(row, "self_correlation")
            else None,
            settings=dict(row.settings_json)
            if hasattr(row, "settings_json") and row.settings_json
            else {},
            raw_payload=dict(row.raw_payload)
            if hasattr(row, "raw_payload") and row.raw_payload
            else {},
            pnl_series=list(row.pnl_series)
            if hasattr(row, "pnl_series") and row.pnl_series
            else [],
            created_at=utc_aware(row.created_at),
            updated_at=utc_aware(row.updated_at),
        )

    def get(self, operation_key: str) -> SubmissionRecord | None:
        with Session(self._engine) as session:
            row = session.get(SubmissionOperationRecord, operation_key)
            return self._to_domain(row) if row is not None else None

    def get_by_alpha_id(self, alpha_id: str) -> SubmissionRecord | None:
        with Session(self._engine) as session:
            stmt = select(SubmissionOperationRecord).where(
                (SubmissionOperationRecord.alpha_id == alpha_id)
                | (SubmissionOperationRecord.external_id == alpha_id)
            )
            row = session.execute(stmt).scalars().first()
            return self._to_domain(row) if row is not None else None

    def list_submitted(self) -> list[SubmissionRecord]:
        """Return all submitted alpha records (status=SUCCEEDED, stage=OS, or date_submitted present),

        incorporating both SubmissionOperationRecord and KnownOsDailyPnlRecord.
        """
        records: list[SubmissionRecord] = []
        seen_alpha_ids: set[str] = set()

        def utc_aware(value: datetime) -> datetime:
            if value.tzinfo is None:
                return value.replace(tzinfo=timezone.utc)
            return value.astimezone(timezone.utc)

        with Session(self._engine) as session:
            stmt = select(SubmissionOperationRecord).where(
                (SubmissionOperationRecord.status == SubmissionStatus.SUCCEEDED.value)
                | (SubmissionOperationRecord.stage == "OS")
                | (SubmissionOperationRecord.date_submitted.is_not(None))
            )
            rows = session.execute(stmt).scalars().all()
            for r in rows:
                dom_rec = self._to_domain(r)
                records.append(dom_rec)
                if dom_rec.alpha_id:
                    seen_alpha_ids.add(dom_rec.alpha_id)
                if dom_rec.external_id:
                    seen_alpha_ids.add(dom_rec.external_id)

            # [GUARD:OS_ALPHA_HYDRATION] Hydrate live/synced OS stage alphas from known_os_daily_pnl (ADR-117)
            try:
                from brain_research.persistence.models import KnownOsDailyPnlRecord

                os_stmt = select(KnownOsDailyPnlRecord)
                os_rows = session.execute(os_stmt).scalars().all()
                for os_rec in os_rows:
                    if not os_rec.alpha_id or os_rec.alpha_id in seen_alpha_ids:
                        continue
                    seen_alpha_ids.add(os_rec.alpha_id)

                    ds = (
                        utc_aware(os_rec.date_submitted)
                        if os_rec.date_submitted
                        else None
                    )
                    pnl_vals: list[float] = []
                    if isinstance(os_rec.daily_pnl_json, dict):
                        pnl_vals = [
                            float(v)
                            for v in os_rec.daily_pnl_json.values()
                            if v is not None
                        ]

                    records.append(
                        SubmissionRecord(
                            operation_key=f"os:{os_rec.alpha_id}",
                            candidate_id=os_rec.alpha_id,
                            candidate_fingerprint=f"os-fp-{os_rec.alpha_id}",
                            request_hash=f"req-os-{os_rec.alpha_id}",
                            status=SubmissionStatus.SUCCEEDED,
                            external_id=os_rec.alpha_id,
                            alpha_id=os_rec.alpha_id,
                            stage="OS",
                            date_submitted=ds,
                            sharpe=os_rec.sharpe,
                            fitness=os_rec.fitness,
                            turnover=os_rec.turnover,
                            returns=os_rec.returns,
                            expression=os_rec.expression,
                            self_correlation=os_rec.self_correlation,
                            settings={
                                "region": os_rec.region,
                                "universe": os_rec.universe,
                            },
                            pnl_series=pnl_vals,
                            created_at=ds or utc_now(),
                            updated_at=utc_now(),
                        )
                    )
            except Exception as exc:
                logger.debug("KnownOsDailyPnlRecord hydration skipped: %s", exc)

        return records

    def get_submitted_alphas(self) -> list[SubmissionRecord]:
        """Alias for list_submitted for compatibility."""
        return self.list_submitted()

    def get_signal_correlation_memory(self) -> Any:
        """Construct SignalCorrelationMemory from all submitted alpha records."""
        from brain_research.domain.portfolio import SignalCorrelationMemory

        memory = SignalCorrelationMemory()
        records = self.list_submitted()
        for rec in records:
            aid = (
                rec.alpha_id or rec.external_id or rec.candidate_id or rec.operation_key
            )
            expr = rec.expression or ""
            rets: list[float] = []
            if hasattr(rec, "pnl_series") and rec.pnl_series:
                rets = list(rec.pnl_series)
            elif hasattr(rec, "returns_series") and rec.returns_series:
                rets = list(rec.returns_series)
            elif hasattr(rec, "returns") and isinstance(rec.returns, list):
                rets = list(rec.returns)
            elif hasattr(rec, "returns") and isinstance(rec.returns, (int, float)):
                rets = [float(rec.returns)]

            memory.add_return_vector(
                alpha_id=aid,
                expression=expr,
                returns=rets,
                submitted_at=rec.date_submitted or rec.created_at,
                status=rec.status.value
                if hasattr(rec.status, "value")
                else str(rec.status),
            )
        return memory

    def create_pending(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        from sqlalchemy.exc import IntegrityError

        ds_val: datetime | None = None
        if isinstance(record.date_submitted, datetime):
            ds_val = record.date_submitted
        elif isinstance(record.date_submitted, str):
            try:
                ds_val = datetime.fromisoformat(record.date_submitted)
            except ValueError:
                ds_val = None

        row = SubmissionOperationRecord(
            operation_key=record.operation_key,
            candidate_id=record.candidate_id,
            candidate_fingerprint=record.candidate_fingerprint,
            request_hash=record.request_hash,
            status=record.status.value,
            external_id=record.external_id,
            evidence_refs=record.evidence_refs,
            alpha_id=record.alpha_id or record.external_id,
            stage=record.stage,
            date_submitted=ds_val,
            sharpe=record.sharpe,
            fitness=record.fitness,
            turnover=record.turnover,
            returns=record.returns,
            expression=record.expression,
            checks_json=record.checks,
            self_correlation=record.self_correlation,
            settings_json=record.settings,
            raw_payload=record.raw_payload,
            pnl_series=record.pnl_series,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )
        try:
            with Session(self._engine) as session, session.begin():
                session.add(row)
                session.flush()
        except IntegrityError:
            existing = self.get(record.operation_key)
            if existing is None:
                raise
            return existing, False
        return record, True

    def update(
        self,
        operation_key: str,
        *,
        status: SubmissionStatus,
        external_id: str | None = None,
        evidence_refs: Sequence[str] = (),
        alpha_id: str | None = None,
        stage: str | None = None,
        date_submitted: datetime | str | None = None,
        sharpe: float | None = None,
        fitness: float | None = None,
        turnover: float | None = None,
        returns: float | None = None,
        expression: str | None = None,
        **kwargs: Any,
    ) -> SubmissionRecord:
        with Session(self._engine) as session, session.begin():
            row = session.get(SubmissionOperationRecord, operation_key)
            if row is None:
                raise KeyError(f"submission operation not found: {operation_key}")
            row.status = status.value
            row.external_id = external_id or row.external_id
            row.alpha_id = alpha_id or row.alpha_id or row.external_id
            row.evidence_refs = list(evidence_refs) or row.evidence_refs
            if stage is not None:
                row.stage = stage
            if date_submitted is not None:
                if isinstance(date_submitted, datetime):
                    row.date_submitted = date_submitted
                elif isinstance(date_submitted, str):
                    try:
                        row.date_submitted = datetime.fromisoformat(date_submitted)
                    except ValueError:
                        pass
            if sharpe is not None:
                row.sharpe = sharpe
            if fitness is not None:
                row.fitness = fitness
            if turnover is not None:
                row.turnover = turnover
            if returns is not None:
                row.returns = returns
            if expression is not None:
                row.expression = expression
            if "checks" in kwargs and kwargs["checks"] is not None:
                row.checks_json = list(kwargs["checks"])
            if "self_correlation" in kwargs and kwargs["self_correlation"] is not None:
                row.self_correlation = float(kwargs["self_correlation"])
            if "settings" in kwargs and kwargs["settings"] is not None:
                row.settings_json = dict(kwargs["settings"])
            if "raw_payload" in kwargs and kwargs["raw_payload"] is not None:
                row.raw_payload = dict(kwargs["raw_payload"])
            row.updated_at = utc_now()
            session.flush()
            return self._to_domain(row)

    def upsert_submitted_alpha(self, record: SubmissionRecord) -> SubmissionRecord:
        """Idempotently insert or update a submitted alpha record."""
        ds_val: datetime | None = None
        if isinstance(record.date_submitted, datetime):
            ds_val = record.date_submitted
        elif isinstance(record.date_submitted, str):
            try:
                ds_val = datetime.fromisoformat(record.date_submitted)
            except ValueError:
                ds_val = None

        with Session(self._engine) as session, session.begin():
            row = session.get(SubmissionOperationRecord, record.operation_key)
            if row is None:
                row = SubmissionOperationRecord(
                    operation_key=record.operation_key,
                    candidate_id=record.candidate_id,
                    candidate_fingerprint=record.candidate_fingerprint,
                    request_hash=record.request_hash,
                    status=record.status.value,
                    external_id=record.external_id,
                    evidence_refs=record.evidence_refs,
                    alpha_id=record.alpha_id or record.external_id,
                    stage=record.stage,
                    date_submitted=ds_val,
                    sharpe=record.sharpe,
                    fitness=record.fitness,
                    turnover=record.turnover,
                    returns=record.returns,
                    expression=record.expression,
                    checks_json=record.checks,
                    self_correlation=record.self_correlation,
                    settings_json=record.settings,
                    raw_payload=record.raw_payload,
                    pnl_series=record.pnl_series,
                    created_at=record.created_at,
                    updated_at=record.updated_at,
                )
                session.add(row)
            else:
                row.status = record.status.value
                row.external_id = record.external_id or row.external_id
                row.alpha_id = record.alpha_id or row.alpha_id or row.external_id
                row.stage = record.stage or row.stage
                if ds_val is not None:
                    row.date_submitted = ds_val
                if record.candidate_fingerprint:
                    row.candidate_fingerprint = record.candidate_fingerprint
                if record.sharpe is not None:
                    row.sharpe = record.sharpe
                if record.fitness is not None:
                    row.fitness = record.fitness
                if record.turnover is not None:
                    row.turnover = record.turnover
                if record.returns is not None:
                    row.returns = record.returns
                if record.expression is not None:
                    row.expression = record.expression
                if record.checks:
                    row.checks_json = record.checks
                if record.self_correlation is not None:
                    row.self_correlation = record.self_correlation
                if record.settings:
                    row.settings_json = record.settings
                if record.raw_payload:
                    row.raw_payload = record.raw_payload
                if record.pnl_series:
                    row.pnl_series = record.pnl_series
                row.updated_at = utc_now()
            session.flush()
            return self._to_domain(row)
