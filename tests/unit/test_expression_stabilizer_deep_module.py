"""Tests for ExpressionStabilizer deep module (ADR-210, codebase-design)."""

from __future__ import annotations

from brain_research.domain.alpha import default_catalog
from brain_research.domain.ast.stabilizers import (
    ExpressionStabilizer,
    StabilizationResult,
)


def test_expression_stabilizer_empty_and_passthrough():
    stabilizer = ExpressionStabilizer(default_catalog())
    res = stabilizer.stabilize("")
    assert res.expression == ""
    assert res.was_modified is False

    clean_expr = "rank(close)"
    res_clean = stabilizer.stabilize(clean_expr)
    assert res_clean.expression == clean_expr
    assert res_clean.was_modified is False
    assert res_clean.is_valid is True


def test_expression_stabilizer_patches_unconstrained_denominators():
    stabilizer = ExpressionStabilizer(default_catalog())
    raw_div = "divide(close, open)"
    res = stabilizer.stabilize(raw_div)
    assert res.was_modified is True
    assert "add(" in res.expression
    assert "divide(" in res.expression
    assert "safe_denominators" in res.modifications


def test_expression_stabilizer_prunes_nested_group_operators():
    stabilizer = ExpressionStabilizer(default_catalog())
    # ADR-203: group operator depth > 2 must be flattened
    nested_expr = (
        "group_neutralize(group_rank(group_rank(close, sector), subindustry), industry)"
    )
    res = stabilizer.stabilize(nested_expr)
    assert res.was_modified is True
    assert "group_operator_depth_pruning" in res.modifications
    assert res.expression.count("group_rank") < 2


def test_expression_stabilizer_comprehensive_pipeline():
    stabilizer = ExpressionStabilizer(default_catalog())
    # Complex expression with unsafe divide and multiple outer rank wrappers
    complex_expr = "rank(rank(divide(close, open)))"
    res = stabilizer.stabilize(complex_expr)
    assert isinstance(res, StabilizationResult)
    assert res.was_modified is True
    assert "add(" in res.expression
    assert res.is_valid is True
