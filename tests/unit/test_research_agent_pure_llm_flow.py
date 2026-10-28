"""Unit tests for end-to-end Pure-LLM research packet assembly and ResearchAgent integration."""

from unittest.mock import MagicMock

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.research_dedup import SemanticResearchDeduplicator
from brain_research.application.research_synthesis import (
    LLMResearchIdea,
    PureLLMResearchGenerator,
    assemble_research_packet_from_llm_idea,
)
from brain_research.config import load_settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    ResearchPacket,
)
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.research_nodes import _research_agent


def test_assemble_research_packet_from_llm_idea() -> None:
    catalog = default_catalog()
    idea = LLMResearchIdea(
        anomaly_name="Operating Profit Guidance Drift",
        factor_category="ANALYST_SENTIMENT",
        economic_rationale="Firms providing upward revisions in operating profit guidance outperform peers as analysts gradually adjust revenue targets.",
        market_mechanism="ANALYST_CONSERVATISM_AND_UNDERREACTION",
        expected_direction="POSITIVE",
        target_categories=["ANALYST", "FUNDAMENTAL"],
        target_field_keywords=["operating_profit_min_guidance", "sales_min_guidance"],
        target_concepts=[
            "minimum operating profit guidance provided by management",
            "minimum quarterly sales guidance",
        ],
        holding_horizon_days=15,
        falsification_criteria=[
            "Turnover exceeds 40% due to frequent guidance updates"
        ],
    )

    packet = assemble_research_packet_from_llm_idea(
        idea,
        catalog=catalog,
        lineage_id="test-lineage",
        call_id="test-call",
        iteration_id="iteration-1",
        topic="Analyst Estimates & Earnings Momentum",
    )

    assert isinstance(packet, ResearchPacket)
    assert packet.evidence_quality == EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED
    assert packet.title == "Operating Profit Guidance Drift"
    assert packet.mechanism == "ANALYST_CONSERVATISM_AND_UNDERREACTION"
    assert packet.expected_direction == ExpectedDirection.POSITIVE
    assert packet.horizon is not None
    assert packet.horizon.value == 15
    assert len(packet.claims) == 2
    assert len(packet.target_categories) > 0
    assert len(packet.target_field_keywords) > 0


def test_research_agent_synthesizes_pure_llm_packet() -> None:
    settings = load_settings()
    catalog = default_catalog()
    mock_llm = MagicMock()

    idea = LLMResearchIdea(
        anomaly_name="Cashflow Asset Turnover Efficiency",
        factor_category="FUNDAMENTAL_EFFICIENCY",
        economic_rationale="High ratio of operating cashflow to total assets indicates capital efficiency.",
        market_mechanism="CAPITAL_EFFICIENCY",
        expected_direction="POSITIVE",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=["cashflow_op", "assets"],
        target_concepts=["cash flow from operations", "total assets"],
        holding_horizon_days=20,
    )
    mock_llm.complete_json.return_value = idea

    generator = PureLLMResearchGenerator(mock_llm, settings=settings, catalog=catalog)
    memory = ResearchMemory()
    deduplicator = SemanticResearchDeduplicator(memory=memory, threshold=0.78)

    agent = ResearchAgent(
        settings=settings,
        allowed_hosts=set(settings.research_allowed_hosts),
        memory=memory,
        research_generator=generator,
        research_deduplicator=deduplicator,
    )

    packet = agent.synthesize_pure_llm_packet(
        topic="Capital efficiency and asset turnover",
    )

    assert packet is not None
    assert packet.evidence_quality == EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED
    assert packet.title == "Cashflow Asset Turnover Efficiency"
    assert len(packet.claims) >= 2


def test_langgraph_research_node_pure_llm_resilience() -> None:
    settings = load_settings()
    catalog = default_catalog()
    mock_llm = MagicMock()

    idea = LLMResearchIdea(
        anomaly_name="Residual Momentum and Idiosyncratic Risk",
        factor_category="MULTI_TIMEFRAME_TREND",
        economic_rationale="Residual returns after removing market factor exposures exhibit persistent cross-sectional momentum.",
        market_mechanism="FACTOR_MOMENTUM_UNDERREACTION",
        expected_direction="POSITIVE",
        target_categories=["PRICE", "MODEL"],
        target_field_keywords=["returns", "beta_last_90_days_spy"],
        target_concepts=["stock returns", "market beta"],
        holding_horizon_days=10,
    )
    mock_llm.complete_json.return_value = idea

    generator = PureLLMResearchGenerator(mock_llm, settings=settings, catalog=catalog)
    memory = ResearchMemory()
    deduplicator = SemanticResearchDeduplicator(memory=memory, threshold=0.78)

    agent = ResearchAgent(
        settings=settings,
        allowed_hosts=set(settings.research_allowed_hosts),
        memory=memory,
        research_generator=generator,
        research_deduplicator=deduplicator,
    )

    state = initial_state(run_id="run-pure-llm-1")
    state["research_topic"] = "Multi-Timeframe Trend & Momentum"

    node_fn = _research_agent(
        provider=None,
        seed_packet=None,
        research_agent=agent,
    )

    out_state = node_fn(state)

    assert out_state["audit_events"][-1]["event_type"] == "RESEARCH_PACKET_ACCEPTED"
    assert out_state["research_packet"] is not None
    assert (
        out_state["research_packet"]["evidence_quality"]
        == EvidenceQuality.SYNTHETIC_LLM_DEDUPLICATED.value
    )


