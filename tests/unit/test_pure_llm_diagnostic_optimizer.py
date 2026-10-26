"""Unit tests for Pure LLM Diagnostic-Guided Alpha Optimizer & Anti-Deadlock Promotion (ADR-122).

Verifies:
1. Composite Fitness Score V2: Reward passed status, margin bonus, and elimination of double turnover penalty.
2. Pass-First Promotion Logic: Unpassed high-Sharpe candidate yields to passed variant, breaking promotion deadlock.
3. Diagnostic-Aware Variant Ordering: Priority routing based on failing checks (CONCENTRATED_WEIGHT, LOW_FITNESS, SUB_UNIVERSE).
4. Decay Coherence Gate: Simulation settings decay set to '0' when AST contains ts_decay_linear to avoid double-decay lag.
5. Zero Destructive Formula Mangling: Mathematical structures are preserved without arbitrary ratio conversions.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.application.optimizer_support import (
    calculate_composite_fitness_score,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult


def test_calculate_composite_fitness_score_v2_rewards_passed_and_margin() -> None:
    """Verify composite score V2 rewards passed status and trade margin while avoiding double-turnover penalty."""
    # Unpassed candidate
    unpassed_metrics = {
        "sharpe": 2.24,
        "fitness": 0.79,
        "turnover": 0.845,
        "returns": 0.105,
        "margin": 0.00025,
    }
    score_unpassed = calculate_composite_fitness_score(unpassed_metrics, passed=False)

    # Passed candidate with moderate Sharpe and healthy margin (10 bps = 0.0010)
    passed_metrics = {
        "sharpe": 2.15,
        "fitness": 1.25,
        "turnover": 0.250,
        "returns": 0.110,
        "margin": 0.0010,
    }
    score_passed = calculate_composite_fitness_score(passed_metrics, passed=True)

    # Passed candidate must score significantly higher due to 100% check pass multiplier
    assert score_passed > score_unpassed
    assert score_passed > 3.0


def test_pass_first_promotion_breaks_deadlock() -> None:
    """Verify that a variant passing 100% of WQ checks always takes precedence over an unpassed base candidate."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_variant = AlphaCandidate(
        candidate_id="cand-base-deadlock-opt-s1v0",
        expression="subtract(group_rank(close, subindustry), group_rank(vwap, subindustry))",
        fingerprint="fp-base-deadlock-var",
        hypothesis_id="hyp-test",
    )
    mock_modeler.refine_candidate_with_llm.return_value = [mock_variant]
    engine = AlphaOptimizerEngine(catalog=catalog, max_steps=1, modeler=mock_modeler)

    base_candidate = AlphaCandidate(
        candidate_id="cand-base-deadlock",
        expression="subtract(group_zscore(close, subindustry), group_zscore(vwap, subindustry))",
        fingerprint="fp-base-deadlock",
        hypothesis_id="hyp-test",
    )

    # Base candidate has high Sharpe but FAILED CONCENTRATED_WEIGHT (passed=False)
    initial_evaluation = EvaluationDecision(
        candidate_id="cand-base-deadlock",
        policy_version="test-policy",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
        scorecard={"sharpe": 2.24, "fitness": 1.05, "turnover": 0.35, "margin": 0.0005},
    )
    initial_simulation = SimulationResult(
        operation_key="op-sim-base",
        candidate_id="cand-base-deadlock",
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 2.24, "fitness": 1.05, "turnover": 0.35, "margin": 0.0005},
        checks=[
            {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"},
            {"name": "LOW_SHARPE", "result": "PASS"},
        ],
        status=ExternalOperationStatus.SUCCEEDED,
    )

    # Mock browser simulating variant that PASSES all checks (passed=True, Sharpe=2.10)
    mock_browser = MagicMock()
    variant_sim_result = SimulationResult(
        operation_key="op-sim-var",
        candidate_id="cand-base-deadlock-opt-s1v0",
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 2.10, "fitness": 1.45, "turnover": 0.22, "margin": 0.0009},
        checks=[
            {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "LOW_FITNESS", "result": "PASS"},
        ],
        status=ExternalOperationStatus.SUCCEEDED,
    )
    mock_browser.simulate.return_value = variant_sim_result

    eval_policy = EvaluationPolicy(
        version="test-policy", min_sharpe=1.25, min_fitness=1.0
    )
    result = engine.optimize(
        candidate=base_candidate,
        initial_evaluation=initial_evaluation,
        initial_simulation=initial_simulation,
        browser=mock_browser,
        evaluation_policy=eval_policy,
        max_simulations=5,
    )

    # Verification: Must be marked improved and best candidate must be the passed variant
    assert result.improved is True
    assert result.best_evaluation is not None
    assert result.best_evaluation.passed is True
    assert result.best_candidate.candidate_id != base_candidate.candidate_id
    assert "-opt-" in result.best_candidate.candidate_id


