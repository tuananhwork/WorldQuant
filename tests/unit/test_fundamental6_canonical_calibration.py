"""Tests for ADR-132: Fundamental6 Canonical Coverage Calibration and Footnote Exclusion."""

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def _make_debt_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-debt-1",
        text="Floating-rate debt refinancing vulnerability and option skew disconnect",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-debt-calib",
        source_manifest=["src-1"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        hypothesis=(
            "Equities with heavy near-term debt maturity profiles and high leverage "
            "exhibiting steepening option implied volatility skew underperform."
        ),
        target_categories=["Fundamental", "Option", "Price Volume"],
        target_field_keywords=[
            "short_term_debt",
            "floating_debt",
            "ebitda_interest_coverage",
            "implied_volatility_mean_skew_30",
        ],
    )


def test_fundamental6_canonical_fields_pass_065_gate_and_footnotes_blocked():
    """Verify that canonical fundamental6 fields (with 0.50 API placeholder coverage) are restored

    while fundamental2 Footnotes (deferred_tax_assets_*, fn_*) and sparse rd_expense are blocked.
    """
    base_cat = default_catalog()

    fields = [
        # Canonical fundamental6 fields with 0.50 placeholder coverage
        CatalogField(
            name="debt_st",
            category="Fundamental",
            dataset_id="fundamental6",
            subcategory="Fundamental Data",
            description="Debt in Current Liabilities",
            coverage=0.50,
        ),
        CatalogField(
            name="debt",
            category="Fundamental",
            dataset_id="fundamental6",
            subcategory="Fundamental Data",
            description="Debt Total",
            coverage=0.50,
        ),
        CatalogField(
            name="interest_expense",
            category="Fundamental",
            dataset_id="fundamental6",
            subcategory="Fundamental Data",
            description="Interest and Related Expense - Total",
            coverage=0.50,
        ),
        CatalogField(
            name="ebitda",
            category="Fundamental",
            dataset_id="fundamental6",
            subcategory="Fundamental Data",
            description="Earnings Before Interest",
            coverage=0.50,
        ),
        # Non-canonical sparse fundamental6 field (should remain blocked at 0.50)
        CatalogField(
            name="rd_expense",
            category="Fundamental",
            dataset_id="fundamental6",
            subcategory="Fundamental Data",
            description="Research And Development (Quarterly)",
            coverage=0.50,
        ),
        # Noisy Footnote fields from fundamental2 with misleadingly high metadata coverage (0.82 - 0.85)
        CatalogField(
            name="deferred_tax_assets_net_value",
            category="Fundamental",
            dataset_id="fundamental2",
            subcategory="Footnotes",
            description="Net value of deferred tax assets.",
            coverage=0.8294,
        ),
        CatalogField(
            name="fn_def_tax_assets_liab_net_a",
            category="Fundamental",
            dataset_id="fundamental2",
            subcategory="Footnotes",
            description="Deferred tax asset footnote.",
            coverage=0.7058,
        ),
        # Option & Price Volume fields
        CatalogField(
            name="implied_volatility_mean_skew_30",
            category="Option",
            dataset_id="option8",
            subcategory="Option Volatility",
            description="Skew steepness for implied volatility 30 days",
            coverage=0.9508,
        ),
        CatalogField(
            name="returns",
            category="Price Volume",
            dataset_id="pv1",
            subcategory="Price Volume",
            description="Daily returns",
            coverage=1.00,
        ),
        CatalogField(
            name="subindustry",
            category="Classification",
            data_type="group",
            description="Subindustry classification",
            coverage=1.00,
        ),
    ]

    catalog = base_cat.model_copy(update={"fields": fields})
    packet = _make_debt_packet()

    selected = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        min_fields=4,
        max_fields=8,
        min_coverage=0.65,
        target_keywords=packet.target_field_keywords,
        target_categories=packet.target_categories,
    )

    selected_names = [getattr(f, "name", str(f)) for f in selected]

    # 1. Canonical fundamental6 debt and earnings fields must be restored and selected
    assert "debt_st" in selected_names or "debt" in selected_names, (
        f"Expected debt_st or debt in selected fields, got: {selected_names}"
    )
    assert "ebitda" in selected_names or "interest_expense" in selected_names, (
        f"Expected ebitda or interest_expense in selected fields, got: {selected_names}"
    )

    # 2. Footnote fields from fundamental2 must be strictly blocked
    assert "deferred_tax_assets_net_value" not in selected_names, (
        f"Footnote field deferred_tax_assets_net_value should be blocked: {selected_names}"
    )
    assert "fn_def_tax_assets_liab_net_a" not in selected_names, (
        f"Footnote field fn_def_tax_assets_liab_net_a should be blocked: {selected_names}"
    )

    # 3. Non-canonical sparse rd_expense (0.50) must remain blocked
    assert "rd_expense" not in selected_names, (
        f"Sparse rd_expense should remain blocked: {selected_names}"
    )
