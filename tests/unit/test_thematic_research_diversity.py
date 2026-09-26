"""Unit tests for hypothesis diversity and paper rotation mechanisms."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.manager import ThemeSelector
from brain_research.application.research import ResearchPacketBuilder
from brain_research.application.thematic_research import (
    ThematicResearchIngestor,
    build_thematic_sources,
    extract_economic_hypothesis,
    fetch_arxiv_papers,
)
from brain_research.domain.cartography import FactorTheme
from brain_research.domain.models import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationMetricThreshold,
    HorizonUnit,
    HypothesisFormulation,
    ResearchHypothesis,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.autonomous import _hypothesis_agent
from brain_research.graph.state import initial_state

MULTI_PAPER_ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <title>ArXiv Query Results</title>
  <entry>
    <id>http://arxiv.org/abs/2301.00001v1</id>
    <published>2023-01-10T10:00:00Z</published>
    <title>Paper 1: Operating Profitability and Asset Growth</title>
    <summary>We study capital efficiency and operating profitability spread across US equities over a quarterly holding horizon.</summary>
    <category term="q-fin.PM"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2301.00002v1</id>
    <published>2023-01-15T12:00:00Z</published>
    <title>Paper 2: Microstructure and Order Flow Imbalance</title>
    <summary>We analyze high-frequency order flow imbalance, bid-ask spread dynamics, and intraday mean reversion signals.</summary>
    <category term="q-fin.TR"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2301.00003v1</id>
    <published>2023-01-20T14:00:00Z</published>
    <title>Paper 3: Analyst Recommendation Revisions and Earnings Surprises</title>
    <summary>We evaluate weekly post-earnings announcement drift and analyst revisions over a 5-day horizon.</summary>
    <category term="q-fin.PM"/>
  </entry>
</feed>
"""


class MockLLMClient:
    """Mock LLM client capturing system and user prompts."""

    def __init__(self, formulation: HypothesisFormulation) -> None:
        self.formulation = formulation
        self.last_system = ""
        self.last_user = ""
        self.call_count = 0

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        response_model: type,
        temperature: float = 0.5,
        **kwargs: object,
    ):
        self.call_count += 1
        self.last_system = system
        self.last_user = user
        return self.formulation


def test_build_thematic_sources_pagination():
    """Verify build_thematic_sources generates URLs with dynamic start index and iteration offsets."""
    sources_default = build_thematic_sources(FactorTheme.PRICE_MOMENTUM_REVERSAL)
    arxiv_url_default = next(s for s in sources_default if "export.arxiv.org" in s)
    assert "start=0" in arxiv_url_default

    sources_start = build_thematic_sources(FactorTheme.PRICE_MOMENTUM_REVERSAL, start=6)
    arxiv_url_start = next(s for s in sources_start if "export.arxiv.org" in s)
    assert "start=6" in arxiv_url_start

    sources_start_idx = build_thematic_sources(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, start_index=12
    )
    arxiv_url_start_idx = next(s for s in sources_start_idx if "export.arxiv.org" in s)
    assert "start=12" in arxiv_url_start_idx

    # iteration_index 4 -> (4 * 3) % 30 = 12
    sources_iter = build_thematic_sources(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, iteration_index=4
    )
    arxiv_url_iter = next(s for s in sources_iter if "export.arxiv.org" in s)
    assert "start=12" in arxiv_url_iter

    # Bounded start parameter
    sources_capped = build_thematic_sources(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, start=100
    )
    arxiv_url_capped = next(s for s in sources_capped if "export.arxiv.org" in s)
    assert "start=100" in arxiv_url_capped


