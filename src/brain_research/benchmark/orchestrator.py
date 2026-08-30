"""Multi-Seed Experiment Matrix Orchestrator for Scientific Benchmark Evaluation.

Manages deterministic experiment specifications, reproducible seed handling,
idempotent matrix execution, failure isolation, execution order randomization, and strict ground-truth boundary preservation.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any

from brain_research.benchmark.agents import (
    AgentExecutionResult,
    AutonomousResearchAgent,
    BaseSearchAgent,
    RandomSearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    BenchmarkMetricsCalculator,
    ResearchIntelligenceReport,
)
from brain_research.benchmark.scenarios import get_scenario
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.memory import ResearchMemory


class RunStatus(str, Enum):
    """Execution status of an individual experiment run."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"
    SKIPPED = "SKIPPED"
    CENSORED = "CENSORED"


@dataclass(frozen=True)
class ExperimentSpec:
    """Deterministic specification for a single experimental run (Experimental Unit)."""

    strategy_name: str
    scenario_id: str
    seed: int
    budget: int
    enable_memory: bool = False
    memory_snapshot_id: str | None = None

    @property
    def experiment_id(self) -> str:
        """Deterministic experiment ID string."""
        mem_suffix = (
            f"-mem-{self.memory_snapshot_id}" if self.memory_snapshot_id else ""
        )
        return f"exp-{self.strategy_name.replace(' ', '_')}-{self.scenario_id}-s{self.seed}-b{self.budget}{mem_suffix}"

    @property
    def fingerprint(self) -> str:
        """SHA256 fingerprint digest of this experiment specification."""
        payload = json.dumps(
            {
                "strategy_name": self.strategy_name,
                "scenario_id": self.scenario_id,
                "seed": self.seed,
                "budget": self.budget,
                "enable_memory": self.enable_memory,
                "memory_snapshot_id": self.memory_snapshot_id,
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass
class ExperimentRun:
    """Execution container for a single experiment run."""

    spec: ExperimentSpec
    status: RunStatus = RunStatus.PENDING
    execution_result: AgentExecutionResult | None = None
    metrics_report: ResearchIntelligenceReport | None = None
    error_message: str | None = None
    execution_time_seconds: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        """Serialize run context for persistence or reporting."""
        return {
            "experiment_id": self.spec.experiment_id,
            "fingerprint": self.spec.fingerprint,
            "spec": asdict(self.spec),
            "status": self.status.value,
            "metrics_report": asdict(self.metrics_report)
            if self.metrics_report
            else None,
            "error_message": self.error_message,
            "execution_time_seconds": self.execution_time_seconds,
        }


@dataclass
class ExperimentMatrix:
    """Multi-dimensional experiment specification grid (Strategies x Seeds x Scenarios x Budgets)."""

    strategies: list[str]
    seeds: list[int]
    scenarios: list[str]
    budgets: list[int]
    specs: list[ExperimentSpec] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.specs:
            self.specs = self._generate_matrix_specs()

    def _generate_matrix_specs(self) -> list[ExperimentSpec]:
        """Generate all combinations in the experiment matrix deterministically."""
        generated: list[ExperimentSpec] = []
        for scen_id in self.scenarios:
            for seed in self.seeds:
                for budget in self.budgets:
                    for strat in self.strategies:
                        generated.append(
                            ExperimentSpec(
                                strategy_name=strat,
                                scenario_id=scen_id,
                                seed=seed,
                                budget=budget,
                                enable_memory=False,
                            )
                        )
        return generated

    @property
    def matrix_id(self) -> str:
        """SHA-256 fingerprint digest of matrix structure."""
        payload = json.dumps(
            {
                "strategies": sorted(self.strategies),
                "seeds": sorted(self.seeds),
                "scenarios": sorted(self.scenarios),
                "budgets": sorted(self.budgets),
                "total_specs": len(self.specs),
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


class ExperimentOrchestrator:
    """Orchestrator for executing paired, idempotent, multi-seed experiment matrices."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self._completed_runs: dict[str, ExperimentRun] = {}

    def _instantiate_agent(
        self, strategy_name: str, enable_memory: bool = False
    ) -> BaseSearchAgent:
        """Instantiate agent strategy by registered name."""
        if strategy_name in {"RandomSearchAgent", "Random Search Baseline"}:
            return RandomSearchAgent(catalog=self.catalog)
        elif strategy_name in {"SimpleHeuristicAgent", "Simple Heuristic Search"}:
            return SimpleHeuristicAgent(catalog=self.catalog)
        elif strategy_name in {
            "AutonomousResearchAgent",
            "Autonomous Research Agent",
            "Autonomous Strategy",
        }:
            return AutonomousResearchAgent(
                catalog=self.catalog, enable_memory=enable_memory
            )
        else:
            raise ValueError(f"Unknown strategy name: '{strategy_name}'")

    def execute_spec(
        self,
        spec: ExperimentSpec,
        memory: ResearchMemory | None = None,
        baseline_result: AgentExecutionResult | None = None,
    ) -> ExperimentRun:
        """Execute a single ExperimentSpec with failure isolation and post-hoc evaluation."""
        if spec.experiment_id in self._completed_runs:
            return self._completed_runs[spec.experiment_id]

        run_container = ExperimentRun(spec=spec, status=RunStatus.PENDING)
        start_time = time.monotonic()

        try:
            scenario_obj = get_scenario(
                spec.scenario_id, catalog=self.catalog, seed=spec.seed
            )
            landscape = SyntheticAlphaLandscape(
                catalog=self.catalog, seed=spec.seed, scenario=scenario_obj
            )
            agent = self._instantiate_agent(
                spec.strategy_name, enable_memory=spec.enable_memory
            )

            # Execute search agent against landscape adapter
            result = agent.run(landscape, budget=spec.budget, memory=memory)
            result.strategy_name = spec.strategy_name

            # Post-hoc evaluation strictly via Metric Engine
            calculator = BenchmarkMetricsCalculator(landscape)
            report = calculator.calculate_metrics(
                result, seed=spec.seed, baseline_result=baseline_result
            )

            run_container.execution_result = result
            run_container.metrics_report = report
            run_container.status = RunStatus.COMPLETED
        except Exception as exc:
            run_container.status = RunStatus.FAILED
            run_container.error_message = str(exc)

        run_container.execution_time_seconds = round(time.monotonic() - start_time, 4)
        self._completed_runs[spec.experiment_id] = run_container
        return run_container

    def execute_matrix(
        self,
        matrix: ExperimentMatrix,
        shuffle_seed: int = 42,
    ) -> list[ExperimentRun]:
        """Execute complete experiment matrix guaranteeing paired condition alignment with randomized execution order."""
        specs = list(matrix.specs)
        rng = random.Random(shuffle_seed)
        rng.shuffle(specs)

        results: list[ExperimentRun] = []
        for spec in specs:
            run_res = self.execute_spec(spec)
            results.append(run_res)
        return results

    @staticmethod
    def summarize_matrix_completion(
        planned_matrix: ExperimentMatrix,
        runs: list[ExperimentRun],
    ) -> dict[str, Any]:
        """Summarize matrix completion, censoring, failure isolation, and pairing integrity."""
        planned_total = len(planned_matrix.specs)
        completed = [r for r in runs if r.status == RunStatus.COMPLETED]
        failed = [r for r in runs if r.status == RunStatus.FAILED]
        skipped = [r for r in runs if r.status == RunStatus.SKIPPED]

        censored = [
            r
            for r in completed
            if r.metrics_report
            and getattr(r.metrics_report, "viable_alpha_discovery_rate", None)
            is not None
            and getattr(r.metrics_report.viable_alpha_discovery_rate, "viable_count", 0)
            == 0
        ]

        # Calculate incomplete pairs
        keys_by_strategy: dict[str, set[tuple[str, int, int]]] = {}
        for r in completed:
            if r.metrics_report:
                strat = r.metrics_report.strategy
                key = (
                    r.metrics_report.scenario_id,
                    r.metrics_report.seed,
                    r.metrics_report.experiment_budget,
                )
                keys_by_strategy.setdefault(strat, set()).add(key)

        all_keys: set[tuple[str, int, int]] = set()
        for k_set in keys_by_strategy.values():
            all_keys.update(k_set)

        incomplete_pairs_count = 0
        for k in all_keys:
            if not all(k in k_set for k_set in keys_by_strategy.values()):
                incomplete_pairs_count += 1

        exclusion_reasons: list[str] = []
        for f in failed:
            exclusion_reasons.append(
                f"Run '{f.spec.experiment_id}' failed: {f.error_message or 'Unknown error'}"
            )

        return {
            "planned_runs": planned_total,
            "completed_runs": len(completed),
            "failed_runs": len(failed),
            "skipped_runs": len(skipped),
            "censored_runs": len(censored),
            "incomplete_pairs": incomplete_pairs_count,
            "exclusion_reasons": exclusion_reasons,
        }
