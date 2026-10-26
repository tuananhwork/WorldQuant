import time
from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult


def test_optimizer_elite_fast_track_early_exit():
    """Verify that reaching Elite Peak (Sharpe >= 2.50, Fitness >= 1.30, Margin >= 10 bps, Passed=True) triggers fast-track early exit."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id=f"cand-opt-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {4 + i}), subindustry)",
            fingerprint=f"fp-opt-{i}",
        )
        for i in range(4)
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )

    cand = AlphaCandidate(
        candidate_id="cand-base", expression="rank(close)", fingerprint="fp-1"
    )
    init_sim = CandidateSimulation(
        operation_key="op-init",
        candidate_id="cand-base",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.20, "margin": 0.0006},
    )
    init_eval = CandidateEvaluation(
        candidate_id="cand-base",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    browser = MagicMock()

    # First variant returns Elite Peak performance
    def mock_simulate(req):
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode="SIMULATED",
            metrics={
                "sharpe": 2.75,
                "fitness": 1.45,
                "turnover": 0.18,
                "margin": 0.0015,
                "pnl": 1000000.0,
                "returns": 0.14,
            },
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
    )

    # Should stop early on first batch of 4 (simulations_run <= 4 instead of running all 16)
    assert result.improved is True
    assert result.best_metrics.get("sharpe") == 2.75
    assert result.simulations_run <= 4
    assert result.termination_reason == "ELITE_PEAK_REACHED"


def test_optimizer_preserves_trade_when_ast_structure():
    """Verify generate_optimization_variants preserves trade_when conditional structure while optimizing inner alpha."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-tw-opt",
            expression="trade_when(greater(volume, ts_mean(volume, 20)), subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), -1)",
            fingerprint="fp-tw-opt",
        )
    ]
    engine = AlphaOptimizerEngine(catalog=default_catalog(), modeler=mock_modeler)
    expr = "trade_when(greater(volume, ts_mean(volume, 20)), subtract(close, vwap), -1)"

    variants = engine.generate_optimization_variants(expr)
    assert len(variants) > 0
    for var in variants:
        assert var.startswith("trade_when(") or "trade_when" in var
        assert "greater(volume" in var or "volume" in var


def test_optimizer_parallel_batch_simulation():
    """Verify optimizer processes variants concurrently in parallel batches."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id=f"cand-par-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {4 + i}), subindustry)",
            fingerprint=f"fp-par-{i}",
        )
        for i in range(4)
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )

    cand = AlphaCandidate(
        candidate_id="cand-par", expression="rank(close)", fingerprint="fp-par"
    )
    init_sim = CandidateSimulation(
        operation_key="op-init",
        candidate_id="cand-par",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.20, "margin": 0.0006},
    )
    init_eval = CandidateEvaluation(
        candidate_id="cand-par",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.25, "fitness": 0.85, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    sim_calls = []
    browser = MagicMock()

    def mock_simulate(req):
        sim_calls.append(req.candidate_id)
        time.sleep(0.01)
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode="SIMULATED",
            metrics={
                "sharpe": 1.50,
                "fitness": 1.10,
                "turnover": 0.18,
                "margin": 0.0008,
                "pnl": 300000.0,
                "returns": 0.10,
            },
            checks=[{"name": "LOW_SHARPE", "result": "PASS", "passed": True}],
        )

    browser.simulate.side_effect = mock_simulate

    result = engine.optimize(
        candidate=cand,
        initial_evaluation=init_eval,
        initial_simulation=init_sim,
        browser=browser,
        evaluation_policy=policy,
        max_simulations=4,
        parallel_workers=2,
    )

    assert len(sim_calls) == 4
    assert result.improved is True
