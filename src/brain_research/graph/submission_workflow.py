"""Minimal durable LangGraph workflow with safe external-operation semantics."""

from __future__ import annotations

import logging
from typing import Any, Callable, Literal, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph

from brain_research.adapters.browser import InMemorySubmissionStore
from brain_research.application.contracts import (
    BrowserAdapter,
    SubmissionStore,
)
from brain_research.application.tracing import traced_graph_node
from brain_research.application.tracing_names import NODE_OBSERVATION_TYPES
from brain_research.domain.models_core import (
    ExternalOperationStatus,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.iteration import (
    next_iteration_id,
)
from brain_research.graph.nodes.policy_nodes import (
    _load_policy,
)
from brain_research.graph.nodes.reconcile_node import _reconcile
from brain_research.graph.submission_workflow_nodes import (
    _browser_submit,
    _SubmissionSimulateStage,
    _submit_preflight,
)

logger = logging.getLogger(__name__)


def _browser_simulate(browser: BrowserAdapter) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        return _SubmissionSimulateStage(browser).run(state)

    return node


def _route_after_simulation(
    state: GraphState,
) -> Literal["reconcile", "submit_preflight", "end"]:
    current = GraphStateModel.from_state(state)
    if current.simulation is None:
        return "end"
    if current.simulation.status == ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT:
        return "reconcile"
    if current.simulation.status == ExternalOperationStatus.SUCCEEDED:
        return "submit_preflight"
    return "end"


def _route_after_preflight(state: GraphState) -> Literal["browser_submit", "end"]:
    return "browser_submit" if state.get("submission_request") is not None else "end"


__all__ = ["build_submission_workflow", "next_iteration_id"]


def build_submission_workflow(
    *,
    browser: BrowserAdapter,
    checkpointer: BaseCheckpointSaver[Any],
    submission_store: SubmissionStore | None = None,
    interrupt_after: list[str] | None = None,
) -> Any:
    """Build the graph with injectable adapters and durable checkpointing."""

    store = submission_store or InMemorySubmissionStore()
    builder: StateGraph[GraphState] = StateGraph(GraphState)
    builder.add_node(
        "load_policy",
        cast(
            Any,
            traced_graph_node("load_policy", NODE_OBSERVATION_TYPES["load_policy"])(
                _load_policy
            ),
        ),
    )
    # LangGraph's current stubs cannot infer the state type through a node
    # factory, although the runtime contract is the same as the direct nodes.
    builder.add_node(
        "browser_simulate",
        cast(
            Any,
            traced_graph_node(
                "browser_simulate", NODE_OBSERVATION_TYPES["browser_simulate"]
            )(_browser_simulate(browser)),
        ),
    )
    builder.add_node(
        "reconcile",
        cast(
            Any,
            traced_graph_node("reconcile", NODE_OBSERVATION_TYPES["reconcile"])(
                _reconcile
            ),
        ),
    )
    builder.add_node(
        "submit_preflight",
        cast(
            Any,
            traced_graph_node(
                "submit_preflight", NODE_OBSERVATION_TYPES["submit_preflight"]
            )(_submit_preflight),
        ),
    )
    builder.add_node(
        "browser_submit",
        cast(
            Any,
            traced_graph_node(
                "browser_submit", NODE_OBSERVATION_TYPES["browser_submit"]
            )(_browser_submit(browser, store)),
        ),
    )
    builder.add_edge(START, "load_policy")
    builder.add_edge("load_policy", "browser_simulate")
    builder.add_conditional_edges(
        "browser_simulate",
        _route_after_simulation,
        {"reconcile": "reconcile", "submit_preflight": "submit_preflight", "end": END},
    )
    builder.add_edge("reconcile", END)
    builder.add_conditional_edges(
        "submit_preflight",
        _route_after_preflight,
        {"browser_submit": "browser_submit", "end": END},
    )
    builder.add_edge("browser_submit", "reconcile")
    return builder.compile(checkpointer=checkpointer, interrupt_after=interrupt_after)
