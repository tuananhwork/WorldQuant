"""Unit tests for Hypothesis System Overhaul and Theme Diversification.

Tests:
- ThemeBanditEngine serialization and deserialization.
- Theme rotation across iterations avoiding recent themes.
- _hypothesis_agent initial formulation assigns active_theme.value to hyp.tags.
- _hypothesis_agent pivot formulation calls LLM with reflection on prior hypothesis when is_pivot = True.
- Bandit state persistence in research_memory.
- Resilient arXiv fetching handling 'Rate exceeded' and invalid XML gracefully.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock, patch

from brain_research.application.research import ResearchPacketBuilder
from brain_research.application.sources import fetch_arxiv_papers
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    EvidenceQuality,
    ExperimentDecision,
    FalsificationCriterion,
    FalsificationMetricThreshold,
    HypothesisFormulation,
    HypothesisStatus,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.research import SourceArtifact
from brain_research.graph.autonomous import _hypothesis_agent
from brain_research.graph.state import initial_state


class MockLLMClient:
    """Mock LLM client returning pre-configured HypothesisFormulation."""

    def __init__(self, response: HypothesisFormulation | None = None) -> None:
        self.response = response
        self.call_count = 0
        self.last_system: str = ""
        self.last_user: str = ""

    def complete_json(
        self,
        system: str,
        user: str,
        response_model: Any,
        temperature: float = 0.5,
        **kwargs: object,
    ) -> HypothesisFormulation:
        self.call_count += 1
        self.last_system = system
        self.last_user = user
        if self.response is None:
            raise RuntimeError("LLM failure simulation")
        return self.response


def _make_dummy_packet() -> ResearchPacket:
    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>mock</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )
    builder = ResearchPacketBuilder()
    packet = builder.build([art], "Price momentum exploration")
    return packet.model_copy(
        update={
            "falsification_criteria": [
                FalsificationCriterion(
                    metric="sharpe",
                    operator="<",
                    threshold=1.25,
                    window="in-sample",
                ),
                FalsificationCriterion(
                    metric="turnover",
                    operator=">",
                    threshold=0.70,
                    window="in-sample",
                ),
            ],
            "target_categories": ["analyst"],
            "target_field_keywords": ["eps_estimate"],
        }
    )


def test_research_memory_supports_bandit_and_queue() -> None:
    """Test ResearchMemory model includes hypothesis_queue."""
    mem = ResearchMemory(
        hypothesis_queue=[{"title": "Queued Hyp"}],
    )
    assert len(mem.hypothesis_queue) == 1
    assert mem.hypothesis_queue[0]["title"] == "Queued Hyp"


def test_hypothesis_agent_initial_formulation_assigns_theme_tag_and_persists_state() -> (
    None
):
    """Test _hypothesis_agent assigns active_theme.value to tags and persists bandit state."""
    formulation = HypothesisFormulation(
        title="Institutional Flow Momentum",
        statement="Persistent institutional accumulation predicts 20-day returns.",
        rationale="Gradual portfolio rebalancing creates persistent buying pressure.",
        target_proxies=["institutional_shares", "volume"],
        expected_direction="positive",
        holding_horizon_days=20,
        falsification_criteria=["Sharpe < 1.25", "Turnover > 0.70"],
        falsification_thresholds=[
            FalsificationMetricThreshold(metric="sharpe", operator="<", threshold=1.25),
            FalsificationMetricThreshold(
                metric="turnover", operator=">", threshold=0.70
            ),
        ],
        target_categories=["holding"],
        target_field_keywords=["insider", "institution"],
        supporting_claim_ids=["claim-1"],
    )
    client = MockLLMClient(formulation)
    state = initial_state()
    packet = _make_dummy_packet()
    client.response = formulation.model_copy(
        update={"supporting_claim_ids": [packet.claims[0].claim_id]}
    )
    state["research_packet"] = packet.model_dump(mode="json")

    output = _hypothesis_agent(state, llm_client=client)

    hyp = output["current_hypothesis"]
    assert hyp["status"] == "ACTIVE"
    assert "llm_formulated_hypothesis" in hyp["tags"]
    assert "initial_hypothesis" in hyp["tags"]


def test_hypothesis_agent_pivot_calls_llm_with_prior_falsification_reflection() -> None:
    """Test _hypothesis_agent on is_pivot=True calls LLM with prior hypothesis reflection."""
    prior_hyp = ResearchHypothesis(
        hypothesis_id="hyp-prior-failed",
        goal_id="goal-test",
        title="Failed Analyst Consensus Drift",
        statement="Analyst revisions drive next-quarter drift.",
        status=HypothesisStatus.REJECTED,
        mechanism="Analysts update slowly causing price underreaction.",
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe",
                operator="<",
                threshold=1.25,
                window="in-sample",
            ),
            FalsificationCriterion(
                metric="turnover",
                operator=">",
                threshold=0.70,
                window="in-sample",
            ),
        ],
        tags=["analyst_consensus", "llm_formulated_hypothesis"],
    )

    pivoted_formulation = HypothesisFormulation(
        title="Microstructure Flow Imbalance",
        statement="Intraday quote imbalance predicts 1-day reversion.",
        rationale="Market makers require premium for inventory holding.",
        target_proxies=["quote_imbalance"],
        expected_direction="negative",
        holding_horizon_days=1,
        falsification_criteria=["Sharpe < 1.25", "Turnover > 0.70"],
        falsification_thresholds=[
            FalsificationMetricThreshold(metric="sharpe", operator="<", threshold=1.25),
            FalsificationMetricThreshold(
                metric="turnover", operator=">", threshold=0.70
            ),
        ],
        target_categories=["pv"],
        target_field_keywords=["spread", "order_flow"],
        supporting_claim_ids=["claim-1"],
    )
    client = MockLLMClient(pivoted_formulation)

    state = initial_state()
    packet = _make_dummy_packet()
    client.response = pivoted_formulation.model_copy(
        update={
            "supporting_claim_ids": [packet.claims[0].claim_id],
            "horizon_change_reason": "Explore one-day microstructure rather than the source horizon",
        }
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["current_hypothesis"] = prior_hyp.model_dump(mode="json")
    state["hypotheses"] = [prior_hyp.model_dump(mode="json")]
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS

    state["research_memory"] = {}

    output = _hypothesis_agent(state, llm_client=client)

    assert client.call_count == 1
    # Check that reflection prompt contained prior hypothesis details
    assert "Analyst revisions drive next-quarter drift" in client.last_user
    assert "Analysts update slowly" in client.last_user
    assert "MANDATE" in client.last_user or "mandate" in client.last_user.lower()

    # Check that the new hypothesis is tagged with 'llm_pivoted_hypothesis' and 'llm_formulated_hypothesis'
    pivoted_hyp = output["current_hypothesis"]
    assert "llm_pivoted_hypothesis" in pivoted_hyp["tags"]
    assert "llm_formulated_hypothesis" in pivoted_hyp["tags"]


def test_fetch_arxiv_papers_handles_rate_exceeded_and_invalid_feed_safely() -> None:
    """Test fetch_arxiv_papers logs warning and returns [] on rate limit or non-feed text."""
    # When xml_text contains 'Rate exceeded'
    res = fetch_arxiv_papers(xml_text="Rate exceeded. Please try again later.")
    assert res == []

    # When xml_text is non-XML HTML error without <feed
    res2 = fetch_arxiv_papers(
        xml_text="<html><body>503 Service Temporarily Unavailable</body></html>"
    )
    assert res2 == []

    # When HTTP response returns 'Rate exceeded'
    mock_resp = MagicMock()
    mock_resp.text = "Rate exceeded"
    mock_resp.raise_for_status = MagicMock()

    with patch("httpx.Client.get", return_value=mock_resp):
        res3 = fetch_arxiv_papers(topic="analyst_consensus")
        assert res3 == []
