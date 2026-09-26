"""Unit tests for target_data_descriptions feature in domain models and context retrieval."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.context_compiler import retrieve_semantic_fields
from brain_research.application.planner import (
    ResearchGoal,
    ResearchOpportunity,
    ResearchPlanner,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.cartography import FactorTheme
from brain_research.domain.models import (
    HypothesisFormulation,
    ResearchClaim,
    ResearchHypothesis,
    ResearchPacket,
)


def test_hypothesis_formulation_target_data_descriptions_parsing():
    """Test that HypothesisFormulation parses and normalizes target_data_descriptions."""
    data = {
        "title": "Test Title",
        "statement": "Test Statement",
        "target_data_descriptions": "Consensus EPS estimates; 30-day target price change",
    }
    formulation = HypothesisFormulation.model_validate(data)
    assert formulation.target_data_descriptions == [
        "Consensus EPS estimates",
        "30-day target price change",
    ]


def test_research_hypothesis_target_data_descriptions():
    """Test ResearchHypothesis model contains target_data_descriptions."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-123",
        statement="Test hypothesis statement",
        target_data_descriptions=["Analyst revision 30d", "Free cash flow yield"],
    )
    assert hyp.target_data_descriptions == [
        "Analyst revision 30d",
        "Free cash flow yield",
    ]


def test_research_packet_target_data_descriptions():
    """Test ResearchPacket model contains target_data_descriptions."""
    now = datetime.now(timezone.utc)
    claim = ResearchClaim(
        claim_id="claim-1",
        text="Test claim text",
        source_ids=["src-1"],
        as_of=now,
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-123",
        source_manifest=["hash1"],
        claims=[claim],
        created_at=now,
        hypothesis="Test hypothesis statement",
        target_data_descriptions=["Quarterly sales growth year over year"],
    )
    assert packet.target_data_descriptions == ["Quarterly sales growth year over year"]


def test_context_compiler_uses_target_data_descriptions(monkeypatch):
    """Test retrieve_semantic_fields includes target_data_descriptions in vector search query."""
    captured_queries = []

    def mock_search_vector_datafields(query, top_k=50, **kwargs):
        captured_queries.append(query)
        return [{"name": "fnd_eps_rev", "score": 0.95}]

    import brain_research.adapters.vector_store as vs

    monkeypatch.setattr(vs, "search_vector_datafields", mock_search_vector_datafields)

    catalog = default_catalog()
    now = datetime.now(timezone.utc)
    claim = ResearchClaim(
        claim_id="claim-1",
        text="Test claim text",
        source_ids=["src-1"],
        as_of=now,
        leakage_checked=True,
    )
    packet = ResearchPacket(
        packet_id="pkt-1",
        source_manifest=["hash1"],
        claims=[claim],
        created_at=now,
        hypothesis="Analyst revisions drive asset price changes",
        target_field_keywords=["eps", "revision"],
        target_data_descriptions=["Analyst 30-day EPS consensus estimate revision"],
    )

    fields = retrieve_semantic_fields(catalog, packet, min_fields=1, max_fields=10)
    assert len(fields) > 0
    assert len(captured_queries) > 0
    query_text = captured_queries[0]
    assert "Analyst 30-day EPS consensus estimate revision" in query_text


def test_planner_formulate_opportunity_target_data_descriptions():
    """Test planner populates target_data_descriptions when formulating from opportunity."""
    planner = ResearchPlanner()
    goal = ResearchGoal(
        goal_id="g1",
        description="test goal",
        target_universe="TOP3000",
        target_region="USA",
    )
    opp = ResearchOpportunity(
        opportunity_id="opp1",
        theme=FactorTheme.ANALYST_SENTIMENT,
        title="Analyst Drift Opportunity",
        economic_rationale="Broker revision momentum drives post-earnings drift",
    )
    hyp = planner.formulate_hypothesis_from_opportunity(goal=goal, opportunity=opp)
    assert len(hyp.target_data_descriptions) > 0
    assert "Broker revision momentum" in hyp.target_data_descriptions[0]
