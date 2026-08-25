"""SQLAlchemy-backed submission idempotency repository."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from brain_research.application.contracts import SubmissionStore
from brain_research.domain.models import SubmissionRecord, SubmissionStatus, utc_now
from brain_research.persistence.models import SubmissionOperationRecord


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
            created_at=utc_aware(row.created_at),
            updated_at=utc_aware(row.updated_at),
        )

    def get(self, operation_key: str) -> SubmissionRecord | None:
        with Session(self._engine) as session:
            row = session.get(SubmissionOperationRecord, operation_key)
            return self._to_domain(row) if row is not None else None

    def create_pending(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        from sqlalchemy.exc import IntegrityError

        row = SubmissionOperationRecord(
            operation_key=record.operation_key,
            candidate_id=record.candidate_id,
            candidate_fingerprint=record.candidate_fingerprint,
            request_hash=record.request_hash,
            status=record.status.value,
            external_id=record.external_id,
            evidence_refs=record.evidence_refs,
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
    ) -> SubmissionRecord:
        with Session(self._engine) as session, session.begin():
            row = session.get(SubmissionOperationRecord, operation_key)
            if row is None:
                raise KeyError(f"submission operation not found: {operation_key}")
            row.status = status.value
            row.external_id = external_id or row.external_id
            row.evidence_refs = list(evidence_refs) or row.evidence_refs
            row.updated_at = utc_now()
            session.flush()
            return self._to_domain(row)
