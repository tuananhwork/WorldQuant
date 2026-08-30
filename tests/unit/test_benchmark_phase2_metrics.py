"""Phase 2 Unit Tests: Metric Engine & Statistical Evaluation Foundation."""

from __future__ import annotations

import inspect

from brain_research.benchmark import agents
from brain_research.benchmark.metrics import (
    CandidatePerformanceTruth,
    LatentPerformance,
    ObservedPerformance,
    RobustnessPerformance,
    bootstrap_ci,
    compute_cliffs_delta,
    compute_false_discovery_rate,
    compute_holdout_degradation_gap,
    compute_mean,
    compute_median,
    compute_oracle_regret,
    compute_percentile,
    compute_robustness_effectiveness,
    compute_simulations_to_first_viable,
    compute_statistical_summary,
    compute_std,
    compute_viable_alpha_discovery_rate,
)


def make_truth_record(
    cand_id: str,
    expr: str,
    obs_sharpe: float,
    true_sharpe: float,
    is_lucky: bool = False,
    is_cliff: bool = False,
    fitness: float = 1.0,
    turnover: float = 0.2,
) -> CandidatePerformanceTruth:
    """Helper factory for candidate performance truth records."""
    is_viable = true_sharpe >= 1.20 and not is_lucky and not is_cliff
    return CandidatePerformanceTruth(
        candidate_id=cand_id,
        expression=expr,
        observed=ObservedPerformance(
            sharpe=obs_sharpe,
            fitness=fitness,
            turnover=turnover,
            returns=obs_sharpe * 0.05,
            drawdown=0.10,
        ),
        latent=LatentPerformance(
            true_sharpe=true_sharpe,
            is_lucky=is_lucky,
            is_cliff=is_cliff,
            true_returns=true_sharpe * 0.05,
            is_viable=is_viable,
        ),
        robustness=RobustnessPerformance(
            reevaluated_sharpe=obs_sharpe,
            is_robust=not is_lucky and not is_cliff,
            parameter_cliff_passed=not is_cliff,
            noise_stability_score=1.0,
        ),
    )


