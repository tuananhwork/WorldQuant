"""Unit tests for Anti-Bloat & AST Depth Guard in AlphaAgent.mutate_expression."""

import pytest

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.transformations import get_ast_depth


@pytest.fixture
def alpha_agent() -> AlphaAgent:
    catalog = default_catalog()
    return AlphaAgent(
        generator=AlphaGenerator(
            client=OpenAICompatibleClient(Settings(llm_api_key="dummy")),
            catalog=catalog,
        ),
        catalog=catalog,
    )


def test_mutate_expression_prevents_outer_bloat_on_already_smoothed_and_grouped(
    alpha_agent: AlphaAgent,
) -> None:
    """Verify that an expression already containing smoothing and group operators

    is not wrapped with redundant duplicate outer smoothing/group layers.
    """
    expr = "group_neutralize(ts_decay_linear(rank(close), 10), subindustry)"
    orig_depth = get_ast_depth(expr)
    assert orig_depth == 4

    # 1. Test HIGH_TURNOVER mutation
    mutations_to = alpha_agent.mutate_expression(
        expr,
        rejection_reasons=["HIGH_TURNOVER"],
        limit=5,
    )
    for m in mutations_to:
        # Must not wrap outer ts_decay_linear or group_neutralize around the whole expression
        assert not m.startswith("ts_decay_linear(group_neutralize(")
        assert not m.startswith("group_neutralize(ts_decay_linear(group_neutralize(")
        # AST depth must not exceed 4
        assert get_ast_depth(m) <= 4

    # 2. Test LOW_FITNESS mutation
    mutations_fit = alpha_agent.mutate_expression(
        expr,
        rejection_reasons=["LOW_FITNESS"],
        limit=5,
    )
    for m in mutations_fit:
        assert not m.startswith("group_neutralize(group_neutralize(")
        assert get_ast_depth(m) <= 4

    # 3. Test Combined HIGH_TURNOVER + LOW_FITNESS
    mutations_both = alpha_agent.mutate_expression(
        expr,
        rejection_reasons=["HIGH_TURNOVER", "LOW_FITNESS"],
        limit=5,
    )
    for m in mutations_both:
        assert not m.startswith("ts_decay_linear(group_neutralize(divide(")
        assert get_ast_depth(m) <= 4


def test_mutate_expression_still_smooths_simple_expression(
    alpha_agent: AlphaAgent,
) -> None:
    """Verify backward compatibility: simple unsmoothed expressions (depth 2)

    are properly smoothed when encountering HIGH_TURNOVER.
    """
    expr = "rank(close)"
    assert get_ast_depth(expr) == 2

    mutations = alpha_agent.mutate_expression(
        expr,
        rejection_reasons=["HIGH_TURNOVER"],
        limit=3,
    )
    assert len(mutations) > 0
    assert any("ts_decay_linear" in m or "ts_mean" in m for m in mutations)


def test_deep_expression_keeps_depth_preserving_operator_mutations(
    alpha_agent: AlphaAgent,
) -> None:
    """Composed parents must not lose all mutations to the anti-bloat guard."""
    expr = "group_neutralize(ts_decay_linear(group_rank(close, subindustry), 5), subindustry)"
    mutations = alpha_agent.mutate_expression(
        expr,
        rejection_reasons=["LOW_SHARPE", "HIGH_TURNOVER"],
        limit=3,
    )

    assert mutations
    assert all(get_ast_depth(mutation) <= get_ast_depth(expr) for mutation in mutations)
    assert all(alpha_agent.compiler.validate(mutation).valid for mutation in mutations)
