"""Report models and markdown generators for Benchmark suite and Holdout Generalization Validation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from brain_research.benchmark.metrics import (
    GeneralizationGap,
    MemoryCounterfactualReport,
    ResearchIntelligenceReport,
    StatisticalComparison,
    StrategyAggregateMetrics,
    ThreeLayerComparison,
)
from brain_research.benchmark.protocol import PreRegisteredProtocol


class ScientificVerdict(str, Enum):
    """Final scientific verdict on autonomous agent generalization capability."""

    EMPIRICAL_EVIDENCE_OF_GENERALIZATION = "EMPIRICAL_EVIDENCE_OF_GENERALIZATION"
    PROMISING_BUT_INSUFFICIENT_EVIDENCE = "PROMISING_BUT_INSUFFICIENT_EVIDENCE"
    MIXED_OR_BUDGET_DEPENDENT_GENERALIZATION = "MIXED_OR_BUDGET_DEPENDENT_GENERALIZATION"
    DEVELOPMENT_BENCHMARK_OVERFITTING = "DEVELOPMENT_BENCHMARK_OVERFITTING"
    BASELINE_SUPERIOR = "BASELINE_SUPERIOR"


@dataclass
class BenchmarkReport:
    """Single-run benchmark report containing metrics and dict serialization."""

    report: ResearchIntelligenceReport

    def to_dict(self) -> dict[str, Any]:
        """Convert report to nested dictionary representation."""
        return asdict(self.report)


@dataclass
class BenchmarkComparisonReport:
    """Multi-strategy multi-scenario benchmark comparison report with statistical aggregation."""

    reports: list[ResearchIntelligenceReport]
    aggregates: list[StrategyAggregateMetrics] = field(default_factory=list)
    comparisons: list[StatisticalComparison] = field(default_factory=list)
    three_layer_comparison: ThreeLayerComparison | None = None

    def to_dict(self) -> dict[str, Any]:
        """Convert comparison report to dictionary representation."""
        res: dict[str, Any] = {
            "reports": [asdict(r) for r in self.reports],
            "aggregates": [asdict(a) for a in self.aggregates],
            "comparisons": [asdict(c) for c in self.comparisons],
        }
        if self.three_layer_comparison:
            res["three_layer_comparison"] = asdict(self.three_layer_comparison)
        return res

    def to_markdown(self) -> str:
        """Generate a comprehensive markdown benchmark report with statistical rigor."""
        lines = [
            "# Research Intelligence Benchmark Audit & Evaluation Report",
            "",
            "## 1. Executive Summary & Statistical Comparison",
            "",
            (
                "| Strategy | Sample Size (N) | Robust Discoveries (Mean +/- Std) | "
                "95% Confidence Interval | Efficiency | FDR | Oracle Regret | Wasted Sims |"
            ),
            ("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |"),
        ]

        for agg in self.aggregates:
            ci_str = f"[{agg.robust_discoveries_ci95[0]:.2f}, {agg.robust_discoveries_ci95[1]:.2f}]"
            lines.append(
                f"| {agg.strategy} | {agg.sample_size} | "
                f"{agg.robust_discoveries_mean:.2f} +/- {agg.robust_discoveries_std:.2f} | "
                f"{ci_str} | {agg.discovery_efficiency_mean:.1%} | "
                f"{agg.false_discovery_rate_mean:.1%} | {agg.oracle_regret_mean:.4f} | "
                f"{agg.wasted_simulations_mean:.1f} |"
            )

        if self.three_layer_comparison:
            tlc = self.three_layer_comparison
            lines.extend(
                [
                    "",
                    "## 2. 3-Layer Independent Metric Semantics Breakdown",
                    "",
                    "### Layer 1: Raw Search Performance (No Deduplication)",
                    "| Strategy | Raw Accepted Candidates | Acceptance Rate (%) | False Positive Rate (%) |",
                    "| :--- | :---: | :---: | :---: |",
                ]
            )
            for agg in self.aggregates:
                lines.append(
                    f"| {agg.strategy} | {agg.raw_accepted_mean:.2f} | {agg.acceptance_rate_mean:.1%} | {agg.false_discovery_rate_mean:.1%} |"
                )

            lines.extend(
                [
                    "",
                    "### Layer 2: Unique Opportunity Discovery (Benchmark-Owned Latent Matching)",
                    "| Strategy | Unique Opps Discovered | Top-1 Coverage (%) | Duplicate Variant Rate (%) |",
                    "| :--- | :---: | :---: | :---: |",
                ]
            )
            for agg in self.aggregates:
                lines.append(
                    f"| {agg.strategy} | {agg.unique_opportunities_mean:.2f} | {agg.top1_coverage_mean:.1%} | {agg.duplicate_variant_rate_mean:.1%} |"
                )

            lines.extend(
                [
                    "",
                    "### Layer 3: Portfolio Value (Marginal Orthogonal Alpha Yield)",
                    "| Strategy | Orthogonal Alphas | Redundancy-Adjusted Yield (%) | Marginal Contribution | Portfolio Regret |",
                    "| :--- | :---: | :---: | :---: | :---: |",
                ]
            )
            for agg in self.aggregates:
                lines.append(
                    f"| {agg.strategy} | {agg.unique_orthogonal_alphas_mean:.2f} | {agg.redundancy_adjusted_yield_mean:.1%} | {agg.marginal_portfolio_contribution_mean:.2f} | {agg.portfolio_level_regret_mean:.4f} |"
                )

            lines.extend(
                [
                    "",
                    "### 3-Layer Category Verdicts",
                    f"- **`RAW_SEARCH_WINNER`**: `{tlc.raw_search_winner}`",
                    f"- **`UNIQUE_DISCOVERY_WINNER`**: `{tlc.unique_discovery_winner}`",
                    f"- **`PORTFOLIO_VALUE_WINNER`**: `{tlc.portfolio_value_winner}`",
                    f"- **Autonomous Superior After Redundancy Adjustment**: `{'YES' if tlc.is_autonomous_superior_after_redundancy_adjustment else 'NO'}`",
                ]
            )

        if self.comparisons:
            lines.extend(
                [
                    "",
                    "## 2. Pairwise Empirical Evidence & Statistical Significance",
                    "",
                    "| Comparison | Win Rate | Robust Discovery Diff | Rel. Improvement | Stat. Significant | Conclusion |",
                    "| :--- | :---: | :---: | :---: | :---: | :--- |",
                ]
            )
            for comp in self.comparisons:
                sig_str = "Yes" if comp.is_statistically_significant else "No"
                lines.append(
                    f"| {comp.autonomous_strategy} vs {comp.baseline_strategy} | "
                    f"{comp.win_rate:.1%} | {comp.robust_discovery_diff:+.2f} | "
                    f"{comp.robust_discovery_relative_pct:+.1f}% | {sig_str} | "
                    f"`{comp.conclusion}` |"
                )

        lines.extend(
            [
                "",
                "## 3. Individual Run Execution Breakdown",
                "",
                (
                    "| Strategy | Scenario | Seed | Budget | Sims | Discoveries | "
                    "Robust | False Pos | Efficiency | Oracle Regret | Search Regret | Budget Regret |"
                ),
                (
                    "| :--- | :--- | :---: | :---: | :---: | :---: | "
                    ":---: | :---: | :---: | :---: | :---: | :---: |"
                ),
            ]
        )

        for r in self.reports:
            eff = r.efficiency_metrics
            lines.append(
                f"| {r.strategy} | {r.scenario_id} | {r.seed} | {r.experiment_budget} | "
                f"{r.simulations_conducted} | {r.accepted_discoveries_count} | "
                f"{r.robust_discoveries_count} | {r.false_positives_count} | "
                f"{eff.discovery_efficiency:.1%} | {eff.oracle_regret:.4f} | "
                f"{eff.search_space_regret:.4f} | {eff.budget_constrained_regret:.4f} |"
            )

        return "\n".join(lines)


@dataclass
class HoldoutValidationReport:
    """Comprehensive holdout generalization validation report."""

    strategy_fingerprint: str
    protocol: PreRegisteredProtocol
    development_comparison: BenchmarkComparisonReport
    holdout_comparison: BenchmarkComparisonReport
    generalization_gaps: list[GeneralizationGap]
    memory_counterfactual_report: MemoryCounterfactualReport
    ablation_results: dict[str, StrategyAggregateMetrics]
    performance_curves: dict[str, dict[int, BenchmarkComparisonReport]]
    failure_distribution_comparison: dict[str, dict[str, int]]
    verdict: ScientificVerdict
    verdict_justification: str

    def to_dict(self) -> dict[str, Any]:
        """Convert report to JSON-serializable dictionary representation."""
        return {
            "strategy_fingerprint": self.strategy_fingerprint,
            "verdict": self.verdict.value,
            "verdict_justification": self.verdict_justification,
            "generalization_gaps": [asdict(g) for g in self.generalization_gaps],
            "development_comparison": self.development_comparison.to_dict(),
            "holdout_comparison": self.holdout_comparison.to_dict(),
            "memory_counterfactual_report": asdict(self.memory_counterfactual_report),
            "ablation_results": {k: asdict(v) for k, v in self.ablation_results.items()},
            "failure_distribution_comparison": self.failure_distribution_comparison,
        }

    def to_markdown(self) -> str:
        """Generate publication-grade Markdown validation report."""
        lines = [
            "# Holdout Generalization Validation & Empirical Audit Report",
            "",
            f"**Strategy Version / Fingerprint**: `{self.strategy_fingerprint}`  ",
            f"**Final Scientific Verdict**: **`{self.verdict.value}`**",
            "",
            "## 1. Executive Scientific Summary & Verdict Justification",
            "",
            f"> {self.verdict_justification}",
            "",
            "## 2. Benchmark Suite Partitions & Pre-Registered Protocol",
            "",
            f"- **Development Scenarios (N={len(self.protocol.development_scenarios)})**: {', '.join(self.protocol.development_scenarios)}",
            f"- **Holdout Scenarios (N={len(self.protocol.holdout_scenarios)})**: {', '.join(self.protocol.holdout_scenarios)}",
            f"- **Evaluation Seeds (N={len(self.protocol.seeds)})**: {self.protocol.seeds}",
            f"- **Experiment Budgets**: B ∈ {self.protocol.budgets}",
            "",
            "## 3. Generalization Gap Analysis (Development vs Holdout)",
            "",
            "| Metric | Development Mean | Holdout Mean | Absolute Gap | Percentage Gap (%) |",
            "| :--- | :---: | :---: | :---: | :---: |",
        ]

        for gap in self.generalization_gaps:
            lines.append(
                f"| {gap.metric_name} | {gap.development_mean:.4f} | {gap.holdout_mean:.4f} | "
                f"{gap.absolute_gap:+.4f} | {gap.percentage_gap:+.2f}% |"
            )

        lines.extend(
            [
                "",
                "## 4. Aggregate Performance Comparison",
                "",
                "### Development Partition Aggregates",
                "",
                "| Strategy | Sample Size (N) | Robust Discoveries (Mean +/- Std) | 95% CI | Discovery Efficiency | FDR | Oracle Regret |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        for agg in self.development_comparison.aggregates:
            ci_str = f"[{agg.robust_discoveries_ci95[0]:.2f}, {agg.robust_discoveries_ci95[1]:.2f}]"
            lines.append(
                f"| {agg.strategy} | {agg.sample_size} | {agg.robust_discoveries_mean:.2f} +/- {agg.robust_discoveries_std:.2f} | "
                f"{ci_str} | {agg.discovery_efficiency_mean:.1%} | {agg.false_discovery_rate_mean:.1%} | {agg.oracle_regret_mean:.4f} |"
            )

        lines.extend(
            [
                "",
                "### Holdout Partition Aggregates",
                "",
                "| Strategy | Sample Size (N) | Robust Discoveries (Mean +/- Std) | 95% CI | Discovery Efficiency | FDR | Oracle Regret |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        for agg in self.holdout_comparison.aggregates:
            ci_str = f"[{agg.robust_discoveries_ci95[0]:.2f}, {agg.robust_discoveries_ci95[1]:.2f}]"
            lines.append(
                f"| {agg.strategy} | {agg.sample_size} | {agg.robust_discoveries_mean:.2f} +/- {agg.robust_discoveries_std:.2f} | "
                f"{ci_str} | {agg.discovery_efficiency_mean:.1%} | {agg.false_discovery_rate_mean:.1%} | {agg.oracle_regret_mean:.4f} |"
            )

        lines.extend(
            [
                "",
                "## 5. Memory Counterfactual Evaluation (Causal Impact)",
                "",
                f"- **Strategy**: `{self.memory_counterfactual_report.strategy_name}`",
                f"- **Positive Contributions (Helpful)**: {self.memory_counterfactual_report.positive_contributions}",
                f"- **Negative Contributions (Harmful)**: {self.memory_counterfactual_report.negative_contributions}",
                f"- **Neutral Contributions**: {self.memory_counterfactual_report.neutral_contributions}",
                f"- **Uncertain Contributions**: {self.memory_counterfactual_report.uncertain_contributions}",
                f"- **Net Causal Memory Score**: `{self.memory_counterfactual_report.net_causal_value:+.2f}`",
                "",
                "## 6. Full Component Ablation (Multi-Scenario, Multi-Seed)",
                "",
                "| Configuration | Robust Discoveries | Efficiency | FDR | Oracle Regret |",
                "| :--- | :---: | :---: | :---: | :---: |",
            ]
        )

        for name, agg in self.ablation_results.items():
            lines.append(
                f"| {name} | {agg.robust_discoveries_mean:.2f} +/- {agg.robust_discoveries_std:.2f} | "
                f"{agg.discovery_efficiency_mean:.1%} | {agg.false_discovery_rate_mean:.1%} | {agg.oracle_regret_mean:.4f} |"
            )

        lines.extend(
            [
                "",
                "## 7. Failure Taxonomy & Generalization Analysis",
                "",
                "| Failure Mode | Development Occurrences | Holdout Occurrences | Distribution Shift |",
                "| :--- | :---: | :---: | :---: |",
            ]
        )

        dev_fails = self.failure_distribution_comparison.get("development", {})
        hold_fails = self.failure_distribution_comparison.get("holdout", {})
        all_keys = sorted(list(set(dev_fails.keys()).union(set(hold_fails.keys()))))

        for fk in all_keys:
            d_cnt = dev_fails.get(fk, 0)
            h_cnt = hold_fails.get(fk, 0)
            shift = f"{h_cnt - d_cnt:+d}"
            lines.append(f"| `{fk}` | {d_cnt} | {h_cnt} | {shift} |")

        return "\n".join(lines)


def evaluate_scientific_verdict(
    dev_comparison: BenchmarkComparisonReport,
    holdout_comparison: BenchmarkComparisonReport,
    generalization_gaps: list[GeneralizationGap],
) -> tuple[ScientificVerdict, str]:
    """Evaluate pre-registered standards to determine final scientific verdict."""
    holdout_auto = next((a for a in holdout_comparison.aggregates if a.strategy == "Autonomous Research Agent"), None)
    holdout_heur = next((a for a in holdout_comparison.aggregates if a.strategy == "Simple Heuristic Search"), None)

    if not holdout_auto or not holdout_heur:
        return (
            ScientificVerdict.PROMISING_BUT_INSUFFICIENT_EVIDENCE,
            "Insufficient strategy run data in holdout partition.",
        )

    auto_rob = holdout_auto.robust_discoveries_mean
    heur_rob = holdout_heur.robust_discoveries_mean

    rob_gap = next((g for g in generalization_gaps if g.metric_name == "robust_discoveries"), None)

    c1 = auto_rob > heur_rob
    heur_comp = next((c for c in holdout_comparison.comparisons if c.baseline_strategy == "Simple Heuristic Search"), None)
    c2 = heur_comp is not None and heur_comp.is_statistically_significant and heur_comp.robust_discovery_ci95_diff[0] > 0
    c3 = holdout_auto.false_discovery_rate_mean <= (holdout_heur.false_discovery_rate_mean + 0.10)
    c4 = holdout_auto.oracle_regret_mean <= (holdout_heur.oracle_regret_mean + 0.20)
    c5 = rob_gap is None or rob_gap.percentage_gap > -40.0

    if c1 and c2 and c3 and c4 and c5:
        return (
            ScientificVerdict.EMPIRICAL_EVIDENCE_OF_GENERALIZATION,
            "Autonomous Research Agent demonstrated statistically significant superiority over baseline search algorithms across structurally distinct unseen holdout scenarios without performance collapse.",
        )

    if c1 and not c2:
        return (
            ScientificVerdict.PROMISING_BUT_INSUFFICIENT_EVIDENCE,
            "Autonomous strategy achieved higher mean robust discoveries on holdout scenarios than baselines, but the confidence interval includes zero or sample size is insufficient for statistical certainty.",
        )

    if auto_rob > 0 and rob_gap is not None and rob_gap.percentage_gap < -40.0:
        return (
            ScientificVerdict.DEVELOPMENT_BENCHMARK_OVERFITTING,
            "Autonomous strategy performance dropped sharply on holdout scenarios relative to development scenarios, indicating benchmark overfitting.",
        )

    if heur_rob > auto_rob:
        return (
            ScientificVerdict.BASELINE_SUPERIOR,
            "Simple Heuristic search baseline outperformed Autonomous Research Agent on unseen holdout scenarios.",
        )

    return (
        ScientificVerdict.MIXED_OR_BUDGET_DEPENDENT_GENERALIZATION,
        "Autonomous strategy showed mixed generalization performance across holdout environments.",
    )
