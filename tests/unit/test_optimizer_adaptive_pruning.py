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


def test_generate_optimization_variants_subindustry_priority_and_capping():
    """Verify variants eliminate coarse sector grouping and are capped at limit."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id=f"cand-opt-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {4 + i}), subindustry)",
            fingerprint=f"fp-{i}",
        )
        for i in range(15)
    ]
    engine = AlphaOptimizerEngine(catalog=default_catalog(), modeler=mock_modeler)
    expr = "subtract(group_zscore(close, subindustry), group_zscore(vwap, subindustry))"

    variants = engine.generate_optimization_variants(
        expr, failing_checks=["CONCENTRATED_WEIGHT"], max_variants=6
    )
    assert len(variants) <= 6
    for var in variants:
        # Sector grouping should be pruned in favor of subindustry / industry
        assert ", sector)" not in var
        assert ",sector)" not in var


def test_generate_optimization_variants_adaptive_decay_for_high_turnover():
    """Verify high turnover (>45%) passes observed turnover and high turnover check to modeler."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id="cand-opt-decay",
            expression="ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 12)",
            fingerprint="fp-opt-decay",
        )
    ]
    engine = AlphaOptimizerEngine(catalog=default_catalog(), modeler=mock_modeler)
    expr = "subtract(group_rank(close, subindustry), group_rank(vwap, subindustry))"

    variants = engine.generate_optimization_variants(
        expr,
        failing_checks=["HIGH_TURNOVER"],
        observed_turnover=0.55,
    )
    assert len(variants) > 0
    assert mock_modeler.refine_candidate_with_llm.called
    call_kwargs = mock_modeler.refine_candidate_with_llm.call_args[1]
    assert call_kwargs["failed_checks"] == [{"name": "HIGH_TURNOVER", "result": "FAIL"}]
    has_large_decay = any(",12)" in var or ", 12)" in var for var in variants)
    assert has_large_decay


def test_optimizer_pass_first_step_early_exit():
    """Verify that finding a passed candidate with Sharpe >= 1.70, Fitness >= 1.00 triggers step early exit."""
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id=f"cand-pass-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {4 + i}), subindustry)",
            fingerprint=f"fp-pass-{i}",
        )
        for i in range(8)
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )

    cand = AlphaCandidate(
        candidate_id="cand-pass-exit", expression="rank(close)", fingerprint="fp-1"
    )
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
            metrics={
                "sharpe": 1.75,
                "fitness": 1.05,
                "turnover": 0.20,
                "margin": 0.0007,
                "pnl": 500000.0,
                "returns": 0.10,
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
        parallel_workers=4,
    )

    # Should exit after first batch of 4 instead of executing all 12+ variants
    assert result.improved is True
    assert result.best_metrics.get("sharpe") == 1.75
    assert len(sim_calls) == 4


def test_optimizer_evaluates_all_simulated_variants_in_batch_before_early_exit():
    """Verify that when early exit is met, all simulated variants in the active batch are evaluated

    before stopping subsequent batches, ensuring no simulated results are dropped.
    """
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        AlphaCandidate(
            candidate_id=f"cand-batch-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {4 + i}), subindustry)",
            fingerprint=f"fp-b-{i}",
        )
        for i in range(8)
    ]
    engine = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )

    cand = AlphaCandidate(
        candidate_id="cand-batch-eval", expression="rank(close)", fingerprint="fp-batch"
    )
    init_sim = CandidateSimulation(
        operation_key="op-init",
        candidate_id="cand-batch-eval",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.20, "fitness": 0.80, "turnover": 0.20, "margin": 0.0006},
    )
    init_eval = CandidateEvaluation(
        candidate_id="cand-batch-eval",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.20, "fitness": 0.80, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    sim_calls = []
    browser = MagicMock()

    # Batch has 4 variants, each progressively better
    def mock_simulate(req):
        sim_calls.append(req.candidate_id)
        idx = len(sim_calls)
        # s1v0: Sharpe 1.72, s1v1: Sharpe 1.76, s1v2: Sharpe 1.82, s1v3: Sharpe 1.95
        sh = 1.70 + idx * 0.05
        fit = 1.00 + idx * 0.10
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode="SIMULATED",
            metrics={
                "sharpe": round(sh, 2),
                "fitness": round(fit, 2),
                "turnover": 0.20,
                "margin": 0.0008,
                "pnl": 500000.0,
                "returns": 0.10,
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
        parallel_workers=4,
    )

    # 1. Exactly 1 batch of 4 was simulated (subsequent batches were skipped)
    assert len(sim_calls) == 4
    # 2. ALL 4 simulated variants in step 1 were evaluated and recorded into history
    step1_variants = [h for h in result.history if h["step"] == 1]
    assert len(step1_variants) == 4
    # 3. The best variant among the entire batch was chosen (s1v3 with Sharpe 1.90 / Fitness 1.40)
    assert result.best_metrics.get("sharpe") == 1.90
    assert result.best_metrics.get("fitness") == 1.40
