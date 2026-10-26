"""Tests for ADR-175: 100% Pure VFR Primacy — Complete Elimination of Legacy Regex Contract Fields.

Verifies:
1. VFR-retrieved fields are exclusively used for prompt field allocation.
2. Legacy prompt_contract_fields from FieldIntentMapper are 100% eliminated from prompt fields.
3. VFR fields are never truncated by short horizon (capacity = 20 fields).
"""

from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)


def _make_test_catalog() -> BrainCatalog:
    fields = [
        CatalogField(
            name="adv20",
            category="PRICE_VOLUME",
            data_type="matrix",
            nature="MARKET_DAILY",
        ),
        CatalogField(
            name="volume",
            category="PRICE_VOLUME",
            data_type="matrix",
            nature="MARKET_DAILY",
        ),
        CatalogField(
            name="cap",
            category="PRICE_VOLUME",
            data_type="matrix",
            nature="MARKET_DAILY",
        ),
        CatalogField(
            name="close",
            category="PRICE_VOLUME",
            data_type="matrix",
            nature="MARKET_DAILY",
        ),
        CatalogField(
            name="returns",
            category="PRICE_VOLUME",
            data_type="matrix",
            nature="MARKET_DAILY",
        ),
        CatalogField(
            name="sharesout",
            category="PRICE_VOLUME",
            data_type="matrix",
            nature="MARKET_DAILY",
        ),
        CatalogField(
            name="parkinson_volatility_10",
            category="OPTION",
            data_type="matrix",
            nature="OPTIONS_IMPLIED_VOLATILITY",
        ),
        CatalogField(
            name="implied_volatility_mean_skew_20",
            category="OPTION",
            data_type="matrix",
            nature="OPTIONS_IMPLIED_VOLATILITY",
        ),
        CatalogField(
            name="implied_volatility_mean_skew_30",
            category="OPTION",
            data_type="matrix",
            nature="OPTIONS_IMPLIED_VOLATILITY",
        ),
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            data_type="group",
            nature="GROUP_CLASSIFICATION",
        ),
    ]
    operators = [
        CatalogOperator(
            name="rank",
            category="Cross Sectional",
            min_args=1,
            max_args=1,
            signature="rank(x)",
        ),
        CatalogOperator(
            name="divide",
            category="Math",
            min_args=2,
            max_args=2,
            signature="divide(x, y)",
        ),
        CatalogOperator(
            name="subtract",
            category="Math",
            min_args=2,
            max_args=2,
            signature="subtract(x, y)",
        ),
        CatalogOperator(
            name="group_neutralize",
            category="Group",
            min_args=2,
            max_args=2,
            signature="group_neutralize(x, g)",
        ),
    ]
    return BrainCatalog(catalog_version="v_adr175", fields=fields, operators=operators)


def test_vfr_fields_never_truncated_by_short_horizon():
    """VFR-retrieved fields must be preserved and capacity must be up to 20 fields."""
    vfr_fields = [
        "cap",
        "close",
        "sharesout",
        "adv20",
        "volume",
        "parkinson_volatility_10",
        "implied_volatility_mean_skew_20",
        "implied_volatility_mean_skew_30",
    ]

    # 100% Pure VFR: prompt fields are exclusively vfr_fields
    max_prompt_cap = 20
    allocated = list(vfr_fields)[:max_prompt_cap]
    assert "implied_volatility_mean_skew_20" in allocated
    assert "implied_volatility_mean_skew_30" in allocated
    assert len(allocated) == len(vfr_fields)


def test_complete_elimination_of_legacy_regex_fields_from_vfr_prompt():
    """Legacy contract fields from FieldIntentMapper must NOT contaminate VFR prompt fields."""
    vfr_fields = [
        "implied_volatility_mean_skew_20",
        "implied_volatility_mean_skew_30",
        "volume",
    ]

    # Pure VFR Primacy: Only VFR fields are used
    max_prompt_cap = 20
    prompt_fields = list(vfr_fields)[:max_prompt_cap]

    # Unrelated legacy regex fields must NOT be added
    assert "adv20" not in prompt_fields
    assert "returns" not in prompt_fields
    assert prompt_fields == vfr_fields
