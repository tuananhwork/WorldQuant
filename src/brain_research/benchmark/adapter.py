"""Benchmark Browser Adapter bridging simulations to Synthetic Alpha Landscape."""

from __future__ import annotations

from typing import Any

from brain_research.application.contracts import BrowserAdapter
from brain_research.benchmark.landscape import (
    LandscapeCandidateEvaluation,
    SyntheticAlphaLandscape,
)
from brain_research.domain.models import (
    ExecutionMode,
    ExternalOperationStatus,
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
)


class BudgetExhaustedError(RuntimeError):
    """Raised when an agent attempts simulation beyond equal budget B."""


class BenchmarkBrowserAdapter(BrowserAdapter):
    """Adapter bridging simulation requests to the benchmark landscape under equal budget B."""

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

        # Standard observable metrics returned to agent strategy (no hidden latent fields)
        return SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            expression=request.expression,
            metrics=eval_res.metrics,
            settings=request.settings,
        )

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        """Mock submission contract for benchmark environment."""
        return SubmissionRecord(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            candidate_fingerprint=f"fp-{request.candidate_id}",
            request_hash=f"hash-{request.candidate_id}",
            status=SubmissionStatus.SUCCEEDED,
            external_id=f"sub-{request.candidate_id}",
        )
