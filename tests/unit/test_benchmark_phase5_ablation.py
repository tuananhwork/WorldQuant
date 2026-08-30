"""Unit tests for Phase 5 System Architecture Deconstruction & Bottleneck Ablation.

Verifies Phase 5 ablation protocol fingerprinting, AblationVariantSpec configurations,
bottleneck diagnostic metrics (Over-filtering rate, Theme HHI, Budget slope),
Phase 5 ablation suite execution, paired statistical metrics, and scientific artifact persistence.
"""

from __future__ import annotations

import os
import tempfile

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
            report_obj = run_full_phase5_ablation_pipeline(output_dir=tmpdir, seed=42)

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
