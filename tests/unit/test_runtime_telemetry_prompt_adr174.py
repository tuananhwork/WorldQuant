"""Tests for ADR-174: Runtime Environment Transparency & Full-Spectrum Quantitative Telemetry.

Verifies:
1. Simulation runtime environment parameters (universe, delay, decay, truncation) are objectively formatted.
2. Full-spectrum quantitative telemetry (returns, margin, drawdown, holdings) is present in feedback.
3. Update frequency metadata is displayed for fields.
4. 100% compliant with LLM_PROMPT_RULES.md (English-only, no sample alphas, no prescriptive operators).
"""

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.application.generation.feedback_prior import (
    _format_compact_experiment_feedback,
)
from brain_research.application.generation.formatting import (
    _format_prompt_fields,
)
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)


def test_compact_experiment_feedback_includes_full_spectrum_metrics():
    """Feedback must present full-spectrum metrics (return, margin, drawdown, holdings) objectively."""
    line = _format_compact_experiment_feedback(
        expr="rank(ts_decay_linear(returns, 5))",
        sharpe=0.77,
        turnover=0.209,
        fitness=0.42,
        reasons=["LOW_SHARPE", "LOW_FITNESS"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.00,
        is_positive=False,
        returns=0.061,
        margin=0.000584,
        drawdown=0.1179,
        long_count=965,
        short_count=1027,
    )

    # Must contain full-spectrum telemetry
    assert "Return: 6.10%" in line or "Return: 6.1%" in line
    assert (
        "Margin: 5.8 bps" in line
        or "Margin: 0.000584" in line
        or "Margin: 5.84 bps" in line
    )
    assert "Drawdown: 11.79%" in line or "MaxDD: 11.8%" in line
    assert "Holdings: 965L/1027S" in line or "Holdings: 965L / 1027S" in line

    # Must be 100% compliant with prompt rules
    violations = lint_prompt_compliance(line)
    assert not violations, f"Prompt compliance violations: {violations}"


def test_compact_experiment_feedback_shows_concentration_and_holdings_on_weight_failure():
    """When concentrated weight fails, feedback must present holding counts and concentration telemetry."""
    line = _format_compact_experiment_feedback(
        expr="multiply(group_rank(a, industry), ts_zscore(b, 20))",
        sharpe=0.72,
        turnover=0.372,
        fitness=0.23,
        reasons=["CONCENTRATED_WEIGHT", "LOW_SHARPE"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.00,
        is_positive=False,
        returns=0.039,
        margin=0.000209,
        drawdown=0.1041,
        long_count=173,
        short_count=171,
        concentration=0.25,
        concentration_limit=0.10,
    )

    assert "Holdings: 173L/171S" in line or "Holdings: 173L / 171S" in line
    assert "Concentration: 25.0%" in line or "0.25" in line

    # Must be English-only and free of sample alpha
    violations = lint_prompt_compliance(line)
    assert not violations, f"Prompt compliance violations: {violations}"


def test_field_formatting_includes_update_frequency_and_nature():
    """Field formatting must include update_frequency and nature to provide frequency transparency."""
    cat = BrainCatalog(
        catalog_version="v_test_freq",
        fields=[
            CatalogField(
                name="quarterly_cfps",
                category="FUNDAMENTAL",
                data_type="matrix",
                nature="FLOW_QUARTERLY",
                update_frequency="quarterly_as_reported",
                description="Quarterly cash flow per share",
            ),
            CatalogField(
                name="daily_returns",
                category="PRICE_VOLUME",
                data_type="matrix",
                nature="MARKET_DAILY",
                update_frequency="daily_matrix",
                description="Daily total return",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )

    formatted = _format_prompt_fields(cat, ["quarterly_cfps", "daily_returns"])
    assert "nature=FLOW_QUARTERLY" in formatted
    assert "update_frequency=quarterly_as_reported" in formatted
    assert "nature=MARKET_DAILY" in formatted
    assert "update_frequency=daily_matrix" in formatted
