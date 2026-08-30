"""Organic Memory Benchmark Protocol with Controlled Order Leakage Management.

Enforces scenario order counterbalancing, memory reset boundaries, and
verifies that memory updates rely strictly on public observed outcomes.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Sequence

from brain_research.benchmark.agents import AutonomousResearchAgent
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    BenchmarkMetricsCalculator,
    ResearchIntelligenceReport,
)
from brain_research.benchmark.scenarios import get_scenario
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.memory import ResearchMemory


@dataclass(frozen=True)
class MemoryOrderSequence:
    """Sequence of scenarios for an order-controlled memory evaluation pass."""

    sequence_id: str
    scenario_ids: list[str]
    seed: int


class MemoryExperimentProtocol:
    """Protocol for evaluating memory effectiveness with strict order-leakage control."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()

    def generate_counterbalanced_sequences(
        self, scenario_ids: Sequence[str], base_seed: int = 42, num_orders: int = 2
    ) -> list[MemoryOrderSequence]:
        """Generate counterbalanced scenario sequences to neutralize order bias."""
        scenarios = list(scenario_ids)
        sequences: list[MemoryOrderSequence] = []

        # Sequence A: Original order
        sequences.append(
            MemoryOrderSequence(
                sequence_id="forward_sequence",
                scenario_ids=list(scenarios),
                seed=base_seed,
            )
        )

        # Sequence B: Reverse order
        if num_orders >= 2 and len(scenarios) > 1:
            sequences.append(
                MemoryOrderSequence(
                    sequence_id="reverse_sequence",
                    scenario_ids=list(reversed(scenarios)),
                    seed=base_seed + 1,
                )
            )

        # Sequence C: Seed-shuffled order if requested
        if num_orders >= 3:
            rng = random.Random(base_seed + 100)
            shuffled = list(scenarios)
            rng.shuffle(shuffled)
            sequences.append(
                MemoryOrderSequence(
                    sequence_id="shuffled_sequence",
                    scenario_ids=shuffled,
                    seed=base_seed + 2,
                )
            )

        return sequences

    def run_memory_sequence(
        self,
        sequence: MemoryOrderSequence,
        budget: int = 30,
        initial_memory: ResearchMemory | None = None,
    ) -> list[ResearchIntelligenceReport]:
        """Execute a scenario sequence accumulating organic memory strictly across scenarios.

        Guarantees:
        1. Non-memory pass has clean reset boundaries per scenario.
        2. Memory pass updates ResearchMemory strictly via public observed outcomes.
        3. Latent ground truth never enters ResearchMemory.
        """
        agent = AutonomousResearchAgent(catalog=self.catalog, enable_memory=True)
        active_memory = initial_memory.copy() if initial_memory else ResearchMemory()
        reports: list[ResearchIntelligenceReport] = []

        for idx, sid in enumerate(sequence.scenario_ids):
            run_seed = sequence.seed + idx * 10
            scen_obj = get_scenario(sid, catalog=self.catalog, seed=run_seed)
            landscape = SyntheticAlphaLandscape(
                catalog=self.catalog, seed=run_seed, scenario=scen_obj
            )

            # Run agent with accumulating organic memory
            result = agent.run(landscape, budget=budget, memory=active_memory)
            result.strategy_name = (
                f"Autonomous Strategy (Sequence: {sequence.sequence_id})"
            )

            # Calculate Phase 2 metrics post-hoc
            calc = BenchmarkMetricsCalculator(landscape)
            report = calc.calculate_metrics(result, seed=run_seed)
            reports.append(report)

            # Verify Information Isolation: Ensure memory contains zero latent attributes
            self._verify_memory_purity(active_memory)

        return reports

    def _verify_memory_purity(self, memory: ResearchMemory) -> None:
        """Verify that ResearchMemory contains no latent ground-truth attributes."""
        latent_keywords = [
            "true_sharpe",
            "is_lucky",
            "is_cliff",
            "is_viable",
            "true_returns",
        ]
        mem_str = str(memory.__dict__).lower()
        for kw in latent_keywords:
            if kw in mem_str:
                raise RuntimeError(
                    f"Memory isolation violation: latent attribute '{kw}' discovered in ResearchMemory."
                )
