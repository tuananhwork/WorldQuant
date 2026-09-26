"""Unit tests for AST depth and operator family analysis utilities."""

from brain_research.domain.transformations import (
    contains_operator_family,
    get_ast_depth,
)


def test_get_ast_depth_leaf_nodes() -> None:
    """Verify depth of field or number leaf nodes is 1."""
    assert get_ast_depth("close") == 1
    assert get_ast_depth("volume") == 1
    assert get_ast_depth("10") == 1
    assert get_ast_depth("") == 0


def test_get_ast_depth_expressions() -> None:
    """Verify depth calculation on nested expressions."""
    # rank(close): depth 2
    assert get_ast_depth("rank(close)") == 2

    # ts_decay_linear(rank(close), 10): depth 3
    assert get_ast_depth("ts_decay_linear(rank(close), 10)") == 3

    # group_neutralize(ts_decay_linear(rank(close), 10), subindustry): depth 4
    assert (
        get_ast_depth("group_neutralize(ts_decay_linear(rank(close), 10), subindustry)")
        == 4
    )

    # Binary op: rank(close) + volume: depth 3
    assert get_ast_depth("rank(close) + volume") == 3


def test_contains_operator_family() -> None:
    """Verify detection of operator families in expressions."""
    smoothing = {"ts_decay_linear", "ts_mean", "ts_decay_exp_window"}
    groups = {"group_neutralize", "group_zscore", "group_scale", "group_rank"}

    expr1 = "ts_decay_linear(rank(close), 10)"
    assert contains_operator_family(expr1, smoothing) is True
    assert contains_operator_family(expr1, groups) is False

    expr2 = "group_neutralize(rank(close), subindustry)"
    assert contains_operator_family(expr2, smoothing) is False
    assert contains_operator_family(expr2, groups) is True

    expr3 = "rank(close)"
    assert contains_operator_family(expr3, smoothing) is False
    assert contains_operator_family(expr3, groups) is False

    # Edge cases
    assert contains_operator_family("", smoothing) is False
    assert contains_operator_family("close", set()) is False
