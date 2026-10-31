"""Decision phase: pivot when a hypothesis stays weak after a refinement round.

[POLICY:WEAK_PARENT_PIVOT] Runs 53-60: refinements of parents at |Sharpe| < 0.5 were 41% of
all refinement children (233 simulations); 2.1% reached |Sharpe| >= 1.0 and none reached the
policy, while fresh initial seeds reached |Sharpe| >= 1.0 at 5.3%. Yet 5 of 20 passed alphas
came from a weak root through one refinement, so the pivot waits for one refinement round:
when neither the target nor any experiment of the active hypothesis reaches the floor after
it, a new hypothesis is drawn.
Strong negatives are handled earlier by polarity inversion, so |Sharpe| is used.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping

from brain_research.domain.models import AlphaCandidate, ExperimentDecision
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME
from brain_research.domain.run_state import GraphState, GraphStateModel
from brain_research.graph.decision.support import _resolve_status_for_running
from brain_research.graph.nodes.common import _with_event

__all__ = ["stronger_hypothesis_peak", "weak_parent_pivot_decision"]

_REASON = "WEAK_PARENT_PIVOT_NEW_HYPOTHESIS"


def _abs_sharpe(metrics: Mapping[str, object] | None) -> float | None:
    value = (metrics or {}).get("sharpe")
    return abs(float(value)) if isinstance(value, (int, float)) else None


def _is_refinement(candidate: AlphaCandidate) -> bool:
    return "refine" in candidate.candidate_id or "llm_refinement" in (
        candidate.lineage or []
    )


def weak_parent_pivot_decision(
    current: GraphStateModel, target: AlphaCandidate | None, floor: float
) -> GraphState | None:
    """NEW_HYPOTHESIS when the refinement target and the hypothesis peak are below ``floor``."""
    if floor <= 0 or target is None or current.current_hypothesis is None:
        return None
    hyp_id = current.current_hypothesis.hypothesis_id
    known: dict[str, float] = {}
    for exp in current.experiments:
        value = _abs_sharpe(exp.metrics)
        if value is None or exp.candidate is None:
            continue
        if (
            exp.hypothesis_id == hyp_id
            or exp.candidate.candidate_id == target.candidate_id
        ):
            known[exp.candidate.candidate_id] = value
    target_sharpe = known.get(target.candidate_id)
    if target_sharpe is None or target_sharpe >= floor or max(known.values()) >= floor:
        return None
    # One refinement round first: 5 of 20 passed alphas came from a weak root through a
    # single refinement, and pivoting on first batches cut the pass rate (runs 61-64).
    refined = any(
        exp.hypothesis_id == hyp_id
        and exp.candidate is not None
        and _is_refinement(exp.candidate)
        for exp in current.experiments
    )
    if not refined:
        return None
    peak = max(known.values())
    reason = f"{_REASON}: peak |Sharpe| {peak:.2f} < {floor:.2f}"
    logging.getLogger(PROGRESS_LOGGER_NAME).info("[WeakParent] %s", reason)
    output = _with_event(
        current,
        "research_decision",
        "DECISION_MADE",
        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
        reason=reason,
        peak_abs_sharpe=peak,
    )
    output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    output["research_decision_reason"] = reason
    output["candidate_batch"] = []
    output["candidate_queue"] = []
    output["next_candidate_queued"] = False
    output["reflection_directives"] = []
    output["diagnostic_culprits"] = []
    output["failure_context"] = None
    output["allocation_contract"] = {}
    output["field_intent_map"] = None
    output["selected_prompt_fields"] = []
    output["hypothesis_card"] = None
    output["candidate"] = None
    output["candidate_id"] = None
    output["status"] = _resolve_status_for_running(current)
    return output


def stronger_hypothesis_peak(
    current: GraphStateModel, target: AlphaCandidate | None, floor: float
) -> AlphaCandidate | None:
    """The hypothesis peak to refine instead of a target below ``floor``, if one clears it.

    run61: a hypothesis at -0.26 / -0.30 / -0.53 refined the -0.26 candidate; children of
    parents below the floor never reached the policy (runs 53-60).
    """
    if floor <= 0 or target is None or current.current_hypothesis is None:
        return None
    hyp_id = current.current_hypothesis.hypothesis_id
    target_sharpe: float | None = None
    peak: tuple[float, AlphaCandidate] | None = None
    for exp in current.experiments:
        value = _abs_sharpe(exp.metrics)
        if value is None or exp.candidate is None:
            continue
        if exp.candidate.candidate_id == target.candidate_id:
            target_sharpe = value
        if exp.hypothesis_id == hyp_id and (peak is None or value > peak[0]):
            peak = (value, exp.candidate)
    if target_sharpe is None or target_sharpe >= floor or peak is None:
        return None
    if peak[0] < floor or peak[1].candidate_id == target.candidate_id:
        return None
    logging.getLogger(PROGRESS_LOGGER_NAME).info(
        "[WeakParent] refining hypothesis peak %s (|Sharpe| %.2f) instead of %s (%.2f).",
        peak[1].candidate_id,
        peak[0],
        target.candidate_id,
        target_sharpe,
    )
    return peak[1]
