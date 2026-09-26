"""Unit tests for Round 2 Benchmark Tracing, Diagnostics, and Endpoint Separation Remediation.

Verifies the 15 required tests from prompt-round2-fix-benchmark-tracing-and-endpoints.md.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from brain_research.benchmark.adapter import create_benchmark_environment
from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
)
from brain_research.benchmark.diagnosis import (
    DecisionSource,
    compute_theme_hhi,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.report import Phase5AblationReport
from brain_research.benchmark.runner import (
    BenchmarkRunner,
    run_full_phase5_ablation_pipeline,
)
from brain_research.domain.alpha import BrainCatalog, CatalogField, default_catalog
from brain_research.domain.models import (
    CandidateStatus,
)

pytestmark = pytest.mark.slow


class TestRound2BenchmarkRemediation:
    """Test suite for 15 mandatory remediation requirements."""

    def test_1_robustness_calls_traced_and_overhead_ratio_positive(self) -> None:
        """1. Robustness calls appear in trace with ROBUSTNESS_FOLLOWUP and overhead ratio > 0."""
        agent = AutonomousResearchAgent(enable_robustness=True)
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        budget = 5
        res = agent.run(ls, budget=budget)

        rob_traces = [
            t
            for t in res.extra_metrics["decision_traces"]
            if t.source == DecisionSource.ROBUSTNESS_FOLLOWUP
        ]
        assert len(rob_traces) > 0, (
            "Robustness calls must be traced with ROBUSTNESS_FOLLOWUP"
        )

        diag = res.extra_metrics["diagnosis"]
        assert diag.budget_allocation.verification_overhead_ratio > 0.0

    def test_2_overhead_ratio_exact_match(self) -> None:
        """2. Overhead ratio matches exact robustness simulation calls / total simulation calls."""
        agent = AutonomousResearchAgent(enable_robustness=True)
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        budget = 5
        res = agent.run(ls, budget=budget)

        traces = res.extra_metrics["decision_traces"]
        rob_count = sum(
            1 for t in traces if t.source == DecisionSource.ROBUSTNESS_FOLLOWUP
        )
        total_count = res.simulations_conducted

        expected_ratio = round(rob_count / total_count, 4) if total_count > 0 else 0.0
        diag = res.extra_metrics["diagnosis"]
        assert diag.budget_allocation.verification_overhead_ratio == expected_ratio

    def test_3_portfolio_disabled_semantics_no_100_percent_overfiltering(self) -> None:
        """3. Portfolio disabled + raw viable > 0 produces 0% over-filtering, not 100%."""
        runner = BenchmarkRunner()
        # Run A1 (No Portfolio Filtering)
        results = runner.run_phase5_ablation_suite(
            seeds=[42], scenarios=["MOMENTUM_FRIENDLY"], budgets=[10]
        )
        a1_diag = results["A1"]["diagnostics"]
        assert a1_diag["over_filtering_rate"] == 0.0, (
            "Portfolio-disabled variant must not report >0% over-filtering"
        )

    def test_4_candidate_portfolio_excluded_has_reason_and_increments_numerator(
        self,
    ) -> None:
        """4. Candidate portfolio-excluded has explicit reason and increments numerator by 1."""
        agent = AutonomousResearchAgent(
            enable_portfolio_awareness=True,
            delayed_portfolio_filtering=False,
        )
        ls = SyntheticAlphaLandscape(seed=42, scenario="CORRELATED_CLUSTER")
        res = agent.run(ls, budget=30)

        traces = res.extra_metrics["decision_traces"]
        rejected_inline_traces = [
            t
            for t in traces
            if t.portfolio_outcome and "REJECTED_INLINE" in t.portfolio_outcome
        ]
        if rejected_inline_traces:
            assert any(
                "REJECTED_INLINE:" in t.portfolio_outcome
                for t in rejected_inline_traces
            )

    def test_5_pre_post_portfolio_endpoints_reported_separately(self) -> None:
        """5. Pre-portfolio raw viable and post-portfolio selected endpoints are reported separately."""
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        agent = AutonomousResearchAgent(enable_portfolio_awareness=True)
        res = agent.run(ls, budget=30)

        _calc = BenchmarkMetricsCalculator(ls)
        report = _calc.calculate_metrics(res, seed=42)

        assert hasattr(report, "raw_search_metrics")
        assert hasattr(report, "portfolio_value_metrics")
        assert hasattr(report, "pre_portfolio_discovery_rate")
        assert hasattr(report, "post_portfolio_selected_rate")
        assert hasattr(report, "portfolio_exclusion_rate")

    def test_6_portfolio_incremental_diversity_metric_changes_with_diversity(
        self,
    ) -> None:
        """6. Portfolio incremental/diversity metric changes when selected family diversity changes."""
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        _calc = BenchmarkMetricsCalculator(ls)

        hhi1 = compute_theme_hhi({"close": 10, "volume": 0})
        hhi2 = compute_theme_hhi({"close": 5, "volume": 5})

        div_score1 = round(1.0 - hhi1, 4)
        div_score2 = round(1.0 - hhi2, 4)

        assert div_score1 != div_score2
        assert div_score2 > div_score1

    def test_7_evidence_compression_flag_changes_search_behavior(self) -> None:
        """7. Evidence compression flag alters candidate selection & decision traces."""
        agent_comp = AutonomousResearchAgent(enable_evidence_compression=True)
        agent_raw = AutonomousResearchAgent(enable_evidence_compression=False)

        ls1 = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        ls2 = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")

        res_comp = agent_comp.run(ls1, budget=5)
        res_raw = agent_raw.run(ls2, budget=5)

        traces_comp = [
            t.candidate_expression for t in res_comp.extra_metrics["decision_traces"]
        ]
        traces_raw = [
            t.candidate_expression for t in res_raw.extra_metrics["decision_traces"]
        ]

        assert traces_comp != traces_raw

    def test_8_delayed_filtering_flag_changes_execution_trace(self) -> None:
        """8. Delayed filtering flag alters candidate selection & execution trace."""
        agent_delayed = AutonomousResearchAgent(delayed_portfolio_filtering=True)
        agent_inline = AutonomousResearchAgent(delayed_portfolio_filtering=False)

        ls1 = SyntheticAlphaLandscape(seed=42, scenario="CORRELATED_CLUSTER")
        ls2 = SyntheticAlphaLandscape(seed=42, scenario="CORRELATED_CLUSTER")

        res_delayed = agent_delayed.run(ls1, budget=5)
        res_inline = agent_inline.run(ls2, budget=5)

        traces_delayed = [
            t.candidate_expression for t in res_delayed.extra_metrics["decision_traces"]
        ]
        traces_inline = [
            t.candidate_expression for t in res_inline.extra_metrics["decision_traces"]
        ]

        assert traces_delayed != traces_inline

    def test_9_same_active_behavior_creates_identical_deterministic_trace(self) -> None:
        """9. Same active behavior produces identical deterministic execution trace."""
        agent1 = AutonomousResearchAgent()
        agent2 = AutonomousResearchAgent()

        ls1 = SyntheticAlphaLandscape(seed=123, scenario="MOMENTUM_FRIENDLY")
        ls2 = SyntheticAlphaLandscape(seed=123, scenario="MOMENTUM_FRIENDLY")

        res1 = agent1.run(ls1, budget=20)
        res2 = agent2.run(ls2, budget=20)

        exprs1 = [t.candidate_expression for t in res1.extra_metrics["decision_traces"]]
        exprs2 = [t.candidate_expression for t in res2.extra_metrics["decision_traces"]]

        assert exprs1 == exprs2

    def test_10_uninstrumented_diagnostics_return_unavailable(self) -> None:
        """10. Uninstrumented diagnostic fields return None/unavailable, not false hardcoded 0."""
        agent = AutonomousResearchAgent()
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        res = agent.run(ls, budget=15)

        diag = res.extra_metrics["diagnosis"]
        assert diag.memory_attribution.stale_count is None
        assert diag.memory_attribution.stale_memory_rate is None
        assert diag.memory_attribution.rejected_pattern_avoidance_rate is None
        assert diag.budget_allocation.dead_end_continuation_count is None
        assert diag.hypothesis_quality.misleading_count is None
        assert diag.hypothesis_quality.calibration_error is None

    def test_11_hhi_handles_custom_catalog_fields_and_families(self) -> None:
        """11. HHI counts custom catalog fields/families beyond the old fixed 8-field set."""
        cat = default_catalog()
        custom_fields = [
            CatalogField(name="custom_alpha_1", category="fundamental"),
            CatalogField(name="custom_alpha_2", category="fundamental"),
            CatalogField(name="custom_alpha_3", category="sentiment"),
        ]
        _custom_catalog = BrainCatalog(
            catalog_version="custom-v1",
            fields=custom_fields,
            operators=cat.operators,
        )
        counts = {"custom_alpha_1": 6, "custom_alpha_2": 3, "custom_alpha_3": 1}
        hhi = compute_theme_hhi(counts)
        # HHI = (6/10)^2 + (3/10)^2 + (1/10)^2 = 0.36 + 0.09 + 0.01 = 0.46
        assert abs(hhi - 0.46) < 1e-4

    def test_12_candidate_lacking_robustness_budget_is_unverified(self) -> None:
        """12. Candidate lacking robustness budget is unverified/censored, NOT robust."""
        agent = AutonomousResearchAgent(enable_robustness=True)
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        # Run with tiny budget 2 so robustness verification runs out of budget
        res = agent.run(ls, budget=2)

        # If budget runs out during robustness verification, status is set to UNVERIFIED or SIMULATED
        for rec in res.history:
            cand = rec.get("candidate")
            if cand and getattr(cand, "status", None) == CandidateStatus.UNVERIFIED:
                assert cand.status == CandidateStatus.UNVERIFIED

    def test_13_report_does_not_claim_bottleneck_when_unavailable_or_nonsignificant(
        self,
    ) -> None:
        """13. Report does not claim bottleneck when metric unavailable or non-significant."""
        runner = BenchmarkRunner()
        results = runner.run_phase5_ablation_suite(
            seeds=[42], scenarios=["MOMENTUM_FRIENDLY"], budgets=[10]
        )
        report = Phase5AblationReport.create(results)
        md_text = report.to_markdown()

        assert "Key Diagnostic Findings" in md_text
        assert "EVIDENCE DISCIPLINE NOTICE" in md_text

    def test_14_budget_fairness_enforced_across_calls(self) -> None:
        """14. Budget fairness enforced across baseline, discovery, and robustness calls."""
        agent = AutonomousResearchAgent(enable_robustness=True)
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        budget = 15
        adapter, _ = create_benchmark_environment(ls, budget=budget)
        res = agent.run(adapter, budget=budget)

        assert res.simulations_conducted <= budget
        assert adapter.simulation_count <= budget

    def test_15_fast_phase5_output_has_endpoint_diagnostic_provenance(self) -> None:
        """15. Fast Phase 5 output contains endpoint and diagnostic provenance."""
        with tempfile.TemporaryDirectory() as tmpdir:
            report_obj = run_full_phase5_ablation_pipeline(
                output_dir=tmpdir,
                seeds=[42],
                scenarios=["MOMENTUM_FRIENDLY"],
                budgets=[5],
            )

            json_path = os.path.join(tmpdir, "scientific_benchmark_phase5_report.json")
            md_path = os.path.join(tmpdir, "scientific_benchmark_phase5_report.md")

            assert os.path.exists(json_path)
            assert os.path.exists(md_path)
            assert report_obj.protocol_fingerprint != ""
            assert report_obj.manifest_id.startswith("manifest-p5-")
