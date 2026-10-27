"""Full contract-first LangGraph pipeline used by the autonomous worker."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import StateGraph

from brain_research.adapters.browser import (
    InMemorySubmissionStore,
)
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.contracts import (
    BrowserAdapter,
    SubmissionStore,
)
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.application.manager import (
    ResearchManager,
)
from brain_research.application.optimizer import (
    AlphaOptimizerEngine,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
)
from brain_research.application.portfolio import (
    PortfolioIntelligence,
)
from brain_research.application.promotion import PromotionService
from brain_research.application.robustness import RobustnessService
from brain_research.application.tracing import (
    traced_graph_node,
)
from brain_research.domain.alpha import (
    resolve_active_catalog,
)
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.evaluation import (
    ScreeningEvaluationPolicy,
)
from brain_research.domain.models_research import (
    ResearchPacket,
)
from brain_research.domain.run_state import (
    GraphState,
)
from brain_research.graph.autonomous_edges import (
    _FIXED_EDGES,
    _ROUTED_EDGES,
    AUTONOMOUS_NODE_NAMES,
)
from brain_research.graph.nodes.common import (
    DuplicateCheck,
    PersistCallback,
    ResearchProvider,
)
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.decision_promotion import (
    _browser_submit,
    _make_submit_preflight_node,
    _optimize_agent,
    _promotion_agent,
    _robustness_agent,
)
from brain_research.graph.nodes.evaluation_nodes import (
    _analyze_node,
    _evaluate,
    _screening_evaluate,
)
from brain_research.graph.nodes.expression_nodes import (
    _dedupe,
    _expression_agent,
    _static_validate,
)
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.graph.nodes.persistence_nodes import (
    _persist_memory,
    _route_after_dedupe,
)
from brain_research.graph.nodes.planning_nodes import _planner_agent
from brain_research.graph.nodes.policy_nodes import _load_policy
from brain_research.graph.nodes.reconcile_node import _reconcile
from brain_research.graph.nodes.research_nodes import (
    _load_catalog,
    _research_agent,
    _research_manager,
)
from brain_research.graph.nodes.simulation_nodes import (
    _browser_simulate,
    _screening_simulate,
)


def _optimize_node(
    browser: BrowserAdapter,
    optimizer_engine: AlphaOptimizerEngine | None,
    catalog: BrainCatalog,
    alpha_agent: AlphaAgent | None,
) -> Callable[[GraphState], GraphState]:
    """Bind the optimizer node to the alpha agent's modeler when available."""
    return _optimize_agent(
        browser,
        optimizer_engine,
        catalog,
        modeler=getattr(alpha_agent, "modeler", None) if alpha_agent else None,
        alpha_agent=alpha_agent,
    )


