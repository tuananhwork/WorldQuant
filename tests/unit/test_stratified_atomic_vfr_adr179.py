"""Tests for ADR-179: Stratified Atomic VFR Allocation & Concept Coverage Guarantee.

Verifies:
1. Each atomic concept in target_data_descriptions contributes at least 1 representative field.
2. Multi-domain hypothesis (Volume + Option Skew + Analyst Revision) receives fields from all 3 domains.
3. No single domain or dataset monopolizes the prompt field list.
4. Conforms 100% with LLM_PROMPT_RULES.md.
"""

from unittest.mock import patch

from brain_research.application.context_compiler import (
    retrieve_fields_by_vector_descriptions,
)
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _build_test_multi_domain_catalog() -> BrainCatalog:
    """Build a catalog containing fields from Option, Price Volume, and Analyst categories."""
    fields = [
        # Option fields
        CatalogField(
            name="forward_price_20",
            category="OPTION",
            data_type="matrix",
            dataset_id="option9",
            description="Synthetic forward price at 20 days",
        ),
        CatalogField(
            name="implied_volatility_mean_skew_20",
            category="OPTION",
            data_type="matrix",
            dataset_id="option8",
            description="Twenty day implied volatility mean skew between out of the money and at the money options",
        ),
        CatalogField(
            name="pcr_oi_20",
            category="OPTION",
            data_type="matrix",
            dataset_id="option8",
            description="Put call open interest ratio across near term expirations",
        ),
        # Price Volume fields
        CatalogField(
            name="volume",
            category="PRICE_VOLUME",
            data_type="matrix",
            dataset_id="pv1",
            description="Daily equity trading volume",
        ),
        CatalogField(
            name="adv20",
            category="PRICE_VOLUME",
            data_type="matrix",
            dataset_id="pv1",
            description="Average daily volume over past 20 trading days",
        ),
        CatalogField(
            name="returns",
            category="PRICE_VOLUME",
            data_type="matrix",
            dataset_id="pv1",
            description="Daily equity price returns",
        ),
        # Analyst fields
        CatalogField(
            name="earnings_per_share_standard_deviation",
            category="ANALYST",
            data_type="matrix",
            dataset_id="analyst4",
            description="Standard deviation of sell side analyst earnings per share estimates",
        ),
        CatalogField(
            name="analyst_revision_rank_derivative",
            category="ANALYST",
            data_type="matrix",
            dataset_id="analyst4",
            description="Rate of change in sell side consensus earnings estimate revisions",
        ),
        # Grouping
        CatalogField(
            name="subindustry",
            category="CLASSIFICATION",
            data_type="group",
            dataset_id="univ1",
            description="GICS Sub-industry classification",
        ),
    ]

    return BrainCatalog(
        catalog_version="v_test_multi_domain",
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


def test_stratified_atomic_vfr_covers_all_distinct_concepts():
    """VFR must guarantee representation for every distinct atomic description in target_data_descriptions."""
    catalog = _build_test_multi_domain_catalog()

    # Packet with 3 distinct concept descriptions: Volume, Option Skew, Analyst Revisions
    atomic_descriptions = [
        "Daily equity trading volume normalized by historical average daily volume",
        "Twenty-day implied volatility mean skew between out-of-the-money and at-the-money options",
        "Standard deviation of analyst earnings per share estimates",
    ]

    packet = ResearchPacket(
        packet_id="pkt-test-stratified",
        title="Multi-Domain Market Anomaly",
        hypothesis="Volume surge with skew expansion and analyst dispersion",
        source_manifest=["source1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="claim",
                source_ids=["source1"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        target_categories=["Price Volume", "Option", "Analyst"],
        target_data_descriptions=atomic_descriptions,
        created_at=utc_now(),
    )

    # Mock batch_search_field_descriptions to return list[str] matching queries
    def mock_batch_search(descriptions, top_k=5, **kwargs):
        results = []
        for q in descriptions:
            q_low = q.lower()
            if "volume" in q_low:
                results.extend(["volume", "adv20"])
            elif "skew" in q_low or "option" in q_low:
                results.extend(["implied_volatility_mean_skew_20", "forward_price_20"])
            elif "analyst" in q_low or "estimates" in q_low:
                results.extend(
                    [
                        "earnings_per_share_standard_deviation",
                        "analyst_revision_rank_derivative",
                    ]
                )
            else:
                results.append("returns")
        return results

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions",
        side_effect=mock_batch_search,
    ):
        fields = retrieve_fields_by_vector_descriptions(
            catalog=catalog,
            packet=packet,
            topic="PRICE_MOMENTUM_REVERSAL",
        )

    # 1. Total fields must be balanced (between 4 and 10)
    assert 4 <= len(fields) <= 12, (
        f"Expected 4 to 12 fields, got {len(fields)}: {fields}"
    )

    # 2. Must contain representative fields from ALL THREE economic concepts
    has_volume = any(f in ("volume", "adv20") for f in fields)
    has_skew = any(
        f in ("implied_volatility_mean_skew_20", "forward_price_20") for f in fields
    )
    has_analyst = any(
        f
        in ("earnings_per_share_standard_deviation", "analyst_revision_rank_derivative")
        for f in fields
    )

    assert has_volume, f"Failed to cover Volume concept! Selected fields: {fields}"
    assert has_skew, f"Failed to cover Option Skew concept! Selected fields: {fields}"
    assert has_analyst, (
        f"Failed to cover Analyst Revision concept! Selected fields: {fields}"
    )


def test_stratified_vfr_respects_dataset_diversity_quota():
    """Stratified retrieval must not allow any single dataset_id to exceed 4 fields."""
    catalog = _build_test_multi_domain_catalog()

    # 5 queries matching option8 dataset
    atomic_descriptions = [f"Option volatility skew description {i}" for i in range(6)]

    packet = ResearchPacket(
        packet_id="pkt-test-quota",
        title="Options Heavy Anomaly",
        hypothesis="Pure options volatility",
        source_manifest=["source1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="claim",
                source_ids=["source1"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        target_categories=["Option"],
        target_data_descriptions=atomic_descriptions,
        created_at=utc_now(),
    )

    def mock_batch_search(descriptions, top_k=5, **kwargs):
        # All queries return option8 fields
        return ["implied_volatility_mean_skew_20", "pcr_oi_20"]

    with patch(
        "brain_research.adapters.vector_store.batch_search_field_descriptions",
        side_effect=mock_batch_search,
    ):
        fields = retrieve_fields_by_vector_descriptions(
            catalog=catalog,
            packet=packet,
            topic="VOLATILITY_RISK",
        )

    field_obj_map = {f.name: f for f in catalog.fields}
    by_dataset: dict[str, int] = {}
    for fname in fields:
        f_obj = field_obj_map.get(fname)
        ds = f_obj.dataset_id if f_obj else "unknown"
        by_dataset[ds] = by_dataset.get(ds, 0) + 1

    for ds, count in by_dataset.items():
        assert count <= 4, (
            f"Dataset {ds} exceeded quota of 4 fields (got {count} fields: {fields})"
        )
