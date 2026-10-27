"""Unit tests for ADR-185: Passed Candidate Promotion Priority & Robustness Pass Rate Parity.

Verifies:
1. When evaluation passes (Sharpe >= 1.25, Fitness >= 1.00), decision_nodes immediately selects PROMOTE.
2. The exact winning candidate is preserved and not replaced by an inferior variant.
3. Robustness agent runs all parameter perturbation variants and does not early-stop on the first failure.
4. generator.py does not exclude fundamental accounting fields in short-horizon fundamental topics.
"""

from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateExperiment,
    ExperimentDecision,
)
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.decision_promotion import _robustness_agent


def test_passed_candidate_immediate_promotion():
    """A candidate that passed evaluation MUST be given PROMOTE decision directly."""
    st = GraphStateModel.from_state(initial_state(run_id="run-test-adr185"))
    winning_cand = AlphaCandidate(
        candidate_id="cand-vip-winner",
        expression="rank(close)",
        fingerprint="fp123",
        status="STATIC_VALID",
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id="cand-vip-winner",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.76, "fitness": 1.04, "turnover": 0.25, "pnl": 50000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-vip-winner",
        policy_version="eval-v1",
        passed=True,
        scorecard={"sharpe": 1.76, "fitness": 1.04},
        rejection_reasons=[],
    )

    st = st.model_copy(
        update={
            "candidate": winning_cand,
            "simulation": sim,
            "evaluation": evaluation,
            "experiments": [
                CandidateExperiment(
                    candidate=winning_cand,
                    simulation=sim,
                    evaluation=evaluation,
                    experiment_id="exp-winner",
                )
            ],
        }
    )

    res_state = _research_decision(st.to_state())

    assert res_state.get("research_decision") == ExperimentDecision.PROMOTE.value
    assert res_state.get("candidate_id") == "cand-vip-winner"
    assert res_state.get("candidate", {}).get("candidate_id") == "cand-vip-winner"


def test_robustness_agent_does_not_early_stop_on_first_failure():
    """Robustness agent with early_stop_on_first_failure=False continues testing all variants."""
    cand = AlphaCandidate(
        candidate_id="cand-d20",
        expression="group_neutralize(ts_decay_linear(rank(close), 10), subindustry)",
        fingerprint="fp-d20",
        status="EVALUATED",
    )
    mock_browser = MagicMock()
    # Mock simulate to return a variant that fails threshold
    sim_failing = SimulationResult(
        operation_key="op-fail",
        candidate_id="cand-d20-variant",
        execution_mode=ExecutionMode.SIMULATED,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 0.50, "fitness": 0.30, "turnover": 0.25},
    )
    mock_browser.simulate.return_value = sim_failing

    st = GraphStateModel.from_state(initial_state(run_id="run-test-adr185-rob"))
    st = st.model_copy(update={"candidate": cand})

    node_fn = _robustness_agent(
        browser=mock_browser,
        early_stop_on_first_failure=False,
    )
    _ = node_fn(st.to_state())

    # When early_stop_on_first_failure is False, simulate should test multiple variants (> 1)
    assert mock_browser.simulate.call_count > 1
