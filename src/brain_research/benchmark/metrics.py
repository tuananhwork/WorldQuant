"""Research Intelligence Metrics Calculator."""

from __future__ import annotations

from dataclasses import dataclass

from brain_research.benchmark.agents import AgentExecutionResult
from brain_research.benchmark.landscape import SyntheticAlphaLandscape


@dataclass
class EfficiencyMetrics:
    """Discovery efficiency and budget utilization metrics."""

    discovery_efficiency: float
    false_discovery_rate: float
    robust_alpha_discovery_rate: float
    budget_utilization: float
    regret_vs_best_sharpe: float


@dataclass
class DiversityMetrics:
    """Search space coverage and saturation metrics."""

    unique_expressions_ratio: float
    family_coverage_ratio: float
    saturated_simulations_ratio: float


@dataclass
class AbandonmentMetrics:
    """Hypothesis abandonment quality metrics."""

    abandonment_precision: float
    false_abandonment_rate: float


@dataclass
class MemoryImpactMetrics:
    """Cross-run memory effectiveness metrics."""

    wasted_experiments_reduction: float
    discovery_efficiency_gain: float
    avoided_known_failures_count: int


@dataclass
class ResearchIntelligenceReport:
    """Comprehensive benchmark metrics report for a strategy execution."""

    strategy: str
    seed: int
    experiment_budget: int
    simulations_conducted: int
    accepted_discoveries_count: int
    robust_discoveries_count: int
    false_positives_count: int
    efficiency_metrics: EfficiencyMetrics
    diversity_metrics: DiversityMetrics
    abandonment_metrics: AbandonmentMetrics
    memory_impact_metrics: MemoryImpactMetrics


class BenchmarkMetricsCalculator:
    """Calculator for research intelligence metrics."""

    def __init__(self, landscape: SyntheticAlphaLandscape) -> None:
        self.landscape = landscape

    def calculate_metrics(
        self,
        result: AgentExecutionResult,
        seed: int = 42,
        baseline_result: AgentExecutionResult | None = None,
    ) -> ResearchIntelligenceReport:
        conducted = max(1, result.simulations_conducted)
        budget = max(1, result.budget)

        accepted = result.accepted_discoveries
        accepted_count = len(accepted)

        robust_count = 0
        false_positives_count = 0
        max_observed_sharpe = 0.0

        for item in result.history:
            eval_res = item["evaluation"]
            obs_s = eval_res.observed_sharpe
            if obs_s > max_observed_sharpe:
                max_observed_sharpe = obs_s

            if item in accepted:
                if eval_res.true_sharpe >= 1.20 and not eval_res.is_lucky:
                    robust_count += 1
                else:
                    false_positives_count += 1

        discovery_eff = accepted_count / conducted
        fdr = false_positives_count / accepted_count if accepted_count > 0 else 0.0
        robust_rate = robust_count / conducted
        budget_util = conducted / budget

        best_possible_sharpe = max(
            fam.base_sharpe for fam in self.landscape.families.values()
        )
        regret = max(0.0, best_possible_sharpe - max_observed_sharpe)

        eff_metrics = EfficiencyMetrics(
            discovery_efficiency=round(discovery_eff, 4),
            false_discovery_rate=round(fdr, 4),
            robust_alpha_discovery_rate=round(robust_rate, 4),
            budget_utilization=round(budget_util, 4),
            regret_vs_best_sharpe=round(regret, 4),
        )

        all_exprs = [item["expression"] for item in result.history]
        unique_exprs = set(all_exprs)
        unique_ratio = len(unique_exprs) / conducted if conducted > 0 else 0.0

        families_explored = {
            item["evaluation"].matched_family_id
            for item in result.history
            if item["evaluation"].matched_family_id
        }
        total_families = len(self.landscape.families)
        family_coverage = (
            len(families_explored) / total_families if total_families > 0 else 0.0
        )

        saturated_count = sum(
            1 for item in result.history if item["evaluation"].saturation_penalty > 0.0
        )
        saturated_ratio = saturated_count / conducted if conducted > 0 else 0.0

        div_metrics = DiversityMetrics(
            unique_expressions_ratio=round(unique_ratio, 4),
            family_coverage_ratio=round(family_coverage, 4),
            saturated_simulations_ratio=round(saturated_ratio, 4),
        )

        abandoned = result.abandoned_hypotheses
        abandon_prec = 1.0 if abandoned else 0.0
        false_abandon = 0.0

        ab_metrics = AbandonmentMetrics(
            abandonment_precision=round(abandon_prec, 4),
            false_abandonment_rate=round(false_abandon, 4),
        )

        mem_impact = self.calculate_memory_impact(
            baseline_result=baseline_result,
            memory_result=result,
        )

        return ResearchIntelligenceReport(
            strategy=result.strategy_name,
            seed=seed,
            experiment_budget=budget,
            simulations_conducted=conducted,
            accepted_discoveries_count=accepted_count,
            robust_discoveries_count=robust_count,
            false_positives_count=false_positives_count,
            efficiency_metrics=eff_metrics,
            diversity_metrics=div_metrics,
            abandonment_metrics=ab_metrics,
            memory_impact_metrics=mem_impact,
        )

    def calculate_memory_impact(
        self,
        baseline_result: AgentExecutionResult | None,
        memory_result: AgentExecutionResult,
    ) -> MemoryImpactMetrics:
        """Quantify memory usefulness by comparing empty vs accumulated memory."""
        if not baseline_result:
            return MemoryImpactMetrics(
                wasted_experiments_reduction=0.0,
                discovery_efficiency_gain=0.0,
                avoided_known_failures_count=0,
            )

        base_wasted = sum(
            1
            for item in baseline_result.history
            if item["evaluation"].observed_sharpe < 1.0
        )
        mem_wasted = sum(
            1
            for item in memory_result.history
            if item["evaluation"].observed_sharpe < 1.0
        )

        wasted_red = (
            (base_wasted - mem_wasted) / base_wasted if base_wasted > 0 else 0.0
        )

        base_eff = len(baseline_result.accepted_discoveries) / max(
            1, baseline_result.simulations_conducted
        )
        mem_eff = len(memory_result.accepted_discoveries) / max(
            1, memory_result.simulations_conducted
        )
        eff_gain = mem_eff - base_eff

        avoided_count = len(memory_result.memory.rejected_patterns)

        return MemoryImpactMetrics(
            wasted_experiments_reduction=round(max(0.0, wasted_red), 4),
            discovery_efficiency_gain=round(eff_gain, 4),
            avoided_known_failures_count=avoided_count,
        )
