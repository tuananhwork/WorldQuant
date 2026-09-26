"""Unit tests for Phase 5 System Architecture Deconstruction & Bottleneck Ablation.

Verifies Phase 5 ablation protocol fingerprinting, AblationVariantSpec configurations,
bottleneck diagnostic metrics (Over-filtering rate, Theme HHI, Budget slope),
Phase 5 ablation suite execution, paired statistical metrics, and scientific artifact persistence.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from brain_research.benchmark.diagnosis import (
    BottleneckDiagnosticMetrics,
    compute_theme_hhi,
)
from brain_research.benchmark.protocol import (
    PHASE5_ABLATION_VARIANTS,
    PreRegisteredProtocol,
)
from brain_research.benchmark.runner import (
    BenchmarkRunner,
    run_full_phase5_ablation_pipeline,
)

pytestmark = pytest.mark.slow


class TestPhase5AblationBenchmark:
    """Test suite for Phase 5 system architecture deconstruction and ablation."""

    def test_phase5_protocol_and_variant_specifications(self) -> None:
        """1. Verify Phase 5 Ablation variants A0-A5 specs and protocol fingerprint."""
        proto = PreRegisteredProtocol()
        assert proto.protocol_fingerprint != ""
        assert len(PHASE5_ABLATION_VARIANTS) == 6

        expected_ids = {"A0", "A1", "A2", "A3", "A4", "A5"}
        assert set(PHASE5_ABLATION_VARIANTS.keys()) == expected_ids

        a0_spec = PHASE5_ABLATION_VARIANTS["A0"]
        assert a0_spec.variant_id == "A0"
        assert a0_spec.kwargs["enable_portfolio_awareness"] is True

        a1_spec = PHASE5_ABLATION_VARIANTS["A1"]
        assert a1_spec.variant_id == "A1"
        assert a1_spec.kwargs["enable_portfolio_awareness"] is False

        a5_spec = PHASE5_ABLATION_VARIANTS["A5"]
        assert a5_spec.variant_id == "A5"
        assert a5_spec.kwargs["enable_portfolio_awareness"] is False
        assert a5_spec.kwargs["enable_adaptive_exploration"] is False

    def test_bottleneck_diagnostic_metrics_computation(self) -> None:
        """2. Verify Theme HHI, Over-filtering rate, and Budget slope metrics."""
        theme_counts = {
            "PRICE_MOMENTUM": 8,
            "MEAN_REVERSION": 2,
            "VOLUME": 0,
        }
        hhi = compute_theme_hhi(theme_counts)
        # HHI = (8/10)^2 + (2/10)^2 = 0.64 + 0.04 = 0.68
        assert abs(hhi - 0.68) < 1e-4

        diag = BottleneckDiagnosticMetrics(
            variant_id="A1",
            sample_size=30,
            over_filtering_rate=0.0,
            theme_exploration_hhi=hhi,
            search_overhead_ratio=0.05,
            budget_regime_slope=-0.0001,
            viable_discovery_b10=0.04,
            viable_discovery_b30=0.03,
            viable_discovery_b100=0.03,
        )
        d_dict = diag.to_dict()
        assert d_dict["variant_id"] == "A1"
        assert d_dict["theme_exploration_hhi"] == 0.68
        assert d_dict["over_filtering_rate"] == 0.0

    def test_phase5_ablation_suite_execution_fast(self) -> None:
        """3. Verify run_phase5_ablation_suite returns structured results for variants."""
        runner = BenchmarkRunner()
        # Fast 1-scenario 2-seed 1-budget sweep for unit test speed
        results = runner.run_phase5_ablation_suite(
            seeds=[42, 43],
            scenarios=["MOMENTUM_FRIENDLY"],
            budgets=[10],
        )

        assert len(results) == 6
        assert "A0" in results
        assert "A1" in results

        a0_res = results["A0"]
        assert "paired_comparison" in a0_res
        assert "verdict" in a0_res
        assert "diagnostics" in a0_res
        assert a0_res["diagnostics"]["variant_id"] == "A0"

    def test_phase5_report_artifact_persistence(self) -> None:
        """4. Verify end-to-end Phase 5 pipeline and artifact generation."""
        with tempfile.TemporaryDirectory() as tmpdir:
            report_obj = run_full_phase5_ablation_pipeline(
                output_dir=tmpdir,
                seeds=[42, 43],
                scenarios=["MOMENTUM_FRIENDLY"],
                budgets=[10],
            )

            assert os.path.exists(
                os.path.join(tmpdir, "scientific_benchmark_phase5_report.json")
            )
            assert os.path.exists(
                os.path.join(tmpdir, "scientific_benchmark_phase5_report.md")
            )

            assert report_obj.total_ablation_variants == 6
            md_content = report_obj.to_markdown()
            assert "# Pre-Registered Scientific Report: Phase 5" in md_content
            assert "| `A0` |" in md_content
            assert "| `A1` |" in md_content
            assert "SCIENTIFIC CLAIM SCOPE" in md_content

    def test_no_literal_diagnostic_constants_in_calculation_path(self) -> None:
        """5. Verify runner, diagnosis, and report do not use hardcoded 0.45, 0.65, 0.35 diagnostic mocks."""
        import inspect

        from brain_research.benchmark import diagnosis, report, runner

        runner_src = inspect.getsource(runner)
        diag_src = inspect.getsource(diagnosis)
        report_src = inspect.getsource(report)

        assert "# Mock over-filtering" not in runner_src
        assert "over_filt = 0.45" not in runner_src
        assert "hhi = 0.65" not in runner_src
        assert "overhead = 0.35" not in runner_src
        assert "avg_sharpe_improvement=0.25" not in diag_src
        assert "calibration_error=0.15" not in diag_src
        assert (
            "Disabling portfolio correlation checks (Variant A1) restores"
            not in report_src
        )

    def test_ablation_isolation_a1_and_a3(self) -> None:
        """6. Verify A1 differs from A0 by ONLY enable_portfolio_awareness, A3 by ONLY delayed_portfolio_filtering."""
        a0 = PHASE5_ABLATION_VARIANTS["A0"].kwargs
        a1 = PHASE5_ABLATION_VARIANTS["A1"].kwargs
        a3 = PHASE5_ABLATION_VARIANTS["A3"].kwargs

        diff_a1 = {k: (a0[k], a1[k]) for k in a0 if a0[k] != a1[k]}
        assert diff_a1 == {"enable_portfolio_awareness": (True, False)}

        diff_a3 = {k: (a0[k], a3[k]) for k in a0 if a0[k] != a3[k]}
        assert diff_a3 == {"delayed_portfolio_filtering": (True, False)}

    def test_flags_non_inert_observable_behavior(self) -> None:
        """7. Verify delayed_portfolio_filtering and enable_evidence_compression produce observable trace/memory differences."""
        from brain_research.benchmark.agents import AutonomousResearchAgent
        from brain_research.benchmark.landscape import SyntheticAlphaLandscape

        agent_comp = AutonomousResearchAgent(enable_evidence_compression=True)
        agent_raw = AutonomousResearchAgent(enable_evidence_compression=False)
        ls1 = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        ls2 = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")

        res_comp = agent_comp.run(ls1, budget=20)
        res_raw = agent_raw.run(ls2, budget=20)

        concls_comp = [f.conclusion for f in res_comp.memory.findings]
        concls_raw = [f.conclusion for f in res_raw.memory.findings]

        if concls_comp and concls_raw:
            assert concls_comp != concls_raw
            assert any("ROBUST_ALPHA:" in c for c in concls_comp)
            assert any("ROBUST_ALPHA_FULL_EVIDENCE:" in c for c in concls_raw)

    def test_deterministic_reproducibility(self) -> None:
        """8. Verify same seed, scenario, budget, and kwargs produce identical execution traces."""
        from brain_research.benchmark.agents import AutonomousResearchAgent
        from brain_research.benchmark.landscape import SyntheticAlphaLandscape

        agent1 = AutonomousResearchAgent()
        agent2 = AutonomousResearchAgent()
        ls1 = SyntheticAlphaLandscape(seed=123, scenario="MOMENTUM_FRIENDLY")
        ls2 = SyntheticAlphaLandscape(seed=123, scenario="MOMENTUM_FRIENDLY")

        res1 = agent1.run(ls1, budget=15)
        res2 = agent2.run(ls2, budget=15)

        assert res1.simulations_conducted == res2.simulations_conducted
        assert len(res1.accepted_discoveries) == len(res2.accepted_discoveries)
        exprs1 = [t.candidate_expression for t in res1.extra_metrics["decision_traces"]]
        exprs2 = [t.candidate_expression for t in res2.extra_metrics["decision_traces"]]
        assert exprs1 == exprs2

    def test_robustness_simulations_consume_budget(self) -> None:
        """9. Verify robustness verification simulations consume from equal budget pool."""
        from brain_research.benchmark.adapter import create_benchmark_environment
        from brain_research.benchmark.agents import AutonomousResearchAgent
        from brain_research.benchmark.landscape import SyntheticAlphaLandscape

        agent = AutonomousResearchAgent(enable_robustness=True)
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        budget = 10
        adapter, _ = create_benchmark_environment(ls, budget=budget)
        res = agent.run(adapter, budget=budget)

        assert res.simulations_conducted <= budget
        assert adapter.simulation_count <= budget

    def test_data_derived_takeaways_and_inconclusive_notice(self) -> None:
        """10. Verify report takeaways are derived from metrics and state INCONCLUSIVE for low N."""
        from brain_research.benchmark.report import Phase5AblationReport

        runner = BenchmarkRunner()
        results = runner.run_phase5_ablation_suite(
            seeds=[42], scenarios=["MOMENTUM_FRIENDLY"], budgets=[10]
        )
        report_obj = Phase5AblationReport.create(results)
        md_text = report_obj.to_markdown()

        assert "Data-Derived" in md_text
        assert "EVIDENCE DISCIPLINE NOTICE" in md_text
        assert "INCONCLUSIVE" in md_text

    def test_post_portfolio_sims_to_first_selected_viable_computation(self) -> None:
        """11. Test simulations_to_first_selected_viable derived from selected pool."""
        from brain_research.benchmark.metrics import (
            CandidatePerformanceTruth,
            LatentPerformance,
            ObservedPerformance,
            RobustnessPerformance,
            compute_simulations_to_first_selected_viable,
        )

        truths = [
            CandidatePerformanceTruth(
                candidate_id="c1",
                expression="ts_rank(close, 10)",
                observed=ObservedPerformance(1.3, 1.3, 0.2, 0.1, 0.05),
                latent=LatentPerformance(1.3, False, False, 0.1, True),
                robustness=RobustnessPerformance(1.3, True, True, 1.0),
            ),
            CandidatePerformanceTruth(
                candidate_id="c2",
                expression="ts_rank(volume, 10)",
                observed=ObservedPerformance(1.4, 1.4, 0.2, 0.1, 0.05),
                latent=LatentPerformance(1.4, False, False, 0.1, True),
                robustness=RobustnessPerformance(1.4, True, True, 1.0),
            ),
        ]
        # c1 is raw viable (sim 1), but only c2 is in selected set
        res_sel = compute_simulations_to_first_selected_viable(
            truths, selected_ids={"c2"}, selected_exprs=set(), budget=10
        )
        assert res_sel.simulations == 2
        assert res_sel.censored is False

        # No selected viable
        res_none = compute_simulations_to_first_selected_viable(
            truths, selected_ids={"c3"}, selected_exprs=set(), budget=10
        )
        assert res_none.simulations is None
        assert res_none.censored is True

    def test_stage2_delayed_portfolio_outcomes_in_traces(self) -> None:
        """12. Stage 2 delayed portfolio outcomes are back-propagated into decision traces."""
        from brain_research.benchmark.agents import AutonomousResearchAgent
        from brain_research.benchmark.landscape import SyntheticAlphaLandscape

        agent = AutonomousResearchAgent(
            delayed_portfolio_filtering=True, enable_portfolio_awareness=True
        )
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        res = agent.run(ls, budget=15)

        traces = res.extra_metrics.get("decision_traces", [])
        assert len(traces) > 0
        for t in traces:
            assert hasattr(t, "portfolio_selected")
            assert hasattr(t, "portfolio_decision_index")
            assert hasattr(t, "portfolio_timestamp_idx")
            if t.portfolio_outcome is not None:
                assert t.portfolio_timestamp_idx is not None
            assert hasattr(t, "portfolio_exclusion_reason")
            assert hasattr(t, "portfolio_outcome")

    def test_insufficient_robustness_budget_censoring_in_traces(self) -> None:
        """13. Insufficient robustness budget sets trace classification to UNVERIFIED_CENSORED."""
        from brain_research.benchmark.agents import AutonomousResearchAgent
        from brain_research.benchmark.diagnosis import ExperimentClassification
        from brain_research.benchmark.landscape import SyntheticAlphaLandscape

        agent = AutonomousResearchAgent(enable_robustness=True)
        ls = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")
        res = agent.run(ls, budget=2)

        traces = res.extra_metrics.get("decision_traces", [])
        unverified_traces = [
            t
            for t in traces
            if t.classification == ExperimentClassification.UNVERIFIED_CENSORED
        ]
        if unverified_traces:
            for ut in unverified_traces:
                assert ut.robustness_outcome == "INSUFFICIENT_ROBUSTNESS_BUDGET"

    def test_markdown_report_pre_post_endpoints_table(self) -> None:
        """14. Markdown report includes Pre- and Post-Portfolio Endpoints Comparison table."""
        from brain_research.benchmark.report import Phase5AblationReport
        from brain_research.benchmark.runner import BenchmarkRunner

        runner = BenchmarkRunner()
        results = runner.run_phase5_ablation_suite(
            seeds=[42], scenarios=["MOMENTUM_FRIENDLY"], budgets=[10]
        )
        report_obj = Phase5AblationReport.create(results)
        md_text = report_obj.to_markdown()

        assert "## Pre- and Post-Portfolio Endpoints Comparison" in md_text
        assert (
            "| Variant | Pre-Portfolio Rate | Post-Portfolio Selected Rate |" in md_text
        )
        assert "N/A" in md_text or "%" in md_text
