# tests/unit/test_ast_compiler_sovereignty.py
"""Unit tests for AST compiler integrity, formula sovereignty, and operator semantics."""

from __future__ import annotations

import pytest

from brain_research.application.ast_validator import (
    validate_densify_units,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog


@pytest.fixture
def compiler() -> ExpressionCompiler:
    return ExpressionCompiler(default_catalog())


def test_matrix_minus_scalar_allowed(compiler: ExpressionCompiler) -> None:
    """close - 10, subtract(close, 10), volume - 1000 should be valid with matrix unit preserved."""
    v1 = compiler.validate("close - 10")
    assert v1.valid is True, f"Failed with errors: {v1.errors}"
    assert v1.unit == "price"

    v2 = compiler.validate("subtract(close, 10)")
    assert v2.valid is True, f"Failed with errors: {v2.errors}"
    assert v2.unit == "price"

    v3 = compiler.validate("volume - 1000")
    assert v3.valid is True, f"Failed with errors: {v3.errors}"
    assert v3.unit == "volume"

    v4 = compiler.validate("close + 5.5")
    assert v4.valid is True, f"Failed with errors: {v4.errors}"
    assert v4.unit == "price"

    v5 = compiler.validate("add(5.5, close)")
    assert v5.valid is True, f"Failed with errors: {v5.errors}"
    assert v5.unit == "price"


def test_bucket_output_unit_is_group(compiler: ExpressionCompiler) -> None:
    """bucket operator returns unit 'Group'."""
    v = compiler.validate("bucket(rank(close), 5)")
    assert v.valid is True, f"Failed with errors: {v.errors}"
    assert v.unit == "Group"


def test_densify_accepts_bucket_output(compiler: ExpressionCompiler) -> None:
    """densify(bucket(rank(close), 5)) reaches valid=True."""
    expr = "densify(bucket(rank(close), 5))"
    v = compiler.validate(expr)
    assert v.valid is True, f"Failed with errors: {v.errors}"
    assert v.unit == "Group"

    # Also test validate_densify_units directly
    valid, err = validate_densify_units("bucket(rank(close), 5)")
    assert valid is True, f"Expected valid densify operand, got error: {err}"


def test_bucket_string_and_bool_parameters(compiler: ExpressionCompiler) -> None:
    """bucket(x, \"0, 1, 0.1\") and bucket(x, 5, false, false) parse successfully."""
    v1 = compiler.validate('bucket(rank(close), "0, 1, 0.1")')
    assert v1.valid is True, f"Failed with errors: {v1.errors}"

    v2 = compiler.validate("bucket(rank(close), 5, false, false)")
    assert v2.valid is True, f"Failed with errors: {v2.errors}"


def test_static_divide_by_zero_rejected(compiler: ExpressionCompiler) -> None:
    """divide(close, 0) and close / 0 must be rejected with STATIC_DIVISION_BY_ZERO."""
    v1 = compiler.validate("divide(close, 0)")
    assert v1.valid is False
    assert any(
        "STATIC_DIVISION_BY_ZERO" in err or "division by zero" in err.lower()
        for err in v1.errors
    )

    v2 = compiler.validate("divide(close, 0.0)")
    assert v2.valid is False
    assert any(
        "STATIC_DIVISION_BY_ZERO" in err or "division by zero" in err.lower()
        for err in v2.errors
    )

    v3 = compiler.validate("close / 0")
    assert v3.valid is False
    assert any(
        "STATIC_DIVISION_BY_ZERO" in err or "division by zero" in err.lower()
        for err in v3.errors
    )


def test_winsorize_and_scale_arity_enforcement(compiler: ExpressionCompiler) -> None:
    """winsorize(x, 3) and scale(x, 1) throw ARITY_MISMATCH, not silently stripped."""
    v1 = compiler.validate("winsorize(close, 3)")
    assert v1.valid is False
    assert any("ARITY_MISMATCH" in err for err in v1.errors)
    assert any("clip(x, low, high)" in err.remediation for err in v1.error_details)

    v2 = compiler.validate("scale(close, 1)")
    assert v2.valid is False
    assert any("ARITY_MISMATCH" in err for err in v2.errors)

    # Valid 1-argument calls must still succeed
    v3 = compiler.validate("winsorize(close)")
    assert v3.valid is True

    v4 = compiler.validate("scale(close)")
    assert v4.valid is True


def test_active_catalog_winsorize_and_scale_single_arity() -> None:
    """Active catalog snapshot must enforce 1 argument for winsorize and scale, matching WQB runtime."""
    from brain_research.domain.alpha import resolve_active_catalog

    cat = resolve_active_catalog()
    assert "winsorize" in cat.operator_map
    w_op = cat.operator_map["winsorize"]
    assert w_op.min_args == 1
    assert w_op.max_args == 1
    assert w_op.signature == "winsorize(x)"

    assert "scale" in cat.operator_map
    s_op = cat.operator_map["scale"]
    assert s_op.min_args == 1
    assert s_op.max_args == 1
    assert s_op.signature == "scale(x)"

    active_compiler = ExpressionCompiler(cat)
    v1 = active_compiler.validate("winsorize(close, 3)")
    assert v1.valid is False
    assert any("ARITY_MISMATCH" in err for err in v1.errors)

    v2 = active_compiler.validate("winsorize(close)")
    assert v2.valid is True

    v3 = active_compiler.validate("scale(close, 1)")
    assert v3.valid is False
    assert any("ARITY_MISMATCH" in err for err in v3.errors)

    v4 = active_compiler.validate("scale(close)")
    assert v4.valid is True


def test_ast_depth_limit_is_10(compiler: ExpressionCompiler) -> None:
    """Expressions with depth 9 or 10 are valid, not capped by local 6 or 8 limits."""
    # Construct an expression of depth 9:
    # d1: close
    # d2: rank(close)
    # d3: ts_rank(d2, 10)
    # d4: ts_decay_linear(d3, 5)
    # d5: zscore(d4)
    # d6: sign(d5)
    # d7: abs(d6)
    # d8: ts_min(d7, 10)
    # d9: rank(d8)
    expr_depth_9 = "rank(ts_min(abs(sign(zscore(ts_decay_linear(ts_rank(rank(close), 10), 5)))), 10))"
    v = compiler.validate(expr_depth_9)
    assert v.valid is True, f"Failed with errors: {v.errors}"
    assert v.depth <= 10


def test_sanitize_ast_root_wrappers_overrides_winsorize_and_scale():
    """Verify sanitize_ast_root_wrappers strips extra arguments from winsorize and scale for simulation safety."""
    from brain_research.domain.transformations import sanitize_ast_root_wrappers

    clean1, _ = sanitize_ast_root_wrappers("winsorize(close, 3)")
    assert clean1 == "winsorize(close)"

    clean2, _ = sanitize_ast_root_wrappers("scale(close, 1)")
    assert clean2 == "scale(close)"

    clean3, _ = sanitize_ast_root_wrappers(
        "group_neutralize(winsorize(add(close, open), 3), sector)"
    )
    assert clean3 == "group_neutralize(winsorize(add(close, open)), sector)"
