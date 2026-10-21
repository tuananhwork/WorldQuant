"""Unit tests verifying LLMResearchIdea accepts long, detailed economic rationales without crashing."""

from brain_research.llm_contracts.synthesis import LLMResearchIdea


def test_llm_research_idea_accepts_rich_economic_rationale():
    """Verify that economic_rationale longer than 512 characters is accepted cleanly."""
    long_rationale = (
        "In liquid US large-cap equities, institutional investors and sell-side analysts systematically underreact "
        "to high-frequency machine-readable news sentiment shocks due to cognitive processing constraints and attention "
        "allocation bottlenecks. The delayed incorporation of qualitative sentiment into forward consensus estimates "
        "creates a persistent multi-week price drift as portfolio managers gradually adjust their target allocations, "
        "generating reliable cross-sectional alpha that is not rapidly arbitraged away by high-frequency market makers "
        "due to inventory risk and finite risk capital during earnings announcement cycles."
    )
    assert len(long_rationale) > 512  # Currently ~580 characters

    long_mechanism = (
        "Institutional attention constraints and career-risk aversion among sell-side analysts delay formal earnings "
        "forecast revisions following acute positive news sentiment spikes, causing transient mispricing."
    )

    idea = LLMResearchIdea(
        anomaly_name="News Sentiment Attention Lag Drift",
        market_mechanism=long_mechanism,
        economic_rationale=long_rationale,
        expected_direction="POSITIVE",
        holding_horizon_days=30,
        target_categories=["NEWS", "ANALYST"],
    )

    assert idea.economic_rationale == long_rationale
    assert idea.market_mechanism == long_mechanism
