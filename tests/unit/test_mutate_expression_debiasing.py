"""Unit tests for debiasing AlphaAgent.mutate_expression and turnover remediation."""

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.graph.nodes.evaluation_nodes_support import (
    build_evaluation_reflection_feedback,
)


class DummyGenerator:
    """Minimal generator dummy for testing AlphaAgent."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)


def test_build_evaluation_reflection_feedback_high_turnover_guidance() -> None:
    """Ensure reflection feedback for HIGH_TURNOVER includes quantitative guidance."""
    feedback = build_evaluation_reflection_feedback(
        candidate_expr="rank((open - close) / (high - low))",
        metrics={"sharpe": 1.5, "turnover": 0.85, "fitness": 1.1},
        rejection_reasons=["HIGH_TURNOVER"],
    )

    assert "HIGH_TURNOVER" in feedback
    assert "0.85" in feedback
