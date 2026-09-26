"""Research Strategy Diagnosis, Tracing, and Failure Analysis Module.

Provides machine-readable diagnostic decision traces, budget allocation tracking,
memory influence tracing, failure mode taxonomy, and diagnostic engines.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class DecisionSource(StrEnum):
    """Origin mechanism of an experiment planning decision."""

    NOVEL_EXPLORATION = "NOVEL_EXPLORATION"
    LOCAL_EXPLOITATION = "LOCAL_EXPLOITATION"
    DETERMINISTIC_RULE = "DETERMINISTIC_RULE"
    MEMORY_RETRIEVAL = "MEMORY_RETRIEVAL"
    PORTFOLIO_FEEDBACK = "PORTFOLIO_FEEDBACK"
    ROBUSTNESS_FOLLOWUP = "ROBUSTNESS_FOLLOWUP"


class ExperimentClassification(StrEnum):
    """Outcome classification of an experiment run on the landscape."""

    ROBUST_DISCOVERY = "ROBUST_DISCOVERY"
    FALSE_POSITIVE = "FALSE_POSITIVE"
    HIGH_TURNOVER_FAILURE = "HIGH_TURNOVER_FAILURE"
    PARAMETER_CLIFF_FAILURE = "PARAMETER_CLIFF_FAILURE"
    FACTOR_SATURATION_FAILURE = "FACTOR_SATURATION_FAILURE"
    PORTFOLIO_CORRELATION_FAILURE = "PORTFOLIO_CORRELATION_FAILURE"
    REGIME_INSTABILITY_FAILURE = "REGIME_INSTABILITY_FAILURE"
    INVALID_SYNTAX_FAILURE = "INVALID_SYNTAX_FAILURE"
    NOISE_FAILURE = "NOISE_FAILURE"
    UNVERIFIED_CENSORED = "UNVERIFIED_CENSORED"
    UNVERIFIED = "UNVERIFIED"


class MemoryOutcome(StrEnum):
    """Operational outcome of a retrieved memory item on agent performance."""

    HELPFUL = "HELPFUL"
    HARMFUL = "HARMFUL"
    NEUTRAL = "NEUTRAL"


class AutonomousStrategyFailure(StrEnum):
    """Structured taxonomy of autonomous research strategy failure modes."""

    PREMATURE_CONVERGENCE = "PREMATURE_CONVERGENCE"
    OVER_FITTING = "OVER_FITTING"
    EXCESSIVE_PERTURBATION_OVERHEAD = "EXCESSIVE_PERTURBATION_OVERHEAD"
    MEMORY_POISONING = "MEMORY_POISONING"
    PORTFOLIO_REDUNDANCY = "PORTFOLIO_REDUNDANCY"
    EXPRESSION_RIGIDITY = "EXPRESSION_RIGIDITY"
    LOW_HYPOTHESIS_CALIBRATION = "LOW_HYPOTHESIS_CALIBRATION"
    INEFFECTIVE_INTERVENTION = "INEFFECTIVE_INTERVENTION"


@dataclass
class ResearchDecisionTrace:
    """Structured machine-readable trace of a single experiment decision."""

    experiment_id: str
    iteration: int
    hypothesis_id: str
    candidate_expression: str
    fingerprint: str
    planner_decision: str
    decision_rationale: str
    source: DecisionSource
    parent_experiment_id: str | None = None
    simulation_metrics: dict[str, float] = field(default_factory=dict)
    robustness_outcome: str | None = None
    portfolio_outcome: str | None = None
    promotion_outcome: str | None = None
    prior_probability: float | None = None
    classification: ExperimentClassification = ExperimentClassification.NOISE_FAILURE
    portfolio_selected: bool | None = None
    portfolio_decision_index: int | None = None
    portfolio_exclusion_reason: str | None = None
    portfolio_timestamp_idx: int | None = None


@dataclass
class MemoryInfluenceTrace:
    """Structured trace capturing the operational influence of a retrieved memory item."""

    memory_id: str
    finding_type: str
    confidence: float
    evidence_count: int
    source_context: dict[str, Any] = field(default_factory=dict)
    retrieval_relevance: float = 0.0
    planner_action_influenced: str = ""
    candidate_avoided: str | None = None
    candidate_transformed: str | None = None
    hypothesis_suppressed: str | None = None
    eventual_outcome: MemoryOutcome = MemoryOutcome.NEUTRAL
    failure_reason: str | None = None


@dataclass
class BudgetAllocationAnalysis:
    """Partitioning and metrics of experiment budget consumption."""

    total_budget: int
    simulations_conducted: int
    novel_exploration_count: int = 0
    local_exploitation_count: int = 0
    parameter_perturbation_count: int = 0
    robustness_verification_count: int = 0
    portfolio_validation_count: int = 0
    duplicate_redundant_count: int = 0
    memory_driven_count: int = 0
    dead_end_continuation_count: int | None = None

    # Computed Ratio Metrics
    exploration_ratio: float = 0.0
    exploitation_ratio: float = 0.0
    verification_overhead_ratio: float = 0.0
    duplicate_rate: float = 0.0
    dead_end_continuation_rate: float | None = None
    avg_experiment_depth_per_hypothesis: float = 0.0
    hypothesis_abandonment_rate: float | None = None
    experiments_per_robust_discovery: float = 0.0


@dataclass
class MemoryAttributionAnalysis:
    """Quantitative evaluation of memory effectiveness and failure rates."""

    retrieval_count: int = 0
    helpful_count: int = 0
    harmful_count: int = 0
    neutral_count: int = 0
    overgeneralization_count: int = 0
    stale_count: int | None = None

    retrieval_precision: float = 0.0
    helpful_memory_rate: float = 0.0
    harmful_memory_rate: float = 0.0
    neutral_memory_rate: float = 0.0
    overgeneralization_rate: float = 0.0
    stale_memory_rate: float | None = None
    rejected_pattern_avoidance_rate: float | None = None
    avoided_pattern_false_negative_rate: float = 0.0


@dataclass
class DiversityTrajectory:
    """Tracking of search space coverage across experiment iterations."""

    iteration_points: list[int] = field(default_factory=list)
    unique_factor_families: list[int] = field(default_factory=list)
    unique_expression_archetypes: list[int] = field(default_factory=list)
    unique_operators: list[int] = field(default_factory=list)
    hypothesis_entropy: list[float] = field(default_factory=list)


@dataclass
class HypothesisQualityAnalysis:
    """Calibration and predictive accuracy metrics for formulated hypotheses."""

    total_hypotheses: int = 0
    productive_count: int = 0
    neutral_count: int = 0
    misleading_count: int | None = None
    repeatedly_failing_count: int | None = None

    hypothesis_success_rate: float = 0.0
    avg_sharpe_improvement: float = 0.0
    probability_of_robust_discovery: float = 0.0
    calibration_error: float | None = None


@dataclass
class StrategyDiagnosisReport:
    """Comprehensive diagnostic report analyzing agent strategy failure modes and efficiency."""

    strategy_name: str
    scenario_id: str
    seed: int
    experiment_budget: int
    simulations_conducted: int
    robust_discoveries_count: int
    budget_allocation: BudgetAllocationAnalysis
    memory_attribution: MemoryAttributionAnalysis
    diversity_trajectory: DiversityTrajectory
    hypothesis_quality: HypothesisQualityAnalysis
    identified_failures: list[AutonomousStrategyFailure]
    decision_traces: list[ResearchDecisionTrace] = field(default_factory=list)
    memory_traces: list[MemoryInfluenceTrace] = field(default_factory=list)


class ResearchDiagnosisEngine:
    """Engine for processing execution traces and producing diagnostic reports."""

    def analyze_run(
        self,
        strategy_name: str,
        scenario_id: str,
        seed: int,
        budget: int,
        decision_traces: list[ResearchDecisionTrace],
        memory_traces: list[MemoryInfluenceTrace],
        hypotheses_count: int = 1,
    ) -> StrategyDiagnosisReport:
        conducted = max(1, len(decision_traces))

        # 1. Budget Allocation Analysis
        novel_exp = sum(
            1 for t in decision_traces if t.source == DecisionSource.NOVEL_EXPLORATION
        )
        local_exp = sum(
            1 for t in decision_traces if t.source == DecisionSource.LOCAL_EXPLOITATION
        )
        rob_verif = sum(
            1
            for t in decision_traces
            if t.source == DecisionSource.ROBUSTNESS_FOLLOWUP
            or "rob" in t.experiment_id
        )
        port_val = sum(
            1 for t in decision_traces if t.source == DecisionSource.PORTFOLIO_FEEDBACK
        )
        mem_driven = sum(
            1 for t in decision_traces if t.source == DecisionSource.MEMORY_RETRIEVAL
        )

        expr_seen = set()
        dups = 0
        for t in decision_traces:
            if t.candidate_expression in expr_seen:
                dups += 1
            else:
                expr_seen.add(t.candidate_expression)

        robust_count = sum(
            1
            for t in decision_traces
            if t.classification == ExperimentClassification.ROBUST_DISCOVERY
        )

        b_alloc = BudgetAllocationAnalysis(
            total_budget=budget,
            simulations_conducted=conducted,
            novel_exploration_count=novel_exp,
            local_exploitation_count=local_exp,
            parameter_perturbation_count=rob_verif,
            robustness_verification_count=rob_verif,
            portfolio_validation_count=port_val,
            duplicate_redundant_count=dups,
            memory_driven_count=mem_driven,
            dead_end_continuation_count=None,
            exploration_ratio=round(novel_exp / conducted, 4),
            exploitation_ratio=round(local_exp / conducted, 4),
            verification_overhead_ratio=round(rob_verif / conducted, 4),
            duplicate_rate=round(dups / conducted, 4),
            dead_end_continuation_rate=None,
            avg_experiment_depth_per_hypothesis=round(
                conducted / max(1, hypotheses_count), 2
            ),
            hypothesis_abandonment_rate=None,
            experiments_per_robust_discovery=(
                round(conducted / robust_count, 2) if robust_count > 0 else float("inf")
            ),
        )

        # 2. Memory Attribution Analysis
        n_mem = len(memory_traces)
        helpful = sum(
            1 for m in memory_traces if m.eventual_outcome == MemoryOutcome.HELPFUL
        )
        harmful = sum(
            1 for m in memory_traces if m.eventual_outcome == MemoryOutcome.HARMFUL
        )
        neutral = sum(
            1 for m in memory_traces if m.eventual_outcome == MemoryOutcome.NEUTRAL
        )
        overgen = sum(
            1
            for m in memory_traces
            if m.failure_reason in {"OVERGENERALIZATION", "LOW_CONTEXT_MATCH"}
        )

        m_attr = MemoryAttributionAnalysis(
            retrieval_count=n_mem,
            helpful_count=helpful,
            harmful_count=harmful,
            neutral_count=neutral,
            overgeneralization_count=overgen,
            stale_count=None,
            retrieval_precision=round(helpful / max(1, n_mem), 4) if n_mem > 0 else 0.0,
            helpful_memory_rate=round(helpful / max(1, n_mem), 4) if n_mem > 0 else 0.0,
            harmful_memory_rate=round(harmful / max(1, n_mem), 4) if n_mem > 0 else 0.0,
            neutral_memory_rate=round(neutral / max(1, n_mem), 4) if n_mem > 0 else 0.0,
            overgeneralization_rate=round(overgen / max(1, n_mem), 4)
            if n_mem > 0
            else 0.0,
            stale_memory_rate=None,
            rejected_pattern_avoidance_rate=None,
            avoided_pattern_false_negative_rate=round(harmful / max(1, n_mem), 4)
            if n_mem > 0
            else 0.0,
        )

        # 3. Diversity Trajectory
        iter_pts = list(range(1, conducted + 1))
        f_families: list[int] = []
        archetypes: list[int] = []
        operators: list[int] = []
        entropies: list[float] = []

        running_families: set[str] = set()
        running_archetypes: set[str] = set()
        running_ops: set[str] = set()

        operators_set = {
            "ts_rank",
            "rank",
            "ts_decay_linear",
            "group_neutralize",
            "stddev",
            "group_rank",
            "ts_mean",
            "abs",
            "log",
            "sign",
            "scale",
        }

        for idx, trace in enumerate(decision_traces):
            expr = trace.candidate_expression
            if "ts_rank" in expr or "rank" in expr:
                running_archetypes.add("RANK_REVERSAL")
            if "ts_decay_linear" in expr:
                running_archetypes.add("SMOOTHED_TREND")
            if "group_neutralize" in expr:
                running_archetypes.add("GROUP_NEUTRAL")

            tokens = [
                t.lower()
                for t in expr.replace("(", " ")
                .replace(")", " ")
                .replace(",", " ")
                .replace("+", " ")
                .replace("-", " ")
                .replace("*", " ")
                .replace("/", " ")
                .split()
            ]
            for tok in tokens:
                tok_clean = tok.strip()
                if not tok_clean or tok_clean.replace(".", "").isdigit():
                    continue
                if tok_clean in operators_set:
                    running_ops.add(tok_clean)
                else:
                    running_families.add(tok_clean)

            f_families.append(len(running_families))
            archetypes.append(len(running_archetypes))
            operators.append(len(running_ops))

            # Shannon entropy approximation over running family counts
            n_tot = max(1, len(running_families))
            entropies.append(round(math.log2(n_tot), 4))

        div_traj = DiversityTrajectory(
            iteration_points=iter_pts,
            unique_factor_families=f_families,
            unique_expression_archetypes=archetypes,
            unique_operators=operators,
            hypothesis_entropy=entropies,
        )

        # Calculate actual Sharpe improvement across parent-child experiment pairs
        trace_map = {t.experiment_id: t for t in decision_traces}
        sharpe_diffs: list[float] = []
        for t in decision_traces:
            if t.parent_experiment_id and t.parent_experiment_id in trace_map:
                parent_t = trace_map[t.parent_experiment_id]
                c_sharpe = t.simulation_metrics.get("sharpe")
                p_sharpe = parent_t.simulation_metrics.get("sharpe")
                if c_sharpe is not None and p_sharpe is not None:
                    sharpe_diffs.append(c_sharpe - p_sharpe)
        avg_sharpe_imp = (
            round(sum(sharpe_diffs) / len(sharpe_diffs), 4) if sharpe_diffs else 0.0
        )

        # Calculate calibration error ONLY if model predictions exist on traces
        traced_priors = [
            (
                t.prior_probability,
                1.0
                if t.classification == ExperimentClassification.ROBUST_DISCOVERY
                else 0.0,
            )
            for t in decision_traces
            if t.prior_probability is not None
        ]
        calib_error = (
            round(sum(abs(p - v) for p, v in traced_priors) / len(traced_priors), 4)
            if traced_priors
            else None
        )

        # 4. Hypothesis Quality Analysis
        hyp_qual = HypothesisQualityAnalysis(
            total_hypotheses=hypotheses_count,
            productive_count=robust_count,
            neutral_count=max(0, hypotheses_count - robust_count),
            misleading_count=None,
            repeatedly_failing_count=None,
            hypothesis_success_rate=round(robust_count / max(1, hypotheses_count), 4),
            avg_sharpe_improvement=avg_sharpe_imp,
            probability_of_robust_discovery=round(robust_count / conducted, 4),
            calibration_error=calib_error,
        )

        # 5. Identify Strategy Failure Modes
        failures: list[AutonomousStrategyFailure] = []
        if rob_verif / conducted > 0.25 and robust_count == 0:
            failures.append(AutonomousStrategyFailure.EXCESSIVE_PERTURBATION_OVERHEAD)
        if dups / conducted > 0.30:
            failures.append(AutonomousStrategyFailure.PREMATURE_CONVERGENCE)
        if n_mem > 0 and (harmful / n_mem) > 0.40:
            failures.append(AutonomousStrategyFailure.MEMORY_POISONING)

        return StrategyDiagnosisReport(
            strategy_name=strategy_name,
            scenario_id=scenario_id,
            seed=seed,
            experiment_budget=budget,
            simulations_conducted=conducted,
            robust_discoveries_count=robust_count,
            budget_allocation=b_alloc,
            memory_attribution=m_attr,
            diversity_trajectory=div_traj,
            hypothesis_quality=hyp_qual,
            identified_failures=failures,
            decision_traces=decision_traces,
            memory_traces=memory_traces,
        )


@dataclass
class BottleneckDiagnosticMetrics:
    """Quantitative diagnostic metrics identifying agent architectural bottlenecks."""

    variant_id: str
    sample_size: int
    over_filtering_rate: (
        float  # % viable candidates (Sharpe >= 1.25) rejected by portfolio/novelty
    )
    theme_exploration_hhi: (
        float  # Herfindahl-Hirschman Index of factor theme concentration
    )
    search_overhead_ratio: float  # Ratio of non-simulation overhead to total budget
    budget_regime_slope: float  # Slope of discovery rate change from B=10 to B=100
    viable_discovery_b10: float = 0.0
    viable_discovery_b30: float = 0.0
    viable_discovery_b100: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Convert metrics to dictionary representation."""
        return {
            "variant_id": self.variant_id,
            "sample_size": self.sample_size,
            "over_filtering_rate": round(self.over_filtering_rate, 4),
            "theme_exploration_hhi": round(self.theme_exploration_hhi, 4),
            "search_overhead_ratio": round(self.search_overhead_ratio, 4),
            "budget_regime_slope": round(self.budget_regime_slope, 6),
            "viable_discovery_b10": round(self.viable_discovery_b10, 4),
            "viable_discovery_b30": round(self.viable_discovery_b30, 4),
            "viable_discovery_b100": round(self.viable_discovery_b100, 4),
        }


