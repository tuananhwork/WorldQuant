"""Unit tests for audit run 2 remediation fixes (2026-09-13).

Covers:
1. ExpressionCompiler static validation of constant scalar lookback arguments.
2. ASTGeneticEngine operator perturbation scalar lookback guards.
"""

import pytest

from brain_research.domain.alpha import default_catalog, ExpressionCompiler
from brain_research.domain.transformations import ASTGeneticEngine


def test_expression_compiler_rejects_non_scalar_lookback():
    """Verify ExpressionCompiler rejects matrix expressions as lookback window arguments."""
    compiler = ExpressionCompiler(default_catalog())
    
    # invalid: last_diff_value with matrix argument 2
    val1 = compiler.validate("last_diff_value(close, rank(adv20))")
    assert not val1.valid
    assert any("lookback" in err.lower() or "constant" in err.lower() or "scalar" in err.lower() for err in val1.errors)

    # invalid: hump with matrix argument 2
    val2 = compiler.validate("hump(close, rank(adv20))")
    assert not val2.valid
    assert any("lookback" in err.lower() or "constant" in err.lower() or "scalar" in err.lower() for err in val2.errors)

    # valid: last_diff_value with constant lookback
    val3 = compiler.validate("last_diff_value(close, 10)")
    assert val3.valid


def test_operator_perturbation_does_not_substitute_scalar_lookback_op_on_matrix_args():
    """Verify operator_perturbation does not introduce last_diff_value(x, y) or hump(x, y) for add(x, y) where y is a matrix."""
    engine = ASTGeneticEngine(default_catalog())
    expr = "add(close, rank(adv20))"
    variants = engine.operator_perturbation(expr)
    
    forbidden_2arg_exprs = {"last_diff_value(close,rank(adv20))", "hump(close,rank(adv20))", "last_diff_value(close, rank(adv20))", "hump(close, rank(adv20))"}
    for var in variants:
        for f_expr in forbidden_2arg_exprs:
            assert f_expr not in var, f"Forbidden 2-arg matrix lookback expression '{f_expr}' found in perturbed variants: {var}"
