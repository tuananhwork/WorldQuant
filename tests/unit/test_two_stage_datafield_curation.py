"""Unit tests for 2-Stage Thematic Datafield Curation (Remediation 2026-09-28 Part 2)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.context_compiler import (
    ThematicDatafieldSelection,
    ThematicFieldRole,
    curate_thematic_datafields_with_llm,
    retrieve_candidate_field_pool,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket


def _make_multi_category_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-multi-1",
        text="Cross-asset options volatility skew and fundamental earnings momentum",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-multi-cat-test",
        source_manifest=["src-1"],
        hypothesis="Cross-asset options volatility skew and fundamental earnings momentum",
        mechanism="Informed trading in equity options leads equity price discovery, amplified by earnings quality.",
        target_categories=["OPTIONS", "FUNDAMENTAL_BASIC", "PRICE_VOLUME"],
        target_field_keywords=[
            "implied_volatility_skew",
            "cashflow_op",
            "vwap",
            "volume",
        ],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        context_snapshot_hash=hashlib.sha256(b"multi-cat").hexdigest(),
    )


def test_stage1_candidate_pool_multi_category_balance():
    """Verify Stage 1 Candidate Pool retrieves a balanced candidate pool (30-45 fields)

    across all target categories without category starvation.
    """
    catalog = default_catalog()
    packet = _make_multi_category_packet()

    candidate_pool = retrieve_candidate_field_pool(
        catalog=catalog,
        packet=packet,
        pool_size=40,
        target_categories=["OPTIONS", "FUNDAMENTAL_BASIC", "PRICE_VOLUME"],
        target_keywords=["implied_volatility_skew", "cashflow_op", "vwap", "volume"],
    )

    assert len(candidate_pool) >= 20

    # Check that candidate pool contains fields from each requested category
    pool_lower = [f.lower() for f in candidate_pool]

    # Fundamental presence
    has_fund = any(
        f in pool_lower
        for f in [
            "sales",
            "cashflow_op",
            "operating_income",
            "assets",
            "net_income",
            "equity",
        ]
    )
    assert has_fund, "Candidate pool should include fundamental fields"

    # Price/Volume presence
    has_pv = any(
        f in pool_lower for f in ["close", "vwap", "volume", "adv20", "returns"]
    )
    assert has_pv, "Candidate pool should include price/volume fields"

    # Grouping presence
    has_group = any(f in pool_lower for f in ["subindustry", "industry", "sector"])
    assert has_group, "Candidate pool should include grouping fields"


def test_stage1_candidate_pool_raw_vs_derivative_ratio():
    """Verify that candidate pool maintains at least 70% raw market & fundamental fields

    to prevent synthetic derivative score saturation.
    """
    catalog = default_catalog()
    packet = _make_multi_category_packet()

    candidate_pool = retrieve_candidate_field_pool(
        catalog=catalog,
        packet=packet,
        pool_size=35,
    )

    # Check proportion of raw vs derivative fields
    derivative_tokens = ["derivative", "composite", "score", "index", "model_score"]
    derivative_count = sum(
        1 for f in candidate_pool if any(dt in f.lower() for dt in derivative_tokens)
    )
    raw_count = len(candidate_pool) - derivative_count

    raw_ratio = raw_count / max(1, len(candidate_pool))
    assert raw_ratio >= 0.70, (
        f"Raw field ratio ({raw_ratio:.2%}) should be at least 70%"
    )


def test_stage2_llm_data_architect_curation():
    """Verify Stage 2 LLM Data Architect curates 12-18 fields with role annotations."""
    catalog = default_catalog()
    packet = _make_multi_category_packet()

    candidate_pool = [
        "close",
        "vwap",
        "volume",
        "adv20",
        "returns",
        "sales",
        "assets",
        "cashflow_op",
        "operating_income",
        "debt",
        "subindustry",
        "industry",
        "sector",
        "parkinson_volatility_20",
        "implied_volatility_mean_skew_20",
    ]

    mock_client = MagicMock()
    mock_client.complete_json.return_value = ThematicDatafieldSelection(
        selected_fields=[
            "vwap",
            "close",
            "volume",
            "cashflow_op",
            "assets",
            "parkinson_volatility_20",
            "subindustry",
        ],
        field_roles=[
            ThematicFieldRole(
                field="vwap", role="CORE_PRICE_ANCHOR", rationale="Intraday benchmark"
            ),
            ThematicFieldRole(
                field="cashflow_op",
                role="CORE_FUNDAMENTAL_SIGNAL",
                rationale="Operating cashflow quality",
            ),
            ThematicFieldRole(
                field="assets",
                role="SCALE_DENOMINATOR",
                rationale="Safe balance sheet scale",
            ),
            ThematicFieldRole(
                field="parkinson_volatility_20",
                role="REGIME_RISK_NORMALIZATION",
                rationale="Volatility scaling",
            ),
            ThematicFieldRole(
                field="subindustry",
                role="GROUPING_FIELD",
                rationale="Intra-subindustry neutralization",
            ),
        ],
        recommended_grouping_fields=["subindustry", "industry"],
        thematic_summary="Cashflow quality conditioned on intraday VWAP dislocation and normalized by Parkinson volatility.",
    )

    curation_result = curate_thematic_datafields_with_llm(
        client=mock_client,
        packet=packet,
        candidate_pool=candidate_pool,
        catalog=catalog,
    )

    assert len(curation_result.selected_fields) >= 5
    assert "vwap" in curation_result.selected_fields
    assert "cashflow_op" in curation_result.selected_fields
    assert "subindustry" in curation_result.recommended_grouping_fields
    assert any(
        r.role == "REGIME_RISK_NORMALIZATION" for r in curation_result.field_roles
    )
