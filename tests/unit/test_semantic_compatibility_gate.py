"""Unit tests for Dynamic Catalog Capabilities Summary & Semantic Compatibility Gate."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.application.context_compiler import (
    compute_semantic_compatibility,
    summarize_catalog_capabilities,
)
from brain_research.application.generation import (
    AlphaGenerator,
    CatalogContextUnsupportedError,
    GeneratedAlphaBatch,
    _select_prompt_fields,
)
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import (
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchClaim,
    ResearchPacket,
)


def _build_mock_catalog(fields_data: list[dict[str, str]]) -> BrainCatalog:
    """Helper to construct BrainCatalog from list of field dicts."""
    fields = [
        CatalogField(
            name=f["name"],
            category=f["category"],
            description=f.get("description", ""),
            data_type=f.get("data_type", "MATRIX"),
        )
        for f in fields_data
    ]
    operators = [
        CatalogOperator(
            name="rank", min_args=1, max_args=1, category="CROSS_SECTIONAL"
        ),
        CatalogOperator(name="ts_mean", min_args=2, max_args=2, category="TIME_SERIES"),
    ]
    return BrainCatalog(
        catalog_version="test_catalog_v1",
        fields=fields,
        operators=operators,
    )


def test_summarize_catalog_capabilities_dynamic() -> None:
    """Verify summarize_catalog_capabilities returns dynamic category summary and top domains."""
    fields_data = (
        [{"name": f"est_{i}", "category": "ANALYST_ESTIMATES"} for i in range(3)]
        + [{"name": f"fund_{i}", "category": "FUNDAMENTAL_BASIC"} for i in range(12)]
        + [{"name": f"pv_{i}", "category": "PRICE_VOLUME"} for i in range(8)]
    )
    catalog = _build_mock_catalog(fields_data)

    summary = summarize_catalog_capabilities(catalog)

    assert summary["categories"]["ANALYST_ESTIMATES"] == 3
    assert summary["categories"]["FUNDAMENTAL_BASIC"] == 12
    assert summary["categories"]["PRICE_VOLUME"] == 8
    assert summary["total_fields"] == 23
    assert summary["top_categories"] == [
        "FUNDAMENTAL_BASIC",
        "PRICE_VOLUME",
        "ANALYST_ESTIMATES",
    ]


def test_summarize_catalog_capabilities_empty() -> None:
    """Verify summarize_catalog_capabilities handles empty catalog gracefully."""
    catalog = BrainCatalog(
        catalog_version="empty_v1",
        fields=[CatalogField(name="dummy", category="UNKNOWN")],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    summary = summarize_catalog_capabilities(catalog)
    assert summary["categories"] == {"UNKNOWN": 1}
    assert summary["top_categories"] == ["UNKNOWN"]
    assert summary["total_fields"] == 1

    # Generic object/dict without fields
    empty_summary = summarize_catalog_capabilities(MagicMock(fields=[]))
    assert empty_summary["categories"] == {}
    assert empty_summary["top_categories"] == []
    assert empty_summary["total_fields"] == 0


def test_semantic_compatibility_unsupported_proxy_short_interest_vs_debt() -> None:
    """Verify low compatibility and unsupported proxy when short interest keywords face debt fields."""
    debt_fields = [
        {
            "name": "debt_effective_interest_rate_pct",
            "category": "CORPORATE_DEBT",
            "description": "Effective interest rate on corporate debt obligations",
        },
        {
            "name": "debt_total",
            "category": "CORPORATE_DEBT",
            "description": "Total corporate debt balance outstanding",
        },
    ]
    catalog = _build_mock_catalog(debt_fields)

    target_keywords = ["short_interest", "borrow_fee"]
    target_categories = ["SHORT_INTEREST", "SECURITIES_LENDING"]
    selected_fields = ["debt_effective_interest_rate_pct", "debt_total"]

    result = compute_semantic_compatibility(
        target_keywords=target_keywords,
        target_categories=target_categories,
        selected_field_names=selected_fields,
        catalog=catalog,
    )

    assert result["is_supported"] is False
    assert result["compatibility_score"] < 0.15
    assert result["matched_proxies"] == []
    assert "short_interest" in result["unmatched_proxies"]
    assert "borrow_fee" in result["unmatched_proxies"]


def test_semantic_compatibility_unsupported_proxy_without_target_categories() -> None:
    """Verify low compatibility even when target_categories is empty if keywords do not match."""
    debt_fields = [
        {
            "name": "debt_effective_interest_rate_pct",
            "category": "CORPORATE_DEBT",
            "description": "Effective interest rate on corporate debt obligations",
        },
    ]
    catalog = _build_mock_catalog(debt_fields)

    result = compute_semantic_compatibility(
        target_keywords=["short_interest", "borrow_fee"],
        target_categories=[],
        selected_field_names=["debt_effective_interest_rate_pct"],
        catalog=catalog,
    )

    assert result["is_supported"] is False
    assert result["compatibility_score"] < 0.15
    assert result["matched_proxies"] == []
    assert result["unmatched_proxies"] == ["short_interest", "borrow_fee"]


def test_semantic_compatibility_supported_proxy_analyst_estimates() -> None:
    """Verify high compatibility and is_supported=True when target keywords match available fields."""
    estimates_fields = [
        {
            "name": "est_eps",
            "category": "ANALYST_ESTIMATES",
            "description": "Consensus analyst EPS estimate for next fiscal year",
        },
        {
            "name": "est_sales",
            "category": "ANALYST_ESTIMATES",
            "description": "Consensus analyst sales estimate for next fiscal year",
        },
    ]
    catalog = _build_mock_catalog(estimates_fields)

    target_keywords = ["eps", "sales"]
    target_categories = ["ANALYST_ESTIMATES"]
    selected_fields = ["est_eps", "est_sales"]

    result = compute_semantic_compatibility(
        target_keywords=target_keywords,
        target_categories=target_categories,
        selected_field_names=selected_fields,
        catalog=catalog,
    )

    assert result["is_supported"] is True
    assert result["compatibility_score"] >= 0.75
    assert sorted(result["matched_proxies"]) == ["eps", "sales"]
    assert result["unmatched_proxies"] == []


def test_semantic_compatibility_partial_support() -> None:
    """Verify behavior when one keyword matches and one does not."""
    estimates_fields = [
        {
            "name": "est_eps",
            "category": "ANALYST_ESTIMATES",
            "description": "Consensus analyst EPS estimate",
        },
    ]
    catalog = _build_mock_catalog(estimates_fields)

    result = compute_semantic_compatibility(
        target_keywords=["eps", "unrelated_metric"],
        target_categories=["ANALYST_ESTIMATES"],
        selected_field_names=["est_eps"],
        catalog=catalog,
    )

    assert "eps" in result["matched_proxies"]
    assert "unrelated_metric" in result["unmatched_proxies"]
    assert result["is_supported"] is True
    assert result["compatibility_score"] >= 0.30


def test_generation_records_compatibility_and_is_supported() -> None:
    """Verify AlphaGenerator.generate and _select_prompt_fields record compatibility_score and is_supported."""
    estimates_fields = [
        {
            "name": "est_eps",
            "category": "ANALYST_ESTIMATES",
            "description": "Consensus analyst EPS estimate",
        },
        {
            "name": "est_sales",
            "category": "ANALYST_ESTIMATES",
            "description": "Consensus analyst sales estimate",
        },
    ]
    catalog = _build_mock_catalog(estimates_fields)

    packet = ResearchPacket(
        packet_id="pkt-compat-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-compat-1",
                text="Analyst earnings revisions predict forward returns.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Analyst earnings revisions predict subsequent cross-sectional returns",
        mechanism="Information diffusion delay",
        target_field_keywords=["eps", "sales"],
        target_categories=["ANALYST_ESTIMATES"],
        created_at=datetime.now(timezone.utc),
    )

    # 1. Test _select_prompt_fields directly
    selected = _select_prompt_fields(
        catalog=catalog,
        packet=packet,
        target_keywords=["eps", "sales"],
        target_categories=["ANALYST_ESTIMATES"],
    )
    assert hasattr(selected, "compatibility_score")
    assert hasattr(selected, "is_supported")
    assert selected.compatibility_score >= 0.70
    assert selected.is_supported is True

    # 2. Test AlphaGenerator.generate integration
    mock_client = MagicMock()
    mock_client.current_model_name = "test-llm"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 40.0}

    captured_metadata: dict[str, Any] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        nonlocal captured_metadata
        captured_metadata = kwargs.get("metadata", {})
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Analyst earnings revisions predict alpha",
            expressions=["rank(est_eps)"],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    gen_result = generator.generate(packet=packet)

    # Check GenerationResult attributes
    assert gen_result.compatibility_score is not None
    assert gen_result.compatibility_score >= 0.70
    assert gen_result.is_supported is True

    # Check usage data
    assert "compatibility_score" in gen_result.usage
    assert gen_result.usage["compatibility_score"] >= 0.70
    assert gen_result.usage["is_supported"] == 1.0

    # Check metadata passed to complete_json (observability / tracing)
    assert "compatibility_score" in captured_metadata
    assert captured_metadata["compatibility_score"] >= 0.70
    assert captured_metadata["is_supported"] is True
    assert "eps" in captured_metadata["matched_proxies"]


def test_generation_blocks_llm_when_catalog_cannot_support_requested_theme() -> None:
    """Unsupported thematic context must not spend an LLM call on off-theme fields."""
    catalog = _build_mock_catalog(
        [
            {
                "name": "est_eps",
                "category": "ANALYST_ESTIMATES",
                "description": "Consensus EPS estimate",
            },
        ]
    )
    packet = ResearchPacket(
        packet_id="pkt-unsupported-theme",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-unsupported-theme",
                text="Short interest pressure claim",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Short interest pressure predicts negative returns",
        target_categories=["SHORT_INTEREST"],
        target_field_keywords=["short_interest"],
        created_at=datetime.now(timezone.utc),
    )
    mock_client = MagicMock()
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    with pytest.raises(
        CatalogContextUnsupportedError, match="CATALOG_CONTEXT_UNSUPPORTED"
    ):
        generator.generate(packet)

    mock_client.complete_json.assert_not_called()


def test_supported_field_intent_map_authorizes_proxy_keyword_context() -> None:
    """A resolved proxy map must survive the generator's compatibility boundary."""
    catalog = _build_mock_catalog(
        [
            {
                "name": "roic",
                "category": "FUNDAMENTAL",
                "description": "Return on invested capital",
            },
            {
                "name": "news_sentiment",
                "category": "NEWS",
                "description": "Financial news sentiment score",
            },
        ]
    )
    packet = ResearchPacket(
        packet_id="pkt-supported-proxy-context",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-supported-proxy-context",
                text="Capital efficiency predicts returns",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Capital efficiency predicts positive returns",
        target_categories=["Fundamental"],
        target_field_keywords=["capital_efficiency"],
        created_at=datetime.now(timezone.utc),
    )
    intent_map = FieldIntentMap(
        hypothesis_id="hyp-supported-proxy-context",
        card_hash="a" * 64,
        bindings=[
            FieldIntentBinding(
                intent="profitability",
                selected_fields=["roic"],
                mapping_kind=MappingKind.APPROVED_PROXY,
                economic_equivalence_score=0.95,
                category="FUNDAMENTAL",
                metadata_authoritative=True,
            )
        ],
        required_intents=["profitability"],
        covered_intents=["profitability"],
        status=IntentMapStatus.SUPPORTED,
    )
    client = MagicMock()
    client.current_model_name = "test-model"
    client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis=packet.hypothesis,
        expressions=["rank(roic)"],
    )

    result = AlphaGenerator(client=client, catalog=catalog).generate(
        packet,
        field_intent_map=intent_map,
    )

    assert result.candidates
    metadata = client.complete_json.call_args.kwargs["metadata"]
    assert metadata["catalog_supported"] is True
    assert metadata["field_intent_map_status"] == "SUPPORTED"
    assert metadata["catalog_support_basis"] == "SUPPORTED_FIELD_INTENT_MAP"


