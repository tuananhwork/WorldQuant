"""TDD Unit Tests for ADR-196:
Motif Stagnation Circuit Breaker, Adaptive Robustness Early-Stopping &
Deterministic Safe Denominator Auto-Patch.
"""

from unittest.mock import MagicMock

from brain_research.domain.ast.stabilizers import (
    auto_patch_safe_denominators,
    has_unconstrained_divide,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.robustness import RobustnessAnalyzer
from brain_research.domain.robustness_analysis import (
    RobustnessStatus,
    RobustnessTestType,
)
from brain_research.graph.nodes.decision_nodes import (
    _research_decision,
    compute_motif_signature,
)


def test_compute_motif_signature_normalizes_parameters() -> None:
    """Verify compute_motif_signature normalizes numeric constants into a structural signature."""
    expr1 = "group_neutralize(ts_decay_linear(multiply(-1, multiply(group_zscore(close, subindustry), volume)), 6), subindustry)"
    expr2 = "group_neutralize(ts_decay_linear(multiply(-1, multiply(group_zscore(close, subindustry), volume)), 10), subindustry)"
    expr3 = "group_neutralize(ts_decay_linear(multiply(-1, multiply(group_zscore(close, sector), volume)), 10), sector)"

    sig1 = compute_motif_signature(expr1)
    sig2 = compute_motif_signature(expr2)
    sig3 = compute_motif_signature(expr3)

    assert sig1 == sig2, f"Expected sig1 == sig2, got {sig1} vs {sig2}"
    assert sig1 != sig3, "Expected sig1 != sig3 across subindustry vs sector"


def test_motif_stagnation_circuit_breaker_forces_new_hypothesis() -> None:
    """Verify that when a motif has been routed to optimizer >= 2 times,
    the circuit breaker triggers NEW_HYPOTHESIS instead of looping on the same motif.
    """
    expr = "group_neutralize(ts_decay_linear(multiply(-1, multiply(group_zscore(close, subindustry), volume)), 6), subindustry)"
    sig = compute_motif_signature(expr)

    cand = AlphaCandidate(
        candidate_id="cand-near-pass-3",
        expression=expr,
        fingerprint="fp-3",
    )
    sim = SimulationResult(
        operation_key="op-3",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.65, "fitness": 0.85, "turnover": 0.40, "pnl": 5000000.0},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="p1",
        passed=False,
        scorecard={"sharpe": 1.65, "fitness": 0.85, "turnover": 0.40},
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
    )

    # State with motif already attempted 2 times
    state_dict = {
        "run_id": "run-test",
        "iteration_id": "iteration-2",
        "candidate": cand.model_dump(mode="json"),
        "simulation": sim.model_dump(mode="json"),
        "evaluation": eval_dec.model_dump(mode="json"),
        "motif_attempts": {sig: 2},
    }

    result = _research_decision(state_dict)

    # Must NOT route to optimizer again
    assert (
        result.get("research_decision_reason")
        != "NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER"
    )
    assert result.get("research_decision") in (
        "NEW_HYPOTHESIS",
        "EXPLOITATION_EXHAUSTED",
        "ABANDON_HYPOTHESIS",
    )
    assert "CIRCUIT_BREAKER" in str(
        result.get("research_decision_reason")
    ) or "EXHAUSTED" in str(result.get("research_decision_reason"))


