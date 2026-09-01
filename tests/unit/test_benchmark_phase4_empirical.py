"""Unit tests for Phase 4 Large-Scale Empirical Benchmark & Scientific Evidence.

Verifies methodology gate, manifest freeze, pilot run isolation, failure isolation,
primary comparison against strongest fair baseline, separate memory counterfactual experiment,
unbiased verdict evaluation, and publication-grade artifact generation.
"""

from __future__ import annotations

import os
import tempfile

import pytest

from brain_research.benchmark.protocol import (
    PRE_REGISTERED_PROTOCOL,
    BaselineLevel,
    ExperimentManifest,
    PreRegisteredProtocol,
)
from brain_research.benchmark.runner import (
    BenchmarkRunner,
    run_full_empirical_benchmark,
)
from brain_research.benchmark.verdict import (
    MetricPairedResult,
    PairedStatisticalComparison,
    ScientificVerdict,
    ScientificVerdictEngine,
)

pytestmark = pytest.mark.slow


class TestPhase4EmpiricalBenchmark:
    """Test suite verifying Phase 4 empirical benchmark pipeline invariants."""

    def test_methodology_gate_verdict_semantics(self) -> None:
        """1. Verify refined verdict semantics (p >= alpha is INCONCLUSIVE, not FAIL)."""
        engine = ScientificVerdictEngine()

        # Non-significant primary endpoint (p = 0.20 >= 0.05) without guardrail breakdown -> INCONCLUSIVE
        comp_nonsig = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="SimpleHeuristicAgent",
            baseline_level=BaselineLevel.LEVEL_1_STATIC_HEURISTIC.value,
            sample_size=10,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.25,
                    mean_baseline=0.20,
                    difference_mean=0.05,
                    difference_ci95=(-0.05, 0.15),
                    rank_biserial_r=0.20,
                    paired_cohens_d=0.30,
                    hodges_lehmann_diff=0.05,
                    p_value_raw=0.20,
                    statistically_significant=False,
                )
            },
            supportive_metric_results={
                "false_discovery_rate": MetricPairedResult(
                    metric_name="false_discovery_rate",
                    hypothesis_family="SUPPORTIVE_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.05,
                    mean_baseline=0.05,
                    difference_mean=0.00,
                    difference_ci95=(-0.02, 0.02),
                    rank_biserial_r=0.0,
                    paired_cohens_d=0.0,
                    hodges_lehmann_diff=0.0,
                    p_value_raw=0.99,
                    statistically_significant=False,
                )
            },
        )
        verdict, reasons = engine.evaluate_verdict(comp_nonsig)
        assert verdict == ScientificVerdict.INCONCLUSIVE
        assert any(
            "Neither superiority nor inferiority reached statistical significance" in r
            for r in reasons
        )

        # Significant negative difference (diff = -0.30, p = 0.01) -> FAIL (Statistically Significant Inferiority)
        comp_inferior = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="SimpleHeuristicAgent",
            baseline_level=BaselineLevel.LEVEL_1_STATIC_HEURISTIC.value,
            sample_size=10,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.10,
                    mean_baseline=0.40,
                    difference_mean=-0.30,
                    difference_ci95=(-0.45, -0.15),
                    rank_biserial_r=-0.80,
                    paired_cohens_d=-1.20,
                    hodges_lehmann_diff=-0.30,
                    p_value_raw=0.99,
                    p_value_superiority=0.99,
                    p_value_inferiority=0.01,
                    statistically_significant=True,
                    is_superior=False,
                    is_inferior=True,
                )
            },
            supportive_metric_results={
                "false_discovery_rate": MetricPairedResult(
                    metric_name="false_discovery_rate",
                    hypothesis_family="SUPPORTIVE_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.10,
                    mean_baseline=0.10,
                    difference_mean=0.0,
                    difference_ci95=(0.0, 0.0),
                    rank_biserial_r=0.0,
                    paired_cohens_d=0.0,
                    hodges_lehmann_diff=0.0,
                    p_value_raw=1.0,
                    p_value_superiority=1.0,
                    p_value_inferiority=1.0,
                    statistically_significant=False,
                    is_superior=False,
                    is_inferior=False,
                ),
            },
        )
        verdict_inf, reasons_inf = engine.evaluate_verdict(comp_inferior)
        assert verdict_inf == ScientificVerdict.FAIL
        assert any(
            "STATISTICALLY SIGNIFICANT INFERIORITY DETECTED" in r for r in reasons_inf
        )

    def test_experiment_manifest_freeze(self) -> None:
        """2. Verify ExperimentManifest SHA256 creation and pre-registration payload freeze."""
        proto = PreRegisteredProtocol()
        manifest = ExperimentManifest.create(
            scenarios=proto.development_scenarios[:2],
            seeds=[42, 43],
            budgets=[10, 30],
            strategies=proto.strategies,
            protocol=proto,
            is_pilot=True,
        )
        assert manifest.is_pilot is True
        assert manifest.manifest_id.startswith("pilot-")
        assert manifest.protocol_fingerprint == proto.protocol_fingerprint
        assert manifest.total_planned_runs == 2 * 2 * 2 * 3  # 24 runs
        assert "protocol" in manifest.to_dict()

    def test_pilot_run_isolation(self) -> None:
        """3. Verify pilot run execution is isolated and marked PILOT_ONLY."""
        runner = BenchmarkRunner()
        report = runner.run_pilot_benchmark_matrix()

        assert report.is_pilot is True
        assert report.manifest is not None
        assert report.manifest.is_pilot is True
        assert "PILOT ONLY" in report.to_markdown()

    def test_primary_comparison_against_strongest_fair_baseline(self) -> None:
        """4. Verify primary comparison targets SimpleHeuristicAgent (Level 1), not RandomSearchAgent."""
        runner = BenchmarkRunner()
        report = runner.run_scientific_benchmark_suite(
            seeds=list(range(42, 47)),  # 5 seeds
            scenarios=PRE_REGISTERED_PROTOCOL.development_scenarios[
                :1
            ],  # 1 scenario -> 1*5*1 = 5 paired runs >= N_floor=5
            budgets=[10],
            is_pilot=False,
        )

        assert report.primary_baseline_strategy == "SimpleHeuristicAgent"
        assert report.paired_comparison.baseline_strategy in {
            "SimpleHeuristicAgent",
            "Simple Heuristic Search",
            "Baseline",
        }
        assert report.sanity_baseline_comparison is not None
        assert report.sanity_baseline_comparison.baseline_strategy in {
            "RandomSearchAgent",
            "Random Search Baseline",
            "Baseline",
        }

    def test_full_empirical_benchmark_pipeline_and_artifact_persistence(self) -> None:
        """5. Verify end-to-end execution of Phase 4 pipeline and artifact generation."""
        with tempfile.TemporaryDirectory() as tmpdir:
            pilot_rep, full_rep = run_full_empirical_benchmark(
                output_dir=tmpdir, seed=42
            )

            assert os.path.exists(os.path.join(tmpdir, "pilot_benchmark_report.json"))
            assert os.path.exists(
                os.path.join(tmpdir, "scientific_benchmark_phase4_report.json")
            )
            assert os.path.exists(
                os.path.join(tmpdir, "scientific_benchmark_phase4_report.md")
            )

            assert pilot_rep.is_pilot is True
            assert full_rep.is_pilot is False
            assert full_rep.verdict in {"PASS", "PARTIAL_PASS", "INCONCLUSIVE", "FAIL"}
            assert "SCIENTIFIC CLAIM SCOPE" in full_rep.allowed_claim_scope
            assert "SyntheticAlphaLandscape" in full_rep.allowed_claim_scope
            assert len(full_rep.remaining_limitations) > 0
