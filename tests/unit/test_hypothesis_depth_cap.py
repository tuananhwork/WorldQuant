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


def _state(
    experiment_count: int,
    cap: int | None,
    current_metrics: dict[str, float] | None = None,
    rejection_reasons: list[str] | None = None,
    optimized: bool = False,
) -> GraphStateModel:
    cand = AlphaCandidate(
        candidate_id="candidate-depth-last",
        expression="rank(ts_zscore(close, 20))",
        fingerprint="fp-depth-last",
    )
    metrics = {"sharpe": 0.4, "fitness": 0.1, "turnover": 0.2, "pnl": 1000.0}
    current = current_metrics or metrics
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
        for i in range(experiment_count - 1)
    ]
    # The latest experiment is the current candidate, as recorded by the analyze node.
    if experiment_count:
        experiments.append(
            CandidateExperiment(
                candidate=cand, hypothesis_id=HYPOTHESIS, metrics=current
            )
        )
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
            metrics=current,
            settings={"universe": "TOP3000", "delay": "1", "decay": "10"},
        ),
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="policy-test",
            passed=False,
            scorecard=current,
            rejection_reasons=rejection_reasons or ["THRESHOLD_FAILED:sharpe"],
        ),
        optimization_report={"candidate_id": cand.candidate_id} if optimized else None,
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


NEAR_PASS = {"sharpe": 1.54, "fitness": 1.38, "turnover": 0.08, "pnl": 4.9e6}
SUB_UNIVERSE_ONLY = [
    "WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE",
    "LOW_SUB_UNIVERSE_SHARPE",
]


def test_near_pass_at_the_budget_keeps_its_hypothesis() -> None:
    # Live case (run33, alpha 88RqopJX): experiment 9 of 8 passed Sharpe and Fitness,
    # failed only the sub-universe check and had already been through the optimizer,
    # yet the hypothesis was dropped.
    out = _decide(
        _state(
            9,
            cap=8,
            current_metrics=NEAR_PASS,
            rejection_reasons=SUB_UNIVERSE_ONLY,
            optimized=True,
        )
    )

    assert out.get("research_decision_reason") != (
        "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"
    )


def test_new_best_sharpe_at_the_budget_keeps_its_hypothesis() -> None:
    improving = {"sharpe": 0.9, "fitness": 0.4, "turnover": 0.2, "pnl": 1000.0}

    out = _decide(_state(8, cap=8, current_metrics=improving))

    assert out.get("research_decision_reason") != (
        "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"
    )


def test_budget_extension_has_a_hard_ceiling() -> None:
    out = _decide(
        _state(
            12,
            cap=8,
            current_metrics=NEAR_PASS,
            rejection_reasons=SUB_UNIVERSE_ONLY,
            optimized=True,
        )
    )

    assert out["research_decision_reason"] == "HYPOTHESIS_EXPERIMENT_BUDGET_EXHAUSTED"
