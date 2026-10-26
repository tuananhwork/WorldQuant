"""Unit tests for SemanticResearchDeduplicator and Orthogonal Loop."""

from unittest.mock import MagicMock

from brain_research.application.research_dedup import SemanticResearchDeduplicator
from brain_research.application.research_synthesis import LLMResearchIdea
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_research import (
    ExpectedDirection,
    HypothesisStatus,
    ResearchHypothesis,
)


def test_semantic_deduplicator_detects_collision() -> None:
    # 1. Setup existing hypothesis in memory
    memory = ResearchMemory()
    prior_hyp = ResearchHypothesis(
        hypothesis_id="hyp-prior-1",
        title="Post Earnings Announcement Drift via Operating Cash Flow",
        anomaly_name="Operating Cash Flow Earnings Surprise",
        statement="Firms reporting abnormal operating cash flow relative to capex experience positive drift.",
        rationale="Firms with high operating cash flow relative to capital expenditure demonstrate capital discipline and pricing power.",
        mechanism="INSTITUTIONAL_UNDERREACTION",
        expected_direction=ExpectedDirection.POSITIVE,
        status=HypothesisStatus.ACTIVE,
    )
    memory.add_hypothesis(prior_hyp)

    deduplicator = SemanticResearchDeduplicator(memory=memory, threshold=0.75)

    # 2. Similar candidate idea (collision expected)
    colliding_idea = LLMResearchIdea(
        anomaly_name="Operating Cash Flow Capex Drift",
        factor_category="FUNDAMENTAL_EFFICIENCY",
        economic_rationale="Firms with high operating cash flow relative to capital expenditures demonstrate capital discipline and pricing power.",
        market_mechanism="INSTITUTIONAL_UNDERREACTION",
        expected_direction="POSITIVE",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=["cashflow_op", "capex"],
        target_data_descriptions=["operating cash flow", "capital expenditures"],
        holding_horizon_days=20,
    )

    res = deduplicator.check_similarity(colliding_idea)
    assert not res.is_unique, (
        f"Colliding idea should be rejected as non-unique, got max_sim={res.max_similarity}"
    )
    assert res.max_similarity > 0.75
    assert res.feedback_payload is not None
    assert "Operating Cash Flow" in res.feedback_payload.matched_anomaly_name

    # 3. Orthogonal candidate idea (unique expected)
    orthogonal_idea = LLMResearchIdea(
        anomaly_name="Options Implied Volatility Smirk Slope",
        factor_category="VOLATILITY_SKEW",
        economic_rationale="Asymmetric institutional demand for out-of-the-money puts steepens the volatility smirk, forecasting negative cross-sectional returns.",
        market_mechanism="OPTIONS_MARKET_INFORMED_FLOW",
        expected_direction="NEGATIVE",
        target_categories=["OPTIONS"],
        target_field_keywords=[
            "implied_volatility_put_30",
            "implied_volatility_call_30",
        ],
        target_data_descriptions=["put implied volatility", "call implied volatility"],
        holding_horizon_days=5,
    )

    res_ortho = deduplicator.check_similarity(orthogonal_idea)
    assert res_ortho.is_unique, (
        f"Orthogonal idea should be unique, got similarity {res_ortho.max_similarity}"
    )
    assert res_ortho.max_similarity < 0.75


def test_orthogonal_loop_retries_until_unique() -> None:
    memory = ResearchMemory()
    prior_hyp = ResearchHypothesis(
        hypothesis_id="hyp-prior-1",
        title="Momentum Anomaly",
        anomaly_name="Short Term Price Momentum",
        statement="Past returns over 12 months forecast positive returns over next month.",
        rationale="Investors underreact to sustained positive news drift.",
        mechanism="MOMENTUM_UNDERREACTION",
        expected_direction=ExpectedDirection.POSITIVE,
        status=HypothesisStatus.ACTIVE,
    )
    memory.add_hypothesis(prior_hyp)

    colliding_idea = LLMResearchIdea(
        anomaly_name="Short Term Price Momentum Reversal",
        factor_category="PRICE_MOMENTUM",
        economic_rationale="Investors underreact to sustained positive news drift over past 12 months.",
        market_mechanism="MOMENTUM_UNDERREACTION",
        expected_direction="POSITIVE",
        target_categories=["PRICE"],
        target_field_keywords=["returns", "close"],
        target_data_descriptions=["stock returns", "closing price"],
        holding_horizon_days=20,
    )

    unique_idea = LLMResearchIdea(
        anomaly_name="Supply Chain Customer Concentration Risk",
        factor_category="SUPPLY_CHAIN",
        economic_rationale="Suppliers with high customer concentration face pricing pressure when key customers report inventory contractions.",
        market_mechanism="SUPPLY_CHAIN_LEAD_LAG",
        expected_direction="NEGATIVE",
        target_categories=["SUPPLY_CHAIN", "FUNDAMENTAL"],
        target_field_keywords=["sales", "operating_income"],
        target_data_descriptions=["supplier sales", "operating income"],
        holding_horizon_days=30,
    )

    mock_generator = MagicMock()
    # First call returns colliding idea, second call returns unique idea
    mock_generator.generate_idea.side_effect = [colliding_idea, unique_idea]

    deduplicator = SemanticResearchDeduplicator(
        memory=memory, threshold=0.78, max_retries=3
    )
    final_idea, dedup_res = deduplicator.generate_orthogonal_idea(
        generator=mock_generator,
        topic="Multi-Timeframe Trend & Momentum",
    )

    assert final_idea.anomaly_name == "Supply Chain Customer Concentration Risk"
    assert dedup_res.is_unique
    assert mock_generator.generate_idea.call_count == 2
