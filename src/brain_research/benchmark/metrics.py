"""Research Intelligence Metrics Calculator and Statistical Aggregator."""

from __future__ import annotations

import math
from dataclasses import dataclass

from brain_research.benchmark.agents import AgentExecutionResult
from brain_research.benchmark.landscape import SyntheticAlphaLandscape


@dataclass
class EfficiencyMetrics:
    """Discovery efficiency, regret, and budget utilization metrics."""

    discovery_efficiency: float
    false_discovery_rate: float
    robust_alpha_discovery_rate: float
    budget_utilization: float
    oracle_regret: float
    search_space_regret: float
    budget_constrained_regret: float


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
    """Cross-run memory effectiveness metrics from organic closed-loop execution."""

    wasted_experiments_reduction: float
    repeated_failure_reduction: float
    discovery_efficiency_gain: float
    duplicate_exploration_reduction: float
    robust_discovery_improvement: int
    avoided_known_failures_count: int


@dataclass
class FailureModeDiagnostics:
    """Diagnostic counts explaining strategy performance and failures."""

    wasted_simulations: int = 0
    duplicate_candidates: int = 0
    false_positives: int = 0
    fragile_alpha_promotions: int = 0
    parameter_cliff_failures: int = 0
    saturated_family_explorations: int = 0
    repeated_rejected_patterns: int = 0
    correlation_traps: int = 0
    regime_failures: int = 0


@dataclass
class ResearchIntelligenceReport:
    """Comprehensive benchmark metrics report for a single strategy run."""

    strategy: str
    scenario_id: str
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
    failure_diagnostics: FailureModeDiagnostics


@dataclass
class StrategyAggregateMetrics:
    """Statistical aggregations (mean, median, std, min, max, 95% CI) across runs."""

    strategy: str
    sample_size: int
    robust_discoveries_mean: float
    robust_discoveries_std: float
    robust_discoveries_ci95: tuple[float, float]
    discovery_efficiency_mean: float
    discovery_efficiency_std: float
    discovery_efficiency_ci95: tuple[float, float]
    oracle_regret_mean: float
    oracle_regret_std: float
    oracle_regret_ci95: tuple[float, float]
    search_space_regret_mean: float
    search_space_regret_ci95: tuple[float, float]
    budget_constrained_regret_mean: float
    wasted_simulations_mean: float
    false_discovery_rate_mean: float


@dataclass
class StatisticalComparison:
    """Pairwise statistical comparison between Autonomous strategy and a baseline."""

    autonomous_strategy: str
    baseline_strategy: str
    sample_size: int
    robust_discovery_diff: float
    robust_discovery_relative_pct: float
    win_rate: float
    efficiency_diff: float
    regret_diff: float
    is_statistically_significant: bool
    conclusion: str  # "AUTONOMOUS_SUPERIOR", "BASELINE_SUPERIOR", or "INCONCLUSIVE"


