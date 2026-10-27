"""Autonomous edges: _route_after_cartography, _route_after_planner."""

from __future__ import annotations

from collections.abc import Callable

from langgraph.graph import END, START

from brain_research.domain.alpha import (
    resolve_active_catalog,
)
from brain_research.graph.nodes.persistence_nodes import (
    _route_after_analyze,
    _route_after_evaluation,
    _route_after_expression,
    _route_after_optimize,
    _route_after_policy,
    _route_after_preflight,
    _route_after_promotion,
    _route_after_research,
    _route_after_robustness,
    _route_after_screening_evaluate,
    _route_after_simulation,
    _route_after_static_validate,
)
from brain_research.graph.nodes.persistence_routes import (
    _route_after_manager,
    _route_after_persist,
    _route_after_research_decision,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
)


def _route_after_cartography(state: GraphState) -> str:
    return "persist_memory" if state.get("status") == "BLOCKED" else "planner_agent"


def _route_after_planner(state: GraphState) -> str:
    from brain_research.application.cartography_context import (
        cartography_context_identity,
    )

    current = GraphStateModel.from_state(state)
    if current.status.value == "BLOCKED":
        return "persist_memory"
    if current.cartography_context_hash and current.current_hypothesis is not None:
        expected = cartography_context_identity(
            current.current_hypothesis,
            current.hypothesis_card,
            resolve_active_catalog(current.catalog),
            current.simulation_settings,
            [*current.excluded_field_names, *current.quarantined_fields],
        )
        if expected != current.cartography_context_hash:
            return "data_cartographer_agent"
    return "expression_agent"


_ROUTED_EDGES: list[tuple[str, Callable[[GraphState], str], list[str]]] = [
    ("load_policy", _route_after_policy, ["load_catalog", "browser_simulate"]),
    (
        "research_agent",
        _route_after_research,
        ["research_manager", "persist_memory"],
    ),
    (
        "research_manager",
        _route_after_manager,
        [
            "expression_agent",
            "hypothesis_agent",
            "robustness_agent",
            "submit_preflight",
            "static_validate",
            "persist_memory",
        ],
    ),
    (
        "data_cartographer_agent",
        _route_after_cartography,
        ["persist_memory", "planner_agent"],
    ),
    (
        "planner_agent",
        _route_after_planner,
        ["persist_memory", "expression_agent", "data_cartographer_agent"],
    ),
    (
        "expression_agent",
        _route_after_expression,
        ["static_validate", "persist_memory"],
    ),
    ("static_validate", _route_after_static_validate, ["dedupe", "persist_memory"]),
    (
        "screening_evaluate",
        _route_after_screening_evaluate,
        ["browser_simulate", "persist_memory"],
    ),
    (
        "browser_simulate",
        _route_after_simulation,
        ["evaluate", "reconcile", "persist_memory"],
    ),
    ("evaluate", _route_after_evaluation, ["analyze", "persist_memory"]),
    ("analyze", _route_after_analyze, ["research_decision", "persist_memory"]),
    (
        "research_decision",
        _route_after_research_decision,
        [
            "expression_agent",
            "optimize_agent",
            "robustness_agent",
            "promotion_agent",
            "submit_preflight",
            "static_validate",
            "hypothesis_agent",
            "research_agent",
            "data_cartographer_agent",
            "persist_memory",
        ],
    ),
    (
        "optimize_agent",
        _route_after_optimize,
        ["robustness_agent", "persist_memory"],
    ),
    (
        "robustness_agent",
        _route_after_robustness,
        ["promotion_agent", "persist_memory"],
    ),
    (
        "promotion_agent",
        _route_after_promotion,
        ["submit_preflight", "persist_memory"],
    ),
    (
        "submit_preflight",
        _route_after_preflight,
        ["browser_submit", "persist_memory"],
    ),
    (
        "persist_memory",
        _route_after_persist,
        [
            "static_validate",
            "hypothesis_agent",
            "research_agent",
            "expression_agent",
            "research_decision",
            END,
        ],
    ),
]


AUTONOMOUS_NODE_NAMES: tuple[str, ...] = (
    "load_policy",
    "load_catalog",
    "research_agent",
    "research_manager",
    "hypothesis_agent",
    "data_cartographer_agent",
    "planner_agent",
    "expression_agent",
    "static_validate",
    "dedupe",
    "screening_simulate",
    "screening_evaluate",
    "browser_simulate",
    "evaluate",
    "analyze",
    "research_decision",
    "optimize_agent",
    "robustness_agent",
    "promotion_agent",
    "submit_preflight",
    "browser_submit",
    "reconcile",
    "persist_memory",
)


_FIXED_EDGES: tuple[tuple[str, str], ...] = (
    (START, "load_policy"),
    ("load_catalog", "research_agent"),
    ("hypothesis_agent", "data_cartographer_agent"),
    ("screening_simulate", "screening_evaluate"),
    ("browser_submit", "reconcile"),
    ("reconcile", "persist_memory"),
)
