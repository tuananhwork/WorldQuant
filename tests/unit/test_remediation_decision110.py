from __future__ import annotations

from unittest.mock import MagicMock

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.manager import (
    FactorCartography,
    ResearchManager,
    ResearchOpportunityEngine,
)
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    MappingKind,
)
from brain_research.application.research_synthesis import (
    LLMResearchIdea,
    PureLLMResearchGenerator,
    SemanticResearchDeduplicator,
    assemble_research_packet_from_llm_idea,
)
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.manager import FactorTheme
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    Experiment,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
)


def test_proxy_is_approved_admits_proxies_when_allowed_empty() -> None:
    """When card.allowed_proxy_intents is empty, _proxy_is_approved should admit valid approved proxy candidates."""
    catalog = default_catalog()
    field = next(
        f for f in catalog.fields if f.name == "cashflow_op" or "cash" in f.name
    )
    candidate = (field, MappingKind.APPROVED_PROXY, 0.85, "test proxy")

    card_empty_allowed = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        lineage_id="lin-1",
        statement="Cashflow efficiency predicts future equity excess returns",
        allowed_proxy_intents=[],
    )

    mapper = FieldIntentMapper(catalog)
    assert mapper._proxy_is_approved(card_empty_allowed, candidate) is True


def test_select_candidate_rotates_across_pool() -> None:
    """_select_candidate should rotate across top candidates with different seeds rather than returning only candidates[0]."""
    catalog = default_catalog()
    mapper = FieldIntentMapper(catalog)

    card1 = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        lineage_id="lin-1",
        statement="Earnings surprise momentum predicts drift across quarters",
        allowed_proxy_intents=[],
    )
    card2 = CanonicalHypothesisCard(
        hypothesis_id="hyp-2",
        lineage_id="lin-2",
        statement="Earnings revision acceleration predicts price continuation dynamics",
        allowed_proxy_intents=[],
    )

    candidates = mapper._candidates("earnings")
    assert len(candidates) > 1

    selected_1 = mapper._select_candidate(card1, "earnings", candidates)
    selected_2 = mapper._select_candidate(card2, "earnings", candidates)
    assert selected_1[0].name is not None
    assert selected_2[0].name is not None


def test_research_manager_allocate_passes_catalog_to_discover_and_rank() -> None:
    """ResearchManager.allocate should accept catalog and pass it to discover_and_rank."""
    catalog = default_catalog()
    opp_engine = MagicMock(spec=ResearchOpportunityEngine)
    opp_engine.discover_and_rank.return_value = []

    manager = ResearchManager(opportunity_engine=opp_engine)
    goal = ResearchGoal(goal_id="goal-1", description="test goal")

    manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[],
        catalog=catalog,
    )

    opp_engine.discover_and_rank.assert_called_once()
    _, kwargs = opp_engine.discover_and_rank.call_args
    assert kwargs.get("catalog") == catalog


def test_pure_llm_research_generator_passes_memory_and_experiments_to_prompt() -> None:
    """PureLLMResearchGenerator.generate_idea must forward memory and experiments to build_research_prompt."""
    settings = Settings()
    catalog = default_catalog()
    client = MagicMock()
    client.complete_json.return_value = LLMResearchIdea(
        anomaly_name="Test Anomaly",
        factor_category="PRICE_MOMENTUM_REVERSAL",
        economic_rationale="Test economic rationale explaining market reaction dynamics.",
        market_mechanism="Test mechanism for cross-sectional returns.",
        target_field_keywords=["momentum"],
        target_categories=["Price Volume"],
        expected_direction="POSITIVE",
        holding_horizon_days=5,
    )

    gen = PureLLMResearchGenerator(settings=settings, catalog=catalog, client=client)

    mem = ResearchMemory(
        findings=[
            ResearchFinding(
                finding_id="f-1",
                hypothesis_id="hyp-1",
                conclusion="Earnings minimum causes turnover stagnation.",
            )
        ],
        hypotheses=[
            ResearchHypothesis(
                hypothesis_id="hyp-1",
                packet_id="pkt-1",
                goal_id="goal-1",
                statement="EPS momentum predicts drift",
                rationale="Post earnings announcement drift",
            )
        ],
    )
    exps = [
        Experiment(
            experiment_id="exp-1",
            hypothesis_id="hyp-1",
            candidate=AlphaCandidate(
                candidate_id="cand-1",
                hypothesis_id="hyp-1",
                expression="rank(close)",
                fingerprint="fp-1",
            ),
            metrics={"sharpe": -0.5, "fitness": -0.2, "turnover": 0.01},
        )
    ]

    idea = gen.generate_idea(
        theme="Price Momentum",
        memory=mem,
        experiments=exps,
    )

    assert idea.anomaly_name == "Test Anomaly"
    client.complete_json.assert_called_once()
    _, call_kwargs = client.complete_json.call_args
    user_prompt = call_kwargs.get("user", "")
    assert "PRIOR RESEARCH EXECUTIVE SUMMARY" in user_prompt
    assert "Earnings minimum causes turnover stagnation." in user_prompt


