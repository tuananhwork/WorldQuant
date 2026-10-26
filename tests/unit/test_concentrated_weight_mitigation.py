"""Tests for CONCENTRATED_WEIGHT mitigation via anti-concentration rank shielding (ADR-204)."""

from brain_research.domain.ast.stabilizers_quantiles import (
    ensure_anti_concentration_bounds,
)


def test_ensure_anti_concentration_bounds_wraps_raw_quotient() -> None:
    """Verify that ensure_anti_concentration_bounds wraps raw continuous division quotients

    under group_neutralize with rank() to eliminate CONCENTRATED_WEIGHT violations.
    """
    raw_expr = "group_neutralize(divide(subtract(anl4_afv4_eps_mean, ts_decay_linear(anl4_afv4_eps_mean, 10)), close), subindustry)"
    protected_expr = ensure_anti_concentration_bounds(raw_expr)

    assert "rank(divide(" in protected_expr
    assert protected_expr.startswith("group_neutralize(rank(divide(")


def test_ensure_anti_concentration_bounds_wraps_raw_decayed_zscore() -> None:
    """Verify that ensure_anti_concentration_bounds wraps raw continuous zscore difference

    inside ts_decay_linear under group_neutralize with rank().
    """
    raw_expr = (
        "group_neutralize("
        "ts_decay_linear("
        "divide(subtract(ts_zscore(returns, 20), ts_zscore(close, 20)), close), "
        "5), "
        "subindustry)"
    )
    protected_expr = ensure_anti_concentration_bounds(raw_expr)

    assert "rank(divide(" in protected_expr


def test_ensure_anti_concentration_bounds_leaves_already_ranked_intact() -> None:
    """Verify that expressions already containing rank() or group_rank() are not double-ranked."""
    ranked_expr = (
        "group_neutralize("
        "ts_decay_linear("
        "subtract(rank(divide(volume, adv20)), rank(close)), "
        "3), "
        "subindustry)"
    )
    protected_expr = ensure_anti_concentration_bounds(ranked_expr)
    assert "rank(rank(" not in protected_expr
    assert protected_expr == ranked_expr