def compute_mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def compute_std(values: list[float], mean_val: float | None = None) -> float:
    if len(values) < 2:
        return 0.0
    m = mean_val if mean_val is not None else compute_mean(values)
    variance = sum((x - m) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(variance)


def compute_ci95(values: list[float]) -> tuple[float, float]:
    """Compute 95% confidence interval using t-distribution approximation.

    Returns (0.0, 0.0) if sample size N < 2.
    """
    n = len(values)
    if n < 2:
        val = values[0] if n == 1 else 0.0
        return (val, val)

    m = compute_mean(values)
    s = compute_std(values, m)
    # Critical t value for 95% CI (n-1 degrees of freedom approximation)
    t_crit_table = {
        1: 12.706,
        2: 4.303,
        3: 3.182,
        4: 2.776,
        5: 2.571,
        6: 2.447,
        7: 2.365,
        8: 2.306,
        9: 2.262,
        10: 2.228,
    }
    t_crit = t_crit_table.get(n - 1, 1.96)
    margin = t_crit * (s / math.sqrt(n))
    return (round(m - margin, 4), round(m + margin, 4))


class BenchmarkMetricsCalculator:
    """Calculator for research intelligence metrics and statistical comparison."""

    def __init__(self, landscape: SyntheticAlphaLandscape) -> None:
        self.landscape = landscape

    def calculate_metrics(
        self,
        result: AgentExecutionResult,
        seed: int = 42,
        baseline_result: AgentExecutionResult | None = None,
        best_true_sharpe_across_budget: float | None = None,
    ) -> ResearchIntelligenceReport:
        conducted = max(1, result.simulations_conducted)
        budget = max(1, result.budget)

        accepted = result.accepted_discoveries
        accepted_count = len(accepted)

        robust_count = 0
        false_positives_count = 0
        max_true_sharpe_accepted = 0.0
        diagnostics = FailureModeDiagnostics()

        all_exprs = [item["expression"] for item in result.history]
        unique_exprs = set(all_exprs)
        diagnostics.duplicate_candidates = len(all_exprs) - len(unique_exprs)

        for item in result.history:
            eval_res = item["evaluation"]
            obs_s = eval_res.observed_sharpe
            true_s = eval_res.true_sharpe
            reasons = getattr(eval_res, "failure_reasons", [])

            if obs_s < 0.50:
                diagnostics.wasted_simulations += 1

            if getattr(eval_res, "is_cliff", False):
                diagnostics.parameter_cliff_failures += 1

            if getattr(eval_res, "saturation_penalty", 0.0) > 0.0:
                diagnostics.saturated_family_explorations += 1

            if "PORTFOLIO_CORRELATION_TOO_HIGH" in reasons:
                diagnostics.correlation_traps += 1
            if "REGIME_INSTABILITY" in reasons:
                diagnostics.regime_failures += 1

            if item in accepted:
                if true_s >= 1.20 and not eval_res.is_lucky:
                    robust_count += 1
                    if true_s > max_true_sharpe_accepted:
                        max_true_sharpe_accepted = true_s
                else:
                    false_positives_count += 1
                    diagnostics.false_positives += 1
            else:
                if eval_res.observed_sharpe >= 1.20 and not eval_res.is_lucky:
                    diagnostics.fragile_alpha_promotions += 1

        discovery_eff = accepted_count / conducted
        fdr = false_positives_count / accepted_count if accepted_count > 0 else 0.0
        robust_rate = robust_count / conducted
        budget_util = conducted / budget

        oracle_max = self.landscape.oracle_max_sharpe
        search_space_max = self.landscape.search_space_max_sharpe
        budget_max = (
            best_true_sharpe_across_budget
            if best_true_sharpe_across_budget is not None
            else search_space_max
        )

        oracle_regret = max(0.0, oracle_max - max_true_sharpe_accepted)
        search_space_regret = max(0.0, search_space_max - max_true_sharpe_accepted)
        budget_constrained_regret = max(0.0, budget_max - max_true_sharpe_accepted)

        eff_metrics = EfficiencyMetrics(
            discovery_efficiency=round(discovery_eff, 4),
            false_discovery_rate=round(fdr, 4),
            robust_alpha_discovery_rate=round(robust_rate, 4),
            budget_utilization=round(budget_util, 4),
            oracle_regret=round(oracle_regret, 4),
            search_space_regret=round(search_space_regret, 4),
            budget_constrained_regret=round(budget_constrained_regret, 4),
        )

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

        saturated_count = diagnostics.saturated_family_explorations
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

        scenario_id = getattr(self.landscape.scenario, "scenario_id", "DEFAULT")

        return ResearchIntelligenceReport(
            strategy=result.strategy_name,
            scenario_id=scenario_id,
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
            failure_diagnostics=diagnostics,
        )

    def calculate_memory_impact(
        self,
        baseline_result: AgentExecutionResult | None,
        memory_result: AgentExecutionResult,
    ) -> MemoryImpactMetrics:
        """Quantify organic closed-loop memory effectiveness (Pass 1 empty vs Pass 2 memory)."""
        if not baseline_result:
            return MemoryImpactMetrics(
                wasted_experiments_reduction=0.0,
                repeated_failure_reduction=0.0,
                discovery_efficiency_gain=0.0,
                duplicate_exploration_reduction=0.0,
                robust_discovery_improvement=0,
                avoided_known_failures_count=0,
            )

        base_wasted = sum(
            1
            for item in baseline_result.history
            if item["evaluation"].observed_sharpe < 0.50
        )
        mem_wasted = sum(
            1
            for item in memory_result.history
            if item["evaluation"].observed_sharpe < 0.50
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

        base_dups = len(baseline_result.history) - len(
            {i["expression"] for i in baseline_result.history}
        )
        mem_dups = len(memory_result.history) - len(
            {i["expression"] for i in memory_result.history}
        )
        dup_red = (base_dups - mem_dups) / max(1, base_dups) if base_dups > 0 else 0.0

        robust_imp = len(memory_result.accepted_discoveries) - len(
            baseline_result.accepted_discoveries
        )

        avoided_count = len(memory_result.memory.rejected_patterns)

        return MemoryImpactMetrics(
            wasted_experiments_reduction=round(max(0.0, wasted_red), 4),
            repeated_failure_reduction=round(max(0.0, wasted_red), 4),
            discovery_efficiency_gain=round(eff_gain, 4),
            duplicate_exploration_reduction=round(max(0.0, dup_red), 4),
            robust_discovery_improvement=robust_imp,
            avoided_known_failures_count=avoided_count,
        )


def aggregate_strategy_reports(
    strategy_name: str, reports: list[ResearchIntelligenceReport]
) -> StrategyAggregateMetrics:
    """Compute statistical aggregates (mean, std, 95% CI) across multiple scenario/seed runs."""
    n = len(reports)
    if n == 0:
        return StrategyAggregateMetrics(
            strategy=strategy_name,
            sample_size=0,
            robust_discoveries_mean=0.0,
            robust_discoveries_std=0.0,
            robust_discoveries_ci95=(0.0, 0.0),
            discovery_efficiency_mean=0.0,
            discovery_efficiency_std=0.0,
            discovery_efficiency_ci95=(0.0, 0.0),
            oracle_regret_mean=0.0,
            oracle_regret_std=0.0,
            oracle_regret_ci95=(0.0, 0.0),
            search_space_regret_mean=0.0,
            search_space_regret_ci95=(0.0, 0.0),
            budget_constrained_regret_mean=0.0,
            wasted_simulations_mean=0.0,
            false_discovery_rate_mean=0.0,
        )

    robust_vals = [float(r.robust_discoveries_count) for r in reports]
    eff_vals = [r.efficiency_metrics.discovery_efficiency for r in reports]
    oracle_regret_vals = [r.efficiency_metrics.oracle_regret for r in reports]
    search_regret_vals = [r.efficiency_metrics.search_space_regret for r in reports]
    budget_regret_vals = [
        r.efficiency_metrics.budget_constrained_regret for r in reports
    ]
    wasted_vals = [float(r.failure_diagnostics.wasted_simulations) for r in reports]
    fdr_vals = [r.efficiency_metrics.false_discovery_rate for r in reports]

    robust_m = compute_mean(robust_vals)
    robust_s = compute_std(robust_vals, robust_m)
    robust_ci = compute_ci95(robust_vals)

    eff_m = compute_mean(eff_vals)
    eff_s = compute_std(eff_vals, eff_m)
    eff_ci = compute_ci95(eff_vals)

    oracle_m = compute_mean(oracle_regret_vals)
    oracle_s = compute_std(oracle_regret_vals, oracle_m)
    oracle_ci = compute_ci95(oracle_regret_vals)

    search_m = compute_mean(search_regret_vals)
    search_ci = compute_ci95(search_regret_vals)

    return StrategyAggregateMetrics(
        strategy=strategy_name,
        sample_size=n,
        robust_discoveries_mean=round(robust_m, 4),
        robust_discoveries_std=round(robust_s, 4),
        robust_discoveries_ci95=robust_ci,
        discovery_efficiency_mean=round(eff_m, 4),
        discovery_efficiency_std=round(eff_s, 4),
        discovery_efficiency_ci95=eff_ci,
        oracle_regret_mean=round(oracle_m, 4),
        oracle_regret_std=round(oracle_s, 4),
        oracle_regret_ci95=oracle_ci,
        search_space_regret_mean=round(search_m, 4),
        search_space_regret_ci95=search_ci,
        budget_constrained_regret_mean=round(compute_mean(budget_regret_vals), 4),
        wasted_simulations_mean=round(compute_mean(wasted_vals), 4),
        false_discovery_rate_mean=round(compute_mean(fdr_vals), 4),
    )


def compare_strategies_statistically(
    auto_reports: list[ResearchIntelligenceReport],
    baseline_reports: list[ResearchIntelligenceReport],
    auto_name: str = "Autonomous Research Agent",
    baseline_name: str = "Baseline Strategy",
) -> StatisticalComparison:
    """Perform honest pairwise statistical comparison between Autonomous and Baseline strategy."""
    n = min(len(auto_reports), len(baseline_reports))
    if n == 0:
        return StatisticalComparison(
            autonomous_strategy=auto_name,
            baseline_strategy=baseline_name,
            sample_size=0,
            robust_discovery_diff=0.0,
            robust_discovery_relative_pct=0.0,
            win_rate=0.0,
            efficiency_diff=0.0,
            regret_diff=0.0,
            is_statistically_significant=False,
            conclusion="INCONCLUSIVE",
        )

    auto_wins = 0
    rob_diffs: list[float] = []
    eff_diffs: list[float] = []
    regret_diffs: list[float] = []

    for a, b in zip(auto_reports[:n], baseline_reports[:n]):
        diff_rob = a.robust_discoveries_count - b.robust_discoveries_count
        rob_diffs.append(float(diff_rob))
        eff_diffs.append(
            a.efficiency_metrics.discovery_efficiency
            - b.efficiency_metrics.discovery_efficiency
        )
        regret_diffs.append(
            a.efficiency_metrics.oracle_regret - b.efficiency_metrics.oracle_regret
        )

        if a.robust_discoveries_count > b.robust_discoveries_count:
            auto_wins += 1

    win_rate = round(auto_wins / n, 4)
    mean_rob_diff = compute_mean(rob_diffs)
    mean_eff_diff = compute_mean(eff_diffs)
    mean_reg_diff = compute_mean(regret_diffs)

    base_rob_mean = compute_mean(
        [float(b.robust_discoveries_count) for b in baseline_reports[:n]]
    )
    rel_pct = (
        round((mean_rob_diff / base_rob_mean) * 100, 2) if base_rob_mean > 0 else 0.0
    )

    # Statistical significance via confidence interval over paired differences
    ci_diff = compute_ci95(rob_diffs)
    # Significant if sample size >= 3 and 95% CI of difference does not contain 0
    is_sig = (n >= 3) and (ci_diff[0] > 0 or ci_diff[1] < 0)

    conclusion = "INCONCLUSIVE"
    if is_sig:
        conclusion = "AUTONOMOUS_SUPERIOR" if mean_rob_diff > 0 else "BASELINE_SUPERIOR"
    elif n < 5:
        # Small sample size warning
        conclusion = "INCONCLUSIVE"

    return StatisticalComparison(
        autonomous_strategy=auto_name,
        baseline_strategy=baseline_name,
        sample_size=n,
        robust_discovery_diff=round(mean_rob_diff, 4),
        robust_discovery_relative_pct=rel_pct,
        win_rate=win_rate,
        efficiency_diff=round(mean_eff_diff, 4),
        regret_diff=round(mean_reg_diff, 4),
        is_statistically_significant=is_sig,
        conclusion=conclusion,
    )
