"""Refinement spends its budget on the hypothesis's strongest candidate.

Evidence (runs 31-40): refining a parent with Sharpe >= 1.0 produced Sharpe >= 1.25 in 19%
of simulations versus 0-2% for weaker parents, yet the strategist sometimes named a weak,
older target (Sharpe 0.36) while the hypothesis already held candidates at 1.03-1.12.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)

HYP = "hyp-target"


def _cand(cid: str, window: int) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=cid,
        expression=f"group_neutralize(rank(ts_mean(returns, {window})), subindustry)",
        fingerprint=f"fp-{cid}",
        hypothesis_id=HYP,
    )


def _sim(cid: str, sharpe: float) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "fitness": sharpe / 2, "turnover": 0.1, "pnl": 1e6},
        settings={"universe": "TOP3000", "decay": "10"},
    )


def _decide(strategist_target: str) -> Any:
    weak_old = _cand("cand-weak-old", 10)
    strong = _cand("cand-strong", 20)
    current = _cand("cand-current", 30)
    experiments = [
        CandidateExperiment(
            candidate=c, simulation=_sim(c.candidate_id, s), hypothesis_id=HYP
        )
        for c, s in ((weak_old, 0.36), (strong, 1.12), (current, 0.55))
    ]
    agent = MagicMock()
    agent.reflect_and_decide_strategy.return_value = SynthesisReflectionDecision(
        economic_diagnosis="Signal needs smoother aggregation.",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id=strategist_target,
        confidence_score=0.8,
        strategic_directives=[
            StrategicDirective(
                action="Smooth the core signal.", intended_improvement="Sharpe"
            )
        ],
    )
    agent.refine_with_strategic_directive.return_value = [_cand("cand-child", 40)]
    state = GraphStateModel(
        run_id="run-target",
        iteration_id="iter-1",
        candidate=current,
        candidate_id=current.candidate_id,
        candidate_batch=[strong, current],
        current_hypothesis=ResearchHypothesis(hypothesis_id=HYP, statement="probe"),
        experiments=experiments,
        simulation=_sim("cand-current", 0.55),
        evaluation=EvaluationDecision(
            candidate_id="cand-current",
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 0.55, "fitness": 0.27, "turnover": 0.1},
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        status=RunStatus.RUNNING,
    )
    _research_decision(state.to_state(), alpha_agent=agent)
    return agent.refine_with_strategic_directive.call_args


def test_weak_strategist_target_yields_to_the_strong_candidate() -> None:
    call = _decide("cand-weak-old")

    assert call is not None
    assert call.kwargs["target_candidate"].candidate_id == "cand-strong"


def test_strategist_target_near_the_best_is_respected() -> None:
    call = _decide("cand-strong")

    assert call is not None
    assert call.kwargs["target_candidate"].candidate_id == "cand-strong"
