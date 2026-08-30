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
from brain_research.benchmark.protocol import ExperimentManifest, PreRegisteredProtocol


class ScientificVerdict(str, Enum):
    """Final scientific verdict on autonomous agent generalization capability."""

    EMPIRICAL_EVIDENCE_OF_GENERALIZATION = "EMPIRICAL_EVIDENCE_OF_GENERALIZATION"
    PROMISING_BUT_INSUFFICIENT_EVIDENCE = "PROMISING_BUT_INSUFFICIENT_EVIDENCE"
    MIXED_OR_BUDGET_DEPENDENT_GENERALIZATION = (
        "MIXED_OR_BUDGET_DEPENDENT_GENERALIZATION"
    )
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
            "ablation_results": {
                k: asdict(v) for k, v in self.ablation_results.items()
            },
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
    holdout_auto = next(
        (
            a
            for a in holdout_comparison.aggregates
            if a.strategy == "Autonomous Research Agent"
        ),
        None,
    )
    holdout_heur = next(
        (
            a
            for a in holdout_comparison.aggregates
            if a.strategy == "Simple Heuristic Search"
        ),
        None,
    )

    if not holdout_auto or not holdout_heur:
        return (
            ScientificVerdict.PROMISING_BUT_INSUFFICIENT_EVIDENCE,
            "Insufficient strategy run data in holdout partition.",
        )

    auto_rob = holdout_auto.robust_discoveries_mean
    heur_rob = holdout_heur.robust_discoveries_mean

    rob_gap = next(
        (g for g in generalization_gaps if g.metric_name == "robust_discoveries"), None
    )

    c1 = auto_rob > heur_rob
    heur_comp = next(
        (
            c
            for c in holdout_comparison.comparisons
            if c.baseline_strategy == "Simple Heuristic Search"
        ),
        None,
    )
    c2 = (
        heur_comp is not None
        and heur_comp.is_statistically_significant
        and heur_comp.robust_discovery_ci95_diff[0] > 0
    )
    c3 = holdout_auto.false_discovery_rate_mean <= (
        holdout_heur.false_discovery_rate_mean + 0.10
    )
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