def test_diagnostic_aware_variant_ordering_prioritizes_remediation() -> None:
    """Verify diagnostic-aware generator routes failing checks and rejection reasons to AlphaModeler."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_cand = AlphaCandidate(
        candidate_id="cand-opt-weight",
        expression="group_neutralize(group_rank(subtract(close, vwap), subindustry), subindustry)",
        fingerprint="fp-opt-w",
        hypothesis_id="hyp-test",
    )
    mock_modeler.refine_candidate_with_llm.return_value = [mock_cand]
    engine = AlphaOptimizerEngine(catalog=catalog, modeler=mock_modeler)

    expr = "subtract(group_zscore(close, subindustry), group_zscore(vwap, subindustry))"

    # Case 1: Failing CONCENTRATED_WEIGHT
    weight_variants = engine.generate_optimization_variants(
        expr,
        failing_checks=["CONCENTRATED_WEIGHT"],
        rejection_reasons=["CONCENTRATED_WEIGHT"],
    )
    assert len(weight_variants) > 0
    assert mock_modeler.refine_candidate_with_llm.called
    call_kwargs = mock_modeler.refine_candidate_with_llm.call_args[1]
    assert call_kwargs["failed_checks"] == [
        {"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}
    ]
    assert call_kwargs["rejection_reasons"] == ["CONCENTRATED_WEIGHT"]

    # Case 2: Zero mechanical wrappers when no modeler is present; parameter grid sweep is used instead (ADR-216)
    no_modeler_engine = AlphaOptimizerEngine(catalog=catalog, modeler=None)
    grid_vars = no_modeler_engine.generate_optimization_variants(expr)
    assert all(ExpressionCompiler(catalog).validate(v).valid for v in grid_vars)


def test_decay_coherence_gate_prevents_double_decay_lag() -> None:
    """Verify that when AST contains ts_decay_linear, simulation settings decay is set to 0."""
    catalog = default_catalog()
    mock_modeler = MagicMock()
    mock_cand = AlphaCandidate(
        candidate_id="cand-decay-ast-opt-s1v0",
        expression="ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 8)",
        fingerprint="fp-opt-d",
        hypothesis_id="hyp-test",
    )
    mock_modeler.refine_candidate_with_llm.return_value = [mock_cand]
    engine = AlphaOptimizerEngine(catalog=catalog, max_steps=1, modeler=mock_modeler)

    decay_candidate = AlphaCandidate(
        candidate_id="cand-decay-ast",
        expression="ts_decay_linear(subtract(group_rank(close, subindustry), group_rank(vwap, subindustry)), 6)",
        fingerprint="fp-decay-ast",
        hypothesis_id="hyp-test",
    )
    initial_evaluation = EvaluationDecision(
        candidate_id="cand-decay-ast",
        policy_version="test-policy",
        passed=False,
        rejection_reasons=["LOW_FITNESS"],
        scorecard={"sharpe": 1.80, "fitness": 0.90, "turnover": 0.40, "margin": 0.0006},
    )
    initial_simulation = SimulationResult(
        operation_key="op-sim-decay",
        candidate_id="cand-decay-ast",
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.80, "fitness": 0.90, "turnover": 0.40, "margin": 0.0006},
        status=ExternalOperationStatus.SUCCEEDED,
    )

    mock_browser = MagicMock()
    mock_browser.simulate.return_value = SimulationResult(
        operation_key="op-sim-var",
        candidate_id="cand-decay-ast-opt-s1v0",
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 2.05, "fitness": 1.40, "turnover": 0.20, "margin": 0.0010},
        checks=[{"name": "LOW_SHARPE", "result": "PASS"}],
        status=ExternalOperationStatus.SUCCEEDED,
    )

    engine.optimize(
        candidate=decay_candidate,
        initial_evaluation=initial_evaluation,
        initial_simulation=initial_simulation,
        browser=mock_browser,
        max_simulations=5,
    )

    # Inspect all SimulationRequests passed to browser.simulate
    assert mock_browser.simulate.called
    for call in mock_browser.simulate.call_args_list:
        req = call[0][0]
        from brain_research.domain.transformations import _find_smoothing_call

        if _find_smoothing_call(req.expression) is not None:
            assert req.settings.get("decay") == "0", (
                f"Expected decay='0' for smoothed expression {req.expression}, got {req.settings.get('decay')}"
            )
        else:
            assert req.settings.get("decay") != "0", (
                f"Expected non-zero decay for unsmoothed expression {req.expression}"
            )


def test_zero_destructive_formula_mangling() -> None:
    """Verify optimizer does not destroy mathematical subtraction structures into crude divisions."""
    catalog = default_catalog()
    engine = AlphaOptimizerEngine(catalog=catalog)

    complex_expr = (
        "subtract(group_zscore(close, subindustry), group_zscore(vwap, subindustry))"
    )
    variants = engine.generate_optimization_variants(complex_expr)

    # Verify no variant blindly converts subtractions to divide(close, vwap)
    assert not any("divide(close,max(abs(vwap)" in v for v in variants)