def test_thematic_research_ingestor_class():
    """Verify ThematicResearchIngestor provides clean API methods for source and paper fetching."""
    ingestor = ThematicResearchIngestor()
    sources = ingestor.build_sources(FactorTheme.VOLUME_LIQUIDITY, iteration_index=2)
    assert any("start=6" in s for s in sources if "export.arxiv.org" in s)

    papers = ingestor.fetch_arxiv_papers(xml_text=MULTI_PAPER_ARXIV_XML)
    assert len(papers) == 3
    assert papers[0]["title"] == "Paper 1: Operating Profitability and Asset Growth"

    thematic_papers = ingestor.fetch_thematic_papers(xml_text=MULTI_PAPER_ARXIV_XML)
    assert len(thematic_papers) == 3


def test_paper_rotation_and_seen_filtering():
    """Verify extracting hypothesis filters out seen titles and IDs to rotate papers."""
    # Default without filters: selects paper 0
    payload_0 = extract_economic_hypothesis(MULTI_PAPER_ARXIV_XML, selected_index=0)
    assert payload_0 is not None
    assert payload_0.anomaly_name == "Paper 1: Operating Profitability and Asset Growth"

    # Selecting specific index 1
    payload_1 = extract_economic_hypothesis(MULTI_PAPER_ARXIV_XML, selected_index=1)
    assert payload_1 is not None
    assert payload_1.anomaly_name == "Paper 2: Microstructure and Order Flow Imbalance"

    # Filter out paper 1 by seen_titles -> automatically rotates to paper 2
    seen_titles = ["Paper 1: Operating Profitability and Asset Growth"]
    payload_rotated = extract_economic_hypothesis(
        MULTI_PAPER_ARXIV_XML, seen_titles=seen_titles, selected_index=0
    )
    assert payload_rotated is not None
    assert (
        payload_rotated.anomaly_name
        == "Paper 2: Microstructure and Order Flow Imbalance"
    )

    # Filter out paper 1 and 2 by seen_ids -> rotates to paper 3
    seen_ids = [
        "http://arxiv.org/abs/2301.00001v1",
        "http://arxiv.org/abs/2301.00002v1",
    ]
    payload_rotated_3 = extract_economic_hypothesis(
        MULTI_PAPER_ARXIV_XML, seen_ids=seen_ids
    )
    assert payload_rotated_3 is not None
    assert (
        payload_rotated_3.anomaly_name
        == "Paper 3: Analyst Recommendation Revisions and Earnings Surprises"
    )

    # If all papers seen, fallback gracefully without crash
    all_seen = [
        "Paper 1: Operating Profitability and Asset Growth",
        "Paper 2: Microstructure and Order Flow Imbalance",
        "Paper 3: Analyst Recommendation Revisions and Earnings Surprises",
    ]
    payload_all_seen = extract_economic_hypothesis(
        MULTI_PAPER_ARXIV_XML, seen_titles=all_seen, selected_index=0
    )
    assert payload_all_seen is not None
    assert (
        payload_all_seen.anomaly_name
        == "Paper 1: Operating Profitability and Asset Growth"
    )


def test_fetch_arxiv_papers_with_seen_filter():
    """Verify fetch_arxiv_papers filters out already seen papers."""
    seen = ["Paper 1: Operating Profitability and Asset Growth"]
    papers = fetch_arxiv_papers(xml_text=MULTI_PAPER_ARXIV_XML, seen_titles=seen)
    assert len(papers) == 2
    assert all(
        p["title"] != "Paper 1: Operating Profitability and Asset Growth"
        for p in papers
    )


