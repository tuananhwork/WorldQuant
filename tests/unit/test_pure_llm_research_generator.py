"""Unit tests for PureLLMResearchGenerator and LLMResearchIdea schema."""

from unittest.mock import MagicMock

from brain_research.application.generation import lint_prompt_compliance
from brain_research.application.research_synthesis import (
    LLMResearchIdea,
    OrthogonalFeedbackPayload,
    PureLLMResearchGenerator,
)
from brain_research.config import load_settings
from brain_research.domain.alpha import default_catalog


def test_llm_research_idea_schema_validation() -> None:
    idea = LLMResearchIdea(
        anomaly_name="Cashflow Capex Decoupling Drift",
        factor_category="FUNDAMENTAL_EFFICIENCY",
        economic_rationale="Firms with high operating cash flow relative to capital expenditure demonstrate capital discipline and pricing power.",
        market_mechanism="INSTITUTIONAL_UNDERREACTION",
        expected_direction="POSITIVE",
        target_categories=["FUNDAMENTAL", "EARNINGS"],
        target_field_keywords=["cashflow_op", "capex", "sales"],
        target_data_descriptions=[
            "operating cash flow from business operations",
            "capital expenditures on fixed assets and equipment",
        ],
        holding_horizon_days=20,
        falsification_criteria=[
            "Signal turns negative during high interest rate tightening cycles",
        ],
    )

    assert idea.anomaly_name == "Cashflow Capex Decoupling Drift"
    assert idea.holding_horizon_days == 20
    assert len(idea.target_field_keywords) == 3


def test_pure_llm_research_generator_prompt_compliance() -> None:
    settings = load_settings()
    catalog = default_catalog()
    mock_client = MagicMock()
    generator = PureLLMResearchGenerator(
        mock_client, settings=settings, catalog=catalog
    )

    system_prompt, user_prompt = generator.build_research_prompt(
        theme="Fundamental Data & Financial Ratios",
        goal=None,
    )

    # 1. Verify prompt is in English and has no non-English diacritics
    assert not lint_prompt_compliance(system_prompt)
    assert not lint_prompt_compliance(user_prompt)

    # 2. Verify negative constraints when feedback payload is provided
    feedback = OrthogonalFeedbackPayload(
        attempt=1,
        max_retries=4,
        max_similarity=0.86,
        matched_anomaly_name="Operating Cash Flow Momentum",
        matched_economic_rationale="Operating cash flow growth predicts quarterly drift.",
        rejected_mechanisms=["Capital reinvestment efficiency", "Cash flow growth"],
        suggested_alternative_themes=["Options Implied Skew", "Analyst Dispersion"],
    )

    sys_fb, user_fb = generator.build_research_prompt(
        theme="Fundamental Data & Financial Ratios",
        feedback=feedback,
    )

    assert not lint_prompt_compliance(sys_fb)
    assert not lint_prompt_compliance(user_fb)
    assert "ORTHOGONAL QUANTITATIVE RESEARCH DIRECTIVE" in user_fb
    assert "Operating Cash Flow Momentum" in user_fb


def test_pure_llm_research_generator_invokes_client() -> None:
    settings = load_settings()
    catalog = default_catalog()
    mock_client = MagicMock()

    expected_idea = LLMResearchIdea(
        anomaly_name="Implied Volatility Term Structure Slope",
        factor_category="VOLATILITY_SKEW",
        economic_rationale="Steepening options implied volatility slope indicates asymmetric downside hedging demand by institutional investors.",
        market_mechanism="OPTIONS_MARKET_INFORMED_FLOW",
        expected_direction="NEGATIVE",
        target_categories=["OPTIONS", "VOLATILITY"],
        target_field_keywords=[
            "implied_volatility_call_30",
            "implied_volatility_put_30",
        ],
        target_data_descriptions=[
            "30-day implied volatility for call options",
            "30-day implied volatility for put options",
        ],
        holding_horizon_days=10,
        falsification_criteria=[
            "Signal performance vanishes in low volatility regimes"
        ],
    )
    mock_client.complete_json.return_value = expected_idea

    generator = PureLLMResearchGenerator(
        mock_client, settings=settings, catalog=catalog
    )
    idea = generator.generate_idea(theme="Volume & Volatility Dynamics")

    assert idea.anomaly_name == "Implied Volatility Term Structure Slope"
    assert mock_client.complete_json.called
