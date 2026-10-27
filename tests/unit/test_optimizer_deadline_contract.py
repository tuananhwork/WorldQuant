"""Contract tests for bounded optimizer deadlines."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import cast
from unittest.mock import MagicMock

import brain_research.application.optimizer_variants as optimizer_module
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
    RunLimits,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphState, initial_state
from brain_research.graph.nodes.decision_promotion import _optimize_agent
from brain_research.graph.nodes.persistence_nodes import _route_after_optimize


def _candidate() -> AlphaCandidate:
    return ExpressionCompiler(default_catalog()).compile(
        candidate_id="cand-deadline",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        hypothesis_id="hyp-deadline",
        lineage=["hyp-deadline"],
    )


def _evaluation() -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id="cand-deadline",
        policy_version="evaluation-deadline",
        passed=True,
        scorecard={"sharpe": 1.3, "fitness": 1.0, "turnover": 0.3},
    )


def _simulation() -> SimulationResult:
    return SimulationResult(
        operation_key="sim-cand-deadline",
        candidate_id="cand-deadline",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.3, "fitness": 1.0, "turnover": 0.3},
        metric_sets={"is": {"sharpe": 1.3, "fitness": 1.0, "turnover": 0.3}},
    )


def test_optimizer_does_not_start_a_new_variant_after_deadline(monkeypatch) -> None:
    """A deadline check between variants must prevent the next remote call."""

    start = datetime(2026, 9, 14, tzinfo=timezone.utc)
    now_values = iter((start, start, start + timedelta(seconds=2)))
    monkeypatch.setattr(
        optimizer_module,
        "utc_now",
        lambda: next(now_values, start + timedelta(seconds=2)),
        raising=False,
    )

    browser = MagicMock()
    browser.simulate.return_value = _simulation()
    mock_modeler = MagicMock()
    mock_modeler.refine_candidate_with_llm.return_value = [
        ExpressionCompiler(default_catalog()).compile(
            candidate_id=f"cand-deadline-v{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {6 + i}), subindustry)",
            hypothesis_id="hyp-deadline",
        )
        for i in range(5)
    ]
    optimizer = AlphaOptimizerEngine(
        catalog=default_catalog(), max_steps=1, modeler=mock_modeler
    )

    result = optimizer.optimize(
        candidate=_candidate(),
        initial_evaluation=_evaluation(),
        initial_simulation=_simulation(),
        browser=browser,
        evaluation_policy=EvaluationPolicy(version="evaluation-deadline"),
        deadline_at=start + timedelta(seconds=1),
        max_simulations=10,
    )

    assert browser.simulate.call_count == 1
    assert result.simulations_run == 1
    assert result.deadline_exceeded is True
    assert result.termination_reason == "DEADLINE_EXCEEDED"
    assert result.variants_skipped >= 1


def test_optimize_node_returns_bounded_terminal_state_when_deadline_expired() -> None:
    """An expired run budget must be visible and terminal at the graph boundary."""

    started_at = datetime.now(timezone.utc) - timedelta(seconds=120)
    state: GraphState = initial_state(
        run_id="run-optimizer-deadline",
        started_at=started_at,
        policy=PolicySnapshot(
            version="policy-deadline",
            limits=RunLimits(max_duration_seconds=60),
        ),
    )
    candidate = _candidate()
    simulation = _simulation()
    queued_candidate = candidate.model_copy(update={"candidate_id": "cand-queued"})
    state.update(
        {
            "candidate": candidate.model_dump(mode="json"),
            "candidate_id": candidate.candidate_id,
            "evaluation": _evaluation()
            .model_copy(update={"passed": False})
            .model_dump(mode="json"),
            "simulation": simulation.model_dump(mode="json"),
            "candidate_queue": [queued_candidate.model_dump(mode="json")],
            "evaluation_policy": EvaluationPolicy(
                version="evaluation-deadline"
            ).model_dump(mode="json"),
        }
    )

    browser = MagicMock()
    output = _optimize_agent(browser)(state)

    assert browser.simulate.call_count == 0
    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert output["graph_status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    assert output["optimization_report"]["termination_reason"] == ("DEADLINE_EXCEEDED")
    assert output["terminal_summary"]["terminal_gate"] == "optimize_agent"
    assert output["terminal_summary"]["terminal_reason"] == (
        "OPTIMIZER_DEADLINE_EXCEEDED"
    )
    assert output["terminal_summary"]["queue_remaining"] == 1
    assert output["terminal_summary"]["resumable"] is True
    assert (
        _route_after_optimize(cast(GraphState, {**state, **output})) == "persist_memory"
    )