def test_soft_robustness_parity_accepts_elite_alpha_with_60pct_pass_rate() -> None:
    """Verify that an elite alpha (Sharpe >= 1.70, peak Sharpe >= 1.80) with
    pass_rate >= 60% (4/6 configs) is validated as ROBUST under soft parity.
    """
    analyzer = RobustnessAnalyzer()
    base_cand = AlphaCandidate(
        candidate_id="cand-elite",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-elite",
    )

    experiments = []
    # 4 passed configs (Sharpe 1.8 - 1.9, Fitness >= 1.0)
    for i in range(4):
        exp = CandidateExperiment(
            experiment_id=f"exp-pass-{i}",
            hypothesis_id="hyp-1",
            candidate=base_cand,
            simulation=SimulationResult(
                operation_key=f"op-pass-{i}",
                candidate_id=base_cand.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                metrics={"sharpe": 1.82, "fitness": 1.02, "turnover": 0.50},
            ),
            evaluation=EvaluationDecision(
                candidate_id=base_cand.candidate_id,
                policy_version="p1",
                passed=True,
                scorecard={"sharpe": 1.82, "fitness": 1.02, "turnover": 0.50},
                rejection_reasons=[],
            ),
        )
        experiments.append(exp)

    # 2 failed configs with minor near-miss (Sharpe 1.68 - 1.75, Fitness 0.92 - 0.94)
    for i in range(2):
        exp = CandidateExperiment(
            experiment_id=f"exp-fail-{i}",
            hypothesis_id="hyp-1",
            candidate=base_cand,
            simulation=SimulationResult(
                operation_key=f"op-fail-{i}",
                candidate_id=base_cand.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.REAL,
                metrics={"sharpe": 1.72, "fitness": 0.93, "turnover": 0.48},
            ),
            evaluation=EvaluationDecision(
                candidate_id=base_cand.candidate_id,
                policy_version="p1",
                passed=False,
                scorecard={"sharpe": 1.72, "fitness": 0.93, "turnover": 0.48},
                rejection_reasons=["THRESHOLD_FAILED:fitness"],
            ),
        )
        experiments.append(exp)

    report = analyzer.analyze(
        candidate_id="cand-elite",
        base_expression=base_cand.expression,
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        experiments=experiments,
        total_trials=6,
        all_trial_sharpes=[1.82, 1.82, 1.82, 1.82, 1.72, 1.72],
    )

    assert report.pass_rate >= 0.60
    assert report.passed is True, (
        f"Expected passed=True for elite alpha with 4/6 passes, got {report.passed} ({report.summary})"
    )
    assert report.status == RobustnessStatus.ROBUST


def test_deterministic_safe_denominator_patch() -> None:
    """Verify that auto_patch_safe_denominators automatically converts unconstrained
    division operations into safe protected denominators.
    """
    raw_expr = "group_neutralize(ts_decay_linear(multiply(-1, divide(volume, adv20)), 5), subindustry)"
    assert has_unconstrained_divide(raw_expr) is True

    patched_expr = auto_patch_safe_denominators(raw_expr)
    assert has_unconstrained_divide(patched_expr) is False
    assert "add(" in patched_expr or "max(" in patched_expr


def test_adaptive_robustness_early_stopping_on_third_failure() -> None:
    """Verify that when 3 tests fail out of 6 variants, the adaptive early-stopping
    immediately halts testing without running variants 4, 5, 6.
    """
    from brain_research.graph.nodes.decision_promotion import _robustness_agent

    base_cand = AlphaCandidate(
        candidate_id="cand-robust-test",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-rob",
    )
    base_sim = SimulationResult(
        operation_key="op-base",
        candidate_id=base_cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.70, "fitness": 1.05, "turnover": 0.35},
    )

    state = {
        "run_id": "run-rob-early",
        "iteration_id": "iteration-1",
        "candidate": base_cand.model_dump(mode="json"),
        "simulation": base_sim.model_dump(mode="json"),
        "evaluation_policy": {"version": "p1", "min_sharpe": 1.25, "min_fitness": 1.0},
        "research_budget": {"max_total_experiments": 10, "experiments_consumed": 0},
    }

    mock_browser = MagicMock()
    # Mock simulate to always return a failing candidate
    mock_browser.simulate.return_value = SimulationResult(
        operation_key="op-mock",
        candidate_id="cand-var",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.50, "fitness": 0.20, "turnover": 0.80},
    )

    agent_node = _robustness_agent(browser=mock_browser)
    res = agent_node(state)
    report_dict = res.get("robustness_report", {})

    # Expected early stopping at test 3
    assert mock_browser.simulate.call_count == 3, (
        f"Expected exactly 3 simulations before early stopping, got {mock_browser.simulate.call_count}"
    )
    assert report_dict.get("details", {}).get("early_stopped") is True
