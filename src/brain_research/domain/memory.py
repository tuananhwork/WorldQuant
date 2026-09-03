"""Cross-run Research Memory object model and ranked retrieval."""

from __future__ import annotations

import hashlib
import random
import re
from collections import Counter
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import ConfigDict, Field, field_validator

from brain_research.domain.manager import (
    FactorCartography,
    FactorTheme,
    ResearchOpportunity,
)
from brain_research.domain.models import (
    AlphaCandidate,
    Experiment,
    ResearchFinding,
    ResearchHypothesis,
    ResearchMemoryItem,
    StrictModel,
    utc_now,
)


class MemoryIsolationError(TypeError):
    """Raised when an object containing latent ground-truth attributes is passed to memory."""

    pass


FORBIDDEN_LATENT_KEYS = {
    "true_sharpe",
    "is_lucky",
    "is_cliff",
    "is_viable",
    "true_returns",
    "latent_performance",
    "ground_truth",
}


class PublicObservationDTO(StrictModel):
    """Public observation DTO containing strictly observable performance evidence.

    Primitive-only immutable boundary:
    - Immutable (`frozen=True`)
    - Accepts ONLY primitive types (`str`, `dict[str, float]`, `list[str]`, `dict[str, str]`)
    - Rejects any nested complex objects, instances, or forbidden latent ground-truth keys.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    candidate_id: str = Field(min_length=1, max_length=128)
    expression: str = Field(min_length=1, max_length=1024)
    metrics: dict[str, float] = Field(default_factory=dict)
    rejection_reasons: list[str] = Field(default_factory=list)
    settings: dict[str, str] = Field(default_factory=dict)

    @field_validator("metrics")
    @classmethod
    def _validate_primitive_metrics(cls, v: dict[str, Any]) -> dict[str, float]:
        validated: dict[str, float] = {}
        for key, val in v.items():
            if not isinstance(key, str):
                raise TypeError(f"Metric key '{key}' must be a primitive string.")
            key_lower = key.lower()
            if any(forbidden in key_lower for forbidden in FORBIDDEN_LATENT_KEYS):
                raise MemoryIsolationError(
                    f"Memory isolation violation: latent key '{key}' is forbidden in PublicObservationDTO metrics."
                )
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                validated[key] = float(val)
            else:
                raise TypeError(
                    f"Metric value for '{key}' must be a primitive float/int, got {type(val).__name__}."
                )
        return validated

    @field_validator("settings")
    @classmethod
    def _validate_primitive_settings(cls, v: dict[str, Any]) -> dict[str, str]:
        validated: dict[str, str] = {}
        for key, val in v.items():
            if not isinstance(key, str):
                raise TypeError(f"Setting key '{key}' must be a primitive string.")
            key_lower = key.lower()
            if any(forbidden in key_lower for forbidden in FORBIDDEN_LATENT_KEYS):
                raise MemoryIsolationError(
                    f"Memory isolation violation: latent key '{key}' is forbidden in PublicObservationDTO settings."
                )
            if isinstance(val, str):
                validated[key] = val
            else:
                raise TypeError(
                    f"Setting value for '{key}' must be a primitive string, got {type(val).__name__}."
                )
        return validated

    @field_validator("rejection_reasons")
    @classmethod
    def _validate_primitive_rejection_reasons(cls, v: list[Any]) -> list[str]:
        validated: list[str] = []
        for item in v:
            if isinstance(item, str):
                validated.append(item)
            else:
                raise TypeError(
                    f"Rejection reason item must be a primitive string, got {type(item).__name__}."
                )
        return validated


class ApplicabilityLevel(StrEnum):
    """Scope level of pattern applicability."""

    LOCAL = "LOCAL"  # Formula / specific archetype
    FAMILY = "FAMILY"  # Factor theme / operator class
    GLOBAL = "GLOBAL"  # Universal cross-theme rule


class EvidenceLevel(StrEnum):
    """Strength of empirical evidence backing a memory finding."""

    ANECDOTAL = "ANECDOTAL"  # 1 failure / observation
    REPEATED = "REPEATED"  # 2-3 failures in same scope
    ROBUST = "ROBUST"  # 4+ failures across themes


class ContextualPattern(StrictModel):
    """Structured failure/promising pattern enriched with scope and evidence context."""

    pattern_id: str = Field(min_length=1, max_length=128)
    pattern_text: str = Field(min_length=1, max_length=1024)
    theme: str | None = Field(default=None, max_length=128)
    expression_archetype: str | None = Field(default=None, max_length=1024)
    applicability: ApplicabilityLevel = ApplicabilityLevel.LOCAL
    evidence: EvidenceLevel = EvidenceLevel.ANECDOTAL
    fail_count: int = Field(default=1, ge=0)
    success_count: int = Field(default=0, ge=0)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=utc_now)


def _tokenize(text: str) -> set[str]:
    """Tokenize text into lowercase alphanumeric keywords."""
    return {
        token.lower() for token in re.findall(r"[A-Za-z0-9_]+", text) if len(token) > 2
    }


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
    cartography: FactorCartography = Field(default_factory=FactorCartography)
    opportunities: list[ResearchOpportunity] = Field(default_factory=list)
    known_correlations: list[dict[str, Any]] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=utc_now)

    def record_actual_correlation(
        self,
        expression: str,
        max_correlation: float,
        correlated_alpha_id: str | None = None,
        fingerprint: str | None = None,
    ) -> None:
        """Record verified actual server self-correlation from WorldQuant BRAIN submission check."""
        entry = {
            "expression": expression,
            "fingerprint": fingerprint,
            "max_correlation": max_correlation,
            "correlated_alpha_id": correlated_alpha_id,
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

        for record in self.known_correlations:
            rec_fp = record.get("fingerprint")
            rec_expr = record.get("expression")
            max_corr = float(record.get("max_correlation") or 0.0)
            corr_id = record.get("correlated_alpha_id")

            if max_corr >= threshold:
                if rec_fp and rec_fp == target_fp:
                    return True, max_corr, corr_id
                if rec_expr:
                    rec_val = compiler.validate(str(rec_expr))
                    rec_norm = (
                        rec_val.normalized_expression
                        if rec_val.valid
                        else str(rec_expr)
                    )
                    if rec_norm == target_norm:
                        return True, max_corr, corr_id
        return False, None, None

    def add_public_observation(self, observation: Any) -> None:
        """Record a public observation with strict type isolation boundaries.

        Raises MemoryIsolationError if the observation object contains latent ground-truth attributes
        or originates from audit sinks / landscape evaluation classes.
        """
        forbidden_types = {
            "SyntheticAlphaLandscape",
            "GroundTruthAuditSink",
            "LatentPerformance",
            "CandidatePerformanceTruth",
            "LandscapeCandidateEvaluation",
        }
        type_name = type(observation).__name__
        if type_name in forbidden_types:
            raise MemoryIsolationError(
                f"Memory isolation violation: object of type '{type_name}' is forbidden from entering public research memory."
            )

        for attr in [
            "true_sharpe",
            "is_lucky",
            "is_cliff",
            "is_viable",
            "true_returns",
        ]:
            if hasattr(observation, attr):
                raise MemoryIsolationError(
                    f"Memory isolation violation: attribute '{attr}' is forbidden from entering public research memory."
                )

        if isinstance(observation, PublicObservationDTO):
            obs = observation
        elif isinstance(observation, dict):
            for key in [
                "true_sharpe",
                "is_lucky",
                "is_cliff",
                "is_viable",
                "true_returns",
            ]:
                if key in observation:
                    raise MemoryIsolationError(
                        f"Memory isolation violation: key '{key}' is forbidden from entering public research memory."
                    )
            obs = PublicObservationDTO.model_validate(observation)
        else:
            raise MemoryIsolationError(
                f"Invalid memory input type '{type_name}'. Expected PublicObservationDTO or dict."
            )

        # Primitive serialization & deep-copy to guarantee no object references are retained
        obs_dump = obs.model_dump()
        metrics_prim = {str(k): float(v) for k, v in obs_dump["metrics"].items()}
        rejection_reasons_prim = [str(r) for r in obs_dump["rejection_reasons"]]

        cand = AlphaCandidate(
            candidate_id=str(obs_dump["candidate_id"]),
            expression=str(obs_dump["expression"]),
            fingerprint=f"fp-{obs_dump['candidate_id']}",
        )
        exp = Experiment(
            candidate=cand,
            hypothesis_id="hyp-public-obs",
            metrics=metrics_prim,
            rejection_reasons=rejection_reasons_prim,
        )
        self.add_experiment(exp)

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

    def add_opportunity(
        self, opportunity: ResearchOpportunity | dict[str, object]
    ) -> None:
        """Record or update a research opportunity."""
        obj = (
            opportunity
            if isinstance(opportunity, ResearchOpportunity)
            else ResearchOpportunity.model_validate(opportunity)
        )
        existing_idx = next(
            (
                i
                for i, o in enumerate(self.opportunities)
                if o.opportunity_id == obj.opportunity_id
            ),
            None,
        )
        if existing_idx is not None:
            self.opportunities[existing_idx] = obj
        else:
            self.opportunities.append(obj)
        self.updated_at = utc_now()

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
            decision = raw_experiment.get("decision")  # type: ignore[assignment]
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
        if passed is True or sharpe >= 1.25:
            if obj.expression not in self.promising_alphas:
                self.promising_alphas.append(obj.expression)
        # Update cartography & contextual patterns
        theme_key = self._infer_theme_for_experiment(obj)
        theme_str = (
            theme_key.value if isinstance(theme_key, FactorTheme) else (theme_key or "")
        )
        for reason in obj.rejection_reasons:
            self.record_contextual_pattern(
                reason, theme=theme_str, expression=obj.expression
            )
        self.cartography.record_experiment(
            theme=theme_key,
            passed=passed,
            rejection_reasons=obj.rejection_reasons,
            fields_used=self._extract_fields(obj.expression),
        )

        self.updated_at = utc_now()

    def _infer_theme_for_experiment(self, exp: Experiment) -> FactorTheme:
        expr = exp.expression.lower()
        if any(
            w in expr for w in ["pe", "pb", "book_value", "ebitda", "fcf", "earnings"]
        ):
            return FactorTheme.FUNDAMENTAL_VALUATION
        if any(w in expr for w in ["roe", "roic", "margin", "growth", "net_income"]):
            return FactorTheme.QUALITY_PROFITABILITY
        if any(
            w in expr for w in ["target_price", "est_", "recommendation", "revision"]
        ):
            return FactorTheme.ANALYST_SENTIMENT
        if any(w in expr for w in ["volume", "adv20", "turnover", "vwap"]):
            return FactorTheme.VOLUME_LIQUIDITY
        if any(w in expr for w in ["volatility", "stddev", "iv_", "atr", "beta"]):
            return FactorTheme.VOLATILITY_RISK
        if any(w in expr for w in ["yield", "oil", "gdp", "cpi", "fed"]):
            return FactorTheme.MACRO_CROSS_ASSET
        return FactorTheme.PRICE_MOMENTUM_REVERSAL

    def _extract_fields(self, expression: str) -> list[str]:
        tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", expression)
        common_ops = {
            "rank",
            "zscore",
            "ts_decay_linear",
            "ts_mean",
            "ts_delta",
            "ts_rank",
            "ts_std_dev",
            "ts_delay",
            "group_rank",
            "group_neutralize",
            "group_zscore",
            "multiply",
            "divide",
            "add",
            "subtract",
            "abs",
            "signed_power",
            "max",
            "min",
            "if_else",
            "subindustry",
            "sector",
            "industry",
            "market",
        }
        return [t for t in tokens if t not in common_ops]

    def record_contextual_pattern(
        self,
        pattern_text: str,
        theme: str | FactorTheme | None = None,
        expression: str | None = None,
    ) -> None:
        """Record a failure pattern with explicit contextual applicability and evidence weighting."""
        theme_str = theme.value if isinstance(theme, FactorTheme) else (theme or "")
        existing = next(
            (
                p
                for p in self.contextual_patterns
                if p.pattern_text == pattern_text and p.theme == theme_str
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
            hash_id = hashlib.sha256(
                f"{pattern_text}:{theme_str}".encode()
            ).hexdigest()[:8]
            pat = ContextualPattern(
                pattern_id=f"cp-{hash_id}",
                pattern_text=pattern_text,
                theme=theme_str or None,
                expression_archetype=expression,
                applicability=ApplicabilityLevel.LOCAL,
                evidence=EvidenceLevel.ANECDOTAL,
                fail_count=1,
                confidence=0.50,
            )
            self.contextual_patterns.append(pat)

        if pattern_text not in self.rejected_patterns:
            self.rejected_patterns.append(pattern_text)
        self.updated_at = utc_now()

    def record_rejected_pattern(self, pattern: str) -> None:
        self.record_contextual_pattern(pattern)

    def get_applicable_rejected_patterns(
        self,
        target_theme: str | FactorTheme | None = None,
        target_expression: str | None = None,
    ) -> list[str]:
        """Retrieve failure patterns that contextually match target theme or expression."""
        if not self.contextual_patterns:
            return list(self.rejected_patterns)

        theme_str = (
            target_theme.value
            if isinstance(target_theme, FactorTheme)
            else (target_theme or "")
        )
        applicable: list[str] = []

        for cp in self.contextual_patterns:
            # GLOBAL ROBUST patterns apply across all themes
            if (
                cp.applicability == ApplicabilityLevel.GLOBAL
                or cp.evidence == EvidenceLevel.ROBUST
            ):
                applicable.append(cp.pattern_text)
                continue
            # FAMILY REPEATED patterns apply if themes match
            if (
                cp.applicability == ApplicabilityLevel.FAMILY
                and theme_str
                and cp.theme == theme_str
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

    def record_promising_alpha(self, expression: str) -> None:
        if expression not in self.promising_alphas:
            self.promising_alphas.append(expression)
            self.updated_at = utc_now()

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

    def format_for_planner(self, query: str, limit: int = 5) -> str:
        """Format retrieved memory into actionable context for planner and agents."""
        items = self.retrieve(query, limit=limit)
        if not items:
            return ""

        findings = [i for i in items if i.item_type == "finding"]
        patterns = [i for i in items if i.item_type == "rejected_pattern"]
        promising = [i for i in items if i.item_type == "promising_alpha"]
        experiments = [i for i in items if i.item_type == "experiment"]

        sections: list[str] = ["Cross-Run Research Memory Context:"]
        if findings:
            sections.append("  [Key Findings]:")
            for f in findings:
                sections.append(f"    - {f.summary}")
        if patterns:
            sections.append("  [Avoided Failure Patterns]:")
            for p in patterns:
                sections.append(f"    - {p.summary}")
        if promising:
            sections.append("  [Promising Structural Directions]:")
            for a in promising:
                sections.append(f"    - {a.summary}")
        if experiments and not findings:
            sections.append("  [Recent Experiments]:")
            for e in experiments[:3]:
                sections.append(f"    - {e.summary}")

        return "\n".join(sections)

    # =========================================================================
    # Strategic Manager Query Extensions
    # =========================================================================

    def get_hypothesis_summary(self, hypothesis_id: str) -> dict[str, Any]:
        """Aggregate performance and history metrics for a specific hypothesis."""
        exps = [e for e in self.experiments if e.hypothesis_id == hypothesis_id]
        passed_count = sum(1 for e in exps if (e.evaluation and e.evaluation.passed))
        sharpes = [e.metrics.get("sharpe", 0.0) for e in exps if "sharpe" in e.metrics]
        best_sharpe = max(sharpes) if sharpes else 0.0
        avg_sharpe = sum(sharpes) / len(sharpes) if sharpes else 0.0

        all_failures: list[str] = []
        for e in exps:
            all_failures.extend(e.rejection_reasons)

        return {
            "hypothesis_id": hypothesis_id,
            "experiment_count": len(exps),
            "passed_count": passed_count,
            "best_sharpe": best_sharpe,
            "avg_sharpe": avg_sharpe,
            "failure_counts": dict(Counter(all_failures)),
            "last_expression": exps[-1].expression if exps else None,
        }

    def get_branch_hierarchy(
        self, hypothesis_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Return parent-child experiment lineage trees."""
        target_exps = (
            [e for e in self.experiments if e.hypothesis_id == hypothesis_id]
            if hypothesis_id
            else self.experiments
        )
        hierarchy: list[dict[str, Any]] = []
        for exp in target_exps:
            hierarchy.append(
                {
                    "experiment_id": exp.experiment_id,
                    "parent_id": exp.parent_experiment_id,
                    "hypothesis_id": exp.hypothesis_id,
                    "expression": exp.expression,
                    "sharpe": exp.metrics.get("sharpe", 0.0),
                    "turnover": exp.metrics.get("turnover", 0.0),
                    "passed": exp.evaluation.passed if exp.evaluation else False,
                }
            )
        return hierarchy

    def get_promising_branches(self, min_sharpe: float = 1.25) -> list[Experiment]:
        """Retrieve experiments with strong signal exceeding threshold."""
        return [
            e
            for e in self.experiments
            if e.metrics.get("sharpe", 0.0) >= min_sharpe
            and e.metrics.get("turnover", 1.0) <= 0.70
        ]

    def get_frequent_failure_patterns(
        self, min_occurrences: int = 2
    ) -> list[tuple[str, int]]:
        """Identify recurrent failure modes across all research branches."""
        counter: Counter[str] = Counter()
        for e in self.experiments:
            counter.update(e.rejection_reasons)
        return [
            (pat, count)
            for pat, count in counter.most_common()
            if count >= min_occurrences
        ]

    def get_unexplored_directions(self, catalog_fields: Sequence[str]) -> list[str]:
        """Detect allowlisted data fields not yet explored in experiments."""
        tested_exprs = " ".join(e.expression for e in self.experiments)
        return [f for f in catalog_fields if f not in tested_exprs]

    def find_similar_alphas(
        self, expression: str, threshold: float = 0.7
    ) -> list[tuple[str, float]]:
        """Find historical expressions with high token/structural similarity."""
        cand_tokens = set(
            expression.replace("(", " ").replace(")", " ").replace(",", " ").split()
        )
        if not cand_tokens:
            return []

        results: list[tuple[str, float]] = []
        for exp in self.experiments:
            other_tokens = set(
                exp.expression.replace("(", " ")
                .replace(")", " ")
                .replace(",", " ")
                .split()
            )
            if other_tokens:
                jaccard = len(cand_tokens & other_tokens) / len(
                    cand_tokens | other_tokens
                )
                if jaccard >= threshold:
                    results.append((exp.expression, round(jaccard, 3)))
        return results

    def get_high_confidence_findings(
        self, min_confidence: float = 0.8
    ) -> list[ResearchFinding]:
        """Retrieve research findings that have high empirical backing."""
        return [f for f in self.findings if f.confidence >= min_confidence]

    def get_exhausted_hypotheses(self, max_experiments: int = 4) -> list[str]:
        """Identify hypotheses that have exhausted budget without passing."""
        exhausted: list[str] = []
        for h in self.hypotheses:
            h_exps = [e for e in self.experiments if e.hypothesis_id == h.hypothesis_id]
            has_passed = any(e.evaluation.passed for e in h_exps if e.evaluation)
            if len(h_exps) >= max_experiments and not has_passed:
                exhausted.append(h.hypothesis_id)
        return exhausted

    def get_unexplored_themes(self) -> list[FactorTheme]:
        """Return FactorThemes that have zero recorded experiments."""
        return [
            theme
            for theme in FactorTheme
            if self.cartography.get_experiment_count(theme) == 0
        ]


