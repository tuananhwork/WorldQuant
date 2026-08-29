"""Report models and markdown generators for Benchmark suite."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from brain_research.benchmark.metrics import ResearchIntelligenceReport


@dataclass
class BenchmarkReport:
    """Single-run benchmark report containing metrics and dict serialization."""

    report: ResearchIntelligenceReport

    def to_dict(self) -> dict[str, Any]:
        """Convert report to nested dictionary representation."""
        return asdict(self.report)


@dataclass
class BenchmarkComparisonReport:
    """Multi-strategy benchmark comparison report."""

    reports: list[ResearchIntelligenceReport]

    def to_dict(self) -> dict[str, Any]:
        """Convert comparison report to dictionary representation."""
        return {"reports": [asdict(r) for r in self.reports]}

    def to_markdown(self) -> str:
        """Generate a formatted markdown comparison report."""
        lines = [
            "# Research Intelligence Benchmark Report",
            "",
            "## Summary Performance Comparison",
            "",
            (
                "| Strategy | Seed | Budget | Sims | Discoveries | "
                "Robust | False Pos | Efficiency | FDR | Diversity | Regret |"
            ),
            (
                "| :--- | :---: | :---: | :---: | :---: | "
                ":---: | :---: | :---: | :---: | :---: | :---: |"
            ),
        ]

        for r in self.reports:
            eff = r.efficiency_metrics
            div = r.diversity_metrics
            lines.append(
                f"| {r.strategy} | {r.seed} | {r.experiment_budget} | "
                f"{r.simulations_conducted} | {r.accepted_discoveries_count} | "
                f"{r.robust_discoveries_count} | {r.false_positives_count} | "
                f"{eff.discovery_efficiency:.4f} | {eff.false_discovery_rate:.4f} | "
                f"{div.family_coverage_ratio:.4f} | {eff.regret_vs_best_sharpe:.4f} |"
            )

        lines.extend(
            [
                "",
                "## Detailed Strategy Metrics",
                "",
            ]
        )

        for r in self.reports:
            eff_val = r.efficiency_metrics.discovery_efficiency
            fdr_val = r.efficiency_metrics.false_discovery_rate
            div_val = r.diversity_metrics.family_coverage_ratio
            sat_val = r.diversity_metrics.saturated_simulations_ratio
            ab_val = r.abandonment_metrics.abandonment_precision
            reg_val = r.efficiency_metrics.regret_vs_best_sharpe
            lines.extend(
                [
                    f"### Strategy: {r.strategy} (Seed: {r.seed})",
                    f"- **Sims**: {r.simulations_conducted}/{r.experiment_budget}",
                    f"- **Robust Discoveries**: {r.robust_discoveries_count}",
                    f"- **False Positives**: {r.false_positives_count}",
                    f"- **Efficiency**: {eff_val:.1%}",
                    f"- **FDR**: {fdr_val:.1%}",
                    f"- **Diversity**: {div_val:.1%}",
                    f"- **Saturation**: {sat_val:.1%}",
                    f"- **Abandonment**: {ab_val:.1%}",
                    f"- **Regret**: {reg_val:.4f}",
                ]
            )
            if (
                r.memory_impact_metrics.wasted_experiments_reduction != 0.0
                or r.memory_impact_metrics.discovery_efficiency_gain != 0.0
            ):
                lines.extend(
                    [
                        f"- **Memory Wasted Sims Reduction**: "
                        f"{r.memory_impact_metrics.wasted_experiments_reduction:.2%}",
                        f"- **Memory Efficiency Gain**: "
                        f"{r.memory_impact_metrics.discovery_efficiency_gain:.4f}",
                        f"- **Avoided Known Failures**: "
                        f"{r.memory_impact_metrics.avoided_known_failures_count}",
                    ]
                )
            lines.append("")

        return "\n".join(lines)