def test_resolve_packet_pure_llm_fails_closed_without_paper_fetching(
    monkeypatch,
) -> None:
    settings = load_settings()
    settings.research_engine_mode = "pure_llm"
    agent = ResearchAgent(
        settings=settings,
        allowed_hosts=set(settings.research_allowed_hosts),
    )
    # Generator is None or fails
    agent.research_generator = None

    thematic_called = False

    def mock_build_thematic(*args, **kwargs):
        nonlocal thematic_called
        thematic_called = True
        return ["https://export.arxiv.org/abs/2101.00001"]

    monkeypatch.setattr(
        "brain_research.application.sources.build_research_sources",
        mock_build_thematic,
        raising=False,
    )

    resolved = agent.resolve_packet(
        existing=None,
        seed=None,
        topic="VOLATILITY_RISK",
        force_refresh=True,
    )

    assert resolved is None
    assert thematic_called is False, (
        "Must not call build_thematic_sources in pure_llm mode"
    )


def test_resolve_packet_pure_llm_exception_fails_closed(monkeypatch) -> None:
    settings = load_settings()
    settings.research_engine_mode = "pure_llm"
    mock_gen = MagicMock()
    agent = ResearchAgent(
        settings=settings,
        allowed_hosts=set(settings.research_allowed_hosts),
        research_generator=mock_gen,
    )

    # Force synthesize_pure_llm_packet to raise
    def mock_synthesize(*args, **kwargs):
        raise RuntimeError("LLM rate limit or network unreachable")

    monkeypatch.setattr(agent, "synthesize_pure_llm_packet", mock_synthesize)

    thematic_called = False

    def mock_build_thematic(*args, **kwargs):
        nonlocal thematic_called
        thematic_called = True
        return ["https://export.arxiv.org/abs/2101.00001"]

    monkeypatch.setattr(
        "brain_research.application.sources.build_research_sources",
        mock_build_thematic,
        raising=False,
    )

    resolved = agent.resolve_packet(
        existing=None,
        seed=None,
        topic="VOLATILITY_RISK",
        force_refresh=True,
    )

    assert resolved is None
    assert thematic_called is False, (
        "Must fail closed without falling back to paper fetching"
    )


def test_non_unique_idea_accepted_after_retries_is_reported(caplog) -> None:  # type: ignore[no-untyped-def]
    import logging

    settings = load_settings()
    mock_llm = MagicMock()
    mock_llm.complete_json.return_value = LLMResearchIdea(
        anomaly_name="Repeated Capital Efficiency Thesis",
        factor_category="FUNDAMENTAL_EFFICIENCY",
        economic_rationale="High ratio of operating cashflow to total assets indicates capital efficiency.",
        market_mechanism="CAPITAL_EFFICIENCY",
        expected_direction="POSITIVE",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=["cashflow_op", "assets"],
        target_concepts=["cash flow from operations", "total assets"],
        holding_horizon_days=20,
    )
    memory = ResearchMemory()
    deduplicator = SemanticResearchDeduplicator(memory=memory, threshold=0.78)
    deduplicator.check_similarity = MagicMock(  # type: ignore[method-assign]
        return_value=MagicMock(
            is_unique=False,
            max_similarity=0.93,
            matched_title="Earlier Thesis",
            feedback_payload=None,
        )
    )
    agent = ResearchAgent(
        settings=settings,
        allowed_hosts=set(settings.research_allowed_hosts),
        memory=memory,
        research_generator=PureLLMResearchGenerator(
            mock_llm, settings=settings, catalog=default_catalog()
        ),
        research_deduplicator=deduplicator,
    )

    with caplog.at_level(logging.WARNING):
        packet = agent.synthesize_pure_llm_packet(topic="Capital efficiency")

    assert packet is not None
    assert any("similarity" in r.getMessage().lower() for r in caplog.records)
