"""Runtime database, quota, lease, and domain-state persistence services."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    Engine,
    delete,
    func,
    select,
    text,
)
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from brain_research.domain.ledger import (
    LedgerEntry,
)
from brain_research.domain.models import (
    utc_now,
)
from brain_research.persistence.models import (
    AuditEventRecord,
    CandidateRecord,
    EvaluationRecord,
    ExperimentRecord,
    IterationRecord,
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
from brain_research.persistence.runtime_writes import _DomainStateRepositoryWrites

logger = logging.getLogger(__name__)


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


class _ResearchMemoryLoad:
    """Method-object form of `DomainStateRepository.load_research_memory`: locals become attributes, phases become methods."""

    def __init__(self, owner: "DomainStateRepository") -> None:
        self.owner = owner
        self.findings: list[dict[str, Any]] = []
        self.hypotheses: list[dict[str, Any]] = []
        self.experiments: list[dict[str, Any]] = []

    def run(
        self,
        *,
        limit: int = 50,
        query: str | None = None,
        category: str | None = None,
        target_fields: list[str] | None = None,
    ) -> dict[str, Any]:
        self.limit = limit
        self.query = query
        self.category = category
        self.target_fields = target_fields
        self._normalize_category()

        with Session(self.owner.engine) as self.session:
            self._query_findings()

            self._query_hypotheses()

            self._query_experiments()

        self._build_findings_and_hypotheses()
        self._build_experiments()

        self._rank_experiments()

        self.findings = self.findings[: self.effective_limit]
        self.hypotheses = self.hypotheses[: self.effective_limit]

        self._attach_cartography()

        return {
            "findings": self.findings,
            "hypotheses": self.hypotheses,
            "experiments": self.experiments,
            "raw_experiment_count": len(self.exp_cand_records),
            "known_correlations": self.known_correlations,
            "cartography": self.cartography,
            "contextual_patterns": self.contextual_patterns,
        }

    def _normalize_category(self) -> None:
        """Normalize the optional category filter."""
        self.effective_limit = max(1, self.limit)
        self.category_str: str | None = None
        if self.category is not None:
            self.raw_cat = (
                self.category.value
                if hasattr(self.category, "value")
                else str(self.category)
            )
            if self.raw_cat.strip():
                self.category_str = self.raw_cat.strip()

    def _query_findings(self) -> None:
        """Load findings filtered by category and target fields."""
        self.findings_stmt = select(ResearchFindingRecord)
        if self.category_str:
            self.findings_stmt = self.findings_stmt.where(
                (ResearchFindingRecord.category == self.category_str)
                | (
                    func.lower(ResearchFindingRecord.category)
                    == self.category_str.lower()
                )
            )
        self.findings_stmt = self.findings_stmt.order_by(
            ResearchFindingRecord.created_at.desc()
        ).limit(self.effective_limit)
        self.findings_records = list(self.session.execute(self.findings_stmt).scalars())

        if self.target_fields:
            self.tf_set = {f.lower() for f in self.target_fields}
            self.findings_records = [
                r
                for r in self.findings_records
                if ({f.lower() for f in (r.target_fields or [])} & self.tf_set)
                or (
                    r.finding_json
                    and (
                        {
                            t.lower()
                            for t in (r.finding_json.get("tags") or [])
                            if isinstance(t, str)
                        }
                        & self.tf_set
                    )
                )
            ]

    def _query_hypotheses(self) -> None:
        """Load hypotheses with their packets, filtered by category."""
        self.hyp_stmt = (
            select(ResearchHypothesisRecord, ResearchPacketRecord)
            .outerjoin(
                ResearchPacketRecord,
                ResearchHypothesisRecord.packet_id == ResearchPacketRecord.packet_id,
            )
            .order_by(ResearchHypothesisRecord.created_at.desc())
            .limit(self.effective_limit)
        )
        self.hyp_rows = list(self.session.execute(self.hyp_stmt).all())
        if self.category_str:
            self.category_lower = self.category_str.lower()
            self.filtered_hyps = [
                row
                for row in self.hyp_rows
                if (
                    self.category_lower in [str(t).lower() for t in (row[0].tags or [])]
                    or self.category_lower in row[0].statement.lower()
                    or self.category_lower in (row[0].title or "").lower()
                    or not row[0].tags
                )
            ]
            if self.filtered_hyps:
                self.hyp_rows = self.filtered_hyps

    def _query_experiments(self) -> None:
        """Load recent experiments with their candidates and latest evaluations."""
        self.exp_stmt = select(ExperimentRecord, CandidateRecord).outerjoin(
            CandidateRecord,
            ExperimentRecord.candidate_id == CandidateRecord.candidate_id,
        )
        if self.category_str:
            self.exp_stmt = self.exp_stmt.where(
                (ExperimentRecord.category == self.category_str)
                | (func.lower(ExperimentRecord.category) == self.category_str.lower())
                | (ExperimentRecord.category.is_(None))
            )
        self.exp_stmt = self.exp_stmt.order_by(
            ExperimentRecord.created_at.desc()
        ).limit(self.effective_limit)
        self.exp_cand_records = list(self.session.execute(self.exp_stmt).all())
        self.candidate_ids = {
            exp_rec.candidate_id
            for exp_rec, _ in self.exp_cand_records
            if exp_rec.candidate_id
        }
        self.eval_records = (
            list(
                self.session.execute(
                    select(EvaluationRecord)
                    .where(EvaluationRecord.candidate_id.in_(self.candidate_ids))
                    .order_by(EvaluationRecord.created_at.desc())
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.latest_evaluations: dict[str, EvaluationRecord] = {}
        for self.e_rec in self.eval_records:
            if self.e_rec.candidate_id not in self.latest_evaluations:
                self.latest_evaluations[self.e_rec.candidate_id] = self.e_rec

    def _build_findings_and_hypotheses(self) -> None:
        """Convert finding and hypothesis rows into payload dicts."""
        self.findings = []
        self.legacy_key = "".join(["th", "eme"])
        for r in reversed(self.findings_records):
            self.f_json = dict(r.finding_json or {})
            if self.legacy_key in self.f_json:
                self.legacy_val = self.f_json.pop(self.legacy_key)
                if not r.category and self.legacy_val:
                    r.category = self.legacy_val
            self.findings.append(
                {
                    "finding_id": r.finding_id,
                    "hypothesis_id": r.hypothesis_id,
                    "conclusion": r.conclusion,
                    "confidence": r.confidence,
                    "evidence_summary": r.evidence_summary,
                    **self.f_json,
                    "category": r.category,
                    "failure_mode": r.failure_mode,
                    "target_fields": list(r.target_fields or []),
                    "created_at": r.created_at.isoformat(),
                }
            )
        self.hypotheses = []
        for r, self.p in reversed(self.hyp_rows):
            self.h_dict = {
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
            if self.p is not None and isinstance(self.p.packet_json, dict):
                self.hp = self.p.packet_json.get("hypothesis_payload")
                if isinstance(self.hp, dict):
                    if self.hp.get("anomaly_name"):
                        self.h_dict["anomaly_name"] = self.hp["anomaly_name"]
                    if self.hp.get("source_citation"):
                        self.h_dict["source_citation"] = self.hp["source_citation"]
                if self.p.source_manifest:
                    self.h_dict["provenance_refs"] = list(self.p.source_manifest)
            self.hypotheses.append(self.h_dict)

    def _build_experiments(self) -> None:
        """Convert experiment rows into payload dicts."""
        self.experiments = []
        for exp_rec, self.cand_rec in self.exp_cand_records:
            try:
                if self.cand_rec is not None:
                    self.cand_dict = {
                        "candidate_id": self.cand_rec.candidate_id,
                        "expression": self.cand_rec.expression,
                        "fingerprint": self.cand_rec.fingerprint,
                        "status": self.cand_rec.status,
                        "lineage": self.cand_rec.lineage or [],
                        "is_orphaned": False,
                    }
                else:
                    logger.debug(
                        "Missing candidate join for historical experiment %s (candidate_id=%s)",
                        exp_rec.experiment_id,
                        exp_rec.candidate_id,
                    )
                    self.cand_dict = {
                        "candidate_id": exp_rec.candidate_id,
                        "expression": "UNKNOWN",
                        "fingerprint": f"fp-{exp_rec.candidate_id}",
                        "status": "ORPHANED",
                        "lineage": [],
                        "is_orphaned": True,
                    }

                self.eval_rec = self.latest_evaluations.get(exp_rec.candidate_id)
                self.eval_dict = None
                self.passed_val = None
                if self.eval_rec is not None:
                    self.eval_dict = {
                        "candidate_id": self.eval_rec.candidate_id,
                        "policy_version": self.eval_rec.policy_version,
                        "passed": self.eval_rec.passed,
                        "scorecard": self.eval_rec.scorecard or {},
                        "rejection_reasons": self.eval_rec.rejection_reasons or [],
                    }
                    self.passed_val = self.eval_rec.passed

                self.experiments.append(
                    {
                        "experiment_id": exp_rec.experiment_id,
                        "run_id": exp_rec.run_id,
                        "hypothesis_id": exp_rec.hypothesis_id,
                        "parent_experiment_id": exp_rec.parent_experiment_id,
                        "candidate": self.cand_dict,
                        "evaluation": self.eval_dict,
                        "passed": self.passed_val,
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

    def _rank_experiments(self) -> None:
        """Rank experiments semantically against the query, then apply the limit."""
        if (self.query or self.category or self.target_fields) and self.experiments:
            try:
                from brain_research.domain.memory_semantic import SemanticMemoryIndex
                from brain_research.domain.models import CandidateExperiment

                self.idx = SemanticMemoryIndex()
                for self.exp_dict in self.experiments:
                    try:
                        self.exp_obj = CandidateExperiment.model_validate(self.exp_dict)
                        self.idx.add_experiment(
                            self.exp_obj,
                            statement=str(
                                self.exp_dict.get("analysis")
                                or self.exp_dict.get("hypothesis_id")
                                or ""
                            ),
                            category=self.category,
                        )
                    except Exception:
                        logger.debug(
                            "Suppressed exception in load_research_memory()",
                            exc_info=True,
                        )
                        continue
                self.scored = self.idx.search(
                    query=self.query or "",
                    current_hypothesis=self.query or "",
                    target_fields=self.target_fields,
                    category=self.category,
                    top_k=self.effective_limit,
                    filter_type="experiment",
                )
                if self.scored:
                    self.ranked_ids = {
                        item.raw_object.experiment_id: rank
                        for rank, (_, item) in enumerate(self.scored)
                    }
                    self.matched = [
                        e
                        for e in self.experiments
                        if e.get("experiment_id") in self.ranked_ids
                    ]
                    self.matched.sort(
                        key=lambda e: self.ranked_ids.get(
                            e.get("experiment_id", ""), 999999
                        )
                    )
                    self.remaining = [
                        e
                        for e in self.experiments
                        if e.get("experiment_id") not in self.ranked_ids
                    ]
                    self.experiments = (self.matched + self.remaining)[
                        : self.effective_limit
                    ]
                else:
                    self.experiments = self.experiments[: self.effective_limit]
            except Exception as exc:
                logger.warning(
                    "Semantic ranking in load_research_memory failed: %s", exc
                )
                self.experiments = self.experiments[: self.effective_limit]
        else:
            self.experiments = self.experiments[: self.effective_limit]

    def _attach_cartography(self) -> None:
        """Attach known correlations, the latest snapshot and cartography counts."""
        self.known_correlations = self.owner.load_known_correlations(
            limit=self.effective_limit
        )
        self.latest_snapshot = self.owner.load_latest_memory_snapshot(
            category=self.category_str, limit=self.effective_limit
        )
        self.cartography = (
            dict(self.latest_snapshot.get("cartography_json", {}))
            if self.latest_snapshot and self.latest_snapshot.get("cartography_json")
            else {}
        )
        if not self.cartography.get("category_experiment_counts"):
            self.category_counts = self.owner.get_category_exploration_counts()
            if self.category_counts:
                self.cartography["category_experiment_counts"] = self.category_counts
        self.contextual_patterns = (
            self.latest_snapshot.get("patterns_json", [])
            if self.latest_snapshot
            else []
        )


class _RunReportBuild:
    """Method-object form of `DomainStateRepository.run_report`: locals become attributes, phases become methods."""

    def __init__(self, owner: "DomainStateRepository") -> None:
        self.owner = owner

    def run(self, run_id: str) -> dict[str, object] | None:
        self.run_id = run_id
        with Session(self.owner.engine) as self.session:
            self.run_record = self.session.get(RunRecord, self.run_id)
            if self.run_record is None:
                return None
            self._query_run_rows()

        self.simulation_successes = sum(
            simulation.status == "SUCCEEDED" for simulation in self.simulations
        )
        self.submission_successes = sum(
            submission.status == "SUCCEEDED" for submission in self.submissions
        )
        self.duplicate_count = len(self.candidate_ids) - len(
            {candidate.fingerprint for candidate in self.candidates}
        )
        return {
            "run_id": self.run_id,
            "status": self.run_record.status,
            "policy_version": self.run_record.policy_version,
            "created_at": self.run_record.created_at.isoformat(),
            "updated_at": self.run_record.updated_at.isoformat(),
            "budget_usage": self.run_record.state_json.get("budget_usage", {}),
            "iterations": len(self.iterations),
            "candidates": len(self.candidates),
            "duplicate_candidates": self.duplicate_count,
            "simulations": {
                "attempts": len(self.simulations),
                "succeeded": self.simulation_successes,
                "success_rate": (
                    self.simulation_successes / len(self.simulations)
                    if self.simulations
                    else 0.0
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
                for simulation in self.simulations
            ],
            "evaluations": {
                "total": len(self.evaluations),
                "passed": sum(evaluation.passed for evaluation in self.evaluations),
                "decisions": [
                    {
                        "candidate_id": evaluation.candidate_id,
                        "policy_version": evaluation.policy_version,
                        "passed": evaluation.passed,
                        "scorecard": evaluation.scorecard,
                        "rejection_reasons": evaluation.rejection_reasons,
                    }
                    for evaluation in self.evaluations
                ],
            },
            "submissions": {
                "attempts": len(self.submissions),
                "succeeded": self.submission_successes,
                "success_rate": (
                    self.submission_successes / len(self.submissions)
                    if self.submissions
                    else 0.0
                ),
            },
            "audit_events": len(self.audit_count),
        }

    def _query_run_rows(self) -> None:
        """Query the run's iterations, candidates, simulations, evaluations and submissions."""
        self.iterations = list(
            self.session.execute(
                select(IterationRecord).where(IterationRecord.run_id == self.run_id)
            ).scalars()
        )
        self.candidates = list(
            self.session.execute(
                select(CandidateRecord).where(CandidateRecord.run_id == self.run_id)
            ).scalars()
        )
        self.candidate_ids = [candidate.candidate_id for candidate in self.candidates]
        self.simulations = (
            list(
                self.session.execute(
                    select(SimulationRecord)
                    .join(
                        CandidateRecord,
                        SimulationRecord.candidate_id == CandidateRecord.candidate_id,
                    )
                    .where(CandidateRecord.run_id == self.run_id)
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.evaluations = (
            list(
                self.session.execute(
                    select(EvaluationRecord)
                    .join(
                        CandidateRecord,
                        EvaluationRecord.candidate_id == CandidateRecord.candidate_id,
                    )
                    .where(CandidateRecord.run_id == self.run_id)
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.submissions = (
            list(
                self.session.execute(
                    select(SubmissionOperationRecord)
                    .join(
                        CandidateRecord,
                        SubmissionOperationRecord.candidate_id
                        == CandidateRecord.candidate_id,
                    )
                    .where(CandidateRecord.run_id == self.run_id)
                ).scalars()
            )
            if self.candidate_ids
            else []
        )
        self.audit_count = self.session.execute(
            select(AuditEventRecord.event_id).where(
                AuditEventRecord.run_id == self.run_id
            )
        ).all()


class DomainStateRepository(_DomainStateRepositoryWrites):
    """Persist the queryable projection alongside LangGraph checkpoints."""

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
        return _ResearchMemoryLoad(self).run(
            limit=limit, query=query, category=category, target_fields=target_fields
        )

    def run_report(self, run_id: str) -> dict[str, object] | None:
        """Build a secret-free durable report for one run."""
        return _RunReportBuild(self).run(run_id=run_id)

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


RuntimeDatabase = DomainStateRepository
SqlAlchemyRunRepository = DomainStateRepository
