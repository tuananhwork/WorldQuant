"""Benchmark Runner for strategy comparisons and memory benchmarks."""

from __future__ import annotations

from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
    RandomSearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import BenchmarkMetricsCalculator
from brain_research.benchmark.report import BenchmarkComparisonReport
from brain_research.domain.alpha import BrainCatalog, default_catalog


class BenchmarkRunner:
    """Orchestrator for executing search agent benchmarks."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()

    def run_benchmark_suite(
        self,
        budget: int = 30,
        seed: int = 42,
        compare_memory: bool = True,
    ) -> BenchmarkComparisonReport:
        """Run full benchmark suite comparing Autonomous Agent against Baselines."""
        landscape_rand = SyntheticAlphaLandscape(catalog=self.catalog, seed=seed)
        agent_rand = RandomSearchAgent(catalog=self.catalog)
        res_rand = agent_rand.run(landscape_rand, budget=budget)
        calc_rand = BenchmarkMetricsCalculator(landscape_rand)
        metrics_rand = calc_rand.calculate_metrics(res_rand, seed=seed)

        landscape_heur = SyntheticAlphaLandscape(catalog=self.catalog, seed=seed)
        agent_heur = SimpleHeuristicAgent(catalog=self.catalog)
        res_heur = agent_heur.run(landscape_heur, budget=budget)
        calc_heur = BenchmarkMetricsCalculator(landscape_heur)
        metrics_heur = calc_heur.calculate_metrics(res_heur, seed=seed)

        landscape_auto = SyntheticAlphaLandscape(catalog=self.catalog, seed=seed)
        agent_auto = AutonomousResearchAgent(catalog=self.catalog)
        res_auto = agent_auto.run(landscape_auto, budget=budget)
        calc_auto = BenchmarkMetricsCalculator(landscape_auto)
        metrics_auto = calc_auto.calculate_metrics(
            res_auto, seed=seed, baseline_result=res_rand
        )

        all_reports = [metrics_rand, metrics_heur, metrics_auto]

        if compare_memory:
            landscape_mem = SyntheticAlphaLandscape(catalog=self.catalog, seed=seed + 1)
            accumulated_memory = res_auto.memory
            res_mem = agent_auto.run(
                landscape_mem, budget=budget, memory=accumulated_memory
            )
            res_mem.strategy_name = "Autonomous Agent (Accumulated Memory)"
            calc_mem = BenchmarkMetricsCalculator(landscape_mem)
            metrics_mem = calc_mem.calculate_metrics(
                res_mem, seed=seed + 1, baseline_result=res_auto
            )
            all_reports.append(metrics_mem)

        return BenchmarkComparisonReport(reports=all_reports)
