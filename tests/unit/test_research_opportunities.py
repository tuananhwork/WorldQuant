"""Unit tests for Cartography, Opportunity Engine, and Manager Allocation."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.manager import (
    ResearchManager,
    ResearchOpportunityEngine,
)
from brain_research.application.planner import ResearchPlanner
from brain_research.domain.alpha import default_catalog
from brain_research.domain.manager import (
    FactorCartography,
    FactorTheme,
    ResearchAction,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    HypothesisStatus,
    InvestmentThemeEnum,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.domain.portfolio import PortfolioAssessment
from brain_research.graph.autonomous import _allocation_contract_targets


def test_factor_cartography_recording() -> None:
    cartography = FactorCartography()
    assert cartography.get_experiment_count(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 0
    assert cartography.get_failure_rate(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 0.0

    # Record 1 failed experiment
    cartography.record_experiment(
        theme=FactorTheme.PRICE_MOMENTUM_REVERSAL,
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
        fields_used=["close", "open"],
    )
    assert cartography.get_experiment_count(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 1
    assert cartography.get_failure_rate(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 1.0
    assert (
        "HIGH_TURNOVER"
        in cartography.theme_failure_patterns[FactorTheme.PRICE_MOMENTUM_REVERSAL.value]
    )
    assert "close" in cartography.explored_field_tokens

    # Record 1 passed experiment
    cartography.record_experiment(
        theme=FactorTheme.PRICE_MOMENTUM_REVERSAL,
        passed=True,
    )
    assert cartography.get_experiment_count(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 2
    assert cartography.get_failure_rate(FactorTheme.PRICE_MOMENTUM_REVERSAL) == 0.5


def test_opportunity_engine_unexplored_bonus() -> None:
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()

    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    assert len(opps) == len(FactorTheme)
    for opp in opps:
        assert opp.score > 0.0
        assert opp.status == "OPEN"
        assert len(opp.candidate_fields) > 0


def test_opportunity_engine_penalizes_repeated_failures() -> None:
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()

    # Record 4 consecutive failures on Price Momentum
    for _ in range(4):
        cartography.record_experiment(
            theme=FactorTheme.PRICE_MOMENTUM_REVERSAL,
            passed=False,
            rejection_reasons=["HIGH_TURNOVER"],
        )

    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    price_opp = next(o for o in opps if o.theme == FactorTheme.PRICE_MOMENTUM_REVERSAL)
    fund_opp = next(o for o in opps if o.theme == FactorTheme.FUNDAMENTAL_VALUATION)

    # Fundamental Valuation should rank higher than repeated failed Price Momentum
    assert fund_opp.score > price_opp.score
    assert price_opp.failure_penalty > 0.30


def test_opportunity_engine_favors_orthogonal_portfolio_themes() -> None:
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()

    # Portfolio assessment with Price expression
    portfolio = PortfolioAssessment(
        candidate_id="cand-1",
        expression="ts_decay_linear(rank(close), 5)",
        is_structurally_novel=True,
    )

    opps = engine.discover_and_rank(
        cartography=cartography, memory=memory, portfolio=portfolio
    )
    price_opp = next(o for o in opps if o.theme == FactorTheme.PRICE_MOMENTUM_REVERSAL)
    fund_opp = next(o for o in opps if o.theme == FactorTheme.FUNDAMENTAL_VALUATION)

    assert fund_opp.portfolio_orthogonality >= price_opp.portfolio_orthogonality


def test_price_reversal_opportunity_no_hardcoded_templates() -> None:
    """Price reversal allocation uses dataset-driven opportunities, not hardcoded templates.

    Updated from Phase 1 refactor: DYNAMIC_THEME_TEMPLATES has been removed.
    This test now verifies the new behavior: discover_and_rank() returns dataset-based
    opportunities without any hardcoded template titles.
    """
    engine = ResearchOpportunityEngine()
    # DYNAMIC_THEME_TEMPLATES must be removed (verified by test_manager_no_hardcode.py)
    assert not hasattr(engine, "DYNAMIC_THEME_TEMPLATES"), (
        "DYNAMIC_THEME_TEMPLATES must be removed. Use discover_and_rank() instead."
    )
    # Verify discover_and_rank still returns PRICE_MOMENTUM_REVERSAL opportunities
    cartography = FactorCartography()
    memory = ResearchMemory()
    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    price_opps = [o for o in opps if o.theme == FactorTheme.PRICE_MOMENTUM_REVERSAL]
    assert len(price_opps) >= 1, "discover_and_rank must return PRICE_MOMENTUM_REVERSAL opportunity"
    # Dataset-based: title should NOT contain the old hardcoded template string
    for opp in price_opps:
        assert "Multi-Horizon Trend Exhaustion & Contrarian Reversal" not in opp.title


def test_price_allocation_keywords_do_not_become_model_intents() -> None:
    """Search vocabulary must not remap a price thesis to an analyst proxy."""
    categories, keywords, intents = _allocation_contract_targets(
        InvestmentThemeEnum.PRICE_VOLUME_REVERSION,
        default_catalog(),
        {
            "target_categories": ["Price Volume", "Technical"],
            "target_keywords": ["momentum", "reversal", "exhaustion"],
        },
    )

    assert categories == ["PRICE_VOLUME"]
    assert keywords == ["momentum", "reversal", "exhaustion"]
    assert intents == ["volume", "returns"]
    assert "momentum" not in intents


def test_research_manager_allocates_opportunity_when_hypotheses_exhausted() -> None:
    memory = ResearchMemory()
    manager = ResearchManager(
        memory=memory, budget=ResearchBudget(max_total_experiments=10)
    )

    goal = ResearchGoal(
        goal_id="goal-test",
        description="Autonomous quantitative test goal",
        max_hypotheses=3,
        max_experiments_per_hypothesis=2,
    )
    hyp1 = ResearchHypothesis(
        hypothesis_id="hyp-exhausted-1",
        goal_id=goal.goal_id,
        statement="Exhausted hypothesis",
        status=HypothesisStatus.ABANDONED,
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[hyp1],
        experiments=[],
    )

    assert alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
    assert alloc.selected_opportunity_id is not None
    assert alloc.selected_theme is not None
    assert "opportunity" in alloc.objective.lower()


def test_research_manager_normalizes_explicit_investment_theme_alias() -> None:
    manager = ResearchManager(
        memory=ResearchMemory(),
        budget=ResearchBudget(max_total_experiments=10),
    )
    goal = ResearchGoal(
        goal_id="goal-theme-alias",
        description="Explicit theme routing",
        max_hypotheses=1,
        max_experiments_per_hypothesis=2,
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[],
        preferred_theme="price_volume_reversion",
    )

    assert alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
    assert alloc.selected_theme == FactorTheme.PRICE_MOMENTUM_REVERSAL.value


def test_fresh_packet_without_ranked_theme_gets_packet_derived_opportunity(
    monkeypatch,
) -> None:
    from brain_research.domain.models import ResearchPacket

    manager = ResearchManager(
        memory=ResearchMemory(), budget=ResearchBudget(max_total_experiments=10)
    )
    goal = ResearchGoal(
        goal_id="packet-goal", description="packet allocation", max_hypotheses=1
    )
    packet = ResearchPacket(
        packet_id="packet-analyst",
        source_manifest=["source"],
        claims=[
            {
                "claim_id": "c1",
                "text": "analyst revision effect",
                "source_ids": ["source"],
                "as_of": datetime.now(timezone.utc),
                "leakage_checked": True,
            }
        ],
        hypothesis="Analyst estimate revisions predict returns",
        title="Estimate revision persistence",
        theme="ANALYST_SENTIMENT",
        target_categories=["Analyst"],
        target_field_keywords=["estimate", "revision"],
        created_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr(
        manager.opportunity_engine,
        "discover_and_rank",
        lambda **kwargs: [
            ResearchOpportunity(
                theme=FactorTheme.FUNDAMENTAL_VALUATION,
                title="Unrelated valuation",
                economic_rationale="book value",
            )
        ],
    )

    allocation = manager.allocate(
        goal=goal, hypotheses=[], experiments=[], packet=packet
    )

    assert allocation.selected_theme == FactorTheme.ANALYST_SENTIMENT.value
    assert allocation.selected_opportunity_id != ""
    assert allocation.metadata["packet_id"] == packet.packet_id
    assert allocation.metadata["target_categories"] == ["Analyst"]
    assert allocation.objective.endswith("Estimate revision persistence")


def test_planner_formulate_from_opportunity() -> None:
    planner = ResearchPlanner()
    goal = ResearchGoal(
        goal_id="goal-planner",
        description="Autonomous quantitative research planner goal",
    )
    opp = ResearchOpportunity(
        theme=FactorTheme.QUALITY_PROFITABILITY,
        title="Quality Profitability Spread",
        economic_rationale="ROIC and margin compounders outperform peers.",
        candidate_fields=["roic", "gross_margin"],
        suggested_operators=["group_rank", "rank"],
    )

    hyp = planner.formulate_hypothesis_from_opportunity(goal=goal, opportunity=opp)
    assert hyp.status == HypothesisStatus.ACTIVE
    assert "roic" in hyp.statement.lower()
    assert FactorTheme.QUALITY_PROFITABILITY.value in hyp.tags
    assert "autonomous_opportunity" in hyp.tags


def test_opportunity_engine_covers_all_factor_themes() -> None:
    """discover_and_rank() must return one opportunity per FactorTheme.

    Updated from Phase 1 refactor: DYNAMIC_THEME_TEMPLATES and get_dynamic_theme_template()
    have been removed. This test now verifies the dataset-driven replacement produces
    opportunities for all themes.
    """
    engine = ResearchOpportunityEngine()
    assert not hasattr(engine, "get_dynamic_theme_template"), (
        "get_dynamic_theme_template() must be removed. Opportunities are dataset-driven."
    )
    cartography = FactorCartography()
    memory = ResearchMemory()
    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    assert len(opps) == len(FactorTheme), (
        f"discover_and_rank must return one opportunity per FactorTheme. "
        f"Expected {len(FactorTheme)}, got {len(opps)}"
    )
    # Each opportunity must have a non-empty title and rationale (dataset-derived)
    for opp in opps:
        assert opp.title, f"Opportunity for {opp.theme} must have a title"
        assert opp.economic_rationale, f"Opportunity for {opp.theme} must have an economic_rationale"
        assert opp.score > 0.0, f"Opportunity for {opp.theme} must have positive score"