def test_extract_economic_hypothesis_horizon_and_proxy_diversity():
    """Verify expanded horizon detection (intraday, weekly, quarterly) and diverse proxies."""
    # Microstructure -> 1 day horizon, bid_ask_spread / order_flow_imbalance
    payload_hft = extract_economic_hypothesis(MULTI_PAPER_ARXIV_XML, selected_index=1)
    assert payload_hft is not None
    assert payload_hft.horizon.value == 1
    assert payload_hft.horizon.unit == HorizonUnit.DAYS
    assert payload_hft.expected_direction == ExpectedDirection.NEGATIVE
    assert (
        "order_flow_imbalance" in payload_hft.target_proxies
        or "bid_ask_spread" in payload_hft.target_proxies
    )

    # Analyst revisions -> 5 day horizon
    payload_rev = extract_economic_hypothesis(MULTI_PAPER_ARXIV_XML, selected_index=2)
    assert payload_rev is not None
    assert payload_rev.horizon.value == 5
    assert payload_rev.horizon.unit == HorizonUnit.DAYS
    assert (
        "analyst_revisions" in payload_rev.target_proxies
        or "earnings_surprise" in payload_rev.target_proxies
    )

    # Capital efficiency -> 60 day horizon
    payload_long = extract_economic_hypothesis(MULTI_PAPER_ARXIV_XML, selected_index=0)
    assert payload_long is not None
    assert payload_long.horizon.value == 60
    assert payload_long.horizon.unit == HorizonUnit.DAYS
    assert (
        "capital_efficiency" in payload_long.target_proxies
        or "operating_profitability" in payload_long.target_proxies
    )


def test_hypothesis_agent_prompts_prior_hypotheses_and_orthogonal_constraint():
    """Verify _hypothesis_agent injects prior hypotheses and orthogonal instructions into LLM prompt."""
    formulation = HypothesisFormulation(
        title="Microstructure Spread Reversal",
        statement="Intraday order flow imbalance produces mean-reverting alpha over 1-day holding horizon.",
        rationale="Transient liquidity shortages cause non-informational price concessions.",
        target_proxies=["bid_ask_spread", "order_flow_imbalance"],
        expected_direction="negative",
        holding_horizon_days=1,
        falsification_criteria=["Sharpe < 1.25", "Turnover > 0.70"],
        falsification_thresholds=[
            FalsificationMetricThreshold(
                metric="sharpe",
                operator="<",
                threshold=1.25,
                rationale="Sharpe too low",
            ),
            FalsificationMetricThreshold(
                metric="turnover",
                operator=">",
                threshold=0.70,
                rationale="Turnover too high",
            ),
        ],
        supporting_claim_ids=["claim-1"],
    )
    client = MockLLMClient(formulation)

    artifact = SourceArtifact(
        source_id="source-1",
        uri="https://export.arxiv.org/abs/2301.00002v1",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="a" * 64,
        byte_size=len(MULTI_PAPER_ARXIV_XML),
        text=MULTI_PAPER_ARXIV_XML,
        evidence_quality=EvidenceQuality.CITED,
    )
    packet = ResearchPacketBuilder().build([artifact], "Seed exploration")

    # Populate existing prior hypotheses in state
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")
    prior_hyp = ResearchHypothesis(
        hypothesis_id="hyp-prior-1",
        goal_id="goal-1",
        title="Operating Profitability Anomaly",
        statement="High operating cash flows drive positive multi-week cross-sectional returns.",
        tags=["initial"],
    )
    state["hypotheses"] = [prior_hyp.model_dump(mode="json")]

    output = _hypothesis_agent(state, llm_client=client)

    assert client.call_count == 1
    # Check that system prompt contains orthogonal / distinct instruction
    assert (
        "distinct and orthogonal" in client.last_system.lower()
        or "orthogonal" in client.last_system.lower()
    )
    # Check that user prompt contains prior hypothesis information
    assert (
        "prior / existing hypotheses" in client.last_user.lower()
        or "prior hypotheses" in client.last_user.lower()
        or "previous hypothesis" in client.last_user.lower()
    )
    assert (
        "Operating Profitability Anomaly" in client.last_user
        or "High operating cash flows" in client.last_user
    )

    hyp = output["current_hypothesis"]
    assert hyp["status"] == "ACTIVE"
    assert hyp["title"] == formulation.title


def test_theme_selector_string_iteration_index():
    """Verify ThemeSelector handles string iteration index gracefully."""
    selector = ThemeSelector(strategy="round_robin")
    t1 = selector.select_next_theme(iteration_index="iteration-1")
    t2 = selector.select_next_theme(iteration_index="iteration-2")
    assert t1 != t2
