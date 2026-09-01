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

    def extract_failure_reasons(
        self,
        decision: EvaluationDecision,
        simulation: SimulationResult | None = None,
    ) -> list[str]:
        """Extract standardized failure codes for metric-driven mutation engine.

        Categorizes threshold and check failures into actionable reasons:
        HIGH_TURNOVER, CONCENTRATED_WEIGHT, LOW_SHARPE, LOW_FITNESS.
        """
        reasons_set = set(decision.rejection_reasons)
        metrics = (simulation.metrics if simulation else {}) or decision.scorecard or {}

        extracted: list[str] = list(decision.rejection_reasons)

        turnover = metrics.get("turnover", 0.0)
        sharpe = metrics.get("sharpe", 0.0)
        fitness = metrics.get("fitness", 0.0)

        if (
            turnover > 0.70
            or "THRESHOLD_FAILED:turnover" in reasons_set
            or any("TURNOVER" in r for r in reasons_set)
        ):
            if "HIGH_TURNOVER" not in extracted:
                extracted.append("HIGH_TURNOVER")

        if any(
            k in r
            for r in reasons_set
            for k in ("CONCENTRATED", "WEIGHT", "VARIANCE", "SUB_UNIVERSE")
        ):
            if "CONCENTRATED_WEIGHT" not in extracted:
                extracted.append("CONCENTRATED_WEIGHT")

        if (
            (sharpe < 1.25 and sharpe != 0.0)
            or "THRESHOLD_FAILED:sharpe" in reasons_set
            or any("SHARPE" in r for r in reasons_set)
        ):
            if "LOW_SHARPE" not in extracted:
                extracted.append("LOW_SHARPE")

        if (
            (fitness < 1.0 and fitness != 0.0)
            or "THRESHOLD_FAILED:fitness" in reasons_set
            or any("FITNESS" in r for r in reasons_set)
        ):
            if "LOW_FITNESS" not in extracted:
                extracted.append("LOW_FITNESS")

        return extracted
