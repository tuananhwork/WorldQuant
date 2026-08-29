"""Report models and markdown generators for Benchmark suite."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from brain_research.benchmark.metrics import (
    ResearchIntelligenceReport,
    StatisticalComparison,
    StrategyAggregateMetrics,
)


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

    def to_dict(self) -> dict[str, Any]:
        """Convert comparison report to dictionary representation."""
        return {
            "reports": [asdict(r) for r in self.reports],
            "aggregates": [asdict(a) for a in self.aggregates],
            "comparisons": [asdict(c) for c in self.comparisons],
        }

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
                sig_str = "YES" if comp.is_statistically_significant else "NO"
                lines.append(
                    f"| {comp.autonomous_strategy} vs {comp.baseline_strategy} | "
                    f"{comp.win_rate:.1%} | {comp.robust_discovery_diff:+.2f} | "
                    f"{comp.robust_discovery_relative_pct:+.1f}% | {sig_str} | "
                    f"`{comp.conclusion}` |"
                )

        lines.extend(
            [
                "",
                "## 3. Individual Run Performance Table",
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
                f"{eff.discovery_efficiency:.4f} | {eff.oracle_regret:.4f} | "
                f"{eff.search_space_regret:.4f} | {eff.budget_constrained_regret:.4f} |"
            )

        lines.extend(
            [
                "",
                "## 4. Failure Mode & Diagnostic Breakdown",
                "",
                "| Strategy | Wasted Sims | Duplicates | Fragile Promotions | Cliff Failures | Saturation Penalties | Correlation Traps |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        for r in self.reports:
            diag = r.failure_diagnostics
            lines.append(
                f"| {r.strategy} | {diag.wasted_simulations} | {diag.duplicate_candidates} | "
                f"{diag.fragile_alpha_promotions} | {diag.parameter_cliff_failures} | "
                f"{diag.saturated_family_explorations} | {diag.correlation_traps} |"
            )

        lines.extend(
            [
                "",
                "## 5. Methodology & Empirical Evidence Standards",
                "",
                "### Key Empirical Question:",
                "> *What empirical evidence would justify claiming that the autonomous research system is better than heuristic search?*",
                "",
                "1. **Statistically Significant Win Rate**: Autonomous strategy must achieve a statistically significant higher mean robust discovery rate across multi-seed, multi-scenario runs (95% CI of pairwise difference > 0).",
                "2. **Lower Oracle & Search-Space Regret**: Demonstrating lower regret under equal experiment budget B.",
                "3. **Organic Cross-Run Memory Gains**: Pass 2 with organic memory must outperform Pass 1 (Empty Memory) on wasted simulation reduction and discovery efficiency without manual knowledge injection.",
                "4. **Honest Reporting of Losses**: When the Autonomous Agent loses (e.g. over-exploiting saturated factor families or parameter cliffs), the benchmark honestly reports `BASELINE_SUPERIOR` or `INCONCLUSIVE` rather than faking superiority.",
                "",
                "### Remaining Benchmark Limitations & Potential Biases:",
                "- **Synthetic Noise Modeling**: Synthetic landscapes model noise via Gaussian/Uniform distributions; real market noise exhibits heavy tails and non-stationary volatility regimes.",
                "- **Catalog Scope**: The candidate universe is bounded by the expressions supported by `BrainCatalog` and `ExpressionCompiler`.",
                "- **Budget Ceiling**: Budget B = 30-50 tests rapid sample efficiency; longer-horizon research (B > 500) may reveal different asymptotic convergence properties.",
            ]
        )

        return "\n".join(lines)
