"""Unit tests for Intent Coherence and Primary vs Optional Intent scoping (Decision 75)."""

from datetime import datetime, timezone

from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    HypothesisFormulation,
    ResearchHypothesis,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _reconcile_formulation_intents,
)


def test_from_hypothesis_limits_required_intents_to_primary():
    """Verify CanonicalHypothesisCard.from_hypothesis extracts at most 2 primary required intents, moving remainder to proxies."""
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
    assert len(card.required_intents) <= 2
    assert card.required_intents == ["analyst_estimates", "sentiment_score"]
    # Check that additional intents are preserved in allowed_proxy_intents
    assert "volume" in card.allowed_proxy_intents
    assert "liquidity" in card.allowed_proxy_intents


def test_reconcile_formulation_intents_scopes_primary_intents():
    """Verify _reconcile_formulation_intents limits primary target_intents to 2 and moves others to proxies."""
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
    assert len(reconciled.target_intents) <= 2
    assert "returns" in reconciled.target_proxies
