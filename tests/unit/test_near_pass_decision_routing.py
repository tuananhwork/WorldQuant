from __future__ import annotations

from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


class _NoMutationAgent:
    def mutate(self, *_args: object, **_kwargs: object) -> list[AlphaCandidate]:
        return []


def _near_pass_state(*, decision: ExperimentDecision | None = None) -> GraphStateModel:
    candidate = AlphaCandidate(
        candidate_id="cand-near-pass",
        expression="rank(close)",
        fingerprint="fp-near-pass",
    )
    return GraphStateModel(
        run_id="run-near-pass-routing",
        candidate=candidate,
        simulation=SimulationResult(
            operation_key="op-near-pass",
            candidate_id=candidate.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.80, "fitness": 0.60},
        ),
        evaluation=EvaluationDecision(
            candidate_id=candidate.candidate_id,
            policy_version="policy-test",
            passed=False,
            scorecard={"sharpe": 0.80, "fitness": 0.60},
            rejection_reasons=["THRESHOLD_FAILED:fitness"],
        ),
        research_decision=decision,
        status=RunStatus.RUNNING,
    )


def test_failed_near_pass_cannot_emit_promote_or_route_to_optimizer() -> None:
    state = _near_pass_state()

    output = _research_decision(state.to_state(), alpha_agent=_NoMutationAgent())

    assert output["research_decision"] != ExperimentDecision.PROMOTE.value
    merged_state = {**state.to_state(), **output}
    assert _route_after_research_decision(merged_state) != "optimize_agent"


def test_failed_evaluation_blocks_stale_promote_from_optimizer_route() -> None:
    state = _near_pass_state(decision=ExperimentDecision.PROMOTE)

    assert _route_after_research_decision(state.to_state()) != "optimize_agent"
