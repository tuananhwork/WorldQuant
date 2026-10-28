"""Cross-run Research Memory object model and ranked retrieval."""

from __future__ import annotations

import hashlib
import logging
from datetime import datetime
from typing import Any

from pydantic import Field, PrivateAttr

from brain_research.domain.manager import (
    FactorCartography,
    ResearchOpportunity,
)
from brain_research.domain.memory_items import (
    ApplicabilityLevel,
    ContextualPattern,
    EvidenceLevel,
    RelevantMemoryItem,
)
from brain_research.domain.memory_retriever import (
    MemoryRetriever,
)
from brain_research.domain.memory_semantic import (
    _tokenize,
    extract_expression_fields,
    infer_category_from_expression_and_fields,
    normalize_category_str,
)
from brain_research.domain.memory_submitted import (
    _SubmittedAlphaHydration,
)
from brain_research.domain.models import Experiment
from brain_research.domain.models_core import StrictModel, utc_now
from brain_research.domain.models_research import (
    ResearchFinding,
    ResearchHypothesis,
    ResearchMemoryItem,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.predictive import PredictiveEvidence, score_candidate

logger = logging.getLogger(__name__)


class TopicScaffoldedFindings(StrictModel):
    """Topic-scaffolded findings partitioned into positive seeds and falsified mechanisms."""

    positive_seeds: list[ResearchFinding] = Field(default_factory=list)
    falsified_mechanisms: list[ResearchFinding] = Field(default_factory=list)

    def __iter__(self) -> Any:
        return iter((self.positive_seeds, self.falsified_mechanisms))

    def __getitem__(self, idx: int) -> list[ResearchFinding]:
        return (self.positive_seeds, self.falsified_mechanisms)[idx]

    def __len__(self) -> int:
        return 2


def _compute_match_score(query_tokens: set[str], target_tokens: set[str]) -> float:
    """Compute normalized token overlap score."""
    if not query_tokens or not target_tokens:
        return 0.2
    intersection = len(query_tokens & target_tokens)
    if intersection == 0:
        return 0.0
    return intersection / len(query_tokens | target_tokens)


class ResearchMemory(StrictModel):
    """In-memory or persisted structured research knowledge bank."""

    findings: list[ResearchFinding] = Field(default_factory=list)
    hypotheses: list[ResearchHypothesis] = Field(default_factory=list)
    experiments: list[Experiment] = Field(default_factory=list)
    rejected_patterns: list[str] = Field(default_factory=list)
    contextual_patterns: list[ContextualPattern] = Field(default_factory=list)
    promising_alphas: list[str] = Field(default_factory=list)
    submitted_alpha_exprs: list[str] = Field(default_factory=list)
    submitted_alphas: list[dict[str, Any]] = Field(default_factory=list)
    cartography: FactorCartography = Field(default_factory=FactorCartography)
    opportunities: list[ResearchOpportunity] = Field(default_factory=list)
    known_correlations: list[dict[str, Any]] = Field(default_factory=list)
    # Persisted schema field (StrictModel forbids extras); no longer read by memory logic.
    catalog_operators: list[str] = Field(default_factory=list)
    category_bandit_state: dict[str, Any] = Field(default_factory=dict)
    hypothesis_queue: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)
    _semantic_retriever: MemoryRetriever | None = PrivateAttr(default=None)

    @classmethod
    def from_payload(cls, payload: Any) -> ResearchMemory:
        """Normalize a repository memory DTO at the graph boundary.

        ``DomainStateRepository.load_research_memory`` adds loader-only metadata such as
        ``raw_experiment_count``; those keys are not part of this strict model and are
        dropped here once instead of crashing the next node after a restart.
        """
        if isinstance(payload, cls):
            return payload
        if not isinstance(payload, dict):
            return cls()
        allowed = set(cls.model_fields)
        return cls.model_validate({k: v for k, v in payload.items() if k in allowed})

    def score_candidate(
        self,
        expression: str,
        *,
        as_of: datetime | None = None,
        current_experiment_id: str | None = None,
    ) -> PredictiveEvidence:
        """Score a candidate using only observable experiments in this memory."""
        return score_candidate(
            expression,
            self.experiments,
            as_of=as_of,
            current_experiment_id=current_experiment_id,
        )

    @property
    def retriever(self) -> MemoryRetriever:
        """Get or initialize lazy-synced semantic memory retriever."""
        if self._semantic_retriever is None:
            self._semantic_retriever = MemoryRetriever(self)
        return self._semantic_retriever

    def query_relevant_feedback(
        self,
        current_hypothesis: str,
        target_fields: list[str],
        category: str | None = None,
        top_k: int = 5,
        catalog_version: str | None = None,
        settings: dict[str, str] | None = None,
        regime: str | None = None,
    ) -> list[RelevantMemoryItem]:
        """Query relevant historical experiments balanced across positive and negative feedback."""
        category_str = str(category or "")
        return self.retriever.query_relevant_feedback(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category_str,
            top_k=top_k,
            catalog_version=catalog_version,
            settings=settings,
            regime=regime,
        )

    def retrieve_relevant_experiments(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
        positive_only: bool | None = None,
    ) -> list[RelevantMemoryItem]:
        """Retrieve top-k contextually relevant experiments matching criteria."""
        category_str = str(category) if category is not None else None
        return self.retriever.retrieve_relevant_experiments(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category_str,
            top_k=top_k,
            positive_only=positive_only,
        )

    def retrieve_relevant_findings(
        self,
        current_hypothesis: str = "",
        target_fields: list[str] | None = None,
        category: str | None = None,
        top_k: int = 5,
    ) -> list[ResearchFinding]:
        """Retrieve top-k contextually relevant research findings matching criteria."""
        category_str = str(category) if category is not None else None
        return self.retriever.retrieve_relevant_findings(
            current_hypothesis=current_hypothesis,
            target_fields=target_fields,
            category=category_str,
            top_k=top_k,
        )

    def get_topic_scaffolded_findings(
        self,
        category: str | None = None,
        limit: int | None = None,
        *,
        min_promising_sharpe: float | None = None,
        deduplicate_by_hypothesis: bool = True,
    ) -> TopicScaffoldedFindings:
        """Retrieve topic-scaffolded findings partitioned into positive seeds and falsified mechanisms."""
        if min_promising_sharpe is None:
            min_promising_sharpe = resolve_policy_thresholds().promising_sharpe
        category_str = normalize_category_str(category) if category else ""

        matching_findings: list[ResearchFinding] = []
        for f in self.findings:
            f_cat = normalize_category_str(getattr(f, "category", None))
            f_tags = [normalize_category_str(t) for t in (getattr(f, "tags", []) or [])]
            if not category_str or f_cat == category_str or category_str in f_tags:
                matching_findings.append(f)

        if deduplicate_by_hypothesis:
            dedup_map: dict[str, ResearchFinding] = {}
            for f in matching_findings:
                h_id = f.hypothesis_id
                if h_id not in dedup_map:
                    dedup_map[h_id] = f
                else:
                    prev_created = getattr(dedup_map[h_id], "created_at", None)
                    cur_created = getattr(f, "created_at", None)
                    if prev_created is None or (
                        cur_created is not None and cur_created > prev_created
                    ):
                        dedup_map[h_id] = f
            matching_findings = list(dedup_map.values())

        hyp_max_sharpe: dict[str, float] = {}
        for exp in self.experiments:
            exp_h_id = getattr(exp, "hypothesis_id", None)
            if not exp_h_id:
                continue
            metrics = (
                getattr(exp.simulation, "metrics", None)
                if getattr(exp, "simulation", None)
                else getattr(exp, "metrics", {})
            )
            metrics = metrics or {}
            sharpe = metrics.get("sharpe", float("-inf"))
            if sharpe > hyp_max_sharpe.get(exp_h_id, float("-inf")):
                hyp_max_sharpe[exp_h_id] = sharpe

        positive_seeds: list[ResearchFinding] = []
        falsified_mechanisms: list[ResearchFinding] = []

        for f in matching_findings:
            best_sharpe = hyp_max_sharpe.get(f.hypothesis_id, float("-inf"))
            failures = getattr(f, "failure_patterns", []) or []
            contradicting = getattr(f, "contradicting_experiments", []) or []
            supporting = getattr(f, "supporting_experiments", []) or []
            confidence = getattr(f, "confidence", 0.5)

            is_positive = (
                best_sharpe >= min_promising_sharpe
                or (
                    len(supporting) > 0
                    and len(contradicting) == 0
                    and confidence >= 0.70
                )
                or (
                    confidence >= 0.70
                    and not failures
                    and len(contradicting) == 0
                    and best_sharpe == float("-inf")
                )
            )
            if is_positive:
                positive_seeds.append(f)
            else:
                falsified_mechanisms.append(f)

        # Callers render only the first few entries: strongest evidence first for
        # seeds, then newest first, so prompts reflect current knowledge rather
        # than whichever findings were recorded first.
        def newest_first(f: ResearchFinding) -> float:
            created = getattr(f, "created_at", None)
            return -created.timestamp() if created is not None else float("inf")

        positive_seeds.sort(
            key=lambda f: (
                -hyp_max_sharpe.get(f.hypothesis_id, float("-inf")),
                newest_first(f),
            )
        )
        falsified_mechanisms.sort(key=newest_first)

        if limit is not None and limit > 0:
            positive_seeds = positive_seeds[:limit]
            falsified_mechanisms = falsified_mechanisms[:limit]

        return TopicScaffoldedFindings(
            positive_seeds=positive_seeds,
            falsified_mechanisms=falsified_mechanisms,
        )

    def record_actual_correlation(
        self,
        expression: str,
        max_correlation: float,
        correlated_alpha_id: str | None = None,
        fingerprint: str | None = None,
        candidate_id: str | None = None,
        toxic_denominators: list[str] | None = None,
        toxic_operators: list[str] | None = None,
    ) -> None:
        """Record verified actual server self-correlation from WorldQuant BRAIN submission check."""
        entry = {
            "expression": expression,
            "fingerprint": fingerprint,
            "max_correlation": max_correlation,
            "correlated_alpha_id": correlated_alpha_id,
            "candidate_id": candidate_id,
            "toxic_denominators": list(toxic_denominators or []),
            "toxic_operators": list(toxic_operators or []),
            "recorded_at": utc_now().isoformat(),
        }
        self.known_correlations.append(entry)
        self.updated_at = utc_now()

    def is_known_correlated(
        self, expression: str, threshold: float = 0.70
    ) -> tuple[bool, float | None, str | None]:
        """Return (True, max_corr, correlated_id) if expression matches a known high-correlation record."""
        from brain_research.domain.alpha import ExpressionCompiler, default_catalog

        compiler = ExpressionCompiler(default_catalog())
        val = compiler.validate(expression)
        target_norm = val.normalized_expression if val.valid else expression
        target_fp = compiler.fingerprint(
            expression=target_norm, catalog_version=compiler.catalog.catalog_version
        )

        # Pass 1: Exact expression / fingerprint match is an identity match (corr = 1.0).
        # Must immediately return True with correlation 1.0 regardless of threshold or stored max_corr.
        for record in self.known_correlations:
            rec_fp = record.get("fingerprint")
            rec_expr = record.get("expression")
            corr_id = record.get("correlated_alpha_id") or record.get("alpha_id")
            if rec_fp and rec_fp == target_fp:
                return True, 1.0, corr_id or "exact_match"
            if rec_expr:
                rec_val = compiler.validate(str(rec_expr))
                rec_norm = (
                    rec_val.normalized_expression if rec_val.valid else str(rec_expr)
                )
                if rec_norm == target_norm:
                    return True, 1.0, corr_id or "exact_match"

        # Pass 2: Non-exact structural similarity checks compare max_corr >= threshold
        for record in self.known_correlations:
            rec_expr = record.get("expression")
            max_corr = float(
                record.get("max_correlation") or record.get("correlation") or 1.0
            )
            corr_id = record.get("correlated_alpha_id") or record.get("alpha_id")
            if rec_expr and max_corr >= threshold:
                from brain_research.domain.portfolio import compute_ast_similarity

                sim = compute_ast_similarity(expression, str(rec_expr))
                if sim >= threshold:
                    return True, max_corr, corr_id or "correlated_match"
        return False, None, None

    def hydrate_from_submitted_alphas(self, alphas: list[Any]) -> int:
        """Hydrate research memory with known submitted OS stage alphas.

        Adds submitted alphas to known_correlations (as saturated signal benchmarks)
        and creates research findings representing verified successful structures.
        """
        return _SubmittedAlphaHydration(self).run(alphas=alphas)

    def add_finding(self, finding: ResearchFinding | dict[str, object]) -> None:
        """Record or update a structured research finding."""
        obj = (
            finding
            if isinstance(finding, ResearchFinding)
            else ResearchFinding.model_validate(finding)
        )
        existing_idx = next(
            (i for i, f in enumerate(self.findings) if f.finding_id == obj.finding_id),
            None,
        )
        if existing_idx is not None:
            self.findings[existing_idx] = obj
        else:
            self.findings.append(obj)
        self.updated_at = utc_now()
        self._semantic_retriever = None

    def add_hypothesis(
        self, hypothesis: ResearchHypothesis | dict[str, object]
    ) -> None:
        """Record or update a research hypothesis."""
        obj = (
            hypothesis
            if isinstance(hypothesis, ResearchHypothesis)
            else ResearchHypothesis.model_validate(hypothesis)
        )
        existing_idx = next(
            (
                i
                for i, h in enumerate(self.hypotheses)
                if h.hypothesis_id == obj.hypothesis_id
                or h.semantic_fingerprint == obj.semantic_fingerprint
            ),
            None,
        )
        if existing_idx is not None:
            existing = self.hypotheses[existing_idx]
            if existing.hypothesis_id != obj.hypothesis_id:
                obj = obj.model_copy(update={"hypothesis_id": existing.hypothesis_id})
            self.hypotheses[existing_idx] = obj
        else:
            self.hypotheses.append(obj)
        self.updated_at = utc_now()
        self._semantic_retriever = None

    def _determine_pass_state(
        self, obj: Experiment, raw_experiment: Experiment | dict[str, object]
    ) -> bool | None:
        """Determine pass-state truth hierarchy:
        1. persisted EvaluationRecord.passed attached to candidate
        2. explicit pass field in experiment DTO if present
        3. documented decision mapping fallback
        4. UNKNOWN state (None) if no evidence
        """
        if obj.evaluation is not None and isinstance(obj.evaluation.passed, bool):
            return obj.evaluation.passed

        if getattr(obj, "passed", None) is not None and isinstance(obj.passed, bool):
            return obj.passed
        if isinstance(raw_experiment, dict):
            raw_passed = raw_experiment.get("passed")
            if raw_passed is not None and isinstance(raw_passed, bool):
                return raw_passed
            raw_eval_passed = raw_experiment.get("evaluation_passed")
            if raw_eval_passed is not None and isinstance(raw_eval_passed, bool):
                return raw_eval_passed

        decision = obj.decision
        if decision is None and isinstance(raw_experiment, dict):
            decision = raw_experiment.get("decision")
        if decision is not None:
            dec_str = decision.value if hasattr(decision, "value") else str(decision)
            if dec_str in {"PROMOTE", "ROBUSTNESS_TEST", "PORTFOLIO_TEST"}:
                return True
            if dec_str in {"ABANDON"}:
                return False

        return None

    def add_experiment(self, experiment: Experiment | dict[str, object]) -> None:
        """Record an experiment, extract patterns, and update cartography."""
        obj = (
            experiment
            if isinstance(experiment, Experiment)
            else Experiment.model_validate(experiment)
        )
        self.experiments.append(obj)
        metrics = obj.metrics
        sharpe = metrics.get("sharpe", 0.0)
        passed = self._determine_pass_state(obj, experiment)
        if passed is True or sharpe >= resolve_policy_thresholds().min_sharpe:
            if obj.expression not in self.promising_alphas:
                self.promising_alphas.append(obj.expression)
        # Update cartography & contextual patterns
        category_key = self._infer_category_for_experiment(obj)
        category_str = str(category_key or "")
        for reason in obj.rejection_reasons:
            self.record_contextual_pattern(
                reason, category=category_str, expression=obj.expression
            )
        self.cartography.record_experiment(
            category=category_key,
            passed=passed,
            rejection_reasons=obj.rejection_reasons,
            fields_used=self._extract_fields(obj.expression),
        )

        self.updated_at = utc_now()
        self._semantic_retriever = None

    def _infer_category_for_experiment(self, exp: Experiment) -> str:
        return infer_category_from_expression_and_fields(exp.expression)

    def _extract_fields(self, expression: str) -> list[str]:
        return extract_expression_fields(expression)

    def record_contextual_pattern(
        self,
        pattern_text: str,
        category: str | None = None,
        expression: str | None = None,
    ) -> None:
        """Record a failure pattern with explicit contextual applicability and evidence weighting."""
        category_str = str(category or "")
        existing = next(
            (
                p
                for p in self.contextual_patterns
                if p.pattern_text == pattern_text and p.category == category_str
            ),
            None,
        )
        if existing:
            existing.fail_count += 1
            if existing.fail_count >= 4:
                existing.evidence = EvidenceLevel.ROBUST
                existing.applicability = ApplicabilityLevel.GLOBAL
                existing.confidence = 0.90
            elif existing.fail_count >= 2:
                existing.evidence = EvidenceLevel.REPEATED
                existing.applicability = ApplicabilityLevel.FAMILY
                existing.confidence = 0.70
        else:
            clean_text = str(pattern_text)[:1024]
            clean_expr = str(expression)[:1024] if expression else None
            hash_id = hashlib.sha256(
                f"{clean_text}:{category_str}".encode()
            ).hexdigest()[:8]
            pat = ContextualPattern(
                pattern_id=f"cp-{hash_id}",
                pattern_text=clean_text,
                category=category_str or None,
                expression_archetype=clean_expr,
                applicability=ApplicabilityLevel.LOCAL,
                evidence=EvidenceLevel.ANECDOTAL,
                fail_count=1,
                confidence=0.50,
            )
            self.contextual_patterns.append(pat)

        if pattern_text not in self.rejected_patterns:
            self.rejected_patterns.append(pattern_text)
        self.updated_at = utc_now()

    def get_applicable_rejected_patterns(
        self,
        target_category: str | None = None,
        target_expression: str | None = None,
    ) -> list[str]:
        """Retrieve failure patterns that contextually match target category or expression."""
        if not self.contextual_patterns:
            return list(self.rejected_patterns)

        category_str = str(target_category or "")
        applicable: list[str] = []

        for cp in self.contextual_patterns:
            # GLOBAL ROBUST patterns apply across all categories
            if (
                cp.applicability == ApplicabilityLevel.GLOBAL
                or cp.evidence == EvidenceLevel.ROBUST
            ):
                applicable.append(cp.pattern_text)
                continue
            # FAMILY REPEATED patterns apply if categories match
            if (
                cp.applicability == ApplicabilityLevel.FAMILY
                and category_str
                and cp.category == category_str
            ):
                applicable.append(cp.pattern_text)
                continue
            # LOCAL ANECDOTAL patterns apply only if expression archetype matches
            if (
                cp.applicability == ApplicabilityLevel.LOCAL
                and target_expression
                and cp.expression_archetype
            ):
                if (
                    target_expression == cp.expression_archetype
                    or cp.pattern_text in target_expression
                ):
                    applicable.append(cp.pattern_text)
                    continue

        return applicable

    def retrieve(
        self,
        query: str,
        *,
        limit: int = 6,
        min_relevance: float = 0.05,
    ) -> list[ResearchMemoryItem]:
        """Rank and retrieve the most relevant knowledge items."""
        query_tokens = _tokenize(query)
        scored_items: list[tuple[float, ResearchMemoryItem]] = []

        # 1. Findings (Priority 3.0)
        for finding in self.findings:
            target_text = (
                f"{finding.hypothesis_statement} {finding.conclusion} "
                f"{finding.evidence_summary} {' '.join(finding.tags)}"
            )
            target_tokens = _tokenize(target_text)
            match_score = _compute_match_score(query_tokens, target_tokens)
            score = 3.0 * match_score * finding.confidence
            if score >= min_relevance:
                item = ResearchMemoryItem(
                    item_id=f"mem-find-{finding.finding_id}",
                    item_type="finding",
                    key=finding.finding_id,
                    summary=finding.conclusion,
                    content=finding.model_dump(mode="json"),
                    tags=finding.tags,
                    relevance_score=min(1.0, score / 3.0),
                    created_at=finding.created_at,
                )
                scored_items.append((score, item))

        # 2. Promising Alphas & Failure Patterns (Priority 2.0)
        for pattern in self.rejected_patterns:
            p_tokens = _tokenize(pattern)
            match_score = _compute_match_score(query_tokens, p_tokens)
            score = 2.0 * match_score
            if score >= min_relevance:
                item = ResearchMemoryItem(
                    item_id=f"mem-pat-{pattern}",
                    item_type="rejected_pattern",
                    key=pattern,
                    summary=f"Known failure pattern: {pattern}",
                    content={"pattern": pattern},
                    tags=["failure_pattern"],
                    relevance_score=min(1.0, score / 2.0),
                )
                scored_items.append((score, item))

        for alpha_expr in self.promising_alphas:
            a_tokens = _tokenize(alpha_expr)
            match_score = _compute_match_score(query_tokens, a_tokens)
            score = 2.0 * match_score
            if score >= min_relevance:
                hash_suffix = hashlib.sha256(alpha_expr.encode()).hexdigest()[:8]
                item = ResearchMemoryItem(
                    item_id=f"mem-alpha-{hash_suffix}",
                    item_type="promising_alpha",
                    key=alpha_expr,
                    summary=f"Promising alpha structure: {alpha_expr}",
                    content={"expression": alpha_expr},
                    tags=["promising_alpha"],
                    relevance_score=min(1.0, score / 2.0),
                )
                scored_items.append((score, item))

        # 3. Raw Experiments (Priority 1.0)
        for exp in reversed(self.experiments[-20:]):
            reasons_str = " ".join(exp.rejection_reasons)
            e_text = f"{exp.expression} {reasons_str} {exp.analysis}"
            e_tokens = _tokenize(e_text)
            match_score = _compute_match_score(query_tokens, e_tokens)
            score = 1.0 * match_score
            if score >= min_relevance:
                e_sharpe = exp.metrics.get("sharpe", 0.0)
                e_turnover = exp.metrics.get("turnover", 0.0)
                summary_line = (
                    f"Experiment '{exp.expression}': Sharpe={e_sharpe:.2f}, "
                    f"Turnover={e_turnover:.2f}"
                )
                item = ResearchMemoryItem(
                    item_id=f"mem-exp-{exp.experiment_id}",
                    item_type="experiment",
                    key=exp.experiment_id,
                    summary=summary_line,
                    content=exp.model_dump(mode="json"),
                    tags=exp.rejection_reasons,
                    relevance_score=min(1.0, score),
                    created_at=exp.created_at,
                )
                scored_items.append((score, item))

        # Sort descending by score
        scored_items.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored_items[:limit]]

    # =========================================================================
    # Strategic Manager Query Extensions
    # =========================================================================