def compute_theme_hhi(theme_counts: dict[str, int]) -> float:
    """Compute Herfindahl-Hirschman Index (HHI = sum(s_i^2)) of theme concentration."""
    total = sum(theme_counts.values())
    if total == 0:
        return 0.0
    return sum((c / total) ** 2 for c in theme_counts.values())


SAFE_LARGE_CAP_DENOMINATORS: frozenset[str] = frozenset(
    {
        "cap",
        "market_capitalization",
        "assets",
        "total_assets",
        "equity",
        "total_equity",
        "debt",
        "total_debt",
        "sales",
        "revenue",
    }
)


def detect_unconstrained_denominators(
    expression: str,
    *,
    universe: str | None = None,
) -> list[str]:
    """Detect unconstrained or volatile near-zero denominator fields in an expression.

    In large-cap equity universes (TOP500, TOP1000, TOP3000), balance sheet scale and
    market capitalization metrics (cap, assets, equity) are strictly positive scalars
    and not unconstrained zero-division risks.
    """
    if not expression or not isinstance(expression, str):
        return []
    import re

    is_large_cap = bool(
        universe and str(universe).upper() in {"TOP500", "TOP1000", "TOP3000"}
    )
    denominators: list[str] = []

    # Match divide(x, y)
    for match in re.finditer(
        r"divide\s*\(\s*[^,]+,\s*([a-zA-Z0-9_]+)\s*\)", expression
    ):
        denom = match.group(1).lower().strip()
        if is_large_cap and denom in SAFE_LARGE_CAP_DENOMINATORS:
            continue
        if denom not in denominators:
            denominators.append(denom)

    # Match x / y
    for match in re.finditer(r"/\s*([a-zA-Z0-9_]+)\b", expression):
        denom = match.group(1).lower().strip()
        if is_large_cap and denom in SAFE_LARGE_CAP_DENOMINATORS:
            continue
        if denom not in denominators:
            denominators.append(denom)

    return denominators
