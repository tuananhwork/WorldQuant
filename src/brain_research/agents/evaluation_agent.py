"""Evaluation capability boundary."""

from __future__ import annotations

from brain_research.application.evaluator import Evaluator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult


class EvaluationAgent:
    """Score reconciled results using an immutable policy and no write tools."""

    def __init__(
        self, policy: EvaluationPolicy, catalog: BrainCatalog | None = None
    ) -> None:
        self.policy = policy
        self.catalog = catalog or default_catalog()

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
        evaluator = Evaluator(policy=self.policy, catalog=self.catalog)
        return evaluator.evaluate_alpha(
            sim_result=simulation,
            expression=expr or "",
            candidate_id=candidate_id,
        )
