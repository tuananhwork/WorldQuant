"""Unit tests for ADR-177: Cross-Iteration Factor Saturation & Exhaustion Memory.

Verifies:
1. Field cluster extraction and statistical exhaustion detection across prior experiments.
2. Objective formatting of saturated clusters, elite anchors, and unexplored fields.
3. Accurate field token representation in compact single-experiment feedback.
4. Strict compliance with LLM_PROMPT_RULES.md (English-only, no sample alphas, no prescriptive code).
"""

from brain_research.application.generation.feedback import (
    analyze_field_cluster_exhaustion,
    build_field_exhaustion_feedback,
    lint_prompt_compliance,
)
from brain_research.application.generation.feedback_prior import (
    _format_compact_experiment_feedback,
    extract_expression_field_tokens,
)


def test_extract_expression_field_tokens():
    """Extract non-group, non-operator field names from FASTEXPR formula."""
    expr = "group_neutralize(subtract(rank(divide(volume, max(sharesout, 0.001))), rank(ts_backfill(parkinson_volatility_10, 5))), subindustry)"
    fields = extract_expression_field_tokens(expr)
    assert "volume" in fields
    assert "sharesout" in fields
    assert "parkinson_volatility_10" in fields
    assert "subindustry" not in fields  # Grouping fields must be excluded
    assert "rank" not in fields  # Operators must be excluded


def test_analyze_field_cluster_exhaustion_detects_saturated_and_elite_clusters():
    """Identify saturated clusters (>= 3 attempts with low Sharpe) and elite anchors (Sharpe >= 1.00)."""
    prior_experiments = [
        # Saturated cluster: volume + adv20 + parkinson (tried 3 times, all Sharpe < 0.3)
        {
            "candidate": {
                "expression": "subtract(rank(divide(volume, max(adv20, 1))), rank(parkinson_volatility_10))"
            },
            "metrics": {"sharpe": 0.11, "returns": 0.015, "turnover": 0.20},
        },
        {
            "candidate": {
                "expression": "subtract(ts_rank(divide(volume, max(adv20, 1)), 10), ts_rank(parkinson_volatility_10, 10))"
            },
            "metrics": {"sharpe": -0.69, "returns": -0.025, "turnover": 0.35},
        },
        {
            "candidate": {
                "expression": "subtract(zscore(divide(volume, max(adv20, 1))), zscore(parkinson_volatility_10))"
            },
            "metrics": {"sharpe": 0.20, "returns": 0.022, "turnover": 0.18},
        },
        # Elite anchor: volume + sharesout + parkinson (Sharpe 1.10)
        {
            "candidate": {
                "expression": "subtract(group_rank(divide(volume, max(sharesout, 0.001)), subindustry), group_rank(ts_backfill(parkinson_volatility_10, 5), subindustry))"
            },
            "metrics": {
                "sharpe": 1.10,
                "returns": 0.0674,
                "turnover": 0.215,
                "margin": 0.000627,
            },
        },
    ]

    active_fields = [
        "volume",
        "adv20",
        "sharesout",
        "parkinson_volatility_10",
        "implied_volatility_mean_skew_20",
        "amihud_illiquidity",
    ]
    analysis = analyze_field_cluster_exhaustion(prior_experiments, active_fields)

    # Check saturated cluster
    assert len(analysis.saturated_clusters) >= 1
    sat = analysis.saturated_clusters[0]
    assert "volume" in sat.fields
    assert "adv20" in sat.fields
    assert sat.attempts == 3
    assert sat.best_sharpe == 0.20

    # Check elite anchor
    assert len(analysis.elite_anchors) >= 1
    elite = analysis.elite_anchors[0]
    assert "sharesout" in elite.fields
    assert elite.best_sharpe == 1.10

    # Check unexplored fields
    assert "implied_volatility_mean_skew_20" in analysis.unexplored_fields
    assert "amihud_illiquidity" in analysis.unexplored_fields
    assert "volume" not in analysis.unexplored_fields


def test_build_field_exhaustion_feedback_formatting_and_compliance():
    """Format empirical exhaustion map into clean English prompt feedback without prompt priming."""
    prior_experiments = [
        {
            "candidate": {
                "expression": "subtract(rank(divide(volume, max(adv20, 1))), rank(parkinson_volatility_10))"
            },
            "metrics": {"sharpe": 0.11, "returns": 0.015, "turnover": 0.20},
        },
        {
            "candidate": {
                "expression": "subtract(ts_rank(divide(volume, max(adv20, 1)), 10), ts_rank(parkinson_volatility_10, 10))"
            },
            "metrics": {"sharpe": -0.69, "returns": -0.025, "turnover": 0.35},
        },
        {
            "candidate": {
                "expression": "subtract(zscore(divide(volume, max(adv20, 1))), zscore(parkinson_volatility_10))"
            },
            "metrics": {"sharpe": 0.20, "returns": 0.022, "turnover": 0.18},
        },
        {
            "candidate": {
                "expression": "subtract(group_rank(divide(volume, max(sharesout, 0.001)), subindustry), group_rank(ts_backfill(parkinson_volatility_10, 5), subindustry))"
            },
            "metrics": {
                "sharpe": 1.10,
                "returns": 0.0674,
                "turnover": 0.215,
                "margin": 0.000627,
            },
        },
    ]

    active_fields = [
        "volume",
        "adv20",
        "sharesout",
        "parkinson_volatility_10",
        "implied_volatility_mean_skew_20",
    ]
    analysis = analyze_field_cluster_exhaustion(prior_experiments, active_fields)
    feedback_text = build_field_exhaustion_feedback(analysis)

    assert "EMPIRICAL FIELD-PAIR EXPLORATION & SATURATION MAP:" in feedback_text
    assert "Saturated Field Combinations" in feedback_text
    assert "High-Performance Anchor Combinations" in feedback_text
    assert "Under-Explored Mapped Fields:" in feedback_text
    assert "implied_volatility_mean_skew_20" in feedback_text

    # Strict compliance check
    violations = lint_prompt_compliance(feedback_text)
    assert not violations, f"Prompt compliance violations: {violations}"


def test_compact_experiment_feedback_shows_explicit_fields():
    """Compact feedback must display the actual fields used instead of generic '(Prior signal in this theme)'."""
    expr = (
        "subtract(rank(divide(volume, max(adv20, 1))), rank(parkinson_volatility_10))"
    )
    line = _format_compact_experiment_feedback(
        expr=expr,
        sharpe=0.20,
        turnover=0.18,
        fitness=0.10,
        reasons=["LOW_SHARPE"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.00,
        is_positive=False,
        fields_used=["volume", "adv20", "parkinson_volatility_10"],
    )

    assert "[volume, adv20, parkinson_volatility_10]" in line
    violations = lint_prompt_compliance(line)
    assert not violations, f"Prompt compliance violations: {violations}"
