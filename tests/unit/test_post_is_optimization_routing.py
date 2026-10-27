"""Unit tests for Post-IS Optimization Gate Routing (Decision 41 & 105)."""

from unittest.mock import MagicMock, patch

import pytest

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    ExperimentDecision,
)
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


@pytest.fixture
def base_candidate():
    return AlphaCandidate(
        candidate_id="cand-test-01",
        expression="ts_decay_linear(group_neutralize(rank(close), subindustry), 5)",
        fingerprint="fp-01",
    )


@pytest.fixture
def passed_simulation(base_candidate):
    return CandidateSimulation(
        operation_key="sim-01",
        candidate_id=base_candidate.candidate_id,
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.35, "fitness": 1.05, "turnover": 0.04, "pnl": 2_000_000.0},
    )


@pytest.fixture
def passed_evaluation(base_candidate):
    return CandidateEvaluation(
        candidate_id=base_candidate.candidate_id,
        policy_version="eval-v1",
        passed=True,
        scorecard={"sharpe": 1.35, "fitness": 1.05, "turnover": 0.04},
        rejection_reasons=[],
    )


def test_route_passed_candidate_to_optimize_agent_first(
    base_candidate, passed_simulation, passed_evaluation
):
    """AC-1: Candidate with evaluation.passed=True routes to optimize_agent when optimization has not run."""
    state = GraphStateModel(
        run_id="run-opt-01",
        status=RunStatus.RUNNING,
        research_decision=ExperimentDecision.PROMOTE,
        candidate=base_candidate,
        simulation=passed_simulation,
        evaluation=passed_evaluation,
        optimization_report=None,
    ).to_state()

    route = _route_after_research_decision(state)
    assert route == "optimize_agent"


def test_route_passed_candidate_to_robustness_after_optimization(
    base_candidate, passed_simulation, passed_evaluation
):
    """AC-2: Passed candidate routes to robustness (never straight to submit) after optimization."""
    state = GraphStateModel(
        run_id="run-opt-01",
        status=RunStatus.RUNNING,
        research_decision=ExperimentDecision.PROMOTE,
        candidate=base_candidate,
        simulation=passed_simulation,
        evaluation=passed_evaluation,
        optimization_report={
            "candidate_id": base_candidate.candidate_id,
            "improved": True,
            "best_score": 1.65,
            "iterations_run": 2,
        },
    ).to_state()

    route = _route_after_research_decision(state)
    assert route == "robustness_agent"


def test_route_passed_candidate_with_disabled_optimization_goes_to_robustness(
    base_candidate, passed_simulation, passed_evaluation, monkeypatch
):
    """AC-3: When enable_post_is_optimization is False, passed candidate routes to robustness (promotion issues the certificate)."""
    state = GraphStateModel(
        run_id="run-opt-01",
        status=RunStatus.RUNNING,
        research_decision=ExperimentDecision.PROMOTE,
        candidate=base_candidate,
        simulation=passed_simulation,
        evaluation=passed_evaluation,
        optimization_report=None,
    ).to_state()

    mock_settings = MagicMock()
    mock_settings.enable_post_is_optimization = False
    with patch("brain_research.config.load_settings", return_value=mock_settings):
        route = _route_after_research_decision(state)
        assert route == "robustness_agent"


def test_route_near_pass_candidate_to_optimize_agent(base_candidate):
    """AC-4: Candidate with evaluation.passed=False but near-pass Sharpe routes to optimize_agent."""
    sim = CandidateSimulation(
        operation_key="sim-near-pass",
        candidate_id=base_candidate.candidate_id,
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.22, "fitness": 0.90, "turnover": 0.04, "pnl": 2_500_000.0},
    )
    ev = CandidateEvaluation(
        candidate_id=base_candidate.candidate_id,
        policy_version="eval-v1",
        passed=False,
        scorecard={"sharpe": 1.22, "fitness": 0.90, "turnover": 0.04},
        rejection_reasons=["WQ_CHECK_FAILED:LOW_FITNESS"],
    )
    pol = EvaluationPolicy(version="eval-pol-v1", min_sharpe=1.25, min_fitness=1.0)

    state = GraphStateModel(
        run_id="run-opt-01",
        status=RunStatus.RUNNING,
        research_decision=ExperimentDecision.MUTATE_CANDIDATE,
        candidate=base_candidate,
        simulation=sim,
        evaluation=ev,
        evaluation_policy=pol,
        optimization_report=None,
    ).to_state()

    route = _route_after_research_decision(state)
    assert route == "optimize_agent"
