"""Benchmark Runner for multi-scenario multi-seed strategy comparisons and organic memory benchmarks."""

from __future__ import annotations

from typing import Sequence

from brain_research.benchmark.agents import (
    AutonomousResearchAgent,
    RandomSearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    BenchmarkMetricsCalculator,
    ResearchIntelligenceReport,
    aggregate_strategy_reports,
    compare_strategies_statistically,
)
from brain_research.benchmark.report import BenchmarkComparisonReport
from brain_research.benchmark.scenarios import (
    BenchmarkScenario,
    get_all_scenarios,
    get_scenario,
)
from brain_research.domain.alpha import BrainCatalog, default_catalog


class BenchmarkRunner:
    """Orchestrator for executing multi-seed, multi-scenario research agent benchmarks."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()

    def run_organic_memory_benchmark(
        self,
        scenario: BenchmarkScenario | str,
        seed: int = 42,
        budget: int = 30,
    ) -> tuple[ResearchIntelligenceReport, ResearchIntelligenceReport]:
        """Run genuine closed-loop memory evaluation (Empty Memory vs Organic Accumulated Memory)."""
        scen_obj = (
            get_scenario(scenario, catalog=self.catalog, seed=seed)
            if isinstance(scenario, str)
            else scenario
        )

        landscape_pass1 = SyntheticAlphaLandscape(
            catalog=self.catalog, seed=seed, scenario=scen_obj
        )
        agent_pass1 = AutonomousResearchAgent(catalog=self.catalog)
        res_pass1 = agent_pass1.run(landscape_pass1, budget=budget, memory=None)

        calc_pass1 = BenchmarkMetricsCalculator(landscape_pass1)
        report_pass1 = calc_pass1.calculate_metrics(res_pass1, seed=seed)

        # Pass 2 uses organically accumulated memory from Pass 1
        organic_memory = res_pass1.memory
        scen_obj_pass2 = (
            get_scenario(scen_obj.scenario_id, catalog=self.catalog, seed=seed + 1)
            if hasattr(scen_obj, "scenario_id")
            else scen_obj
        )
        landscape_pass2 = SyntheticAlphaLandscape(
            catalog=self.catalog, seed=seed + 1, scenario=scen_obj_pass2
        )
        agent_pass2 = AutonomousResearchAgent(catalog=self.catalog)
        res_pass2 = agent_pass2.run(
            landscape_pass2, budget=budget, memory=organic_memory
        )
        res_pass2.strategy_name = "Autonomous Agent (Accumulated Memory)"

        calc_pass2 = BenchmarkMetricsCalculator(landscape_pass2)
        report_pass2 = calc_pass2.calculate_metrics(
            res_pass2, seed=seed + 1, baseline_result=res_pass1
        )

        return (report_pass1, report_pass2)

    def run_benchmark_suite(
        self,
        budget: int = 30,
        seed: int = 42,
        seeds: Sequence[int] | None = None,
        scenario_ids: Sequence[str] | None = None,
        compare_memory: bool = True,
    ) -> BenchmarkComparisonReport:
        """Run full benchmark suite across scenarios and seeds, returning aggregated report."""
        eval_seeds = list(seeds) if seeds else [seed]
        target_scenarios: list[BenchmarkScenario] = []

        if scenario_ids:
            for sid in scenario_ids:
                target_scenarios.append(
                    get_scenario(sid, catalog=self.catalog, seed=seed)
                )
        else:
            target_scenarios = get_all_scenarios(catalog=self.catalog, seed=seed)

        all_reports: list[ResearchIntelligenceReport] = []

        for scen in target_scenarios:
            for s in eval_seeds:
                # 1. Random Search Strategy
                landscape_rand = SyntheticAlphaLandscape(
                    catalog=self.catalog, seed=s, scenario=scen.scenario_id
                )
                agent_rand = RandomSearchAgent(catalog=self.catalog)
                res_rand = agent_rand.run(landscape_rand, budget=budget)
                calc_rand = BenchmarkMetricsCalculator(landscape_rand)
                rep_rand = calc_rand.calculate_metrics(res_rand, seed=s)
                all_reports.append(rep_rand)

                # 2. Simple Heuristic Strategy
                landscape_heur = SyntheticAlphaLandscape(
                    catalog=self.catalog, seed=s, scenario=scen.scenario_id
                )
                agent_heur = SimpleHeuristicAgent(catalog=self.catalog)
                res_heur = agent_heur.run(landscape_heur, budget=budget)
                calc_heur = BenchmarkMetricsCalculator(landscape_heur)
                rep_heur = calc_heur.calculate_metrics(res_heur, seed=s)
                all_reports.append(rep_heur)

                # 3. Autonomous Strategy (Empty Memory)
                landscape_auto = SyntheticAlphaLandscape(
                    catalog=self.catalog, seed=s, scenario=scen.scenario_id
                )
                agent_auto = AutonomousResearchAgent(catalog=self.catalog)
                res_auto = agent_auto.run(landscape_auto, budget=budget, memory=None)
                calc_auto = BenchmarkMetricsCalculator(landscape_auto)
                rep_auto = calc_auto.calculate_metrics(
                    res_auto, seed=s, baseline_result=res_rand
                )
                all_reports.append(rep_auto)

                # 4. Autonomous Strategy (Accumulated Memory) if requested
                if compare_memory:
                    landscape_mem = SyntheticAlphaLandscape(
                        catalog=self.catalog, seed=s + 500, scenario=scen.scenario_id
                    )
                    organic_mem = res_auto.memory
                    res_mem = agent_auto.run(
                        landscape_mem, budget=budget, memory=organic_mem
                    )
                    res_mem.strategy_name = "Autonomous Agent (Accumulated Memory)"
                    calc_mem = BenchmarkMetricsCalculator(landscape_mem)
                    rep_mem = calc_mem.calculate_metrics(
                        res_mem, seed=s + 500, baseline_result=res_auto
                    )
                    all_reports.append(rep_mem)

        # Statistical Aggregations by Strategy Name
        strategies_set = sorted(list({r.strategy for r in all_reports}))
        aggregates = [
            aggregate_strategy_reports(
                strat_name, [r for r in all_reports if r.strategy == strat_name]
            )
            for strat_name in strategies_set
        ]

        # Pairwise Statistical Comparisons
        comparisons = []
        auto_reports = [
            r for r in all_reports if r.strategy == "Autonomous Research Agent"
        ]
        rand_reports = [
            r for r in all_reports if r.strategy == "Random Search Baseline"
        ]
        heur_reports = [
            r for r in all_reports if r.strategy == "Simple Heuristic Search"
        ]

        if auto_reports and rand_reports:
            comparisons.append(
                compare_strategies_statistically(
                    auto_reports,
                    rand_reports,
                    auto_name="Autonomous Research Agent",
                    baseline_name="Random Search Baseline",
                )
            )

        if auto_reports and heur_reports:
            comparisons.append(
                compare_strategies_statistically(
                    auto_reports,
                    heur_reports,
                    auto_name="Autonomous Research Agent",
                    baseline_name="Simple Heuristic Search",
                )
            )

        return BenchmarkComparisonReport(
            reports=all_reports,
            aggregates=aggregates,
            comparisons=comparisons,
        )
