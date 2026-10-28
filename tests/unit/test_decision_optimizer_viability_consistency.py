"""The research decision must not route to the optimizer what the optimizer would refuse."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from brain_research.application.routing_policy import optimizer_route
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


def _state(sharpe: float, fitness: float, pnl: float) -> GraphStateModel:
    cand = AlphaCandidate(
        candidate_id="candidate-viability-1",
        expression="rank(ts_zscore(close, 20))",
        fingerprint="fp-viability-1",
    )
    metrics = {"sharpe": sharpe, "fitness": fitness, "turnover": 0.2, "pnl": pnl}
    return GraphStateModel(
        run_id="run-viability",
        iteration_id="iter-1",
        candidate=cand,
        candidate_id=cand.candidate_id,
        simulation=SimulationResult(
            operation_key="op-viability-1",
            candidate_id=cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics=metrics,
            settings={"universe": "TOP200", "delay": "1", "decay": "10"},
        ),
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="policy-test",
            passed=False,
            scorecard=metrics,
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
        status=RunStatus.RUNNING,
    )


@pytest.mark.parametrize(
    ("sharpe", "fitness", "pnl"),
    [(1.05, 0.40, 3_000_000.0), (1.03, 0.87, 5_000_000.0)],
)
def test_high_pnl_alone_does_not_route_a_non_viable_candidate_to_the_optimizer(
    sharpe: float, fitness: float, pnl: float
) -> None:
    state = _state(sharpe, fitness, pnl)
    out = _research_decision(state.to_state(), alpha_agent=MagicMock())
    merged = {**state.to_state(), **out}
    current = GraphStateModel.from_state(merged)

    routed = _route_after_research_decision(merged) == "optimize_agent"
    assert not routed or optimizer_route(current, None) is not None
