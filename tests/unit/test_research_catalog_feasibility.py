"""Unit tests for Research Engine catalog awareness, single-stock relevance filtering, and data feasibility gate.

Decisions: docs/decisions/53-research-engine-catalog-awareness-and-feasibility-gate.md
Plans: docs/plans/53-research-engine-catalog-awareness-and-feasibility-gate.md
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.application.thematic_research import (
    THEME_ARXIV_QUERIES,
    extract_economic_hypothesis,
)
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.cartography import FactorTheme
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    FalsificationCriterion,
    FalsificationMetricThreshold,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.autonomous import (
    _clean_boundary_truncate,
    _hypothesis_agent,
    _hypothesis_statement_consistent,
    _retain_supported_target_categories,
)
from brain_research.graph.state import GraphStateModel

SAMPLE_ARXIV_XML_WITH_MACRO_PORTFOLIO = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Simple Dynamic Stock/Bond/Gold Portfolios</title>
    <summary>For more than four decades, the 60/40 stock/bond portfolio has served as a benchmark. In this paper we evaluate dynamic asset allocation across stocks, bonds, and gold with monthly rebalancing. These portfolios also outperform a suite of standard risk-based allocation methods.</summary>
    <published>2026-09-07T19:58:36Z</published>
    <category term="q-fin.PM"/>
    <category term="math.OC"/>
    <link href="http://arxiv.org/abs/2609.00001"/>
  </entry>
  <entry>
    <title>Analyst Target Price Revision Drift in US Equities</title>
    <summary>We study how sell-side analyst revisions in price targets generate persistent cross-sectional abnormal returns across US equities. Stocks with large upward revisions outperform their industry peers over a 60-day horizon.</summary>
    <published>2026-09-06T10:00:00Z</published>
    <category term="q-fin.PR"/>
    <link href="http://arxiv.org/abs/2609.00002"/>
  </entry>
</feed>
"""


def test_thematic_queries_refined() -> None:
    """Verify arXiv queries for analyst sentiment do not use overly broad 'OR forecast'."""
    query = THEME_ARXIV_QUERIES[FactorTheme.ANALYST_SENTIMENT]
    assert "OR forecast" not in query
    assert "sentiment" in query or "analyst" in query


def test_extract_economic_hypothesis_skips_macro_asset_allocation() -> None:
    """extract_economic_hypothesis must skip multi-asset macro allocation papers and pick single-stock anomalies."""
    payload = extract_economic_hypothesis(SAMPLE_ARXIV_XML_WITH_MACRO_PORTFOLIO)
    assert payload is not None
    # Should skip Paper 1 (Stock/Bond/Gold) and pick Paper 2 (Analyst Target Price Revision Drift)
    assert "Stock/Bond/Gold" not in payload.anomaly_name
    assert "Analyst Target Price Revision Drift" in payload.anomaly_name


def test_extract_economic_hypothesis_yield_verb_not_macro_curve() -> None:
    """Ensure the English verb 'yield' (e.g. 'yield improvement') does not get mapped to macro_yield_curve."""
    xml = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <title>Cross-Sectional Momentum in US Stocks</title>
    <summary>We study momentum strategies that yield further substantial improvement in risk-adjusted performance without using leverage.</summary>
    <published>2026-09-05T00:00:00Z</published>
    <category term="q-fin.PR"/>
  </entry>
