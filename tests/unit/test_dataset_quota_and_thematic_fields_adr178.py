"""Tests for ADR-178: Eliminate Keyword Priority, Zero Alphabet Remainder, and Enforce Dataset-Level Quota.

Verifies:
1. No substring keyword matching (Keyword Priority completely removed).
2. Zero Alphabetical Remainder dumping (Truncate at Empty: quality over quantity).
3. Scalable Dataset-Level Diversity Quota (<= 4 fields per dataset_id).
4. No spam of repetitive vendor prefix (e.g., anl4_ cannot exceed quota).
"""

from brain_research.agents.alpha.fields import _resolve_thematic_fields
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)


def _build_mock_multi_dataset_catalog() -> BrainCatalog:
    """Build a catalog with 20 anl4_ fields, 10 pv1_ fields, and 10 fnd6_ fields."""
    fields = []
    # 20 analyst4 fields
    for i in range(20):
        fields.append(
            CatalogField(
                name=f"anl4_metric_{i:02d}",
                category="ANALYST",
                data_type="matrix",
                nature="MARKET_DAILY",
                dataset_id="analyst4",
                coverage=0.90,
                description=f"Analyst estimate metric {i}",
            )
        )
    # 5 price volume fields
    for i in range(5):
        fields.append(
            CatalogField(
                name=f"pv_metric_{i:02d}",
                category="PRICE_VOLUME",
                data_type="matrix",
                nature="MARKET_DAILY",
                dataset_id="pv1",
                coverage=0.99,
                description=f"Price volume metric {i}",
            )
        )
    # 5 fundamental fields
    for i in range(5):
        fields.append(
            CatalogField(
                name=f"fnd6_metric_{i:02d}",
                category="FUNDAMENTAL",
                data_type="matrix",
                nature="FLOW_QUARTERLY",
                dataset_id="fundamental6",
                coverage=0.95,
                description=f"Company fundamental metric {i}",
            )
        )
    # 5 option fields
    for i in range(5):
        fields.append(
            CatalogField(
                name=f"opt8_metric_{i:02d}",
                category="OPTION",
                data_type="matrix",
                nature="OPTIONS_IMPLIED_VOLATILITY",
                dataset_id="option8",
                coverage=0.85,
                description=f"Option volatility metric {i}",
            )
        )

    return BrainCatalog(
        catalog_version="v_mock_multi_dataset",
        fields=fields,
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )


def test_dataset_level_quota_limits_fields_per_dataset():
    """Each dataset_id must have at most MAX_FIELDS_PER_DATASET (4) fields in thematic_fields."""
    catalog = _build_mock_multi_dataset_catalog()

    # Even if query/vector search returns many fields from analyst4, quota must cap at 4
    resolved = _resolve_thematic_fields(
        catalog,
        hypothesis={
            "statement": "Analyst consensus revision momentum",
            "category": "Analyst",
        },
        max_fields=50,
    )

    # Group by dataset_id
    field_obj_map = {f.name: f for f in catalog.fields}
    by_dataset: dict[str, int] = {}
    for fname in resolved:
        f_obj = field_obj_map.get(fname)
        ds = f_obj.dataset_id if f_obj else "unknown"
        by_dataset[ds] = by_dataset.get(ds, 0) + 1

    for ds, count in by_dataset.items():
        assert count <= 4, (
            f"Dataset {ds} exceeded quota of 4 fields (got {count} fields: {[f for f in resolved if field_obj_map.get(f).dataset_id == ds]})"
        )


def test_truncate_at_empty_does_not_dump_alphabetical_remainder():
    """When prioritized/relevant fields are exhausted, do NOT dump un-matched A-Z catalog fields."""
    catalog = _build_mock_multi_dataset_catalog()

    # Request matching only option fields
    resolved = _resolve_thematic_fields(
        catalog,
        hypothesis={
            "statement": "Options skew",
            "category": "Option",
            "target_categories": ["Option"],
        },
        max_fields=50,
    )

    # Must NOT contain arbitrary unrelated analyst fields dumped from alphabet start
    # Only fields relevant to Option (and at most 4 per dataset) should be present
    anl_fields_in_option_query = [f for f in resolved if f.startswith("anl4_")]
    assert len(anl_fields_in_option_query) == 0, (
        f"Option-specific query dumped unrelated anl4_ fields from alphabetical remainder: {anl_fields_in_option_query}"
    )


def test_no_substring_keyword_matching_spam():
    """Keyword Priority substring match must be removed so words like 'metric' don't match 30 fields."""
    catalog = _build_mock_multi_dataset_catalog()

    # 'metric' appears in all field names in this mock catalog
    resolved = _resolve_thematic_fields(
        catalog,
        hypothesis={"statement": "Generic metric", "target_field_keywords": ["metric"]},
        max_fields=50,
    )

    # Must be bounded by dataset quota and NOT spam 20 anl4_ fields
    anl_count = sum(1 for f in resolved if f.startswith("anl4_"))
    assert anl_count <= 4, f"Expected at most 4 anl4_ fields, got {anl_count}"
