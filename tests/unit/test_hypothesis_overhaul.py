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
from brain_research.application.thematic_research import fetch_arxiv_papers
from brain_research.application.theme_diversification import ThemeBanditEngine
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    EvidenceQuality,
    ExperimentDecision,
    FalsificationCriterion,
    FalsificationMetricThreshold,
    HypothesisFormulation,
    HypothesisStatus,
    InvestmentThemeEnum,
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


def test_theme_bandit_serialization_and_deserialization() -> None:
    """Test to_dict and from_dict on ThemeBanditEngine."""
    engine = ThemeBanditEngine(exploration_constant=2.0)
    engine.record_result(InvestmentThemeEnum.SHORT_INTEREST, success=True, reward=1.5)
    engine.record_result(InvestmentThemeEnum.ESG_ALTERNATIVE, success=False, reward=0.0)

    data = engine.to_dict()
    assert isinstance(data, dict)
    assert data["exploration_constant"] == 2.0
    assert data["trials"]["short_interest"] == 1
    assert data["successes"]["short_interest"] == 1
    assert data["total_reward"]["short_interest"] == 1.5
    assert data["trials"]["esg_alternative"] == 1
    assert data["successes"]["esg_alternative"] == 0

    restored = ThemeBanditEngine.from_dict(data)
    assert restored.c == 2.0
    assert restored.trials[InvestmentThemeEnum.SHORT_INTEREST] == 1
    assert restored.successes[InvestmentThemeEnum.SHORT_INTEREST] == 1
    assert restored.total_reward[InvestmentThemeEnum.SHORT_INTEREST] == 1.5
    assert restored.trials[InvestmentThemeEnum.ESG_ALTERNATIVE] == 1
    assert restored.successes[InvestmentThemeEnum.ESG_ALTERNATIVE] == 0


def test_theme_rotation_avoids_recent_themes() -> None:
    """Test that select_next_theme rotates and avoids the 2 most recent themes."""
    engine = ThemeBanditEngine()
    # Mark all themes as explored once
    for t in engine.themes:
        engine.record_result(t, success=True, reward=1.0)

    recent = ["analyst_consensus", "short_interest"]
    chosen = engine.select_next_theme(recent)
    assert chosen not in {
        InvestmentThemeEnum.ANALYST_CONSENSUS,
        InvestmentThemeEnum.SHORT_INTEREST,
    }

    recent2 = [chosen.value, "institutional_flow"]
    chosen2 = engine.select_next_theme(recent2)
    assert chosen2 not in {chosen, InvestmentThemeEnum.INSTITUTIONAL_FLOW}


def test_research_memory_supports_bandit_and_queue() -> None:
    """Test ResearchMemory model includes theme_bandit_state and hypothesis_queue."""
    mem = ResearchMemory(
        theme_bandit_state={"trials": {"analyst_consensus": 2}},
        hypothesis_queue=[{"title": "Queued Hyp"}],
    )
    assert mem.theme_bandit_state == {"trials": {"analyst_consensus": 2}}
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
    state["research_packet"] = _make_dummy_packet().model_dump(mode="json")

    output = _hypothesis_agent(state, llm_client=client)

    hyp = output["current_hypothesis"]
    assert hyp["status"] == "ACTIVE"
    # Tag must have active_theme.value at index 0
    assert len(hyp["tags"]) >= 2
    active_theme_str = hyp["tags"][0]
    norm_theme = ThemeBanditEngine.normalize_theme(active_theme_str)
    assert norm_theme in ThemeBanditEngine().themes
    assert "llm_formulated_hypothesis" in hyp["tags"]
    assert "initial_hypothesis" in hyp["tags"]

    # Check persistence in research_memory
    res_mem = output.get("research_memory")
    assert res_mem is not None
    assert "theme_bandit_state" in res_mem
    bandit_state = res_mem["theme_bandit_state"]
    assert bandit_state["trials"][active_theme_str] >= 1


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
    state["research_packet"] = _make_dummy_packet().model_dump(mode="json")
    state["current_hypothesis"] = prior_hyp.model_dump(mode="json")
    state["hypotheses"] = [prior_hyp.model_dump(mode="json")]
    state["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS

    # Give prior bandit state so analyst_consensus was tried
    initial_bandit = ThemeBanditEngine()
    initial_bandit.record_result(
        InvestmentThemeEnum.ANALYST_CONSENSUS, success=False, reward=0.0
    )
    state["research_memory"] = {"theme_bandit_state": initial_bandit.to_dict()}

    output = _hypothesis_agent(state, llm_client=client)

    assert client.call_count == 1
    # Check that reflection prompt contained prior hypothesis details
    assert "Analyst revisions drive next-quarter drift" in client.last_user
    assert "Analysts update slowly" in client.last_user
    assert "MANDATE" in client.last_user or "mandate" in client.last_user.lower()

    # Check that the new hypothesis is tagged with the pivot theme and 'llm_pivoted_hypothesis'
    pivoted_hyp = output["current_hypothesis"]
    assert "llm_pivoted_hypothesis" in pivoted_hyp["tags"]
    pivot_theme = pivoted_hyp["tags"][0]
    # It should not repeat analyst_consensus
    assert pivot_theme != "analyst_consensus"

    # Verify updated bandit state is in output research_memory
    res_mem = output["research_memory"]
    assert res_mem["theme_bandit_state"]["trials"][pivot_theme] >= 1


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
        res3 = fetch_arxiv_papers(theme="analyst_consensus")
        assert res3 == []
