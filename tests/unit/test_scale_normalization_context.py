"""Unit tests for Baseline Scaling and Scale Normalization in Field Retrieval (Decision 75)."""

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def test_retrieve_semantic_fields_includes_baseline_scale_anchors():
    """Verify retrieve_semantic_fields ensures presence of baseline scale/normalizer fields in prompt context."""
    catalog = default_catalog()
    claim = ResearchClaim(
        claim_id="clm-1",
        text="Analyst earnings revision drift",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-scale-test",
        claims=[claim],
        hypothesis="Capturing analyst revisions.",
        target_categories=["Analyst"],
        target_field_keywords=["sales_estimate_average", "analyst_revision"],
        source_manifest=["source-1"],
        created_at=datetime.now(timezone.utc),
    )
    selected = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        min_fields=10,
        max_fields=25,
        region="USA",
        delay=1,
        universe="TOP3000",
    )
    assert len(selected) >= 10
    # Baseline scale anchors: at least one of close, cap, adv20, returns, volume should be present
    baseline_scale_fields = {
        "close",
        "cap",
        "adv20",
        "returns",
        "volume",
        "equity",
        "sales",
    }
    selected_lower = {str(f).lower() for f in selected}
    has_scale_anchor = bool(selected_lower & baseline_scale_fields)
    assert has_scale_anchor, f"Expected at least one scale anchor in {selected_lower}"
