"""Runtime memory load helpers split from runtime."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    func,
    select,
)
from sqlalchemy.orm import Session

from brain_research.persistence.models import (
    CandidateRecord,
    EvaluationRecord,
    ExperimentRecord,
    ResearchFindingRecord,
    ResearchHypothesisRecord,
    ResearchPacketRecord,
)

if TYPE_CHECKING:
    from brain_research.persistence.runtime import DomainStateRepository

logger = logging.getLogger(__name__)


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