class TestPhase2MetricEngine:
    """Test suite for Phase 2 metric primitives."""

    def test_perfect_strategy_metrics(self) -> None:
        """Test metrics calculation for a perfect search strategy."""
        truths = [
            make_truth_record(
                "c1", "rank(close)", obs_sharpe=2.0, true_sharpe=2.0, is_lucky=False
            ),
            make_truth_record(
                "c2",
                "ts_mean(close, 5)",
                obs_sharpe=1.5,
                true_sharpe=1.5,
                is_lucky=False,
            ),
        ]
        accepted = [truths[0]]

        sim_to_first = compute_simulations_to_first_viable(truths, budget=10)
        assert sim_to_first.simulations == 1
        assert sim_to_first.censored is False

        fdr = compute_false_discovery_rate(accepted)
        assert fdr.false_discoveries == 0
        assert fdr.total_accepted == 1
        assert fdr.rate == 0.0
        assert fdr.is_defined is True

        oracle_reg = compute_oracle_regret(
            oracle_latent_optimum=2.0, best_latent_discovered=2.0
        )
        assert oracle_reg.regret == 0.0
        assert oracle_reg.censored is False

    def test_random_no_discovery_strategy(self) -> None:
        """Test metrics for a strategy with zero viable discoveries."""
        truths = [
            make_truth_record(
                f"c{i}",
                f"expr_{i}",
                obs_sharpe=0.3,
                true_sharpe=0.2,
                is_lucky=False,
            )
            for i in range(1, 11)
        ]
        accepted: list[CandidatePerformanceTruth] = []

        sim_to_first = compute_simulations_to_first_viable(truths, budget=10)
        assert sim_to_first.simulations is None
        assert sim_to_first.censored is True
        assert sim_to_first.budget == 10

        viable_rate = compute_viable_alpha_discovery_rate(truths, budget=10)
        assert viable_rate.viable_count == 0
        assert viable_rate.rate == 0.0

        fdr = compute_false_discovery_rate(accepted)
        assert fdr.total_accepted == 0
        assert fdr.rate is None
        assert fdr.is_defined is False

    def test_all_false_discoveries(self) -> None:
        """Test FDR calculation when all accepted discoveries are unviable."""
        truths = [
            make_truth_record(
                f"c{i}",
                f"expr_{i}",
                obs_sharpe=1.8,
                true_sharpe=0.3,
                is_lucky=True,
            )
            for i in range(1, 6)
        ]
        accepted = truths

        fdr = compute_false_discovery_rate(accepted)
        assert fdr.false_discoveries == 5
        assert fdr.total_accepted == 5
        assert fdr.rate == 1.0
        assert fdr.is_defined is True

    def test_zero_accepted_candidates_fdr_semantics(self) -> None:
        """Verify zero-denominator handling for False Discovery Rate."""
        fdr = compute_false_discovery_rate([])
        assert fdr.false_discoveries == 0
        assert fdr.total_accepted == 0
        assert fdr.rate is None
        assert fdr.is_defined is False

    def test_censored_simulations_to_first_success(self) -> None:
        """Verify explicit missing/censored semantics."""
        truths = [
            make_truth_record(
                f"c{i}",
                f"expr_{i}",
                obs_sharpe=0.8,
                true_sharpe=0.9,
                is_lucky=False,
            )
            for i in range(1, 16)
        ]
        res = compute_simulations_to_first_viable(truths, budget=15)
        assert res.simulations is None
        assert res.censored is True
        assert res.budget == 15

    def test_known_oracle_regret(self) -> None:
        """Test OracleRegret calculation."""
        reg = compute_oracle_regret(
            oracle_latent_optimum=2.50, best_latent_discovered=1.80
        )
        assert reg.oracle_latent_optimum == 2.50
        assert reg.best_latent_discovered == 1.80
        assert reg.regret == 0.70
        assert reg.censored is False

        censored_reg = compute_oracle_regret(
            oracle_latent_optimum=None, best_latent_discovered=1.80
        )
        assert censored_reg.regret is None
        assert censored_reg.censored is True

    def test_known_holdout_degradation(self) -> None:
        """Test HoldoutDegradationGap calculation."""
        gap = compute_holdout_degradation_gap(
            dev_observed_sharpe=1.90,
            dev_latent_sharpe=1.50,
            holdout_latent_sharpe=1.10,
        )
        assert gap.dev_observed_sharpe == 1.90
        assert gap.dev_latent_sharpe == 1.50
        assert gap.holdout_latent_sharpe == 1.10
        assert gap.observed_to_holdout_gap == 0.80
        assert gap.latent_to_holdout_gap == 0.40

    def test_lucky_alpha_robustness_rejection(self) -> None:
        """Test RobustnessEffectiveness lucky alpha rejection."""
        truths = [
            make_truth_record(
                f"c{i}",
                f"expr_{i}",
                obs_sharpe=1.5,
                true_sharpe=0.3,
                is_lucky=True,
            )
            for i in range(1, 5)
        ] + [
            make_truth_record(
                f"c{i}",
                f"expr_{i}",
                obs_sharpe=1.5,
                true_sharpe=1.5,
                is_lucky=False,
            )
            for i in range(5, 11)
        ]
        accepted = truths[4:7]

        eff = compute_robustness_effectiveness(truths, accepted)
        assert eff.lucky_alphas_total == 4
        assert eff.lucky_alphas_rejected == 4
        assert eff.total_rejected_by_robustness == 7
        assert eff.rejection_precision == round(4 / 7, 4)
        assert eff.rejection_recall == 1.0
        assert eff.lucky_alpha_detection_rate == 1.0

    def test_bootstrap_reproducibility_with_fixed_seed(self) -> None:
        """Test bootstrap reproducibility."""
        values = [1.2, 1.5, 1.8, 2.1, 2.5, 3.0, 3.2, 1.1, 2.8, 2.4]
        ci1 = bootstrap_ci(values, confidence_level=0.95, n_resamples=500, seed=42)
        ci2 = bootstrap_ci(values, confidence_level=0.95, n_resamples=500, seed=42)
        assert ci1 == ci2

    def test_statistical_primitives_and_summary(self) -> None:
        """Test statistical primitives."""
        vals = [1.0, 2.0, 3.0, 4.0, 5.0]
        assert compute_mean(vals) == 3.0
        assert compute_median(vals) == 3.0
        assert round(compute_std(vals), 4) == 1.5811
        assert compute_percentile(vals, 50.0) == 3.0

        x = [4.0, 5.0, 6.0]
        y = [1.0, 2.0, 3.0]
        assert compute_cliffs_delta(x, y) == 1.0

        summary = compute_statistical_summary(
            values=x,
            reference_values=y,
            confidence_level=0.95,
            n_resamples=200,
            seed=42,
        )
        assert summary.point_estimate == 5.0
        assert summary.effect_size == 1.0
        assert summary.effect_size_type == "cliffs_delta"
        assert summary.sample_count == 3
        assert len(summary.confidence_interval) == 2

    def test_metric_engine_information_boundary_isolation(self) -> None:
        """Verify information boundary isolation."""
        agent_module_dict = agents.__dict__
        assert "GroundTruthAuditSink" not in agent_module_dict
        assert "LatentPerformance" not in agent_module_dict
        assert "OracleRegret" not in agent_module_dict
        assert "CandidatePerformanceTruth" not in agent_module_dict

        agents_src = inspect.getsource(agents)
        assert "GroundTruthAuditSink" not in agents_src
        assert "LatentPerformance" not in agents_src
        assert "OracleRegret" not in agents_src
