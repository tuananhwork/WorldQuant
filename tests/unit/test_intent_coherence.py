"""Unit tests for Intent Coherence and Primary vs Optional Intent scoping (Decision 75)."""

from datetime import datetime, timezone

from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    ResearchHypothesis,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _reconcile_formulation_intents,
)
from brain_research.llm_contracts.hypothesis import HypothesisFormulation


def test_from_hypothesis_preserves_all_required_intents():
    """Verify all sourced hypothesis intents remain mandatory in the canonical card."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        title="Test Multi-Intent Hypothesis",
        statement="Capturing multi-analyst consensus migration while controlling for sentiment and volume.",
        expected_direction=ExpectedDirection.POSITIVE,
        target_intents=["analyst_estimates", "sentiment_score", "volume", "liquidity"],
        target_categories=["Analyst", "Social Media"],
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp)
    assert card.required_intents == [
        "analyst_estimates",
        "sentiment_score",
        "volume",
        "liquidity",
    ]
    assert card.allowed_proxy_intents == []


def test_reconcile_formulation_intents_preserves_supported_intents():
    """Verify catalog reconciliation never demotes a supported required intent."""
    catalog = default_catalog()
    formulation = HypothesisFormulation(
        title="Test Reconcile",
        statement="Test statement",
        rationale="Test rationale",
        expected_direction="positive",
        holding_horizon_days=22,
        target_intents=["sales_estimate_average", "sentiment", "adv20", "volume"],
        target_proxies=["returns"],
    )
    reconciled = _reconcile_formulation_intents(formulation, catalog)
    assert reconciled.target_intents == [
        "sales_estimate_average",
        "sentiment",
        "adv20",
        "volume",
    ]
    assert reconciled.target_proxies == ["returns"]


def test_reconcile_preserves_unavailable_required_intent_without_pivot():
    formulation = HypothesisFormulation(
        title="Cash flow yield",
        statement="Operating cash flow relative to enterprise value predicts returns.",
        rationale="Cash generation can be mispriced.",
        target_intents=["operating_cash_flow", "enterprise_value"],
    )

    reconciled = _reconcile_formulation_intents(formulation, default_catalog())

    assert reconciled.target_intents == ["operating_cash_flow", "enterprise_value"]
    assert reconciled.target_proxies == []