def test_semantic_compatibility_unsupported_when_zero_matched_proxies_despite_category_overlap() -> (
    None
):
    """Verify that is_supported is False when target keywords have zero matched proxies,

    even if a general category like PRICE_VOLUME partially matches catalog fields.
    """
    pv_fields = [
        {"name": "volume", "category": "PRICE_VOLUME", "description": "Trading volume"},
        {
            "name": "returns",
            "category": "PRICE_VOLUME",
            "description": "Daily stock return",
        },
        {
            "name": "adv20",
            "category": "PRICE_VOLUME",
            "description": "Average daily volume 20 days",
        },
    ]
    catalog = _build_mock_catalog(pv_fields)

    # Keywords from a short squeeze / securities lending hypothesis
    target_keywords = [
        "borrow_fee",
        "loan_utilization",
        "short_interest",
        "days_to_cover",
    ]
    # Category includes PRICE_VOLUME alongside short interest
    target_categories = ["PRICE_VOLUME", "SHORT_INTEREST"]
    selected_fields = ["volume", "returns", "adv20"]

    result = compute_semantic_compatibility(
        target_keywords=target_keywords,
        target_categories=target_categories,
        selected_field_names=selected_fields,
        catalog=catalog,
    )

    assert result["matched_proxies"] == []
    assert len(result["unmatched_proxies"]) == 4
    # Even if category overlap gives a non-zero score (~0.18), is_supported MUST be False
    assert result["is_supported"] is False
