"""Unit tests for Finding 4: Objective Quantitative Diagnostic Feedback without Prescriptive Educational Text."""


from brain_research.graph.nodes.evaluation_nodes import (
    build_evaluation_reflection_feedback,
)


def test_reflection_feedback_is_objective_and_not_prescriptive():
    """Verify that build_evaluation_reflection_feedback outputs objective quantitative diagnostics
    and contains NO prescriptive instructional text ("Educational guidance", "apply subindustry...", etc.).
    """
    rejection_reasons = ["CONCENTRATED_WEIGHT", "LOW_SHARPE", "HIGH_TURNOVER"]
    metrics = {
        "sharpe": 0.45,
        "fitness": 0.30,
        "turnover": 0.85,
        "pnl": 150000.0,
    }
    policy = {
        "min_sharpe": 1.25,
        "min_fitness": 1.0,
        "max_turnover": 0.70,
    }

    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics=metrics,
        rejection_reasons=rejection_reasons,
        policy=policy,
    )

    forbidden_phrases = [
        "Educational guidance",
        "apply subindustry cross-sectional neutralization wrappers",
        "combining cross-sectional neutralization with multi-horizon temporal decay",
        "consider temporal smoothing over lookback horizons",
    ]

    for phrase in forbidden_phrases:
        assert phrase not in feedback, f"Prescriptive text found in reflection feedback: '{phrase}'"

    # Test low sharpe diagnostic specifically
    low_sharpe_feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics={"sharpe": 0.45, "fitness": 0.30, "turnover": 0.20, "pnl": 50000.0},
        rejection_reasons=["LOW_SHARPE"],
        policy=policy,
    )
    for phrase in forbidden_phrases:
        assert phrase not in low_sharpe_feedback

    assert "Sharpe=0.45" in low_sharpe_feedback
    assert "policy hurdle: 1.25" in low_sharpe_feedback
