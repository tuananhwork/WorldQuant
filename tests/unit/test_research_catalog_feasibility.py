"""Unit tests for Research Engine catalog awareness, single-stock relevance filtering, and data feasibility gate.

Decisions: docs/decisions/53-research-engine-catalog-awareness-and-feasibility-gate.md
Plans: docs/plans/53-research-engine-catalog-awareness-and-feasibility-gate.md
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.sources import build_research_sources
from brain_research.application.sources_evidence import extract_economic_hypothesis
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models_research import (
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchPacket,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.hypothesis_contract import (
    _clean_boundary_truncate,
    _hypothesis_statement_consistent,
)
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis import HypothesisFormulation
from tests.unit.llm_doubles import ground_aware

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
    sources = build_research_sources(topic="analyst sentiment")
    arxiv_url = next(s for s in sources if "export.arxiv.org" in s)
    assert "OR+forecast" not in arxiv_url
    assert "sentiment" in arxiv_url or "analyst" in arxiv_url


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
    assert (
        truncated.endswith(".") or truncated.endswith("...") or truncated[-1].isalnum()
    )


def test_hypothesis_feasibility_filters_unsupported_markers() -> None:
    """_build_hypothesis_from_formulation must filter out 13f, insider, borrow_fee, and macro curve markers."""
    from brain_research.graph.nodes.hypothesis_formulation import (
        _build_hypothesis_from_formulation,
    )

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
        target_field_keywords=[
            "insider_trading",
            "13f_holdings",
            "borrow_fee",
            "est_eps",
            "sales",
        ],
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


def test_hypothesis_builder_rejects_unknown_claim_alias() -> None:
    """Builder must not manufacture support for an unresolvable claim ID."""
    import pytest

    from brain_research.graph.nodes.hypothesis_formulation import (
        _build_hypothesis_from_formulation,
    )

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

    with pytest.raises(ValueError, match="Unknown supporting claim IDs"):
        _build_hypothesis_from_formulation(
            formulation, goal_id="goal-claim-alias", packet=packet, tags=["test"]
        )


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
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.25, window="in-sample"
            ),
            FalsificationCriterion(
                metric="turnover", operator=">", threshold=0.70, window="in-sample"
            ),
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
        operators=[
            {
                "name": "rank",
                "min_args": 1,
                "max_args": 1,
                "category": "Cross Sectional",
                "signature": "rank(x)",
            }
        ],
    )
    formulation = HypothesisFormulation(
        title="Sentiment and liquidity friction",
        statement=packet.hypothesis,
        rationale=packet.mechanism or "",
        expected_direction="positive",
        holding_horizon_days=20,
        target_proxies=["sentiment_score", "bid_ask_spread"],
        target_intents=["sentiment_score", "bid_ask_spread"],
        supporting_claim_ids=[packet.claims[0].claim_id],
        falsification_criteria=["Sharpe < 1.25", "Turnover > 0.70"],
    )
    client = MagicMock()
    client.complete_json.side_effect = ground_aware(formulation)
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
    assert card["required_intents"] == ["sentiment_score", "bid_ask_spread"]
    assert card["allowed_proxy_intents"] == []
    prompt = client.complete_json.call_args_list[0].kwargs["user"]
    assert "bid_ask_spread" not in prompt


def test_source_shaped_packet_can_be_reformulated_from_evidence_dossier() -> None:
    """A long source abstract is evidence input, not an immutable hypothesis statement."""
    source_packet = (
        "Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, "
        "Macroeconomic Indicators, and Technical Signals. "
        "We study uncertainty-aware portfolio construction across multiple stock-selection regimes and holding periods. "
        "The paper evaluates model-predicted risk, transaction costs, and macro exposure in Russell 2000 equities."
    )
    generated = (
        "News sentiment and trading liquidity predict cross-sectional equity returns."
    )

    assert _hypothesis_statement_consistent(source_packet, generated)
    assert not _hypothesis_statement_consistent(
        "Short-term analyst revisions predict returns.",
        "Balance-sheet leverage predicts cash-flow resilience.",
    )
