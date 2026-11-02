"""Runtime writes: _DomainStateRepositoryWrites."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import (
    or_,
    select,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    AuditEvent,
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
    utc_now,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchPacket
from brain_research.persistence.models import (
    AuditEventRecord,
    CandidateRecord,
    EvaluationRecord,
    IterationRecord,
    KnownCorrelationRecord,
    ResearchHypothesisRecord,
    ResearchPacketRecord,
    RunRecord,
    SimulationRecord,
    SubmissionOperationRecord,
)
from brain_research.persistence.runtime_base import _DomainStateRepositoryBase
from brain_research.persistence.runtime_support import (
    _hash_payload,
    _iteration_record_key,
    _simulation_record_key,
    _update_simulation_record,
)
from brain_research.persistence.simulation_cache import compute_ast_fingerprint

logger = logging.getLogger(__name__)


class _DomainStateRepositoryWrites(_DomainStateRepositoryBase):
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

    def save_optimizer_trials(
        self, *, run_id: str, iteration_id: str, trials: list[dict[str, Any]]
    ) -> None:
        """Store simulated optimizer variants as candidate rows (idempotent)."""
        for trial in trials:
            cid, expression = trial.get("candidate_id"), trial.get("expression")
            if not isinstance(cid, str) or not isinstance(expression, str):
                continue
            lineage = trial.get("lineage")
            self.save_candidate(
                run_id=run_id,
                iteration_id=iteration_id,
                candidate=AlphaCandidate(
                    candidate_id=cid,
                    expression=expression,
                    fingerprint=str(trial.get("fingerprint") or cid),
                    lineage=list(lineage) if isinstance(lineage, list) else [],
                    hypothesis_id=trial.get("hypothesis_id"),
                ),
            )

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
