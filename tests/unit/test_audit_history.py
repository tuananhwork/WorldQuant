"""Tests for audit-chain identity and candidate experiment retention."""

from __future__ import annotations

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
)
from brain_research.domain.models_execution import SimulationResult
from brain_research.graph.nodes.evaluation_nodes import _evaluate
from brain_research.graph.state import GraphStateModel
from brain_research.graph.workflow_events import _with_event
from brain_research.graph.workflow_legacy_nodes import _simulation_operation_key


def test_repeated_same_node_events_have_unique_ids_and_chain():
    state = GraphStateModel(run_id="run-a")
    first = _with_event(state, "node", "REPEATED")
    first_state = GraphStateModel.from_state({**state.to_state(), **first})
    second = _with_event(first_state, "node", "REPEATED")

    assert first_state.audit_events[0].event_id != second["audit_events"][1]["event_id"]
    assert (
        second["audit_events"][1]["payload"]["previous_hash"]
        == first_state.audit_events[0].payload["event_hash"]
    )


def test_evaluation_appends_immutable_experiment_snapshot():
    state = GraphStateModel(
        run_id="run-a",
        policy=PolicySnapshot(version="policy-a"),
        candidate=AlphaCandidate(
            candidate_id="candidate-a",
            expression="rank(close)",
            fingerprint="fingerprint-a",
        ),
        simulation=SimulationResult(
            operation_key="run-a:simulation",
            candidate_id="candidate-a",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.2, "fitness": 1.1},
            metrics_source="worldquant_api",
        ),
        evaluation_policy=EvaluationPolicy(
            version="evaluation-a",
            require_metrics=["sharpe", "fitness"],
            require_authoritative_metrics=True,
        ),
    )

    result = _evaluate(state.to_state())
    evaluated = GraphStateModel.from_state({**state.to_state(), **result})

    assert len(evaluated.experiments) == 1
    assert evaluated.experiments[0].candidate.candidate_id == "candidate-a"
    assert evaluated.experiments[0].evaluation is not None
    assert evaluated.experiments[0].evaluation.passed is True


def test_simulation_operation_key_is_bounded_and_candidate_specific():
    first = _simulation_operation_key("run", "iteration", "candidate-a")
    second = _simulation_operation_key("run", "iteration", "candidate-b")
    bounded = _simulation_operation_key("r" * 128, "i" * 128, "c" * 128)

    assert first != second
    assert len(bounded) <= 256
