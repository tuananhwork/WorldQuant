"""Unit tests for operator arity validation and prompt signature enrichment."""

from __future__ import annotations

import pytest

from brain_research.application.generation import _format_prompt_operators
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import CatalogOperator


@pytest.fixture(autouse=True)
def _reset_compiler_cache() -> None:
    ExpressionCompiler.clear_cache()


def test_trade_when_with_two_arguments_fails_with_arity_mismatch() -> None:
    """trade_when requires exactly 3 arguments (trigger, alpha, exit).

    Passing 2 arguments must fail validation with rule_code='ARITY_MISMATCH'.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    # 2 arguments: trigger and alpha, missing exit condition
    validation = compiler.validate("trade_when(greater(returns, 0), close)")
    assert validation.valid is False
    assert len(validation.error_details) > 0

    err = validation.error_details[0]
    assert err.rule_code == "ARITY_MISMATCH"
    assert err.operator == "trade_when"
    assert "trade_when" in err.message and "received 2" in err.message
    assert (
        "trade_when" in err.remediation
        and "Provide exactly 3 argument(s)" in err.remediation
    )


def test_trade_when_with_three_arguments_passes() -> None:
    """trade_when with 3 arguments (trigger, alpha, exit) is valid."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    validation = compiler.validate("trade_when(greater(returns, 0), close, -1)")
    assert validation.valid is True
    assert len(validation.error_details) == 0


def test_trade_when_with_positive_numeric_exit_fails_semantic_validation() -> None:
    """trade_when with positive numeric constant exit condition fails semantic validation."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    validation = compiler.validate("trade_when(greater(returns, 0), close, 20)")
    assert validation.valid is False
    assert any(
        e.rule_code == "SEMANTIC_TRADE_WHEN_INVALID_EXIT"
        for e in validation.error_details
    )
    err = next(
        e
        for e in validation.error_details
        if e.rule_code == "SEMANTIC_TRADE_WHEN_INVALID_EXIT"
    )
    assert (
        "trade_when exit condition received positive numeric constant 20" in err.message
    )
    assert (
        err.remediation
        == "Use -1 for indefinite hold or provide a boolean exit condition (e.g. less(close, open))."
    )


def test_trade_when_with_four_arguments_fails_with_arity_mismatch() -> None:
    """trade_when with 4 arguments exceeds max_args=3."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    validation = compiler.validate("trade_when(greater(returns, 0), close, -1, 5)")
    assert validation.valid is False
    assert len(validation.error_details) > 0
    err = validation.error_details[0]
    assert err.rule_code == "ARITY_MISMATCH"
    assert err.operator == "trade_when"
    assert "trade_when" in err.message and "received 4" in err.message
    assert (
        "trade_when" in err.remediation
        and "Provide exactly 3 argument(s)" in err.remediation
    )


def test_hump_arity_enforcement() -> None:
    """hump accepts 1 or 2 arguments."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    assert compiler.validate("hump(returns)").valid is True
    assert compiler.validate("hump(returns, 0.01)").valid is True

    # 3 arguments should fail
    val = compiler.validate("hump(returns, 0.01, 2)")
    assert val.valid is False
    assert val.error_details[0].rule_code == "ARITY_MISMATCH"
    assert (
        "Operator 'hump' expects 1..2 arguments, but received 3."
        in val.error_details[0].message
    )


def test_bucket_arity_enforcement() -> None:
    """bucket accepts 1 to 4 arguments."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    assert compiler.validate("bucket(returns)").valid is True
    assert compiler.validate("bucket(returns, 5)").valid is True

    # 5 arguments should fail
    val = compiler.validate("bucket(returns, 5, 1, 2, 3)")
    assert val.valid is False
    assert val.error_details[0].rule_code == "ARITY_MISMATCH"
    assert (
        "Operator 'bucket' expects 1..4 arguments, but received 5."
        in val.error_details[0].message
    )


def test_format_prompt_operators_includes_enriched_signatures() -> None:
    """Operator signatures in prompts must be descriptive and follow WQ BRAIN specifications."""
    catalog = default_catalog()

    formatted = _format_prompt_operators(
        catalog,
        ["trade_when", "hump", "bucket", "ts_regression", "if_else"],
    )

    assert "trade_when(trigger, alpha, exit)" in formatted
    assert "hump(x, threshold)" in formatted
    assert "bucket(x, buckets)" in formatted
    assert "ts_regression(y, x, d, lag, rettype)" in formatted
    assert "if_else(condition, true_expr, false_expr)" in formatted


def test_format_prompt_operators_synthesizes_placeholder_when_signature_missing() -> (
    None
):
    """When an operator lacks an explicit signature, synthesize a placeholder from min/max args.

    Never display bare name like 'custom_op'.
    """
    catalog = default_catalog()

    # Custom operators without signature or definition
    custom_ops = [
        CatalogOperator(name="ternary_op", min_args=3, max_args=3, category="Math"),
        CatalogOperator(name="variadic_op", min_args=2, max_args=4, category="Logical"),
        CatalogOperator(
            name="unary_op", min_args=1, max_args=1, category="Time Series"
        ),
        CatalogOperator(name="zero_arg_op", min_args=0, max_args=0, category="Other"),
    ]
    catalog_with_custom = catalog.model_copy(
        update={"operators": list(catalog.operators) + custom_ops}
    )

    formatted = _format_prompt_operators(
        catalog_with_custom,
        ["ternary_op", "variadic_op", "unary_op", "zero_arg_op"],
    )

    assert "ternary_op(arg1, arg2, arg3)" in formatted
    assert "variadic_op(arg1, arg2, arg3, arg4)" in formatted
    assert "unary_op(x)" in formatted or "unary_op(arg1)" in formatted
    assert "zero_arg_op()" in formatted
    assert "ternary_op," not in formatted
    # Check that each operator name is followed by '(' rather than appearing as a bare token
    for op_name in ["ternary_op", "variadic_op", "unary_op", "zero_arg_op"]:
        assert f"{op_name}(" in formatted, f"Expected {op_name}( in formatted text"
