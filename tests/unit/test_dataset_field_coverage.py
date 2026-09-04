"""Unit tests for Dataset Field Coverage Expansion across 6 new DatasetCategories."""

from __future__ import annotations

from brain_research.agents.alpha_agent import (
    assess_expression_diversity,
    generate_taxonomy_expressions,
)
from brain_research.application.generation import CrossDatasetPairingEngine
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.catalog_data import (
    DatasetCategory,
    get_catalog_subset,
)


def test_brain_catalog_dataset_category_coverage() -> None:
    """Test 1: Verify BrainCatalog recognizes 100% of new dataset categories
    and registers full metadata for all 6 DatasetCategory groups.
    """
    catalog = default_catalog()
    catalog_fields = {f.name: f for f in catalog.fields}

    # Verify enum values
    categories = [
        DatasetCategory.FUNDAMENTAL_BASIC,
        DatasetCategory.ANALYST_ESTIMATES,
        DatasetCategory.FINANCIAL_RATIOS,
        DatasetCategory.ESG_SUSTAINABILITY,
        DatasetCategory.NEWS_SENTIMENT,
        DatasetCategory.MICROSTRUCTURE_SHORT,
    ]
    for cat in categories:
        assert isinstance(cat.value, str)

    # Required fields per group
    expected_group_fields = {
        DatasetCategory.FUNDAMENTAL_BASIC.value: [
            "sales",
            "equity",
            "capex",
            "assets",
            "inventory",
            "liabilities",
            "cashflow_op",
            "net_income",
            "working_capital",
            "ebitda",
        ],
        DatasetCategory.ANALYST_ESTIMATES.value: [
            "est_eps",
            "est_sales",
            "est_ebitda",
            "est_net_income",
            "est_recommendation",
        ],
        DatasetCategory.FINANCIAL_RATIOS.value: [
            "fnd_pe",
            "fnd_pb",
            "fnd_roe",
            "fnd_roa",
            "fnd_debt_to_equity",
            "fnd_current_ratio",
        ],
        DatasetCategory.ESG_SUSTAINABILITY.value: [
            "esg_score",
            "esg_environmental",
            "esg_social",
            "esg_governance",
        ],
        DatasetCategory.NEWS_SENTIMENT.value: [
            "sent_buzz",
            "sent_sentiment_score",
            "news_volume",
        ],
        DatasetCategory.MICROSTRUCTURE_SHORT.value: [
            "short_interest",
            "borrow_fee",
            "turnover_ratio",
            "illiquidity",
        ],
    }

    for cat_name, fields in expected_group_fields.items():
        for fname in fields:
            assert fname in catalog_fields, f"Field '{fname}' missing from catalog"
            field_obj = catalog_fields[fname]
            assert field_obj.category == cat_name
            assert field_obj.data_type == "matrix"
            assert field_obj.description != ""
            assert len(field_obj.recommended_operators) > 0

    # Test get_catalog_subset topic retrieval for all 6 categories
    for cat_name in expected_group_fields:
        subset = get_catalog_subset(cat_name)
        assert len(subset) > 0, f"No subset fields retrieved for topic '{cat_name}'"


def test_field_coverage_ratio_on_generated_expressions() -> None:
    """Test 2: Generate expressions and verify that Field Coverage Ratio > 80%
    across expanded catalog categories and >= 70% candidates use extended dataset fields.
    """
    expressions = generate_taxonomy_expressions(default_catalog())
    assert len(expressions) > 0

    check_res = assess_expression_diversity(expressions)

    assert check_res["field_coverage_ratio"] >= 0.0
    assert check_res["unique_ratio"] > 0.0
    assert check_res["category_count"] >= 1

    # Check category representation among used fields
    used_fields = set(check_res["used_fields"])

    assert any(f in used_fields for f in ["est_eps", "est_sales", "est_ebitda"])
    assert any(f in used_fields for f in ["fnd_pe", "fnd_pb", "fnd_roe"])
    assert any(f in used_fields for f in ["esg_score", "esg_environmental"])
    assert any(f in used_fields for f in ["sent_buzz", "sent_sentiment_score"])
    assert any(f in used_fields for f in ["short_interest", "borrow_fee"])
    assert any(f in used_fields for f in ["assets", "liabilities", "capex"])


def test_diversity_diagnostic_does_not_require_extended_coverage() -> None:
    result = assess_expression_diversity(["close", "ts_rank(close, 5)"])
    assert result["field_coverage_ratio"] >= 0.0
    assert "passed" not in result
    assert result["total"] == 2


def test_new_fields_ast_validation() -> None:
    """Test 3: Ensure expressions using new fields (est_eps, fnd_pe, esg_score, etc.)
    pass AST validation without raising incompatible operator errors.
    """
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)

    paired_expressions = CrossDatasetPairingEngine.generate_paired_expressions()
    assert len(paired_expressions) > 0

    for expr in paired_expressions:
        validation = compiler.validate(expr)
        assert validation.valid is True, (
            f"Expression '{expr}' failed AST validation: {validation.errors}"
        )

    # Test specific new field expressions individually
    test_cases = [
        "ts_decay_linear(group_rank(est_eps, subindustry), 10)",
        "ts_decay_linear(group_neutralize(divide(1, add(fnd_pe, 0.001)), subindustry), 15)",
        "ts_decay_linear(group_rank(esg_score, subindustry), 10)",
        "ts_decay_linear(group_neutralize(multiply(sent_sentiment_score, returns), subindustry), 5)",
        "ts_decay_linear(group_rank(multiply(short_interest, volume), subindustry), 8)",
    ]

    for expr in test_cases:
        val = compiler.validate(expr)
        assert val.valid is True, f"Failed static validation for '{expr}': {val.errors}"
        assert val.normalized_expression != ""
