"""Unit tests for Cartography, Opportunity Engine, and Manager Allocation."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.manager import (
    ResearchManager,
    ResearchOpportunityEngine,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.manager import (
    FactorCartography,
    ResearchAction,
    ResearchBudget,
    ResearchOpportunity,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    HypothesisStatus,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.graph.autonomous import _allocation_contract_targets


def test_factor_cartography_recording() -> None:
    cartography = FactorCartography()
    assert cartography.get_experiment_count("PRICE_VOLUME") == 0
    assert cartography.get_failure_rate("PRICE_VOLUME") == 0.0

    # Record 1 failed experiment
    cartography.record_experiment(
        theme="PRICE_VOLUME",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
        fields_used=["close", "open"],
    )
    assert cartography.get_experiment_count("PRICE_VOLUME") == 1
    assert cartography.get_failure_rate("PRICE_VOLUME") == 1.0
    assert (
        "HIGH_TURNOVER"
        in cartography.theme_failure_patterns["PRICE_VOLUME"]
    )
    assert "close" in cartography.explored_field_tokens

    # Record 1 passed experiment
    cartography.record_experiment(
        theme="PRICE_VOLUME",
        passed=True,
    )
    assert cartography.get_experiment_count("PRICE_VOLUME") == 2
    assert cartography.get_failure_rate("PRICE_VOLUME") == 0.5


def test_opportunity_engine_unexplored_bonus() -> None:
    engine = ResearchOpportunityEngine()
    cartography = FactorCartography()
    memory = ResearchMemory()

    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    assert len(opps) > 0
    for opp in opps:
        assert opp.score > 0.0
        assert opp.status == "OPEN"
        assert len(opp.candidate_fields) > 0


def test_price_allocation_keywords_do_not_become_model_intents() -> None:
    """Search vocabulary must not remap a price thesis to an analyst proxy."""
    categories, keywords, intents = _allocation_contract_targets(
        "PRICE_VOLUME",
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
                theme="FUNDAMENTAL_VALUATION",
                title="Unrelated valuation",
                economic_rationale="book value",
            )
        ],
    )

    allocation = manager.allocate(
        goal=goal, hypotheses=[], experiments=[], packet=packet
    )

    assert allocation.selected_theme == "Analyst" or allocation.selected_opportunity_id != ""
    assert allocation.selected_opportunity_id != ""
    assert allocation.metadata["packet_id"] == packet.packet_id
    assert allocation.metadata["target_categories"] == ["Analyst"]
    assert allocation.objective.endswith("Estimate revision persistence")


def test_opportunity_engine_covers_all_dataset_categories() -> None:
    """discover_and_rank() must return opportunities based on catalog/dataset categories."""
    engine = ResearchOpportunityEngine()
    assert not hasattr(engine, "get_dynamic_theme_template"), (
        "get_dynamic_theme_template() must be removed. Opportunities are dataset-driven."
    )
    cartography = FactorCartography()
    memory = ResearchMemory()
    opps = engine.discover_and_rank(cartography=cartography, memory=memory)
    assert len(opps) > 0
    # Each opportunity must have a non-empty title and rationale (dataset-derived)
    for opp in opps:
        assert opp.title, f"Opportunity for {opp.theme} must have a title"
        assert opp.economic_rationale, f"Opportunity for {opp.theme} must have an economic_rationale"
        assert opp.score > 0.0, f"Opportunity for {opp.theme} must have positive score"