class AlphaIndividual(StrictModel):
    """An individual candidate in an evolving Alpha population."""

    candidate_id: str
    expression: str
    metrics: dict[str, float] = Field(default_factory=dict)
    generation_id: int = 0
    fitness_score: float = 0.0


class AlphaPopulation(StrictModel):
    """Population manager for multi-generation evolutionary selection and tournament selection."""

    max_population_size: int = Field(default=50, ge=5)
    current_generation: int = Field(default=0, ge=0)
    individuals: list[AlphaIndividual] = Field(default_factory=list)

    def add_individual(
        self,
        expression: str,
        metrics: dict[str, float] | None = None,
        generation_id: int | None = None,
        candidate_id: str | None = None,
    ) -> AlphaIndividual:
        """Add an Alpha candidate to the current population."""
        metrics = metrics or {}
        gen = self.current_generation if generation_id is None else generation_id
        cid = candidate_id or f"alpha-gen{gen}-{len(self.individuals) + 1}"

        sharpe = float(metrics.get("sharpe", 0.0))
        turnover = float(metrics.get("turnover", 0.3))
        fitness = float(
            metrics.get("fitness", sharpe * (1.0 - max(0.0, turnover - 0.7)))
        )

        ind = AlphaIndividual(
            candidate_id=cid,
            expression=expression,
            metrics=metrics,
            generation_id=gen,
            fitness_score=max(0.0, fitness),
        )
        self.individuals.append(ind)
        return ind

    def select_parents_tournament(
        self, k: int = 2, tournament_size: int = 3
    ) -> list[AlphaIndividual]:
        """Use Tournament Selection to select top-fitness parents for crossover."""
        if not self.individuals:
            return []
        parents: list[AlphaIndividual] = []
        for _ in range(k):
            sample_size = min(tournament_size, len(self.individuals))
            sample = random.sample(self.individuals, sample_size)
            winner = max(sample, key=lambda x: x.fitness_score)
            parents.append(winner)
        return parents

    def advance_generation(self, keep_top: int = 20) -> None:
        """Advance generation counter and prune population to top individuals."""
        self.current_generation += 1
        self.individuals.sort(key=lambda x: x.fitness_score, reverse=True)
        self.individuals = self.individuals[:keep_top]

    def get_best_individual(self) -> AlphaIndividual | None:
        """Retrieve individual with highest fitness score."""
        if not self.individuals:
            return None
        return max(self.individuals, key=lambda x: x.fitness_score)
