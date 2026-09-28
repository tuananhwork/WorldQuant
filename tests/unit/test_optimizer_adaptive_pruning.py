from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    ExternalOperationStatus,
    SimulationResult,
)


def test_generate_optimization_variants_subindustry_priority_and_capping():
    """Verify variants eliminate coarse sector grouping and are capped at 12 variants."""
    engine = AlphaOptimizerEngine(catalog=default_catalog())
    expr = "subtract(group_zscore(close, subindustry), group_zscore(vwap, subindustry))"

    variants = engine.generate_optimization_variants(expr, failing_checks=["CONCENTRATED_WEIGHT"])
    assert len(variants) <= 12
    for var in variants:
        # Sector grouping should be pruned in favor of subindustry / industry
        assert ", sector)" not in var
        assert ",sector)" not in var


def test_generate_optimization_variants_adaptive_decay_for_high_turnover():
    """Verify high turnover (>45%) adapts decay grid to larger lookbacks (8, 12, 16) rather than 2."""
    engine = AlphaOptimizerEngine(catalog=default_catalog())
    expr = "subtract(group_rank(close, subindustry), group_rank(vwap, subindustry))"

    variants = engine.generate_optimization_variants(
        expr,
        failing_checks=["HIGH_TURNOVER"],
        observed_turnover=0.55,
    )
    # Check that variants do not include redundant small decay like 2 when turnover is extreme
    has_decay_2 = any(", 2)" in var or ",2)" in var for var in variants)
    assert not has_decay_2
    has_large_decay = any(", 8)" in var or ", 12)" in var or ", 16)" in var or ",8)" in var or ",12)" in var for var in variants)
    assert has_large_decay


def test_optimizer_pass_first_step_early_exit():
    """Verify that finding a passed candidate with Sharpe >= 1.70, Fitness >= 1.00 triggers step early exit."""
    engine = AlphaOptimizerEngine(catalog=default_catalog(), max_steps=1)

    cand = AlphaCandidate(candidate_id="cand-pass-exit", expression="rank(close)", fingerprint="fp-1")
    init_sim = CandidateSimulation(
        operation_key="op-init",
        candidate_id="cand-pass-exit",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.20, "margin": 0.0006},
    )
    init_eval = CandidateEvaluation(
        candidate_id="cand-pass-exit",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    sim_calls = []
    browser = MagicMock()
    # First batch variant passes with Sharpe 1.75, Fitness 1.05, Margin 7.0 bps
    def mock_simulate(req):
        sim_calls.append(req.candidate_id)
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode="SIMULATED",
            metrics={"sharpe": 1.75, "fitness": 1.05, "turnover": 0.20, "margin": 0.0007, "pnl": 500000.0, "returns": 0.10},
            checks=[
                {"name": "LOW_SHARPE", "result": "PASS", "passed": True},
                {"name": "LOW_FITNESS", "result": "PASS", "passed": True},
                {"name": "CONCENTRATED_WEIGHT", "result": "PASS", "passed": True},
            ],
        )
    browser.simulate.side_effect = mock_simulate

    result = engine.optimize(
        candidate=cand,
        initial_evaluation=init_eval,
        initial_simulation=init_sim,
        browser=browser,
        evaluation_policy=policy,
        max_simulations=16,
        parallel_workers=4,
    )

    # Should exit after first batch of 4 instead of executing all 12+ variants
    assert result.improved is True
    assert result.best_metrics.get("sharpe") == 1.75
    assert len(sim_calls) == 4
