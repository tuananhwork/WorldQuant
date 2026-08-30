"""Unit tests for Phase 3.1 Scientific Benchmark Methodology Hardening.

Verifies pre-registered hypothesis families, single primary endpoint, evidence floor,
target sample sizes, paired rank-biserial effect sizes, permutation test correctness,
explicit permutation statistic pre-registration, primitive-only immutable memory isolation,
baseline taxonomy hierarchy, and hardened verdict rules (FAIL vs INCONCLUSIVE).
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.protocol import BaselineLevel, PreRegisteredProtocol
from brain_research.benchmark.verdict import (
    MetricPairedResult,
    PairedStatisticalComparison,
    ScientificVerdict,
    ScientificVerdictEngine,
    compute_hodges_lehmann_estimator,
    compute_paired_cohens_d,
    compute_paired_rank_biserial,
    paired_permutation_test,
)
from brain_research.domain.memory import (
    MemoryIsolationError,
    PublicObservationDTO,
    ResearchMemory,
)


class TestPhase31ScientificMethodologyHardening:
    """Test suite verifying scientific invariants for Phase 3.1 methodology hardening."""

    def test_sample_size_discipline_blocks_pass_when_below_target_sample_size(
        self,
    ) -> None:
        """1. PASS is strictly blocked when sample size N < 10 (target sample size)."""
        engine = ScientificVerdictEngine()
        # N = 8 is below target_confirmatory_sample_size (10)
        comp = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="RandomSearchAgent",
            baseline_level=BaselineLevel.LEVEL_0_SANITY.value,
            sample_size=15,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=15,
                    censored_count=0,
                    mean_auto=0.40,
                    mean_baseline=0.10,
                    difference_mean=0.30,
                    difference_ci95=(0.15, 0.45),
                    rank_biserial_r=0.80,  # >= 0.30
                    paired_cohens_d=1.20,
                    hodges_lehmann_diff=0.30,
                    p_value_raw=0.01,
                    p_value_superiority=0.01,
                    p_value_inferiority=0.99,
                    p_value_adjusted=0.01,
                    statistically_significant=True,
                    is_superior=True,
                    is_inferior=False,
                )
            },
            supportive_metric_results={
                "false_discovery_rate": MetricPairedResult(
                    metric_name="false_discovery_rate",
                    hypothesis_family="SUPPORTIVE_CONFIRMATORY",
                    sample_size=15,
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
        verdict, reasons = engine.evaluate_verdict(comp)
        assert verdict == ScientificVerdict.PARTIAL_PASS
        assert verdict != ScientificVerdict.PASS
        assert any(
            "below pre-registered target sample size N_target=30" in r for r in reasons
        )

    def test_multiple_hypothesis_family_classification(self) -> None:
        """2. Protocol explicitly classifies primary, supportive, and exploratory metric families."""
        proto = PreRegisteredProtocol()
        assert proto.primary_endpoint == "viable_alpha_discovery_rate"
        assert (
            "simulations_to_first_viable_alpha" in proto.supportive_confirmatory_metrics
        )
        assert "false_discovery_rate" in proto.supportive_confirmatory_metrics
        assert "oracle_regret" in proto.exploratory_metrics

    def test_exploratory_significance_cannot_trigger_pass(self) -> None:
        """3. Significant exploratory metric alone CANNOT trigger PASS verdict."""
        engine = ScientificVerdictEngine()
        comp = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="SimpleHeuristicAgent",
            baseline_level=BaselineLevel.LEVEL_1_STATIC_HEURISTIC.value,
            sample_size=12,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=12,
                    censored_count=0,
                    mean_auto=0.10,
                    mean_baseline=0.10,
                    difference_mean=0.00,  # Not superior
                    difference_ci95=(-0.05, 0.05),
                    rank_biserial_r=0.00,
                    paired_cohens_d=0.00,
                    hodges_lehmann_diff=0.00,
                    p_value_raw=0.50,
                    p_value_adjusted=0.50,
                    statistically_significant=False,
                )
            },
            exploratory_metric_results={
                "oracle_regret": MetricPairedResult(
                    metric_name="oracle_regret",
                    hypothesis_family="EXPLORATORY",
                    sample_size=12,
                    censored_count=0,
                    mean_auto=0.01,
                    mean_baseline=0.50,
                    difference_mean=-0.49,
                    difference_ci95=(-0.60, -0.35),
                    rank_biserial_r=-0.90,
                    paired_cohens_d=-2.10,
                    hodges_lehmann_diff=-0.49,
                    p_value_raw=0.001,
                    p_value_adjusted=0.001,
                    statistically_significant=True,
                )
            },
        )
        verdict, _ = engine.evaluate_verdict(comp)
        assert verdict == ScientificVerdict.INCONCLUSIVE
        assert verdict != ScientificVerdict.PASS

    def test_paired_effect_size_preserves_pairing(self) -> None:
        """4. Paired rank-biserial correlation and Cohen's dz preserve pairing structure."""
        diffs = [0.1, 0.2, 0.15, 0.3, 0.05, 0.25]
        r_rb = compute_paired_rank_biserial(diffs)
        dz = compute_paired_cohens_d(diffs)
        hl = compute_hodges_lehmann_estimator(diffs)

        assert r_rb == 1.0  # All differences are strictly positive
        assert dz is not None and dz > 0.0
        assert hl is not None and hl > 0.0

        # Mixed differences yield bounded r_rb in [-1, 1]
        mixed_diffs = [0.2, -0.1, 0.15, -0.05]
        r_mixed = compute_paired_rank_biserial(mixed_diffs)
        assert r_mixed is not None and -1.0 <= r_mixed <= 1.0

    def test_permutation_test_determinism_with_seed(self) -> None:
        """5. Permutation test is deterministic when executed with fixed RNG seed."""
        diffs = [0.1, -0.05, 0.2, 0.15, -0.02, 0.08, 0.12]
        p1, m1, n1 = paired_permutation_test(diffs, seed=42)
        p2, m2, n2 = paired_permutation_test(diffs, seed=42)

        assert p1 == p2
        assert m1 == m2 == "EXACT_SIGN_FLIP"
        assert n1 == n2 == 128  # 2^7 exact sign flips

    def test_exact_vs_monte_carlo_mode_reporting(self) -> None:
        """6. Exact mode used for N <= 16; Monte Carlo mode used for N > 16."""
        small_diffs = [0.1] * 10
        p_exact, mode_exact, count_exact = paired_permutation_test(small_diffs, seed=42)
        assert mode_exact == "EXACT_SIGN_FLIP"
        assert count_exact == 1024  # 2^10

        large_diffs = [0.1] * 20
        p_mc, mode_mc, count_mc = paired_permutation_test(large_diffs, seed=42)
        assert mode_mc == "MONTE_CARLO"
        assert count_mc == 2000

    def test_one_sided_superiority_direction(self) -> None:
        """7. One-sided superiority test correctly returns p ~ 1.0 for negative differences."""
        neg_diffs = [-0.2, -0.1, -0.15, -0.05, -0.25]
        p_val, _, _ = paired_permutation_test(neg_diffs, seed=42, alternative="greater")
        assert (
            p_val >= 0.95
        )  # Superiority H1 (Autonomous > Baseline) is strongly rejected

    def test_type_boundary_memory_isolation_rejection(self) -> None:
        """8 & 9. Hidden ground-truth objects rejected by type signature at memory write boundary."""
        mem = ResearchMemory()
        landscape = SyntheticAlphaLandscape(seed=42, scenario="MOMENTUM_FRIENDLY")

        # Passing SyntheticAlphaLandscape object directly raises MemoryIsolationError
        with pytest.raises(MemoryIsolationError, match="Memory isolation violation"):
            mem.add_public_observation(landscape)

        # Passing object with true_sharpe attribute raises MemoryIsolationError
        class FakeLatentResult:
            true_sharpe = 2.5

        with pytest.raises(MemoryIsolationError, match="Memory isolation violation"):
            mem.add_public_observation(FakeLatentResult())

        # Valid PublicObservationDTO is accepted cleanly
        valid_obs = PublicObservationDTO(
            candidate_id="c1",
            expression="rank(close)",
            metrics={"sharpe": 1.5, "turnover": 0.3},
        )
        mem.add_public_observation(valid_obs)
        assert len(mem.experiments) == 1

    def test_guardrail_failure_overrides_superiority_claim(self) -> None:
        """10. FDR guardrail breakdown overrides primary discovery superiority."""
        engine = ScientificVerdictEngine()
        comp = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="SimpleHeuristicAgent",
            baseline_level=BaselineLevel.LEVEL_1_STATIC_HEURISTIC.value,
            sample_size=15,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=15,
                    censored_count=0,
                    mean_auto=0.50,
                    mean_baseline=0.10,
                    difference_mean=0.40,
                    difference_ci95=(0.20, 0.60),
                    rank_biserial_r=0.90,
                    paired_cohens_d=1.50,
                    hodges_lehmann_diff=0.40,
                    p_value_raw=0.001,
                    p_value_adjusted=0.001,
                    statistically_significant=True,
                )
            },
            supportive_metric_results={
                "false_discovery_rate": MetricPairedResult(
                    metric_name="false_discovery_rate",
                    hypothesis_family="SUPPORTIVE_CONFIRMATORY",
                    sample_size=15,
                    censored_count=0,
                    mean_auto=0.60,
                    mean_baseline=0.10,
                    difference_mean=0.50,  # Delta FDR = +0.50 > guardrail tolerance +0.10
                    difference_ci95=(0.30, 0.70),
                    rank_biserial_r=0.95,
                    paired_cohens_d=2.00,
                    hodges_lehmann_diff=0.50,
                    p_value_raw=0.0001,
                    p_value_adjusted=0.0001,
                    statistically_significant=True,
                )
            },
        )
        verdict, reasons = engine.evaluate_verdict(comp)
        assert verdict == ScientificVerdict.FAIL
        assert any("GUARDRAIL BREAKDOWN" in r for r in reasons)

    # =========================================================================
    # REGRESSION TESTS FOR FINALIZED VERDICT & DATA BOUNDARY INVARIANTS
    # =========================================================================

    def test_verdict_fail_vs_inconclusive_semantics_regression(self) -> None:
        """Verify strict separation of FAIL vs INCONCLUSIVE verdict semantics."""
        engine = ScientificVerdictEngine()

        # 1. N = 4 (< evidence_floor_sample_size=5) -> INCONCLUSIVE
        comp_small = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="RandomSearchAgent",
            baseline_level=BaselineLevel.LEVEL_0_SANITY.value,
            sample_size=4,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=4,
                    censored_count=0,
                    mean_auto=0.5,
                    mean_baseline=0.0,
                    difference_mean=0.5,
                    difference_ci95=(0.1, 0.9),
                    rank_biserial_r=1.0,
                    paired_cohens_d=2.0,
                    hodges_lehmann_diff=0.5,
                    p_value_raw=0.06,
                    statistically_significant=False,
                )
            },
        )
        verdict_small, reasons_small = engine.evaluate_verdict(comp_small)
        assert verdict_small == ScientificVerdict.INCONCLUSIVE
        assert any("below evidence floor N_floor=10" in r for r in reasons_small)

        # 2. N = 10, Primary metric undefined -> INCONCLUSIVE
        comp_undef = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="RandomSearchAgent",
            baseline_level=BaselineLevel.LEVEL_0_SANITY.value,
            sample_size=10,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=30,
                    censored_count=10,
                    mean_auto=None,
                    mean_baseline=None,
                    difference_mean=None,
                    difference_ci95=None,
                    rank_biserial_r=None,
                    paired_cohens_d=None,
                    hodges_lehmann_diff=None,
                    p_value_raw=None,
                    is_defined=False,
                )
            },
        )
        verdict_undef, reasons_undef = engine.evaluate_verdict(comp_undef)
        assert verdict_undef == ScientificVerdict.INCONCLUSIVE
        assert any(
            "is undefined across evaluated paired runs" in r for r in reasons_undef
        )

        # 3. N = 10, Primary metric difference <= 0 but non-significant -> INCONCLUSIVE
        comp_fail_diff = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="RandomSearchAgent",
            baseline_level=BaselineLevel.LEVEL_0_SANITY.value,
            sample_size=10,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.10,
                    mean_baseline=0.20,
                    difference_mean=-0.10,
                    difference_ci95=(-0.25, 0.05),
                    rank_biserial_r=-0.50,
                    paired_cohens_d=-0.80,
                    hodges_lehmann_diff=-0.10,
                    p_value_raw=0.75,
                    p_value_superiority=0.75,
                    p_value_inferiority=0.25,
                    statistically_significant=False,
                    is_superior=False,
                    is_inferior=False,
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
        verdict_fail_diff, reasons_fail_diff = engine.evaluate_verdict(comp_fail_diff)
        assert verdict_fail_diff == ScientificVerdict.INCONCLUSIVE
        assert any(
            "Neither superiority nor inferiority reached statistical significance" in r
            for r in reasons_fail_diff
        )

        # 4. N = 10, Guardrail breakdown (FDR diff = +0.15 > max_fdr 0.10) -> FAIL (NOT INCONCLUSIVE)
        comp_fail_fdr = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="RandomSearchAgent",
            baseline_level=BaselineLevel.LEVEL_0_SANITY.value,
            sample_size=10,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.50,
                    mean_baseline=0.10,
                    difference_mean=0.40,
                    difference_ci95=(0.20, 0.60),
                    rank_biserial_r=0.90,
                    paired_cohens_d=1.50,
                    hodges_lehmann_diff=0.40,
                    p_value_raw=0.001,
                    statistically_significant=True,
                )
            },
            supportive_metric_results={
                "false_discovery_rate": MetricPairedResult(
                    metric_name="false_discovery_rate",
                    hypothesis_family="SUPPORTIVE_CONFIRMATORY",
                    sample_size=10,
                    censored_count=0,
                    mean_auto=0.25,
                    mean_baseline=0.10,
                    difference_mean=0.15,  # > 0.10 tolerance
                    difference_ci95=(0.05, 0.25),
                    rank_biserial_r=0.60,
                    paired_cohens_d=0.90,
                    hodges_lehmann_diff=0.15,
                    p_value_raw=0.02,
                    statistically_significant=True,
                )
            },
        )
        verdict_fail_fdr, reasons_fail_fdr = engine.evaluate_verdict(comp_fail_fdr)
        assert verdict_fail_fdr == ScientificVerdict.FAIL
        assert any("GUARDRAIL BREAKDOWN" in r for r in reasons_fail_fdr)

    def test_evidence_floor_and_target_sample_size_discipline_regression(self) -> None:
        """Verify evidence_floor_sample_size (5) vs target_confirmatory_sample_size (10) protocol thresholds."""
        proto = PreRegisteredProtocol()
        assert proto.evidence_floor_sample_size == 10
        assert proto.target_confirmatory_sample_size == 30
        assert proto.min_exploratory_sample_size == 10
        assert proto.min_confirmatory_sample_size == 30

        engine = ScientificVerdictEngine(proto)

        # N = 30, All conditions met -> PASS
        comp_pass = PairedStatisticalComparison(
            auto_strategy="AutonomousResearchAgent",
            baseline_strategy="RandomSearchAgent",
            baseline_level=BaselineLevel.LEVEL_0_SANITY.value,
            sample_size=30,
            primary_metric_results={
                "viable_alpha_discovery_rate": MetricPairedResult(
                    metric_name="viable_alpha_discovery_rate",
                    hypothesis_family="PRIMARY_CONFIRMATORY",
                    sample_size=30,
                    censored_count=0,
                    mean_auto=0.40,
                    mean_baseline=0.10,
                    difference_mean=0.30,
                    difference_ci95=(0.15, 0.45),
                    rank_biserial_r=0.80,  # >= 0.30
                    paired_cohens_d=1.20,
                    hodges_lehmann_diff=0.30,
                    p_value_raw=0.01,
                    p_value_superiority=0.01,
                    p_value_inferiority=0.99,
                    statistically_significant=True,
                    is_superior=True,
                    is_inferior=False,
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
                    difference_mean=0.00,  # <= 0.10 tolerance
                    difference_ci95=(-0.05, 0.05),
                    rank_biserial_r=0.00,
                    paired_cohens_d=0.00,
                    hodges_lehmann_diff=0.00,
                    p_value_raw=0.99,
                    statistically_significant=False,
                )
            },
        )
        verdict_pass, reasons_pass = engine.evaluate_verdict(comp_pass)
        assert verdict_pass == ScientificVerdict.PASS
        assert any("CONFIRMATORY PASS" in r for r in reasons_pass)

    def test_public_observation_dto_primitive_immutable_boundary_regression(
        self,
    ) -> None:
        """Verify PublicObservationDTO is primitive-only and strictly immutable."""
        dto = PublicObservationDTO(
            candidate_id="c100",
            expression="rank(ts_corr(close, volume, 10))",
            metrics={"sharpe": 2.1, "turnover": 0.15},
            settings={"region": "USA"},
            rejection_reasons=["low_fitness"],
        )

        # 1. Immutability: Mutating field raises ValidationError / FrozenInstanceError
        with pytest.raises(ValidationError):
            dto.candidate_id = "c200"

        with pytest.raises(ValidationError):
            dto.metrics = {"sharpe": 3.0}

        # 2. Non-primitive metric value raises ValidationError / TypeError
        with pytest.raises((ValidationError, TypeError)):
            PublicObservationDTO(
                candidate_id="c101",
                expression="rank(close)",
                metrics={"sharpe": {"nested": 2.5}},  # dict instead of float
            )

        # 3. Latent ground-truth key in metrics raises MemoryIsolationError
        with pytest.raises(MemoryIsolationError, match="Memory isolation violation"):
            PublicObservationDTO(
                candidate_id="c102",
                expression="rank(close)",
                metrics={"true_sharpe": 2.5},
            )

        # 4. Latent ground-truth key in settings raises MemoryIsolationError
        with pytest.raises(MemoryIsolationError, match="Memory isolation violation"):
            PublicObservationDTO(
                candidate_id="c103",
                expression="rank(close)",
                settings={"ground_truth": "revealed"},
            )

    def test_explicit_preregistered_permutation_statistic_regression(self) -> None:
        """Verify explicit pre-registration and reporting of permutation statistic."""
        proto = PreRegisteredProtocol()
        assert proto.permutation_statistic == "MEAN_PAIRED_DIFFERENCE"
        assert proto.permutation_null_distribution == "SYMMETRIC_SIGN_FLIP"
        proto2 = PreRegisteredProtocol(permutation_statistic="MEDIAN_PAIRED_DIFFERENCE")
        assert proto.protocol_fingerprint != proto2.protocol_fingerprint

        res = MetricPairedResult(
            metric_name="viable_alpha_discovery_rate",
            hypothesis_family="PRIMARY_CONFIRMATORY",
            sample_size=10,
            censored_count=0,
            mean_auto=0.5,
            mean_baseline=0.2,
            difference_mean=0.3,
            difference_ci95=(0.1, 0.5),
            rank_biserial_r=0.8,
            paired_cohens_d=1.2,
            hodges_lehmann_diff=0.3,
            p_value_raw=0.01,
            permutation_statistic="MEAN_PAIRED_DIFFERENCE",
        )
        assert res.permutation_statistic == "MEAN_PAIRED_DIFFERENCE"
        assert res.to_dict()["permutation_statistic"] == "MEAN_PAIRED_DIFFERENCE"
