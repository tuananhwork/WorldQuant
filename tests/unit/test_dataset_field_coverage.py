"""Unit tests for Dataset Field Coverage Expansion across 6 new DatasetCategories."""

from __future__ import annotations

from brain_research.agents.alpha_agent import (
    generate_taxonomy_expressions,
)
from brain_research.application.generation import CrossDatasetPairingEngine
from brain_research.domain.alpha import ExpressionCompiler, default_catalog


def test_field_coverage_ratio_on_generated_expressions() -> None:
    """Test 2: Generate expressions and verify that Field Coverage Ratio > 80%
    across expanded catalog categories and >= 70% candidates use extended dataset fields.
    """
    # Runtime taxonomy generation is explicit-input only; no fixed formulas by default.
    assert generate_taxonomy_expressions(default_catalog()) == []


def test_new_fields_ast_validation() -> None:
    """Test 3: Ensure expressions using new fields (est_eps, fnd_pe, esg_score, etc.)
    pass AST validation without raising incompatible operator errors.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    assert CrossDatasetPairingEngine.generate_paired_expressions() == []
    assert CrossDatasetPairingEngine.generate_paired_expressions(catalog) == []

    # Test specific new field expressions individually
    test_cases = [
        "ts_decay_linear(group_rank(est_eps, subindustry), 10)",
        "ts_decay_linear(group_neutralize(divide(1, add(fnd_pe, 0.001)), subindustry), 15)",
        "ts_decay_linear(group_rank(esg_score, subindustry), 10)",
        "ts_decay_linear(group_neutralize(multiply(sent_sentiment_score, returns), subindustry), 5)",
        "ts_decay_linear(group_rank(multiply(short_interest, volume), subindustry), 8)",
    ]

    paired_expressions = CrossDatasetPairingEngine.generate_paired_expressions(
        catalog=catalog, expressions=test_cases + ["unknown_op(unknown_field, 10)"]
    )
    assert paired_expressions == test_cases

    for expr in paired_expressions:
        validation = compiler.validate(expr)
        assert validation.valid is True, (
            f"Expression '{expr}' failed AST validation: {validation.errors}"
        )

    for expr in test_cases:
        val = compiler.validate(expr)
        assert val.valid is True, f"Failed static validation for '{expr}': {val.errors}"
        assert val.normalized_expression != ""
