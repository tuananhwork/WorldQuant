"""A hypothesis that has consumed its experiment budget yields to a new hypothesis."""

from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    PolicySnapshot,
    RunLimits,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision

HYPOTHESIS = "hyp-depth"


def _state(experiment_count: int, cap: int | None) -> GraphStateModel:
    cand = AlphaCandidate(
        candidate_id="candidate-depth-last",
        expression="rank(ts_zscore(close, 20))",
        fingerprint="fp-depth-last",
    )
    metrics = {"sharpe": 0.4, "fitness": 0.1, "turnover": 0.2, "pnl": 1000.0}
    experiments = [
        CandidateExperiment(
            candidate=AlphaCandidate(
                candidate_id=f"candidate-depth-{i}",
                expression=f"rank(ts_zscore(close, {10 + i}))",
                fingerprint=f"fp-depth-{i}",
            ),
            hypothesis_id=HYPOTHESIS,
            metrics=metrics,
        )
        for i in range(experiment_count)
    ]
    return GraphStateModel(
        run_id="run-depth",
        iteration_id="iter-1",
        candidate=cand,
        candidate_id=cand.candidate_id,
        current_hypothesis=ResearchHypothesis(
            hypothesis_id=HYPOTHESIS, statement="depth cap probe"
        ),
        experiments=experiments,
        policy=PolicySnapshot(
            version="policy-test",
            limits=RunLimits(max_hypothesis_experiments=cap),
        ),
        simulation=SimulationResult(
            operation_key="op-depth",
            candidate_id=cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics=metrics,
            settings={"universe": "TOP3000", "delay": "1", "decay": "10"},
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


def _decide(state: GraphStateModel) -> dict[str, object]:
    return dict(_research_decision(state.to_state(), alpha_agent=MagicMock()))


def test_exhausted_hypothesis_budget_forces_a_new_hypothesis() -> None:
    out = _decide(_state(experiment_count=8, cap=8))

    assert out["research_decision"] == "NEW_HYPOTHESIS"
    assert out["research_decision_reason"] == "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"


def test_hypothesis_under_budget_keeps_refining() -> None:
    out = _decide(_state(experiment_count=3, cap=8))

    assert out.get("research_decision_reason") != (
        "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"
    )


def test_unset_budget_never_forces_a_pivot() -> None:
    out = _decide(_state(experiment_count=30, cap=None))

    assert out.get("research_decision_reason") != (
        "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"
    )