@dataclass
class Phase5AblationReport:
    """Scientific report for Phase 5 System Architecture Deconstruction & Bottleneck Ablation."""

    protocol_fingerprint: str
    manifest_id: str
    created_at: str
    total_ablation_variants: int
    sample_size_per_variant: int
    ablation_results: dict[str, Any]
    allowed_claim_scope: str = (
        "SCIENTIFIC CLAIM SCOPE: All empirical ablation findings and bottleneck metrics "
        "in this report are strictly bounded to the synthetic benchmark environment (SyntheticAlphaLandscape). "
        "No claims of superiority or performance guarantees on live financial markets are implied or permitted."
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert report to nested dictionary representation."""
        return {
            "protocol_fingerprint": self.protocol_fingerprint,
            "manifest_id": self.manifest_id,
            "created_at": self.created_at,
            "total_ablation_variants": self.total_ablation_variants,
            "sample_size_per_variant": self.sample_size_per_variant,
            "ablation_results": self.ablation_results,
            "allowed_claim_scope": self.allowed_claim_scope,
        }

    def to_json(self) -> str:
        """Serialize report to formatted JSON string."""
        import json

        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def create(cls, ablation_results: dict[str, Any]) -> Phase5AblationReport:
        """Create Phase5AblationReport instance from raw ablation execution results."""
        import hashlib
        import json

        from brain_research.benchmark.protocol import (
            PRE_REGISTERED_PROTOCOL,
            utc_now_iso,
        )

        proto_hash = PRE_REGISTERED_PROTOCOL.protocol_fingerprint
        payload = json.dumps(list(ablation_results.keys()), sort_keys=True)
        m_id = "manifest-p5-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]

        sample_size = 0
        if ablation_results:
            first_res = next(iter(ablation_results.values()))
            sample_size = first_res["paired_comparison"]["sample_size"]

        return cls(
            protocol_fingerprint=proto_hash,
            manifest_id=m_id,
            created_at=utc_now_iso(),
            total_ablation_variants=len(ablation_results),
            sample_size_per_variant=sample_size,
            ablation_results=ablation_results,
        )

    def to_markdown(self) -> str:
        """Generate publication-grade Scientific Markdown report for Phase 5 Ablation."""
        lines = [
            "# Pre-Registered Scientific Report: Phase 5 System Architecture Deconstruction & Bottleneck Ablation",
            "",
            f"- **Protocol Fingerprint**: `{self.protocol_fingerprint}`",
            f"- **Manifest ID**: `{self.manifest_id}`",
            f"- **Paired Sample Size per Variant (N)**: `{self.sample_size_per_variant}`",
            f"- **Evaluated Ablation Variants**: `{self.total_ablation_variants}` (A0 to A5)",
            "- **Primary Fair Baseline**: `SimpleHeuristicAgent` (Level 1 Static Heuristic)",
            "",
            "## Executive Summary & Ablation Verdict Matrix",
            "",
            r"| Variant | Name | Target Hypothesis | Verdict vs Baseline | Diff Mean (\Delta) | 95% Bootstrap CI | Rank-Biserial $r_{rb}$ | $p_{\text{inf}}$ |",
            "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: |",
        ]

        for var_id, res in self.ablation_results.items():
            spec = res["spec"]
            comp = res["paired_comparison"]

            pri = (
                comp.get("primary_metrics", {}).get("viable_alpha_discovery_rate")
                if isinstance(comp, dict)
                else comp.primary_metric_results.get("viable_alpha_discovery_rate")
            )

            v_str = res["verdict"]

            diff_val = (
                pri.get("difference_mean")
                if isinstance(pri, dict)
                else (pri.difference_mean if pri else None)
            )
            ci_val = (
                pri.get("difference_ci95")
                if isinstance(pri, dict)
                else (pri.difference_ci95 if pri else None)
            )
            r_rb_val = (
                pri.get("rank_biserial_r")
                if isinstance(pri, dict)
                else (pri.rank_biserial_r if pri else None)
            )
            p_inf_val = (
                pri.get("p_value_inferiority")
                if isinstance(pri, dict)
                else (pri.p_value_inferiority if pri else None)
            )

            diff_str = f"{diff_val:+.4f}" if diff_val is not None else "N/A"
            ci_str = f"[{ci_val[0]:.4f}, {ci_val[1]:.4f}]" if ci_val else "N/A"
            r_rb_str = f"{r_rb_val:.4f}" if r_rb_val is not None else "N/A"
            p_inf_str = f"{p_inf_val:.4f}" if p_inf_val is not None else "N/A"

            spec_name = (
                spec.get("name")
                if isinstance(spec, dict)
                else getattr(spec, "name", str(spec))
            )
            spec_hyp = (
                spec.get("target_hypothesis")
                if isinstance(spec, dict)
                else getattr(spec, "target_hypothesis", str(spec))
            )

            lines.append(
                f"| `{var_id}` | {spec_name} | {spec_hyp} | **`{v_str}`** | {diff_str} | {ci_str} | {r_rb_str} | {p_inf_str} |"
            )

        lines.extend(
            [
                "",
                "## Pre- and Post-Portfolio Endpoints Comparison",
                "",
                f"> **Sample Scope & Denominator**: Aggregated across N={self.sample_size_per_variant} paired runs per variant. Pre-portfolio metrics reflect raw candidate discoveries prior to Stage-2 portfolio selection; Post-portfolio metrics reflect final selected portfolio discoveries. Censored or undefined values are reported as `N/A`. Primary Verdict evaluates raw viable alpha discovery rate.",
                "",
                "| Variant | Pre-Portfolio Rate | Post-Portfolio Selected Rate | Exclusion Rate | Sims to First Raw | Sims to First Selected | Raw FDR | Post FDR | Portfolio Incremental/Diversity |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        for var_id, res in self.ablation_results.items():
            ep_sum = res.get("endpoint_summary", {})
            pre_r = ep_sum.get("pre_portfolio_rate")
            post_r = ep_sum.get("post_portfolio_rate")
            excl_r = ep_sum.get("exclusion_rate")
            raw_s = ep_sum.get("sims_to_first_raw")
            sel_s = ep_sum.get("sims_to_first_selected")
            raw_fdr = ep_sum.get("raw_fdr")
            post_fdr = ep_sum.get("post_fdr")
            p_div = ep_sum.get("portfolio_diversity")

            pre_str = f"{pre_r:.2%}" if pre_r is not None else "N/A"
            post_str = f"{post_r:.2%}" if post_r is not None else "N/A"
            excl_str = f"{excl_r:.2%}" if excl_r is not None else "N/A"
            raw_s_str = f"{raw_s:.2f}" if raw_s is not None else "N/A"
            sel_s_str = f"{sel_s:.2f}" if sel_s is not None else "N/A"
            raw_fdr_str = f"{raw_fdr:.2%}" if raw_fdr is not None else "N/A"
            post_fdr_str = f"{post_fdr:.2%}" if post_fdr is not None else "N/A"
            p_div_str = f"{p_div:.4f}" if p_div is not None else "N/A"

            lines.append(
                f"| `{var_id}` | {pre_str} | {post_str} | {excl_str} | {raw_s_str} | {sel_s_str} | {raw_fdr_str} | {post_fdr_str} | {p_div_str} |"
            )

        lines.extend(
            [
                "",
                "## Bottleneck Diagnostic Metrics & Budget Slope Analysis",
                "",
                "| Variant | Over-Filtering Rate | Theme HHI | Overhead Ratio | B=10 Mean | B=30 Mean | B=100 Mean | Budget Slope |",
                "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )

        for var_id, res in self.ablation_results.items():
            diag = res["diagnostics"]
            lines.append(
                f"| `{var_id}` | {diag['over_filtering_rate']:.2%} | {diag['theme_exploration_hhi']:.4f} | {diag['search_overhead_ratio']:.2%} | {diag['viable_discovery_b10']:.2%} | {diag['viable_discovery_b30']:.2%} | {diag['viable_discovery_b100']:.2%} | {diag['budget_regime_slope']:+.6f} |"
            )

        a0_diag = self.ablation_results.get("A0", {}).get("diagnostics", {})
        a1_diag = self.ablation_results.get("A1", {}).get("diagnostics", {})
        a2_diag = self.ablation_results.get("A2", {}).get("diagnostics", {})
        a4_diag = self.ablation_results.get("A4", {}).get("diagnostics", {})

        a0_of = a0_diag.get("over_filtering_rate", 0.0)
        a1_of = a1_diag.get("over_filtering_rate", 0.0)
        a0_slope = a0_diag.get("budget_regime_slope", 0.0)
        a4_slope = a4_diag.get("budget_regime_slope", 0.0)
        a0_hhi = a0_diag.get("theme_exploration_hhi", 0.0)
        a2_hhi = a2_diag.get("theme_exploration_hhi", 0.0)

        t1 = (
            f"1. **Portfolio Over-Filtering Analysis**: Disabling portfolio awareness (Variant A1) shifted measured over-filtering rate from {a0_of:.1%} (Control A0) to {a1_of:.1%}."
            if a0_of > 0.0
            else f"1. **Portfolio Over-Filtering Analysis**: Measured over-filtering rate in Control A0 was {a0_of:.1%}; no portfolio over-filtering bottleneck was detected under current landscape."
        )
        t2 = f"2. **Budget Regime Slope & Search Overhead**: Control A0 budget slope is {a0_slope:+.6f}, compared to minimal variant A4 ({a4_slope:+.6f})."
        t3 = f"3. **Theme Exploration Concentration**: Measured theme exploration HHI was {a0_hhi:.4f} in Control A0 vs {a2_hhi:.4f} in Unconstrained Planner A2."

        takeaways = [
            "",
            "## Key Diagnostic Findings & Architectural Takeaways (Data-Derived)",
            "",
            t1,
            t2,
            t3,
        ]

        if self.sample_size_per_variant < 10:
            takeaways.append(
                f"4. **EVIDENCE DISCIPLINE NOTICE**: Paired sample size per variant (N={self.sample_size_per_variant}) is below the pre-registered minimum floor (N=10). Verdict status is **INCONCLUSIVE** for final scientific claims until full matrix N>=10 execution."
            )

        takeaways.extend(
            [
                "",
                "## Allowed Scientific Claim Scope & Methodological Limitations (SYNTHETIC BENCHMARK ENVIRONMENT)",
                "",
                f"> **{self.allowed_claim_scope}**",
                "",
            ]
        )
        lines.extend(takeaways)

        return "\n".join(lines)


@dataclass
class ScientificBenchmarkReport:
    """Pre-registered Scientific Benchmark Report containing paired comparisons, matrix statistics, and verdict."""

    protocol_fingerprint: str
    protocol: PreRegisteredProtocol
    manifest: ExperimentManifest | None
    matrix_id: str
    is_pilot: bool
    sample_size: int
    censored_observations_count: int
    primary_baseline_strategy: str
    paired_comparison: Any
    sanity_baseline_comparison: Any | None = None
    memory_counterfactual_comparison: Any | None = None
    completion_statistics: dict[str, Any] = field(default_factory=dict)
    verdict: str = "INCONCLUSIVE"
    verdict_reasons: list[str] = field(default_factory=list)
    execution_time_seconds: float = 0.0
    allowed_claim_scope: str = (
        "SCIENTIFIC CLAIM SCOPE: All empirical superiority claims and statistical findings "
        "in this report are strictly bounded to the synthetic benchmark environment (SyntheticAlphaLandscape). "
        "No claims of superiority or performance guarantees on live financial markets are implied or permitted."
    )
    remaining_limitations: list[str] = field(
        default_factory=lambda: [
            "Evaluations are conducted against synthetic factor landscapes, which approximate real market dynamics but do not reflect live execution friction.",
            "Real WorldQuant BRAIN submission route remains disabled in offline benchmark mode.",
        ]
    )

    def to_dict(self) -> dict[str, Any]:
        """Convert report to nested dictionary representation."""
        return {
            "protocol_fingerprint": self.protocol_fingerprint,
            "protocol": asdict(self.protocol),
            "manifest": self.manifest.to_dict() if self.manifest else None,
            "matrix_id": self.matrix_id,
            "is_pilot": self.is_pilot,
            "sample_size": self.sample_size,
            "censored_observations_count": self.censored_observations_count,
            "primary_baseline_strategy": self.primary_baseline_strategy,
            "paired_comparison": self.paired_comparison.to_dict()
            if hasattr(self.paired_comparison, "to_dict")
            else self.paired_comparison,
            "sanity_baseline_comparison": self.sanity_baseline_comparison.to_dict()
            if self.sanity_baseline_comparison is not None
            and hasattr(self.sanity_baseline_comparison, "to_dict")
            else self.sanity_baseline_comparison,
            "memory_counterfactual_comparison": self.memory_counterfactual_comparison.to_dict()
            if self.memory_counterfactual_comparison is not None
            and hasattr(self.memory_counterfactual_comparison, "to_dict")
            else self.memory_counterfactual_comparison,
            "completion_statistics": self.completion_statistics,
            "verdict": self.verdict,
            "verdict_reasons": self.verdict_reasons,
            "execution_time_seconds": self.execution_time_seconds,
            "allowed_claim_scope": self.allowed_claim_scope,
            "remaining_limitations": self.remaining_limitations,
        }

    def to_json(self) -> str:
        """Serialize report to formatted JSON string."""
        import json

        return json.dumps(self.to_dict(), indent=2)

    def to_markdown(self) -> str:
        """Generate formatted scientific Markdown report."""
        lines = [
            "# Pre-Registered Scientific Benchmark Report & Verdict",
            "",
            f"- **Protocol Fingerprint**: `{self.protocol_fingerprint}`",
            f"- **Matrix ID**: `{self.matrix_id}`",
            f"- **Manifest ID**: `{self.manifest.manifest_id if self.manifest else 'N/A'}`",
            f"- **Paired Sample Size (N)**: `{self.sample_size}`",
            f"- **Primary Fair Baseline**: `{self.primary_baseline_strategy}` (Level 1 Static Heuristic)",
            f"- **Censored Observations**: `{self.censored_observations_count}`",
            f"- **Execution Time**: `{self.execution_time_seconds:.2f}s`",
            "",
            f"## Final Pre-Registered Verdict: **`{self.verdict}`**",
            "",
            "### Supporting Evidence & Verdict Rationale:",
        ]
        for r in self.verdict_reasons:
            lines.append(f"- {r}")

        if self.is_pilot:
            lines.extend(
                [
                    "",
                    "> **PILOT ONLY**: This is a pilot run report and is excluded from final pre-registered verdict evidence.",
                ]
            )

        lines.extend(
            [
                "",
                "## 5. Allowed Scientific Claim Scope & Methodological Limitations",
                "",
                f"> **{self.allowed_claim_scope}**",
                "",
                "### Remaining Methodological Limitations:",
            ]
        )
        for lim in self.remaining_limitations:
            lines.append(f"- {lim}")

        return "\n".join(lines)
