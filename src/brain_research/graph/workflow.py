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
from brain_research.domain.models_core import (
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.workflow_events import _with_event
from brain_research.graph.workflow_legacy_nodes import (
    _browser_submit,
    _LegacyBrowserSimulateStage,
    _reconcile,
    _submit_preflight,
)

logger = logging.getLogger(__name__)


def next_iteration_id(current_iteration_id: str | None) -> str:
    """Increment iteration ID safely (e.g. 'iteration-1' -> 'iteration-2')."""
    if not current_iteration_id:
        return "iteration-1"
    if (
        "-" in current_iteration_id
        and current_iteration_id.rsplit("-", 1)[-1].isdigit()
    ):
        prefix, num_str = current_iteration_id.rsplit("-", 1)
        return f"{prefix}-{int(num_str) + 1}"
    if current_iteration_id.isdigit():
        return f"iteration-{int(current_iteration_id) + 1}"
    return f"{current_iteration_id}-iter"


def _load_policy(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    policy = current.policy
    result = _with_event(
        current, "load_policy", "POLICY_LOADED", policy_version=policy.version
    )
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
    status = (
        current.status.value
        if current.status.value in terminal_statuses
        else RunStatus.RUNNING.value
    )
    result.update(
        {
            "policy": policy.model_dump(mode="json"),
            "policy_version": policy.version,
            "status": status,
        }
    )
    return result


def _browser_simulate(browser: BrowserAdapter) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        return _LegacyBrowserSimulateStage(browser).run(state)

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


__all__ = ["build_workflow", "next_iteration_id"]


def build_workflow(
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
        cast(Any, traced_graph_node("load_policy", "span")(_load_policy)),
    )
    # LangGraph's current stubs cannot infer the state type through a node
    # factory, although the runtime contract is the same as the direct nodes.
    builder.add_node(
        "browser_simulate",
        cast(
            Any,
            traced_graph_node("browser_simulate", "agent")(_browser_simulate(browser)),
        ),
    )
    builder.add_node(
        "reconcile",
        cast(Any, traced_graph_node("reconcile", "span")(_reconcile)),
    )
    builder.add_node(
        "submit_preflight",
        cast(Any, traced_graph_node("submit_preflight", "span")(_submit_preflight)),
    )
    builder.add_node(
        "browser_submit",
        cast(
            Any,
            traced_graph_node("browser_submit", "agent")(
                _browser_submit(browser, store)
            ),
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
