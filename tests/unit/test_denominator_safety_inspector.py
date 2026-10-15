# tests/unit/test_denominator_safety_inspector.py
"""Unit tests for static denominator safety inspection and zero-mutation guarantees."""

from __future__ import annotations

from brain_research.domain.transformations import (
    find_unconstrained_denominators,
    is_denominator_stabilized,
    stabilize_unstable_denominators,
)


def test_find_unconstrained_denominators_detects_raw_divide() -> None:
    """Accurately extracts raw/unprotected denominators from AST."""
    # Unprotected expressions
    expr1 = "divide(close, open)"
    assert find_unconstrained_denominators(expr1) == ["open"]

    expr2 = "divide(sales, assets)"
    assert find_unconstrained_denominators(expr2) == ["assets"]

    expr3 = "close / (high - low)"
    unconstrained3 = find_unconstrained_denominators(expr3)
    assert len(unconstrained3) == 1
    assert (
        "high - low" in unconstrained3[0]
        or "high-low" in unconstrained3[0]
        or "(high - low)" in unconstrained3[0]
    )

    # Nested unprotected divide
    expr4 = "add(divide(close, open), divide(volume, turnover))"
    unconstrained4 = find_unconstrained_denominators(expr4)
    assert "open" in unconstrained4
    assert "turnover" in unconstrained4

    # Explicitly guarded expressions return empty list
    expr_safe1 = "divide(close, add(abs(open), 0.001))"
    assert find_unconstrained_denominators(expr_safe1) == []

    expr_safe2 = "divide(close, max(abs(open), 1e-4))"
    assert find_unconstrained_denominators(expr_safe2) == []

    expr_safe3 = "divide(close, rank(volume))"
    assert find_unconstrained_denominators(expr_safe3) == ["rank(volume)"]

    expr_safe4 = "divide(close, 10)"
    assert find_unconstrained_denominators(expr_safe4) == []


def test_is_denominator_stabilized_recognizes_safe_patterns() -> None:
    """Only explicit nonzero guards establish numerical denominator safety."""
    # Protected patterns
    assert is_denominator_stabilized("add(abs(x), 0.001)") is True
    assert is_denominator_stabilized("max(abs(x), 1e-4)") is True
    assert is_denominator_stabilized("add(x, 0.0001)") is False
    assert is_denominator_stabilized("rank(x)") is False
    assert is_denominator_stabilized("group_rank(x, subindustry)") is False
    assert is_denominator_stabilized("ts_rank(x, 10)") is False
    assert is_denominator_stabilized("ts_zscore(x, 20)") is False
    assert is_denominator_stabilized("group_zscore(x, sector)") is False
    assert is_denominator_stabilized("10") is True
    assert is_denominator_stabilized("100.0") is True

    # Unprotected patterns
    assert is_denominator_stabilized("open") is False
    assert is_denominator_stabilized("assets") is False
    assert is_denominator_stabilized("subtract(high, low)") is False
    assert is_denominator_stabilized("0") is False
    assert is_denominator_stabilized("0.0") is False


def test_stabilize_unstable_denominators_is_passthrough() -> None:
    """Formula sovereignty: stabilize_unstable_denominators does NOT mutate LLM expressions."""
    raw_expr = "divide(sales, assets)"
    res = stabilize_unstable_denominators(raw_expr)
    assert res == raw_expr, "Expression must remain 100% unmutated for LLM sovereignty"

    raw_expr2 = "subtract(group_rank(divide(cashflow, abs(working_capital)), sector), rank(alpha))"
    res2 = stabilize_unstable_denominators(raw_expr2)
    assert res2 == raw_expr2, (
        "Expression must remain 100% unmutated for LLM sovereignty"
    )