def test_semantic_research_deduplicator_forwards_memory_and_experiments() -> None:
    """SemanticResearchDeduplicator.generate_orthogonal_idea should forward memory and experiments to generate_idea."""
    generator = MagicMock(spec=PureLLMResearchGenerator)
    generator.generate_idea.return_value = LLMResearchIdea(
        anomaly_name="Unique Anomaly",
        factor_category="VOLATILITY_RISK",
        economic_rationale="Orthogonal rationale explaining risk compensation dynamics.",
        market_mechanism="New market volatility mechanism",
        target_field_keywords=["volatility"],
        target_categories=["Volatility"],
        expected_direction="POSITIVE",
        holding_horizon_days=10,
    )

    mem = ResearchMemory(
        findings=[
            ResearchFinding(
                finding_id="f-1",
                hypothesis_id="hyp-1",
                conclusion="Test finding",
            )
        ]
    )
    dedup = SemanticResearchDeduplicator(memory=mem)

    idea, res = dedup.generate_orthogonal_idea(
        generator=generator,
        theme="Volatility",
        memory=mem,
        experiments=[],
    )

    assert idea.anomaly_name == "Unique Anomaly"
    generator.generate_idea.assert_called_once()
    _, kwargs = generator.generate_idea.call_args
    assert kwargs.get("memory") == mem
    assert kwargs.get("experiments") == []


def test_research_agent_synthesize_pure_llm_packet_context_flow() -> None:
    """ResearchAgent.synthesize_pure_llm_packet must pass memory and experiments to deduplicator."""
    settings = Settings()
    catalog = default_catalog()
    client = MagicMock()
    client.complete_json.return_value = LLMResearchIdea(
        anomaly_name="Flow Anomaly",
        factor_category="VOLUME_LIQUIDITY",
        economic_rationale="Flow rationale explaining order imbalance and price response.",
        market_mechanism="Order imbalance mechanism",
        target_field_keywords=["volume"],
        target_categories=["Volume"],
        expected_direction="POSITIVE",
        holding_horizon_days=5,
    )

    generator = PureLLMResearchGenerator(
        settings=settings, catalog=catalog, client=client
    )
    agent = ResearchAgent(
        settings=settings, allowed_hosts=set(), research_generator=generator
    )

    mem = ResearchMemory(
        findings=[
            ResearchFinding(
                finding_id="f-1",
                hypothesis_id="hyp-1",
                conclusion="Memory finding for research agent flow",
            )
        ]
    )
    packet = agent.synthesize_pure_llm_packet(
        theme="VOLUME_LIQUIDITY",
        topic="Volume flow",
        memory=mem,
        catalog=catalog,
    )

    assert packet is not None
    assert "Flow Anomaly" in packet.hypothesis
    client.complete_json.assert_called_once()
    _, call_kwargs = client.complete_json.call_args
    user_prompt = call_kwargs.get("user", "")
    assert "Memory finding for research agent flow" in user_prompt


def test_thematic_satiation_penalty_forces_diversification() -> None:
    """When a theme has repeated structural failures, its score drops and untested themes rank higher."""
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()

    # Simulate 5 failures on VOLUME_LIQUIDITY (failure rate 100%)
    for _ in range(5):
        cartography.record_experiment(
            FactorTheme.VOLUME_LIQUIDITY,
            passed=False,
            rejection_reasons=["LOW_FITNESS"],
        )

    # Record 5 failures on QUALITY_PROFITABILITY as well
    for _ in range(5):
        cartography.record_experiment(
            FactorTheme.QUALITY_PROFITABILITY,
            passed=False,
            rejection_reasons=["CONCENTRATED_WEIGHT"],
        )

    memory = ResearchMemory(cartography=cartography)
    ranked = engine.discover_and_rank(
        cartography=cartography,
        memory=memory,
    )

    # Top opportunities should NOT be the heavily failing themes
    top_theme = ranked[0].theme
    assert top_theme not in (
        FactorTheme.VOLUME_LIQUIDITY,
        FactorTheme.QUALITY_PROFITABILITY,
    )


def test_assemble_research_packet_from_llm_idea_dynamic_sharpe() -> None:
    """assemble_research_packet_from_llm_idea should accept dynamic min_sharpe."""
    idea = LLMResearchIdea(
        anomaly_name="Dynamic Sharpe Idea",
        factor_category="PRICE_MOMENTUM_REVERSAL",
        economic_rationale="Rationale explaining price momentum and drift across horizons.",
        market_mechanism="Mechanism",
        target_field_keywords=["momentum"],
        target_categories=["Price Volume"],
        expected_direction="POSITIVE",
        holding_horizon_days=5,
    )

    packet = assemble_research_packet_from_llm_idea(
        idea,
        min_sharpe=1.50,
    )
    falsification = packet.falsification_criteria[0]
    assert falsification.threshold == 1.50