</feed>
"""
    payload = extract_economic_hypothesis(xml)
    assert payload is not None
    assert "macro_yield_curve" not in payload.target_proxies


def test_clean_boundary_truncate() -> None:
    """Verify _clean_boundary_truncate does not break words mid-character."""
    text = "For more than four decades, the 60/40 stock/bond portfolio has served as a benchmark. In this paper we ask: how much improvement over benchmark."
    truncated = _clean_boundary_truncate(text, max_chars=90)
    assert not truncated.endswith("improv")
    assert not truncated.endswith("o")
    # Must end with full word or punctuation
    assert truncated.endswith(".") or truncated.endswith("...") or truncated[-1].isalnum()


def test_known_abstract_theme_survives_physical_category_filter() -> None:
    """Theme routing intents must survive even when their mapped categories are physical names."""
    retained = _retain_supported_target_categories(
        ["SHORT_INTEREST", "MACROECONOMIC"],
        ["NEWS", "PRICE_VOLUME"],
    )

    assert retained == ["SHORT_INTEREST"]


def test_hypothesis_agent_injects_catalog_categories_and_filters_unsupported() -> None:
    """_hypothesis_agent should prompt available catalog categories and filter out hallucinated ones like MACROECONOMIC."""
    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["src-1"],
        created_at=datetime.now(timezone.utc),
        hypothesis="Test exploratory research on analyst revisions",
        mechanism="Sell-side analyst price target upgrades generate persistent informed drift.",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=60, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(metric="sharpe", operator="<", threshold=1.25, window="in-sample"),
            FalsificationCriterion(metric="turnover", operator=">", threshold=0.70, window="in-sample"),
        ],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                source_ids=["src-1"],
                text="Analyst target revisions predict positive 60-day cross-sectional equity excess returns.",
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
    )

    state = GraphStateModel(
        run_id="run-test-feasibility",
        iteration_id="iteration-1",
        research_packet=packet,
        catalog={
            "catalog_version": "catalog-v1",
            "fields": [
                {"name": "est_eps", "category": "ANALYST_ESTIMATES"},
                {"name": "target_price", "category": "ANALYST_ESTIMATES"},
                {"name": "close", "category": "PRICE_VOLUME"},
            ],
            "operators": [
                {"name": "abs", "min_args": 1, "max_args": 1}
            ],
        },
        simulation_settings={"universe": "TOP500", "region": "USA"},
        research_decision="NEW_HYPOTHESIS",
    ).to_state()

    # Mock client that returns MACROECONOMIC (which is not in catalog)
    mock_client = MagicMock()
    mock_client.complete_json.return_value = HypothesisFormulation(
        title="Macro-Yield-Curve Filtered Analyst Drift",
        statement="Equities with upward analyst target revisions exhibit persistent excess returns.",
        rationale="Analyst consensus revisions create sustained drift.",
        expected_direction="positive",
        holding_horizon_days=60,
        falsification_criteria=["Sharpe ratio below 1.20"],
        falsification_thresholds=[
            FalsificationMetricThreshold(
                metric="sharpe_ratio", operator="<", threshold=1.2, rationale="Hurdle"
            )
        ],
        target_categories=["ANALYST_ESTIMATES", "MACROECONOMIC"],
            target_field_keywords=["target_price", "est_eps", "yield_curve"],
            target_proxies=["analyst_target_revision"],
            supporting_claim_ids=["claim-1"],
        )

    out = _hypothesis_agent(state, llm_client=mock_client)
    assert out["current_hypothesis"] is not None
    hyp = ResearchHypothesis.model_validate(out["current_hypothesis"])

    # Feasibility gate must strip out MACROECONOMIC
    assert "MACROECONOMIC" not in hyp.target_categories
    assert "ANALYST_ESTIMATES" in hyp.target_categories

    # Check that prompt sent to LLM included catalog categories
    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user") or call_args[1].get("user")
    system_prompt = call_args.kwargs.get("system") or call_args[1].get("system")
    assert "ANALYST_ESTIMATES" in user_prompt or "ANALYST_ESTIMATES" in system_prompt
    assert "TOP500" in user_prompt or "TOP500" in system_prompt

def test_hypothesis_feasibility_filters_unsupported_markers() -> None:
    """_build_hypothesis_from_formulation must filter out 13f, insider, borrow_fee, and macro curve markers."""
    from brain_research.graph.autonomous import _build_hypothesis_from_formulation

    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-raw",
        source_manifest=["src-1"],
        created_at=now,
        hypothesis="Original raw hypothesis",
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                source_ids=["src-1"],
                text="Empirical research claim.",
                as_of=now,
                leakage_checked=True,
            )
        ],
    )
    formulation = HypothesisFormulation(
        title="Insider Ownership and Borrow Fee Squeeze",
        statement="13F Institutional ownership and executive insider buys coupled with borrow fee spikes generate alpha.",
        rationale="Informed holdings drift.",
        expected_direction="positive",
        holding_horizon_days=30,
        falsification_criteria=["sharpe < 1.25", "turnover > 0.70"],
        falsification_thresholds=[],
        target_categories=["ANALYST", "FUNDAMENTAL"],
        target_field_keywords=["insider_trading", "13f_holdings", "borrow_fee", "est_eps", "sales"],
        target_proxies=["insider_net_buy", "borrow_fee_bps", "consensus_eps"],
    )

    hyp, updated_pkt = _build_hypothesis_from_formulation(
        formulation,
        goal_id="goal-1",
        packet=packet,
        tags=["test"],
        valid_categories=["ANALYST", "FUNDAMENTAL"],
    )

    # Unsupported proxies and keywords must be stripped
    assert "insider_net_buy" not in updated_pkt.conditioning
    assert "borrow_fee_bps" not in updated_pkt.conditioning
    assert "consensus_eps" in updated_pkt.conditioning

    assert "insider_trading" not in updated_pkt.target_field_keywords
    assert "13f_holdings" not in updated_pkt.target_field_keywords
    assert "borrow_fee" not in updated_pkt.target_field_keywords
    assert "est_eps" in updated_pkt.target_field_keywords
    assert "sales" in updated_pkt.target_field_keywords


def test_hypothesis_builder_resolves_dossier_claim_alias_to_packet_claim_id() -> None:
    """LLM-facing claim-1 aliases must become durable packet claim IDs."""
    from brain_research.graph.autonomous import _build_hypothesis_from_formulation

    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-claim-alias",
        source_manifest=["src-1"],
        created_at=now,
        hypothesis="News sentiment predicts equity returns.",
        claims=[
            ResearchClaim(
                claim_id="claim-uuid-1",
                source_ids=["src-1"],
                text="News sentiment predicts cross-sectional equity returns.",
                as_of=now,
                leakage_checked=True,
            )
        ],
    )
    formulation = HypothesisFormulation(
        title="Sentiment drift",
        statement=packet.hypothesis,
        rationale="Information diffusion creates delayed price discovery.",
        expected_direction="positive",
        holding_horizon_days=20,
        target_intents=["sentiment_score", "returns"],
        supporting_claim_ids=["claim-1"],
        falsification_criteria=["sharpe < 1.25", "turnover > 0.70"],
    )

    hypothesis, updated_packet = _build_hypothesis_from_formulation(
        formulation,
        goal_id="goal-claim-alias",
        packet=packet,
        tags=["test"],
    )

    assert hypothesis.supporting_claim_ids == ["claim-uuid-1"]
    assert updated_packet.supporting_claim_ids == ["claim-uuid-1"]


def test_hypothesis_agent_reconciles_unavailable_intents_with_live_catalog() -> None:
    """Unsupported research intents must be explicitly generalized before card creation."""
    now = datetime.now(timezone.utc)
    packet = ResearchPacket(
        packet_id="pkt-live-intents",
        source_manifest=["src-1"],
        created_at=now,
        hypothesis="News sentiment and liquidity friction predict equity returns.",
        mechanism="Information shocks and trading frictions create temporary cross-sectional mispricing.",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(metric="sharpe", operator="<", threshold=1.25, window="in-sample"),
            FalsificationCriterion(metric="turnover", operator=">", threshold=0.70, window="in-sample"),
        ],
        claims=[
            ResearchClaim(
                claim_id="clm-1",
                source_ids=["src-1"],
                source_tier="paper",
                text="News sentiment and liquidity information predict cross-sectional equity returns.",
                as_of=now,
                leakage_checked=True,
            )
        ],
    )
    catalog = BrainCatalog(
        catalog_version="live-rich-test",
        fields=[
            {
                "name": "mean_composite_sentiment_score",
                "category": "News",
                "description": "Average composite sentiment score for news stories.",
                "data_type": "matrix",
                "is_event": False,
                "region": "USA",
                "universe": "TOP3000",
                "delay": 1,
                "coverage": 1.0,
                "metadata_status": "authoritative",
            },
            {
                "name": "adv20",
                "category": "Price Volume",
                "description": "Average daily volume in past 20 days.",
                "data_type": "matrix",
                "is_event": False,
                "region": "USA",
                "universe": "TOP3000",
                "delay": 1,
                "coverage": 1.0,
                "metadata_status": "authoritative",
            },
        ],
        operators=[{"name": "rank", "min_args": 1, "max_args": 1, "category": "Cross Sectional", "signature": "rank(x)"}],
    )
    formulation = HypothesisFormulation(
        title="Sentiment and liquidity friction",
        statement=packet.hypothesis,
        rationale=packet.mechanism or "",
        expected_direction="positive",
        holding_horizon_days=20,
        target_proxies=["sentiment_score", "bid_ask_spread"],
        target_intents=["sentiment_score", "bid_ask_spread"],
        supporting_claim_ids=["claim-1"],
        falsification_criteria=["Sharpe < 1.25", "Turnover > 0.70"],
    )
    client = MagicMock()
    client.complete_json.return_value = formulation
    state = GraphStateModel(
        run_id="run-live-intents",
        iteration_id="iteration-1",
        research_packet=packet,
        catalog=catalog,
        simulation_settings={"universe": "TOP3000", "region": "USA"},
        research_decision="NEW_HYPOTHESIS",
    ).to_state()

    out = _hypothesis_agent(state, llm_client=client)

    card = out["hypothesis_card"]
    assert card["required_intents"] == ["sentiment_score", "liquidity"]
    assert "bid_ask_spread" not in card["required_intents"]
    assert any("bid_ask_spread" in assumption for assumption in card["assumptions"])
    intent_map = FieldIntentMapper(catalog, mode="enforced").map(
        CanonicalHypothesisCard.model_validate(card)
    )
    assert intent_map.status.value == "SUPPORTED"
    assert intent_map.bindings[0].selected_fields == ["mean_composite_sentiment_score"]
    prompt = client.complete_json.call_args.kwargs["user"]
    assert "bid_ask_spread" not in prompt


def test_source_shaped_packet_can_be_reformulated_from_evidence_dossier() -> None:
    """A long source abstract is evidence input, not an immutable hypothesis statement."""
    source_packet = (
        "Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, "
        "Macroeconomic Indicators, and Technical Signals. "
        "We study uncertainty-aware portfolio construction across multiple stock-selection regimes and holding periods. "
        "The paper evaluates model-predicted risk, transaction costs, and macro exposure in Russell 2000 equities."
    )
    generated = "News sentiment and trading liquidity predict cross-sectional equity returns."

    assert _hypothesis_statement_consistent(source_packet, generated)
    assert not _hypothesis_statement_consistent(
        "Short-term analyst revisions predict returns.",
        "Balance-sheet leverage predicts cash-flow resilience.",
    )
