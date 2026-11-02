"""An LLM refinement that beats its optimized parent goes back to the optimizer.

Runs 45-66: 50 LLM refinements of optimizer outputs; 10 beat the optimized parent's Sharpe
and 8 of those reached |Sharpe| >= 1.25 (up to 1.93 / Fitness 1.32), yet none was sent to
the optimizer because any optimizer id in the lineage blocked the near-pass route. Optimizer
families of 1.25-1.50 parents passed at 4/46 versus 0.5% per refinement simulation.
A refinement that does not beat its optimized parent still does not loop back.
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

HYP = "hyp-reopt"
PARENT = "candidate-pkt-abc-1-0001-opt-s1v0"
ROUTE = "NEAR_PASS_ROUTE_TO_OPTIMIZER"


def _sim(cid: str, sharpe: float, fitness: float) -> SimulationResult:
    return SimulationResult(
        operation_key=f"op-{cid}",
        candidate_id=cid,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "fitness": fitness, "turnover": 0.08},
    )


def _eval(cid: str, sharpe: float, fitness: float) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id=cid,
        policy_version="p",
        passed=False,
        scorecard={"sharpe": sharpe, "fitness": fitness, "turnover": 0.08},
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
    )


def _decide(parent_sharpe: float, child_sharpe: float) -> dict[str, Any]:
    parent = AlphaCandidate(
        candidate_id=PARENT,
        expression="group_neutralize(rank(ts_mean(returns, 20)), subindustry)",
        fingerprint="fp-parent",
        hypothesis_id=HYP,
    )
    child = AlphaCandidate(
        candidate_id="candidatepk-refine-0002",
        expression="group_neutralize(rank(ts_delta(close, 15)), industry)",
        fingerprint="fp-child",
        hypothesis_id=HYP,
        lineage=[HYP, PARENT, "llm_refinement"],
    )
    agent = MagicMock()
    agent.refine_with_strategic_directive.return_value = []
    agent.refine_candidate_with_llm.return_value = []
    state = GraphStateModel(
        run_id="run-reopt",
        iteration_id="iter-1",
        candidate=child,
        candidate_id=child.candidate_id,
        current_hypothesis=ResearchHypothesis(hypothesis_id=HYP, statement="probe"),
        experiments=[
            CandidateExperiment(
                candidate=c,
                simulation=_sim(c.candidate_id, s, 0.8),
                evaluation=_eval(c.candidate_id, s, 0.8),
                hypothesis_id=HYP,
            )
            for c, s in ((parent, parent_sharpe), (child, child_sharpe))
        ],
        simulation=_sim(child.candidate_id, child_sharpe, 0.8),
        evaluation=_eval(child.candidate_id, child_sharpe, 0.8),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        status=RunStatus.RUNNING,
    )
    return dict(_research_decision(state.to_state(), alpha_agent=agent))


def test_a_refinement_that_beats_its_optimized_parent_is_optimized_again() -> None:
    out = _decide(parent_sharpe=1.30, child_sharpe=1.60)

    assert out.get("research_decision_reason") == ROUTE


def test_a_refinement_no_better_than_its_optimized_parent_does_not_loop_back() -> None:
    out = _decide(parent_sharpe=1.60, child_sharpe=1.30)

    assert out.get("research_decision_reason") != ROUTE
