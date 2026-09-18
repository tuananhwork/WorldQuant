from brain_research.domain.models import CanonicalHypothesisCard


def test_canonical_hypothesis_card_caps_required_intents_to_4():
    intents_28 = [
        "est_eps", "est_sales", "est_ebitda", "est_net_income", "est_recommendation",
        "target_price", "target_price_mean", "eps_estimate", "recommendation_mean", "eps_revisions",
        "rating_upgrade_ratio", "eps_est_revision", "esg_score", "esg_environmental", "esg_social",
        "esg_governance", "sent_buzz", "sent_sentiment_score", "news_volume", "sentiment_score",
        "news_count", "eps", "min_net_income_guidance", "rev", "gross_margin", "operating_margin",
        "ebitda", "sales"
    ]
    card = CanonicalHypothesisCard(
        hypothesis_id="hyp-1",
        lineage_id="hyp-1",
        statement="Test hypothesis capping",
        required_intents=intents_28,
    )
    assert len(card.required_intents) <= 4
    assert card.required_intents == intents_28[:4]

def test_from_hypothesis_caps_required_intents_to_4():
    intents_28 = [f"intent_{i}" for i in range(28)]
    card = CanonicalHypothesisCard.from_hypothesis(
        {
            "hypothesis_id": "hyp-2",
            "statement": "Test from_hypothesis capping",
            "required_intents": intents_28,
        }
    )
    assert len(card.required_intents) <= 4
    assert card.required_intents == intents_28[:4]