def build_autonomous_workflow(
    *,
    browser: BrowserAdapter,
    checkpointer: BaseCheckpointSaver[Any],
    submission_store: SubmissionStore | None = None,
    catalog: BrainCatalog | None = None,
    seed_packet: ResearchPacket | None = None,
    research_provider: ResearchProvider | None = None,
    generator: AlphaGenerator | None = None,
    research_agent: ResearchAgent | None = None,
    alpha_agent: AlphaAgent | None = None,
    evaluation_agent: EvaluationAgent | None = None,
    duplicate_check: DuplicateCheck | None = None,
    persist: PersistCallback | None = None,
    research_planner: ResearchPlanner | None = None,
    experiment_planner: ExperimentPlanner | None = None,
    research_manager: ResearchManager | None = None,
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
    robustness_service: RobustnessService | None = None,
    optimizer_engine: AlphaOptimizerEngine | None = None,
    enable_screening: bool = False,
    screening_policy: ScreeningEvaluationPolicy | None = None,
    llm_client: Any | None = None,
) -> Any:
    """Compile the complete closed-loop autonomous alpha research workflow."""
    store = submission_store or InMemorySubmissionStore()
    selected_catalog = resolve_active_catalog(catalog)
    active_exp_planner = experiment_planner or ExperimentPlanner(
        catalog=selected_catalog
    )
    from brain_research.graph.nodes.cartography_nodes import _data_cartographer_agent

    builder: StateGraph[GraphState] = StateGraph(GraphState)
    node_specs: list[tuple[str, str, Callable[[GraphState], GraphState]]] = [
        ("load_policy", "span", _load_policy),
        ("load_catalog", "span", _load_catalog(selected_catalog)),
        (
            "research_agent",
            "agent",
            _research_agent(research_provider, seed_packet, research_agent),
        ),
        ("research_manager", "agent", _research_manager(research_manager)),
        (
            "hypothesis_agent",
            "agent",
            lambda s: _hypothesis_agent(s, llm_client=llm_client),
        ),
        (
            "data_cartographer_agent",
            "agent",
            lambda s: _data_cartographer_agent(llm_client=llm_client)(s),
        ),
        ("planner_agent", "agent", _planner_agent(active_exp_planner)),
        ("expression_agent", "agent", _expression_agent(generator, alpha_agent)),
        ("static_validate", "span", _static_validate),
        ("dedupe", "span", _dedupe(duplicate_check, persist=persist)),
        ("screening_simulate", "agent", _screening_simulate(browser)),
        ("screening_evaluate", "agent", _screening_evaluate(screening_policy)),
        ("browser_simulate", "agent", _browser_simulate(browser)),
        (
            "evaluate",
            "agent",
            lambda state: _evaluate(state, evaluation_agent, browser=browser),
        ),
        ("analyze", "agent", _analyze_node(generator)),
        (
            "research_decision",
            "agent",
            lambda state: _research_decision(
                state, alpha_agent=alpha_agent, planner=active_exp_planner
            ),
        ),
        (
            "optimize_agent",
            "agent",
            _optimize_node(browser, optimizer_engine, selected_catalog, alpha_agent),
        ),
        (
            "robustness_agent",
            "agent",
            _robustness_agent(browser, robustness_service, selected_catalog),
        ),
        (
            "promotion_agent",
            "agent",
            _promotion_agent(portfolio_intelligence, promotion_service, store),
        ),
        ("submit_preflight", "span", _make_submit_preflight_node(store, browser)),
        ("browser_submit", "agent", _browser_submit(browser, store)),
        ("reconcile", "span", _reconcile),
        ("persist_memory", "span", _persist_memory(persist)),
    ]
    assert tuple(n for n, _, _ in node_specs) == AUTONOMOUS_NODE_NAMES
    for name, kind, node in node_specs:
        builder.add_node(name, cast(Any, traced_graph_node(name, kind)(node)))

    _wire_edges(builder, enable_screening=enable_screening)
    return builder.compile(checkpointer=checkpointer)


_DEDUPE_TARGETS = ("screening_simulate", "browser_simulate", "persist_memory")


def autonomous_topology() -> tuple[tuple[str, ...], list[tuple[str, str, bool]]]:
    """Node names and ``(source, target, conditional)`` edges of the autonomous graph."""
    edges: list[tuple[str, str, bool]] = [(a, b, False) for a, b in _FIXED_EDGES]
    edges.extend(("dedupe", target, True) for target in _DEDUPE_TARGETS)
    for source, _router, targets in _ROUTED_EDGES:
        edges.extend((source, target, True) for target in targets)
    return AUTONOMOUS_NODE_NAMES, edges


def _wire_edges(builder: StateGraph[GraphState], *, enable_screening: bool) -> None:
    """Connect the autonomous graph: fixed edges first, then routed edges."""
    for source, target in _FIXED_EDGES:
        builder.add_edge(source, target)

    builder.add_conditional_edges(
        "dedupe",
        lambda state: _route_after_dedupe(state, force_screening=enable_screening),
        {target: target for target in _DEDUPE_TARGETS},
    )
    for source, router, targets in _ROUTED_EDGES:
        builder.add_conditional_edges(
            source, router, {target: target for target in targets}
        )
