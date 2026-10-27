from __future__ import annotations

from brain_research.graph.nodes.evaluation_nodes_support import (
    build_evaluation_reflection_feedback,
)


def test_reflection_feedback_is_expression_neutral() -> None:
    expression = "rank((open - close) / (high - low))"

    feedback = build_evaluation_reflection_feedback(
        candidate_expr=expression,
        metrics={"turnover": 0.85},
        rejection_reasons=["HIGH_TURNOVER"],
    )

    assert expression not in feedback
    assert "HIGH_TURNOVER" in feedback
    assert "turnover=0.8500" in feedback
    assert "ts_mean" not in feedback
    assert "ts_decay_linear" not in feedback
    assert "trade_when" not in feedback


def test_reflection_feedback_is_forwarded_for_all_rejections() -> None:
    """Sharpe/fitness failures must not lose the evaluate-to-mutation handoff."""
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank(close)",
        metrics={"sharpe": 0.2, "fitness": 0.1},
        rejection_reasons=["THRESHOLD_FAILED:sharpe", "THRESHOLD_FAILED:fitness"],
    )

    assert "THRESHOLD_FAILED:sharpe" in feedback
    assert "THRESHOLD_FAILED:fitness" in feedback
    assert feedback
