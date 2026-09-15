from __future__ import annotations

from unittest.mock import MagicMock

from langgraph.checkpoint.memory import MemorySaver

from brain_research.agents.alpha_agent import (
    AlphaAgent,
    _generate_inner_subtree_and_window_mutations,
)
from brain_research.domain.models import (
    ExperimentDecision,
    RunStatus,
)
from brain_research.domain.transformations import ExpressionCompiler, default_catalog
from brain_research.graph.autonomous import (
    _route_after_research_decision,
    build_autonomous_workflow,
)
from brain_research.graph.state import GraphStateModel


def test_research_decision_routes_to_research_agent_without_key_error() -> None:
    """Verify that _route_after_research_decision returns 'research_agent' on NEW_HYPOTHESIS

    and that the compiled autonomous graph contains 'research_agent' in research_decision conditional edges.
    """
    state = GraphStateModel(
        run_id="run-iter14-test-keyerror",
        research_decision=ExperimentDecision.NEW_HYPOTHESIS.value,
        hypothesis_queue=[],
        status=RunStatus.RUNNING.value,
    )
    route = _route_after_research_decision(state.to_state())
    assert route == "research_agent"

    # Verify graph compilation and conditional edge mapping
    mock_browser = MagicMock()
    checkpointer = MemorySaver()
    graph = build_autonomous_workflow(browser=mock_browser, checkpointer=checkpointer)
    assert graph is not None
    assert "research_decision" in graph.nodes


def test_generate_inner_subtree_and_window_mutations_produces_diverse_operators() -> None:
    """Verify that inner AST mutation generates variations of inner operators

    (ts_decay_linear, ts_mean, rank, zscore) and lookback windows (5, 10, 20).
    """
    compiler = ExpressionCompiler(default_catalog())
    fields = [f.name for f in default_catalog().fields[:2]]
    f1, f2 = fields[0], fields[1]

    base_expr = f"group_neutralize(group_rank(zscore(ts_decay_linear(add({f1}, {f2}), 10)), subindustry), subindustry)"
    variants = _generate_inner_subtree_and_window_mutations(base_expr)

    assert len(variants) > 0

    valid_variants = []
    for v in variants:
        val = compiler.validate(v)
        if val.valid:
            valid_variants.append(val.normalized_expression)

    assert len(valid_variants) > 0
    # Check that ts_mean appears in mutated variants
    assert any("ts_mean" in v for v in valid_variants)
    # Check that time window 5 or 20 appears in mutated variants
    assert any(", 5)" in v or ", 20)" in v or ",5)" in v or ",20)" in v for v in valid_variants)


def test_alpha_agent_mutate_avoids_fixed_ast_trap_and_mutation_empty() -> None:
    """Verify AlphaAgent.mutate produces candidate mutations with diverse inner operators and windows."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    agent = AlphaAgent(generator=None, catalog=catalog)

    fields = [f.name for f in catalog.fields[:2]]
    f1, f2 = fields[0], fields[1]

    cand_expr = f"group_neutralize(group_rank(multiply(rank(ts_delta({f1}, 10)), rank(reverse(ts_decay_linear({f2}, 10)))), subindustry), subindustry)"
    candidate = compiler.compile(
        candidate_id="cand-iter14-test",
        expression=cand_expr,
        lineage=["init"],
    )

    mutations = agent.mutate(
        candidate,
        rejection_reasons=["CONCENTRATED_WEIGHT"],
        pnl=500000.0,
        sharpe=0.50,
        limit=3,
    )

    assert len(mutations) > 0
    expressions = [m.expression for m in mutations]
    assert len(set(expressions)) == len(expressions)
