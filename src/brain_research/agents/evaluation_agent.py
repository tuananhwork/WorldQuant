"""Evaluation capability boundary."""

from __future__ import annotations

from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import EvaluationDecision, SimulationResult


class EvaluationAgent:
    """Score reconciled results using an immutable policy and no write tools."""

    def __init__(self, policy: EvaluationPolicy) -> None:
        self.policy = policy

    def evaluate(
        self,
        *,
        candidate_id: str,
        simulation: SimulationResult,
        expression: str | None = None,
    ) -> EvaluationDecision:
        expr = expression
        if expr is None and hasattr(simulation, "expression"):
            expr = getattr(simulation, "expression", None)
        return evaluate_simulation(
            candidate_id=candidate_id,
            metrics=simulation.metrics,
            metric_sets=simulation.metric_sets,
            policy=self.policy,
            metrics_source=simulation.metrics_source,
            quality_grade=simulation.quality_grade,
            checks=simulation.checks,
            expression=expr,
        )
