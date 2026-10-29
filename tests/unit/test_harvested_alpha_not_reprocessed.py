"""A passed alpha already harvested under a disabled submit policy is not reprocessed.

Live (run43, 88RAvV27): after optimize -> robustness -> promotion -> SUBMISSION_BLOCKED
(POLICY_DISABLED), a later decision promoted the same candidate again through ADR-185's
direct promotion; it was re-optimized (3 simulations) and finally rejected for portfolio
correlation 1.00 with itself, about 40 minutes later.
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

HYP = "hyp-harvest"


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
        metrics={"sharpe": sharpe, "fitness": sharpe * 0.75, "turnover": 0.07},
        settings={"universe": "TOP3000", "decay": "10"},
    )


def _eval(cid: str, passed: bool, sharpe: float) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id=cid,
        policy_version="p",
        passed=passed,
        scorecard={"sharpe": sharpe, "fitness": sharpe * 0.75, "turnover": 0.07},
        rejection_reasons=[] if passed else ["THRESHOLD_FAILED:sharpe"],
    )


def _decide(harvested: list[str], disposition: str | None = None) -> dict[str, Any]:
    winner = _cand("cand-winner", 20)
    current = _cand("cand-current", 40)
    agent = MagicMock()
    agent.refine_with_strategic_directive.return_value = []
    agent.refine_candidate_with_llm.return_value = []
    state = GraphStateModel(
        run_id="run-harvest",
        iteration_id="iter-1",
        candidate=current,
        candidate_id=current.candidate_id,
        current_hypothesis=ResearchHypothesis(hypothesis_id=HYP, statement="probe"),
        experiments=[
            CandidateExperiment(
                candidate=winner,
                simulation=_sim("cand-winner", 1.36),
                evaluation=_eval("cand-winner", True, 1.36),
                hypothesis_id=HYP,
                candidate_disposition=disposition,
            ),
            CandidateExperiment(
                candidate=current,
                simulation=_sim("cand-current", 0.4),
                evaluation=_eval("cand-current", False, 0.4),
                hypothesis_id=HYP,
            ),
        ],
        simulation=_sim("cand-current", 0.4),
        evaluation=_eval("cand-current", False, 0.4),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        harvested_candidate_ids=harvested,
        status=RunStatus.RUNNING,
    )
    return dict(_research_decision(state.to_state(), alpha_agent=agent))


def test_unharvested_passed_alpha_is_still_promoted_directly() -> None:
    out = _decide([])

    assert out.get("research_decision_reason") == (
        "CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION"
    )


def test_harvested_passed_alpha_is_not_promoted_again() -> None:
    out = _decide(["cand-winner"])

    assert out.get("research_decision_reason") != (
        "CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION"
    )


def test_alpha_marked_harvested_on_its_experiment_is_not_promoted_again() -> None:
    # Across harvest cycles only experiments are carried over, not the id list.
    out = _decide([], disposition="HARVESTED")

    assert out.get("research_decision_reason") != (
        "CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION"
    )
