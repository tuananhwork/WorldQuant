from __future__ import annotations

from langgraph.graph import END

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    EvaluationDecision,
    ExecutionMode,
    ExperimentDecision,
    ExternalOperationStatus,
    RunStatus,
    SimulationResult,
)
from brain_research.graph.autonomous import _research_decision, _route_after_persist
from brain_research.graph.state import GraphStateModel


def test_final_abandon_is_terminal_and_has_summary() -> None:
    candidate = AlphaCandidate(
        candidate_id="cand-terminal",
        expression="rank(close)",
        fingerprint="fp-terminal",
        status=CandidateStatus.EVALUATED,
    )
    state = GraphStateModel(
        run_id="run-terminal-abandon",
        candidate=candidate,
        research_decision=None,
    )

    output = _research_decision(state.to_state(), alpha_agent=None, planner=None)

    assert output["research_decision"] == ExperimentDecision.ABANDON.value
    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    summary = output["terminal_summary"]
    assert summary["terminal_gate"] == "research_decision"
    assert summary["terminal_reason"] == "NO_VIABLE_EXPERIMENT_OR_HYPOTHESIS_REMAINING"
    assert summary["decision"] == ExperimentDecision.ABANDON.value


def test_completed_without_submission_routes_to_end() -> None:
    state = GraphStateModel(
        run_id="run-terminal-route",
        status=RunStatus.COMPLETED_WITHOUT_SUBMISSION,
    )

    assert _route_after_persist(state.to_state()) == END


def test_noop_sanitized_mutation_is_not_queued_for_simulation() -> None:
    baseline = AlphaCandidate(
        candidate_id="cand-noop-baseline",
        expression="rank(close)",
        fingerprint="fp-noop-baseline",
        status=CandidateStatus.EVALUATED,
    )
    mutation = AlphaCandidate(
        candidate_id="cand-noop-mutation",
        expression="ts_decay_linear(rank(close), 10)",
        fingerprint="fp-noop-mutation",
        status=CandidateStatus.STATIC_VALID,
    )
    simulation = SimulationResult(
        operation_key="op-noop-baseline",
        candidate_id=baseline.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        settings={"decay": 10, "neutralization": "SUBINDUSTRY"},
        metrics={"sharpe": 0.1, "fitness": 0.1},
    )
    evaluation = EvaluationDecision(
        candidate_id=baseline.candidate_id,
        policy_version="test-policy",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )

    class StubAlphaAgent:
        def mutate(self, *_args: object, **_kwargs: object) -> list[AlphaCandidate]:
            return [mutation]

    state = GraphStateModel(
        run_id="run-noop-mutation",
        candidate=baseline,
        simulation=simulation,
        evaluation=evaluation,
        research_decision=ExperimentDecision.MUTATE_CANDIDATE,
    )

    output = _research_decision(state.to_state(), alpha_agent=StubAlphaAgent())

    assert output["research_decision"] == ExperimentDecision.ABANDON.value
    assert output["candidate_queue"] == []
    assert output["next_candidate_queued"] is False
