"""Benchmark Browser Adapter bridging simulations to Synthetic Alpha Landscape."""

from __future__ import annotations

from typing import Any

from brain_research.adapters.browser import BrowserAdapter
from brain_research.benchmark.landscape import (
    LandscapeCandidateEvaluation,
    SyntheticAlphaLandscape,
)
from brain_research.domain.models import SimulationRequest, SimulationResult


class BudgetExhaustedError(RuntimeError):
    """Raised when an agent attempts simulation beyond equal budget B."""


class BenchmarkBrowserAdapter(BrowserAdapter):
    """Adapter bridging simulation requests to the benchmark landscape."""

    def __init__(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        regime: str = "BULL",
    ) -> None:
        self.landscape = landscape
        self.budget = budget
        self.regime = regime
        self.simulation_count = 0
        self.simulation_history: list[dict[str, Any]] = []

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        """Simulate an alpha expression under equal budget B."""
        if self.simulation_count >= self.budget:
            raise BudgetExhaustedError(
                f"Budget B={self.budget} exhausted ({self.simulation_count} conducted)"
            )

        self.simulation_count += 1

        is_robustness = request.settings.get("is_robustness", "false").lower() == "true"
        eval_res: LandscapeCandidateEvaluation = self.landscape.evaluate_expression(
            expression=request.expression,
            regime=self.regime,
            is_robustness_check=is_robustness,
        )

        record = {
            "simulation_number": self.simulation_count,
            "candidate_id": request.candidate_id,
            "expression": request.expression,
            "evaluation": eval_res,
            "is_robustness": is_robustness,
        }
        self.simulation_history.append(record)

        return SimulationResult(
            request=request,
            status="COMPLETED",
            metrics=eval_res.metrics,
            logs=[
                f"Benchmark simulation #{self.simulation_count}",
                f"Family: {eval_res.matched_family_id or 'UNKNOWN'}",
                f"Observed Sharpe: {eval_res.observed_sharpe:.4f}",
            ],
        )

    def submit(self, candidate_id: str, expression: str) -> dict[str, Any]:
        """Mock submission contract for benchmark environment."""
        return {
            "candidate_id": candidate_id,
            "status": "SUBMITTED",
            "benchmark": True,
        }
