"""Unit tests for long-horizon hypothesis deduplication (ADR-215)."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.application.research_synthesis import (
    SemanticResearchDeduplicator,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.llm_contracts.synthesis import LLMResearchIdea
from brain_research.persistence.models import Base, ResearchHypothesisRecord
from brain_research.persistence.runtime import DomainStateRepository


@pytest.fixture
def test_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_load_historical_hypothesis_signatures_and_dedup(test_db):
    """Verify that SemanticResearchDeduplicator with long-horizon signatures detects duplicate."""
    repo = DomainStateRepository(test_db)
    now = datetime.now(timezone.utc)

    # Pre-seed 60 hypotheses into the DB
    with Session(test_db) as session, session.begin():
        for i in range(60):
            title = f"Hypothesis Title {i}"
            stmt = (
                f"Market inefficiency around factor {i} predicts returns over 30 days."
            )
            if i == 55:  # Old hypothesis, beyond 50 limit!
                title = "Cash Flow Earnings Quality & Accrual Persistence Arbitrage"
                stmt = "Differentiating genuine economic earnings from working capital accruals."
            session.add(
                ResearchHypothesisRecord(
                    hypothesis_id=f"hyp-{i}",
                    run_id="run-old",
                    packet_id=f"pkt-{i}",
                    goal_id="goal-1",
                    title=title,
                    statement=stmt,
                    status="ACTIVE",
                    rationale="rationale",
                    created_at=now,
                    updated_at=now,
                )
            )

    signatures = repo.load_historical_hypothesis_signatures(limit=100)
    assert len(signatures) == 60

    # Initialize deduplicator with an empty memory, but pass 60 historical signatures
    dedup = SemanticResearchDeduplicator(
        memory=ResearchMemory(),
        threshold=0.75,
        existing_items=signatures,
    )

    # Candidate idea matching the old hypothesis (i=55)
    candidate_idea = LLMResearchIdea(
        anomaly_name="Cash Flow Earnings Quality & Accrual Persistence Arbitrage",
        market_mechanism="Firms with high working capital accruals suffer from earnings quality decay that analysts miss.",
        economic_rationale="Differentiating genuine economic earnings from working capital accruals over intermediate horizons.",
        expected_direction="POSITIVE",
        holding_horizon_days=30,
        target_categories=["Fundamental", "Analyst"],
        target_field_keywords=["accruals", "cashflow", "net_income"],
        target_data_descriptions=[
            "Net operating working capital",
            "Operating cash flow",
        ],
    )

    result = dedup.check_similarity(candidate_idea)

    # Should detect collision with the historical hypothesis
    assert result.is_unique is False
    assert result.max_similarity > 0.75
    assert (
        result.matched_title
        == "Cash Flow Earnings Quality & Accrual Persistence Arbitrage"
    )
    assert result.feedback_payload is not None


def test_orthogonal_hypothesis_passes_long_horizon_dedup(test_db):
    """Verify that a truly distinct research hypothesis passes deduplication."""
    repo = DomainStateRepository(test_db)
    now = datetime.now(timezone.utc)

    # Pre-seed 60 hypotheses into the DB
    with Session(test_db) as session, session.begin():
        for i in range(60):
            session.add(
                ResearchHypothesisRecord(
                    hypothesis_id=f"hyp-{i}",
                    run_id="run-old",
                    packet_id=f"pkt-{i}",
                    goal_id="goal-1",
                    title=f"Accruals and Cash Flow Disparity {i}",
                    statement=f"Cash flow vs accrual divergence {i}",
                    status="ACTIVE",
                    rationale="rationale",
                    created_at=now,
                    updated_at=now,
                )
            )

    signatures = repo.load_historical_hypothesis_signatures(limit=100)
    dedup = SemanticResearchDeduplicator(
        memory=ResearchMemory(),
        threshold=0.75,
        existing_items=signatures,
    )

    orthogonal_idea = LLMResearchIdea(
        anomaly_name="Supply Chain Lead-Time Lag and Shipping Backlog Spillover",
        market_mechanism="Upstream supplier backlog delays inventory delivery, suppressing downstream customer revenue with a 60-day lag.",
        economic_rationale="Cross-firm information transmission friction between shipping container backlogs and downstream inventory turnover.",
        expected_direction="NEGATIVE",
        holding_horizon_days=60,
        target_categories=["Fundamental", "Model"],
        target_field_keywords=[
            "supplier_delay",
            "inventory_turnover",
            "shipping_backlog",
        ],
        target_data_descriptions=[
            "Supplier lead-time index",
            "Days sales of inventory",
        ],
    )

    result = dedup.check_similarity(orthogonal_idea)
    assert result.is_unique is True
    assert result.max_similarity < 0.75
