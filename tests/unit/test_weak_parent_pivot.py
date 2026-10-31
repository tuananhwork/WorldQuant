"""A hypothesis whose best experiment stays weak after a refinement round pivots.

Runs 53-60: refinements of parents at |Sharpe| < 0.5 were 41% of all refinement children
(233 simulations); 2.1% of them reached |Sharpe| >= 1.0 and none reached the policy. Fresh
initial seeds reached |Sharpe| >= 1.0 at 5.3%. But 5 of 20 passed alphas came from a weak
root through one refinement (e.g. 0.08 -> 1.09, passed as d5WqPO6w), and after the pivot
fired on first batches the pass rate fell from ~0.41/h to ~0.08/h (runs 61-64). So a weak
hypothesis gets one refinement round before it pivots.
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

HYP = "hyp-weak"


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
        metrics={"sharpe": sharpe, "fitness": sharpe * 0.5, "turnover": 0.1},
    )


def _eval(cid: str, sharpe: float) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id=cid,
        policy_version="p",
        passed=False,
        scorecard={"sharpe": sharpe, "fitness": sharpe * 0.5, "turnover": 0.1},
        rejection_reasons=["THRESHOLD_FAILED:sharpe"],
    )


def _decide(sharpes: list[float], refined: int = 0) -> dict[str, Any]:
    cands = [
        _cand(f"cand-{'refine-' if i >= len(sharpes) - refined else ''}{i}", 10 + 5 * i)
        for i in range(len(sharpes))
    ]
    agent = MagicMock()
    agent.refine_with_strategic_directive.return_value = []
    agent.refine_candidate_with_llm.return_value = []
    current = cands[-1]
    state = GraphStateModel(
        run_id="run-weak",
        iteration_id="iter-1",
        candidate=current,
        candidate_id=current.candidate_id,
        current_hypothesis=ResearchHypothesis(hypothesis_id=HYP, statement="probe"),
        experiments=[
            CandidateExperiment(
                candidate=c,
                simulation=_sim(c.candidate_id, s),
                evaluation=_eval(c.candidate_id, s),
                hypothesis_id=HYP,
            )
            for c, s in zip(cands, sharpes)
        ],
        simulation=_sim(current.candidate_id, sharpes[-1]),
        evaluation=_eval(current.candidate_id, sharpes[-1]),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        status=RunStatus.RUNNING,
    )
    return dict(_research_decision(state.to_state(), alpha_agent=agent))


def test_a_weak_first_batch_still_gets_one_refinement_round() -> None:
    out = _decide([0.31, -0.22, 0.12])

    assert not str(out.get("research_decision_reason", "")).startswith(
        "WEAK_PARENT_PIVOT"
    )


def test_still_weak_after_a_refinement_round_pivots_to_a_new_hypothesis() -> None:
    out = _decide([0.31, -0.22, 0.12], refined=1)

    assert out.get("research_decision") == "NEW_HYPOTHESIS"
    assert str(out.get("research_decision_reason", "")).startswith("WEAK_PARENT_PIVOT")


def test_a_parent_above_the_floor_is_still_refined() -> None:
    out = _decide([0.31, 0.62, 0.12])

    assert not str(out.get("research_decision_reason", "")).startswith(
        "WEAK_PARENT_PIVOT"
    )


def test_a_weak_target_yields_to_a_hypothesis_peak_above_the_floor() -> None:
    # run61: experiments at -0.26, -0.30, -0.53; the -0.26 candidate was refined while the
    # peak at |Sharpe| 0.53 cleared the floor.
    cands = [_cand(f"cand-{i}", 10 + 5 * i) for i in range(3)]
    sharpes = [0.62, 0.31, 0.12]
    agent = MagicMock()
    agent.refine_with_strategic_directive.return_value = []
    agent.refine_candidate_with_llm.return_value = []
    current = cands[-1]
    state = GraphStateModel(
        run_id="run-weak",
        iteration_id="iter-1",
        candidate=current,
        candidate_id=current.candidate_id,
        current_hypothesis=ResearchHypothesis(hypothesis_id=HYP, statement="probe"),
        experiments=[
            CandidateExperiment(
                candidate=c,
                simulation=_sim(c.candidate_id, s),
                evaluation=_eval(c.candidate_id, s),
                hypothesis_id=HYP,
            )
            for c, s in zip(cands, sharpes)
        ],
        simulation=_sim(current.candidate_id, sharpes[-1]),
        evaluation=_eval(current.candidate_id, sharpes[-1]),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        status=RunStatus.RUNNING,
    )

    _research_decision(state.to_state(), alpha_agent=agent)

    calls = (
        agent.refine_with_strategic_directive.call_args_list
        + agent.refine_candidate_with_llm.call_args_list
    )
    refined = [
        (c.kwargs.get("candidate") or c.kwargs.get("target_candidate") or c.args[0])
        for c in calls
    ]
    assert refined, "a refinement is expected"
    assert all(getattr(r, "candidate_id", None) == "cand-0" for r in refined)
    sims = [c.kwargs.get("simulation") for c in calls]
    assert all(getattr(s, "candidate_id", None) == "cand-0" for s in sims)
