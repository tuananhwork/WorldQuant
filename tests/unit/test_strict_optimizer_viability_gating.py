from unittest.mock import MagicMock

from brain_research.application.optimizer import OptimizationResult
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import ExternalOperationStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_promotion import _optimize_agent


def test_optimizer_gate_rejects_weak_candidates():
    """Verify weak candidates (e.g. Sharpe 0.60, Fitness 0.40) are NOT viable and skip optimizer."""
    browser = MagicMock()
    optimizer_engine = MagicMock()
    opt_node = _optimize_agent(browser=browser, optimizer_engine=optimizer_engine)

    cand = AlphaCandidate(
        candidate_id="cand-weak-1", expression="rank(close)", fingerprint="fp-1"
    )
    sim = CandidateSimulation(
        operation_key="op-weak-1",
        candidate_id="cand-weak-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 0.60, "fitness": 0.40, "turnover": 0.20, "pnl": 50000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-weak-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 0.60, "fitness": 0.40, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        evaluation_policy=policy,
        simulation_count=1,
    ).to_state()

    _ = opt_node(state)
    assert optimizer_engine.optimize.call_count == 0


def test_optimizer_gate_accepts_near_pass_candidate():
    """Verify near-pass candidate (Sharpe 1.18 >= 0.90*1.25 and Fitness 0.75 >= 0.70*1.0) is viable and triggers optimizer."""
    browser = MagicMock()
    optimizer_engine = MagicMock()

    cand = AlphaCandidate(
        candidate_id="cand-near-1", expression="rank(close)", fingerprint="fp-2"
    )
    sim = CandidateSimulation(
        operation_key="op-near-1",
        candidate_id="cand-near-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.18, "fitness": 0.75, "turnover": 0.20, "pnl": 150000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-near-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.18, "fitness": 0.75, "turnover": 0.20},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    opt_res = OptimizationResult(
        improved=False,
        initial_candidate=cand,
        initial_metrics={"sharpe": 1.18, "fitness": 0.75},
        best_candidate=cand,
        best_evaluation=evaluation,
        best_simulation=sim,
        best_metrics={"sharpe": 1.18, "fitness": 0.75},
        simulations_run=1,
        iterations_run=1,
        initial_score=1.0,
        best_score=1.0,
    )
    optimizer_engine.optimize.return_value = opt_res
    opt_node = _optimize_agent(browser=browser, optimizer_engine=optimizer_engine)

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        evaluation_policy=policy,
        simulation_count=1,
    ).to_state()

    _ = opt_node(state)
    assert optimizer_engine.optimize.call_count == 1


def test_optimizer_gate_accepts_passed_candidate():
    """Verify already passed candidate triggers optimizer for Pareto maximization."""
    browser = MagicMock()
    optimizer_engine = MagicMock()

    cand = AlphaCandidate(
        candidate_id="cand-passed-1", expression="rank(close)", fingerprint="fp-3"
    )
    sim = CandidateSimulation(
        operation_key="op-passed-1",
        candidate_id="cand-passed-1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="SIMULATED",
        metrics={"sharpe": 1.45, "fitness": 1.20, "turnover": 0.15, "pnl": 500000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-passed-1",
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.45, "fitness": 1.20, "turnover": 0.15},
    )
    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0)

    opt_res = OptimizationResult(
        improved=True,
        initial_candidate=cand,
        initial_metrics={"sharpe": 1.45, "fitness": 1.20},
        best_candidate=cand,
        best_evaluation=evaluation,
        best_simulation=sim,
        best_metrics={"sharpe": 1.80, "fitness": 1.50},
        simulations_run=2,
        iterations_run=1,
        initial_score=1.5,
        best_score=2.0,
    )
    optimizer_engine.optimize.return_value = opt_res
    opt_node = _optimize_agent(browser=browser, optimizer_engine=optimizer_engine)

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iter-1",
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        evaluation_policy=policy,
        simulation_count=1,
    ).to_state()

    _ = opt_node(state)
    assert optimizer_engine.optimize.call_count == 1
