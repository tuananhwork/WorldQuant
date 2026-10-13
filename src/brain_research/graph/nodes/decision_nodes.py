"""Research decision graph nodes connecting LangGraph to StrategicDecisionService (ADR-211, codebase-design)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.planner import ExperimentPlanner
from brain_research.graph.nodes.common import typed_node
from brain_research.graph.nodes.decision_promotion import (
    _browser_submit,
    _optimize_agent,
    _promotion_agent,
    _robustness_agent,
    _submit_preflight_full,
)
from brain_research.graph.nodes.evaluation_nodes import _analyze
from brain_research.graph.state import GraphState, GraphStateModel


def compute_motif_signature(expression: str) -> str:
    from brain_research.application.decision_service import (
        compute_motif_signature as _fn,
    )
    return _fn(expression)


def compute_refinement_depth(lineage: list[str]) -> int:
    from brain_research.application.decision_service import (
        compute_refinement_depth as _fn,
    )
    return _fn(lineage)


def compute_adaptive_rollback_ceiling(peak_exp: Any, settings: Any = None) -> int:
    from brain_research.application.decision_service import (
        compute_adaptive_rollback_ceiling as _fn,
    )
    return _fn(peak_exp, settings=settings)


def _inner_research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    from brain_research.application.decision_service import (
        _inner_research_decision_impl as _fn,
    )
    return _fn(state, alpha_agent=alpha_agent, planner=planner)


def _research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    from brain_research.application.decision_service import (
        _research_decision_impl as _fn,
    )
    return _fn(state, alpha_agent=alpha_agent, planner=planner)


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    from brain_research.application.decision_service import _research_decision as _fn
    return _fn(state, alpha_agent=alpha_agent, planner=planner)


def _decision_agent(
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> Callable[[GraphState], GraphState]:
    """Thin LangGraph node adapter delegating to StrategicDecisionService (ADR-211)."""
    from brain_research.application.decision_service import StrategicDecisionService

    service = StrategicDecisionService(alpha_agent=alpha_agent, planner=planner)

    @typed_node
    def node(current: GraphStateModel) -> dict[str, Any]:
        return service.decide(current)

    return node


def _improve_or_queue(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Backward-compatible wrapper executing analysis and research decision."""
    state_after_analysis = _analyze(state)
    merged = {**state, **state_after_analysis}
    return _research_decision(merged, alpha_agent=alpha_agent, planner=planner)


research_decision_node = _research_decision

__all__ = [
    "_browser_submit",
    "_decision_agent",
    "_improve_or_queue",
    "_inner_research_decision_impl",
    "_optimize_agent",
    "_promotion_agent",
    "_research_decision",
    "_research_decision_impl",
    "_robustness_agent",
    "_submit_preflight_full",
    "compute_adaptive_rollback_ceiling",
    "compute_motif_signature",
    "compute_refinement_depth",
    "research_decision_node",
]
