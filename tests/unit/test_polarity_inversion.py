"""Strong negative signals are re-simulated with inverted polarity (ADR-219 amendment).

Evidence (runs 31-41, 584 initial candidates): signal polarity was a coin flip (78 positive
vs 84 negative at |Sharpe| >= 0.5) and all 23 candidates at Sharpe <= -0.8 were dropped
without being refined, optimized or inverted.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.domain.ast.polarity import invert_polarity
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

HYP = "hyp-polarity"
SIGNAL = "group_neutralize(rank(ts_mean(returns, 20)), subindustry)"


def _cand(
    cid: str, expression: str, lineage: list[str] | None = None
) -> AlphaCandidate:
    return AlphaCandidate(
        candidate_id=cid,
        expression=expression,
        fingerprint=f"fp-{cid}",
        hypothesis_id=HYP,
        lineage=lineage or [],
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


def _decide(sibling: AlphaCandidate, sibling_sharpe: float) -> dict[str, Any]:
    current = _cand(
        "cand-current", "group_neutralize(rank(ts_mean(returns, 60)), subindustry)"
    )
    state = GraphStateModel(
        run_id="run-polarity",
        iteration_id="iter-1",
        candidate=current,
        candidate_id=current.candidate_id,
        candidate_batch=[sibling, current],
        current_hypothesis=ResearchHypothesis(hypothesis_id=HYP, statement="probe"),
        experiments=[
            CandidateExperiment(
                candidate=sibling,
                simulation=_sim(sibling.candidate_id, sibling_sharpe),
                hypothesis_id=HYP,
            ),
            CandidateExperiment(
                candidate=current,
                simulation=_sim("cand-current", 0.3),
                hypothesis_id=HYP,
            ),
        ],
        simulation=_sim("cand-current", 0.3),
        evaluation=EvaluationDecision(
            candidate_id="cand-current",
            policy_version="p",
            passed=False,
            scorecard={"sharpe": 0.3, "fitness": 0.15, "turnover": 0.1},
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
        evaluation_policy=EvaluationPolicy(
            version="p", min_sharpe=1.25, min_fitness=1.0
        ),
        status=RunStatus.RUNNING,
    )
    return dict(_research_decision(state.to_state(), alpha_agent=MagicMock()))


def _norm(expression: str) -> str:
    return "".join(expression.split())


def test_inversion_wraps_and_unwraps_without_nesting() -> None:
    assert _norm(invert_polarity(SIGNAL)) == _norm(f"subtract(0, {SIGNAL})")
    assert _norm(invert_polarity(invert_polarity(SIGNAL))) == _norm(SIGNAL)


def test_strong_negative_sibling_is_queued_inverted() -> None:
    out = _decide(_cand("cand-negative", SIGNAL), -1.3)

    assert out["research_decision_reason"] == "POLARITY_INVERSION"
    batch = out["candidate_batch"]
    assert [_norm(c["expression"]) for c in batch] == [_norm(f"subtract(0, {SIGNAL})")]
    assert "polarity_inversion" in batch[0]["lineage"]
    assert batch[0]["hypothesis_id"] == HYP


def test_weak_negative_is_left_to_the_strategist() -> None:
    out = _decide(_cand("cand-negative", SIGNAL), -0.5)

    assert out.get("research_decision_reason") != "POLARITY_INVERSION"


def test_an_inversion_is_never_inverted_again() -> None:
    inverted = _cand("cand-inverted", f"subtract(0, {SIGNAL})", ["polarity_inversion"])

    out = _decide(inverted, -1.3)

    assert out.get("research_decision_reason") != "POLARITY_INVERSION"
