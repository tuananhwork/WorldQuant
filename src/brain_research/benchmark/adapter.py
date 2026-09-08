"""Benchmark Browser Adapter & Public Simulation Environment.

Defines the clean public simulation interface for benchmark search agents.
Strictly insulates agent strategies from accessing hidden scenario internals or
ground-truth evaluation sinks.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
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


class GroundTruthAuditSink:
    """Hidden audit sink owned by BenchmarkRunner to record ground truth evaluations post-hoc."""

    def __init__(self) -> None:
        self.audit_records: list[dict[str, Any]] = []

    def record_evaluation(
        self,
        simulation_number: int,
        candidate_id: str,
        expression: str,
        evaluation: LandscapeCandidateEvaluation,
        is_robustness: bool,
    ) -> None:
        self.audit_records.append(
            {
                "simulation_number": simulation_number,
                "candidate_id": candidate_id,
                "expression": expression,
                "evaluation": evaluation,
                "is_robustness": is_robustness,
            }
        )


_SECRET_EVALUATORS: dict[str, Any] = {}


class BenchmarkEnvironment(BrowserAdapter):
    """Clean public simulation environment for benchmark search agents.

    Exposes ONLY standard observable simulation contracts.
    Does NOT contain .landscape or .scenario or hidden ground-truth fields in its object graph.
    """

    def __init__(
        self,
        env_id: str,
        budget: int = 30,
        seed: int = 42,
        regime: str = "BULL",
    ) -> None:
        self._env_id = env_id
        self.budget = budget
        self.seed = seed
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

        eval_entry = _SECRET_EVALUATORS.get(self._env_id)
        if eval_entry is None:
            raise RuntimeError(
                f"Benchmark environment '{self._env_id}' is not registered"
            )

        eval_fn, sink = eval_entry
        eval_res: LandscapeCandidateEvaluation = eval_fn(
            request.expression, self.regime, is_robustness
        )

        if sink is not None:
            sink.record_evaluation(
                simulation_number=self.simulation_count,
                candidate_id=request.candidate_id,
                expression=request.expression,
                evaluation=eval_res,
                is_robustness=is_robustness,
            )

        # Observable record stored in environment's public simulation_history (NO hidden ground truth)
        public_record = {
            "simulation_number": self.simulation_count,
            "candidate_id": request.candidate_id,
            "expression": request.expression,
            "is_robustness": is_robustness,
            "metrics": eval_res.metrics,
        }
        self.simulation_history.append(public_record)

        return SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            expression=request.expression,
            metrics=eval_res.metrics,
            settings=request.settings,
        )

    def simulate_batch(
        self, requests: Sequence[SimulationRequest]
    ) -> list[SimulationResult]:
        return [self.simulate(req) for req in requests]

    def check_submission(
        self,
        alpha_id: str,
        client: Any = None,
        poll_pending: bool = True,
        timeout: float | None = None,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        """Mock check submission for benchmark environment."""
        return {
            "is": {
                "checks": [
                    {"name": "LOW_SHARPE", "result": "PASS"},
                    {"name": "LOW_FITNESS", "result": "PASS"},
                    {"name": "LOW_TURNOVER", "result": "PASS"},
                    {"name": "HIGH_TURNOVER", "result": "PASS"},
                    {"name": "CONCENTRATED_WEIGHT", "result": "PASS"},
                    {"name": "LOW_SUB_UNIVERSE_SHARPE", "result": "PASS"},
                    {"name": "SELF_CORRELATION", "result": "PASS"},
                    {"name": "MATCHES_COMPETITION", "result": "PASS"},
                ]
            }
        }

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


def create_benchmark_environment(
    landscape: SyntheticAlphaLandscape,
    budget: int = 30,
    regime: str = "BULL",
) -> tuple[BenchmarkEnvironment, GroundTruthAuditSink]:
    """Factory creating an insulated BenchmarkEnvironment and its paired GroundTruthAuditSink."""
    env_id = f"env-{uuid.uuid4().hex}"
    sink = GroundTruthAuditSink()

    def _eval_fn(
        expression: str, regime_arg: str, is_robustness: bool
    ) -> LandscapeCandidateEvaluation:
        return landscape.evaluate_expression(
            expression=expression,
            regime=regime_arg,
            is_robustness_check=is_robustness,
        )

    _SECRET_EVALUATORS[env_id] = (_eval_fn, sink)
    env = BenchmarkEnvironment(
        env_id=env_id,
        budget=budget,
        seed=landscape.seed,
        regime=regime,
    )
    return env, sink


class BenchmarkBrowserAdapter(BenchmarkEnvironment):
    """Backwards compatible public adapter wrapper for legacy test instantiation."""

    def __init__(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        regime: str = "BULL",
    ) -> None:
        env, sink = create_benchmark_environment(
            landscape, budget=budget, regime=regime
        )
        super().__init__(
            env_id=env._env_id, budget=budget, seed=landscape.seed, regime=regime
        )
        self.sink = sink
