"""Decision phase: re-simulate strong negative signals with inverted polarity.

[POLICY:POLARITY_INVERSION] (ADR-219 amendment, 2026-10-29). Across runs 31-41 initial
candidates were as often strongly negative as strongly positive, and every candidate at
Sharpe <= -0.8 was dropped untouched. A just-simulated candidate at Sharpe <= -0.8x the
policy minimum is queued once as ``invert_polarity(expression)``; inversions are never
re-inverted and an inversion that was already simulated is not queued again.
"""

from __future__ import annotations

import logging
from typing import Any

from brain_research.domain.alpha import ExpressionCompiler, resolve_active_catalog
from brain_research.domain.ast.polarity import POLARITY_INVERSION_TAG, invert_polarity
from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.graph.decision.support import _resolve_status_for_running
from brain_research.graph.iteration import next_iteration_id
from brain_research.graph.nodes.common import _with_event

__all__ = ["INVERSION_SHARPE_RATIO", "polarity_inversion_decision"]

INVERSION_SHARPE_RATIO = 0.8
_REASON = "POLARITY_INVERSION"


def _key(expression: str) -> str:
    return "".join(expression.split())


def _inverted_candidates(current: GraphStateModel) -> list[AlphaCandidate]:
    floor = (
        -INVERSION_SHARPE_RATIO
        * resolve_policy_thresholds(current.evaluation_policy).min_sharpe
    )
    latest = {c.candidate_id for c in current.candidate_batch}
    if current.candidate is not None:
        latest.add(current.candidate.candidate_id)
    simulated = {
        _key(e.candidate.expression)
        for e in current.experiments
        if e.candidate is not None and e.simulation is not None
    }
    compiler = ExpressionCompiler(resolve_active_catalog(current.catalog))
    inverted: list[AlphaCandidate] = []
    for exp in current.experiments:
        source = exp.candidate
        if source is None or exp.simulation is None:
            continue
        if source.candidate_id not in latest:
            continue
        if POLARITY_INVERSION_TAG in (source.lineage or []):
            continue
        sharpe = (exp.metrics or {}).get("sharpe")
        if sharpe is None or float(sharpe) > floor:
            continue
        try:
            expression = invert_polarity(source.expression)
        except ValueError, SyntaxError:
            continue
        if _key(expression) in simulated or not compiler.validate(expression).valid:
            continue
        compiled = compiler.compile(
            candidate_id=f"{source.candidate_id}-inv",
            expression=expression,
            lineage=[*source.lineage, source.candidate_id, POLARITY_INVERSION_TAG],
            hypothesis_id=source.hypothesis_id,
        )
        inverted.append(
            compiled.model_copy(
                update={
                    "plan_id": source.plan_id,
                    "card_hash": source.card_hash,
                    "field_intents": list(source.field_intents or []),
                }
            )
        )
        simulated.add(_key(expression))
    return inverted


def polarity_inversion_decision(current: GraphStateModel) -> GraphState | None:
    """MUTATE_CANDIDATE with the inverted strong negatives of the latest batch, if any."""
    inverted = _inverted_candidates(current)
    if not inverted:
        return None
    logging.getLogger(PROGRESS_LOGGER_NAME).info(
        "[PolarityInversion] re-simulating %d strong negative candidate(s) inverted: %s",
        len(inverted),
        ", ".join(c.candidate_id for c in inverted),
    )
    primary = inverted[0]
    output = _with_event(
        current,
        "research_decision",
        "DECISION_MADE",
        decision=ExperimentDecision.MUTATE_CANDIDATE.value,
        reason=_REASON,
        candidate_id=primary.candidate_id,
        remediation_count=len(inverted),
    )
    queue: list[Any] = [c.model_dump(mode="json") for c in inverted[1:]]
    queue += [c.model_dump(mode="json") for c in current.candidate_queue]
    output.update(
        {
            "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
            "research_decision_reason": _REASON,
            "candidate": primary.model_dump(mode="json"),
            "candidate_id": primary.candidate_id,
            "candidate_batch": [c.model_dump(mode="json") for c in inverted],
            "candidate_queue": queue,
            "simulation": None,
            "evaluation": None,
            "optimization_report": None,
            "robustness_report": None,
            "submission_request": None,
            "next_candidate_queued": True,
            "status": _resolve_status_for_running(current),
            "workflow_mode": "exploitation",
            "iteration_id": next_iteration_id(current.iteration_id),
        }
    )
    return output
