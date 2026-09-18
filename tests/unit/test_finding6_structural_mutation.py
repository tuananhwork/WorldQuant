from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog


def test_mutate_expression_triggers_structural_mutation_on_low_sharpe():
    catalog = default_catalog()
    agent = AlphaAgent(generator=MagicMock(), catalog=catalog)

    weak_expr = "multiply(rank(sales), add(rank(snt_buzz_bfl), rank(eps_revisions)))"
    mutations = agent.mutate_expression(
        weak_expr,
        rejection_reasons=["LOW_SHARPE", "SHARPE_BELOW_HURDLE"],
        limit=5,
    )

    assert len(mutations) > 0
    # Verify that structural AST mutation (operator perturbation or subtree mutation) occurred
    has_structural_change = any(
        m for m in mutations
        if "snt_buzz_bfl" not in m or "sales" not in m or m.startswith("subtract") or m.startswith("divide") or m.startswith("add") or m.startswith("group_zscore")
    )
    assert has_structural_change
