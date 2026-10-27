"""TDD Unit Tests for ADR-191:
Compact sub-span telemetry inside robustness_agent.
"""

from unittest.mock import MagicMock, patch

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


def test_robustness_agent_emits_compact_subspans_for_each_tested_configuration() -> (
    None
):
    """Verify that _robustness_agent creates informative compact sub-spans
    (robustness:test:*) for each executed robustness configuration,
    recording test index, configuration name, expression, and compact scorecard.
    """
    candidate = AlphaCandidate(
        candidate_id="cand-rob-test",
        expression="rank(close)",
        fingerprint="fp-rob-test",
    )
    from brain_research.domain.manager import ResearchBudget

    state = GraphStateModel(
        run_id="run-rob-test",
        iteration_id="iter-1",
        candidate=candidate,
        candidate_id=candidate.candidate_id,
        research_budget=ResearchBudget(max_total_experiments=10),
        simulation=SimulationResult(
            operation_key="op-sim-base",
            candidate_id=candidate.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": 1.45,
                "fitness": 0.95,
                "turnover": 0.25,
                "returns": 0.12,
            },
        ),
        evaluation=EvaluationDecision(
            candidate_id=candidate.candidate_id,
            policy_version="policy-test",
            passed=False,
            scorecard={"sharpe": 1.45, "fitness": 0.95},
        ),
        simulation_settings={"universe": "TOP3000", "decay": "5"},
        status=RunStatus.RUNNING,
    )

    mock_browser = MagicMock()
    mock_sim_result = SimulationResult(
        operation_key="op-sim-rob-var",
        candidate_id="cand-rob-test-var1",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.30, "fitness": 0.85, "turnover": 0.28, "returns": 0.10},
    )
    mock_browser.simulate.return_value = mock_sim_result

    # Mock service to return exactly 2 variants for bounded testing
    mock_service = MagicMock()
    var1 = AlphaCandidate(
        candidate_id="cand-rob-test-decay-3",
        expression="ts_decay_linear(rank(close), 3)",
        fingerprint="fp-v1",
    )
    var2 = AlphaCandidate(
        candidate_id="cand-rob-test-decay-5",
        expression="ts_decay_linear(rank(close), 5)",
        fingerprint="fp-v2",
    )
    mock_service.generate_full_suite.return_value = [var1, var2]
    mock_service.include_universe_test = False
    mock_service.early_stop_on_first_failure = False

    mock_report = RobustnessReport(
        candidate_id=candidate.candidate_id,
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        base_expression=candidate.expression,
        passed=False,
        status=RobustnessStatus.FRAGILE,
        configurations_tested=2,
        passed_count=0,
        failed_count=2,
        pass_rate=0.0,
        confidence=0.9,
    )
    mock_service.evaluate_results.return_value = mock_report

    spans_captured = []

    def mock_trace_span(name, input_data=None, metadata=None, **kwargs):
        span_mock = MagicMock()
        spans_captured.append(
            {"name": name, "input_data": input_data, "metadata": metadata}
        )
        span_mock.__enter__ = MagicMock(return_value=span_mock)
        span_mock.__exit__ = MagicMock(return_value=None)
        return span_mock

    with patch(
        "brain_research.application.tracing.LangfuseTracer.trace_span",
        side_effect=mock_trace_span,
    ):
        node_func = _robustness_agent(
            browser=mock_browser,
            robustness_service=mock_service,
        )
        node_func(state.to_state())

    # Verify that compact sub-spans were created for each tested configuration
    rob_spans = [s for s in spans_captured if s["name"].startswith("robustness:test:")]
    assert len(rob_spans) == 2, (
        f"Expected 2 compact robustness sub-spans, got {len(rob_spans)}: {[s['name'] for s in spans_captured]}"
    )

    # Verify that input_data contains informative and compact details
    first_span = rob_spans[0]
    assert first_span["input_data"]["test_index"] == 1
    assert first_span["input_data"]["total_tests"] == 2
    assert "cand-rob-test-decay-3" in first_span["input_data"]["configuration"]
    assert "ts_decay_linear" in first_span["input_data"]["expression"]
