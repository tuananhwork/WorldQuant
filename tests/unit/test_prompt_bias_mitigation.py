"""Unit tests for prompt bias mitigation, metadata enrichment, and unconstrained exploration.

Verifies AC-1 through AC-5 from docs/plans/worldquant-brain-prompt-bias-mitigation.md.
"""

from __future__ import annotations

from brain_research.adapters.direct_api import _field_specs
from brain_research.application.context_compiler import (
    build_dynamic_exploration_guidance,
    compress_correlation_feedback,
)
from brain_research.application.generation import (
    _format_prompt_fields,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.catalog_inference import infer_field_metadata
from brain_research.domain.memory_semantic import extract_expression_fields

# ============================================================================
# 1. AC-1: Field Metadata Heuristic Inference & Clean Prompt Formatting
# ============================================================================


def test_infer_field_metadata_heuristics() -> None:
    """infer_field_metadata must accurately infer category, data_type, and description from bare tokens."""
    # Fundamental keywords
    cat, dtype, desc = infer_field_metadata("capital_expenditure_reported_value")
    assert cat == "FUNDAMENTAL_BASIC"
    assert dtype == "matrix"
    assert "capital expenditure" in desc.lower()

    cat, dtype, desc = infer_field_metadata("debt_basis_spread_variable_rate")
    assert cat in ("FUNDAMENTAL_BASIC", "FINANCIAL_RATIOS")
    assert dtype == "matrix"

    # Financial ratios
    cat, dtype, desc = infer_field_metadata("fscore_bfl_profitability")
    assert cat == "FINANCIAL_RATIOS"
    assert dtype == "matrix"
    assert "profitability" in desc.lower()

    cat, dtype, desc = infer_field_metadata("cashflow_efficiency_rank_derivative")
    assert cat == "FINANCIAL_RATIOS"
    assert dtype == "matrix"

    # Options & Volatility
    cat, dtype, desc = infer_field_metadata("implied_volatility_call_30")
    assert cat == "OPTIONS"
    assert dtype == "matrix"

    # Analyst estimates
    cat, dtype, desc = infer_field_metadata("eps_estimate_q1")
    assert cat == "ANALYST_ESTIMATES"
    assert dtype == "matrix"

    # Price / Volume
    cat, dtype, desc = infer_field_metadata("intraday_high_price")
    assert cat == "PRICE_VOLUME"
    assert dtype == "matrix"

    # Classification
    cat, dtype, desc = infer_field_metadata("subindustry")
    assert cat == "CLASSIFICATION"
    assert dtype == "group"


def test_field_specs_enriches_bare_names_without_unknown() -> None:
    """_field_specs must never emit category='unknown' or data_type='unknown' for bare field names."""
    bare_items = [
        {"id": "capital_expenditure_amount"},
        {"id": "fscore_quality"},
        {"id": "implied_volatility_30"},
        {"id": "exchange"},
    ]
    specs = _field_specs(bare_items)
    for s in specs:
        assert s.category.lower() != "unknown"
        assert s.data_type.lower() != "unknown"
        assert bool(s.description.strip())


def test_format_prompt_fields_eliminates_unknown_label() -> None:
    """_format_prompt_fields must never print '[unknown]' and must organize by valid categories."""
    catalog = default_catalog()
    fields = [
        "fscore_profitability",
        "capital_expenditure_amount",
        "cashflow_efficiency_rank_derivative",
        "country",
    ]
    formatted = _format_prompt_fields(catalog, fields)
    assert "[unknown]" not in formatted
    assert "UNKNOWN:" not in formatted
    assert "Allowed fields by Category:" in formatted


# ============================================================================
# 2. AC-2: Cross-Dataset Mandate Double Bind Trap Elimination
# ============================================================================


def test_dynamic_exploration_guidance_no_double_bind() -> None:
    """When prompt fields only contain core drivers, mandate must NOT require absent alternative datasets."""
    catalog = default_catalog()

    # Case 1: Injected fields only have FUNDAMENTAL_BASIC and PRICE_VOLUME
    injected_core_only = ["capex", "working_capital", "high"]
    guidance = build_dynamic_exploration_guidance(catalog, injected_core_only)

    assert "ANALYST_ESTIMATES" not in guidance
    assert "OPTIONS" not in guidance
    assert "NEWS_SENTIMENT" not in guidance
    assert (
        "CROSS-DATASET & EXPLORATION GUIDANCE:" in guidance
        or "CROSS-DATASET & EXPLORATION MANDATE:" in guidance
    )

    # Case 2: Injected fields actually contain an alternative category (e.g. OPTIONS)
    injected_with_opt = (
        ["capex", "implied_volatility_call_30"]
        if "implied_volatility_call_30" in catalog.field_names
        else ["capex"]
    )
    if "implied_volatility_call_30" in catalog.field_names:
        guidance_opt = build_dynamic_exploration_guidance(catalog, injected_with_opt)
        assert "OPTIONS" in guidance_opt


# ============================================================================
# 3. AC-3: Full Operator Recognition in Memory & Cartography
# ============================================================================


def test_extract_expression_fields_filters_all_operators_and_groups() -> None:
    """extract_expression_fields must accurately filter all 66 Brain operators and classification fields."""
    expr = "group_scale(group_neutralize(multiply(ts_zscore(close, 20), rank(volume)), subindustry), market)"
    fields = extract_expression_fields(expr)

    # Must only contain close and volume
    assert set(fields) == {"close", "volume"}
    assert "group_scale" not in fields
    assert "group_neutralize" not in fields
    assert "ts_zscore" not in fields
    assert "subindustry" not in fields
    assert "market" not in fields


# ============================================================================
# 4. AC-4: Unconstrained Decorrelation Directives
# ============================================================================


def test_compress_correlation_feedback_does_not_ban_primitive_operators() -> None:
    """compress_correlation_feedback must not generate blanket bans for primitive operators like ts_decay_linear."""
    records = [
        {
            "expression": "ts_decay_linear(rank(close), 10)",
            "correlated_alpha_id": "alpha-123",
            "correlation": 0.95,
        },
        {
            "expression": "multiply(rank(close), rank(volume))",
            "correlated_alpha_id": "alpha-456",
            "correlation": 0.88,
        },
    ]

    feedback = compress_correlation_feedback(records)
    # Must NOT blanket ban ts_decay_linear(...) or *(*(...))
    assert (
        "DO NOT generate expressions matching the saturated structural patterns: ts_decay_linear"
        not in feedback
    )
    assert (
        "DECORRELATION DIRECTIVES:" in feedback
        or "DECORRELATION DIRECTIVE:" in feedback
        or "AVOID expressions structurally similar to" in feedback
    )
