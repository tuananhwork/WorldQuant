"""TDD Unit Tests for ADR-192:
Synchronize Robustness Simulation Settings with Optimizer.
"""

from unittest.mock import MagicMock

from brain_research.domain.manager import ResearchBudget
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.robustness_analysis import (
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_promotion import _robustness_agent


def test_robustness_agent_inherits_optimized_simulation_settings_and_enforces_zero_decay() -> (
    None
):
    """Verify that _robustness_agent inherits truncation=0.05 from optimized simulation
    and sanitizes root wrappers via Single-Point Smoothing (ADR-08 & ADR-192),
    preventing Double Decay and CONCENTRATED_WEIGHT failures.
    """
    candidate = AlphaCandidate(
        candidate_id="candidate-opt-test-s1v0",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-opt-test",
    )

    # State has default/un-optimized settings (decay=5, truncation=0.08)
    # but the candidate's actual simulation result has optimized settings (decay=0, truncation=0.05)
    state = GraphStateModel(
        run_id="run-sync-test",
        iteration_id="iter-1",
        candidate=candidate,
        candidate_id=candidate.candidate_id,
        research_budget=ResearchBudget(max_total_experiments=10),
        simulation=SimulationResult(
            operation_key="op-opt-s1v0",
            candidate_id=candidate.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": 1.62,
                "fitness": 0.95,
                "turnover": 0.37,
                "returns": 0.128,
            },
            settings={
                "universe": "TOP3000",
                "delay": "1",
                "decay": "0",
                "neutralization": "SUBINDUSTRY",
                "truncation": "0.05",
                "pasteurization": "ON",
            },
        ),
        evaluation=EvaluationDecision(
            candidate_id=candidate.candidate_id,
            policy_version="policy-test",
            passed=False,
            scorecard={"sharpe": 1.62, "fitness": 0.95},
        ),
        simulation_settings={
            "universe": "TOP3000",
            "delay": "1",
            "decay": "5",  # Old default!
            "neutralization": "SUBINDUSTRY",
            "truncation": "0.08",  # Old default!
        },
        status=RunStatus.RUNNING,
    )

    simulated_requests = []

    def mock_simulate(req):
        simulated_requests.append(req)
        return SimulationResult(
            operation_key=req.operation_key,
            candidate_id=req.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": 1.55,
                "fitness": 0.92,
                "turnover": 0.35,
                "returns": 0.12,
            },
        )

    mock_browser = MagicMock()
    mock_browser.simulate.side_effect = mock_simulate

    mock_service = MagicMock()
    var1 = AlphaCandidate(
        candidate_id="candidate-opt-test-s1v0-decay-3",
        expression="group_neutralize(ts_decay_linear(rank(close), 3), subindustry)",
        fingerprint="fp-v1",
    )
    mock_service.generate_full_suite.return_value = [var1]
    mock_service.include_universe_test = False
    mock_service.early_stop_on_first_failure = False

    mock_report = RobustnessReport(
        candidate_id=candidate.candidate_id,
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        base_expression=candidate.expression,
        passed=True,
        status=RobustnessStatus.ROBUST,
        configurations_tested=1,
        passed_count=1,
        failed_count=0,
        pass_rate=1.0,
        confidence=0.9,
    )
    mock_service.evaluate_results.return_value = mock_report

    node_func = _robustness_agent(
        browser=mock_browser,
        robustness_service=mock_service,
    )
    node_func(state.to_state())

    assert len(simulated_requests) == 1, "Expected 1 simulation request"
    req = simulated_requests[0]

    # 1. Verify that the simulation settings inherited truncation=0.05 from the optimized simulation
    assert str(req.settings.get("truncation")) == "0.05", (
        f"Expected truncation 0.05, got {req.settings.get('truncation')}"
    )

    # Signal transformations and optimized portfolio settings remain distinct.
    assert req.expression == var1.expression
    assert str(req.settings.get("decay")) == "0"
