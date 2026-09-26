"""Benchmark Runner for multi-scenario multi-seed strategy comparisons, holdout validation, and organic memory benchmarks."""

from __future__ import annotations

import time
from dataclasses import asdict
from typing import Any, Sequence

from brain_research.benchmark.agents import (
    FROZEN_STRATEGY_FINGERPRINT,
    AutonomousResearchAgent,
    RandomSearchAgent,
    SimpleHeuristicAgent,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.benchmark.metrics import (
    BenchmarkMetricsCalculator,
    GeneralizationGap,
    MemoryCounterfactualReport,
    ResearchIntelligenceReport,
    StrategyAggregateMetrics,
    aggregate_strategy_reports,
    compare_strategies_statistically,
    compare_strategies_three_layers,
    compute_generalization_gap,
)
from brain_research.benchmark.orchestrator import (
    ExperimentMatrix,
    ExperimentOrchestrator,
)
from brain_research.benchmark.protocol import (
    PRE_REGISTERED_PROTOCOL,
    ExperimentManifest,
    PreRegisteredProtocol,
)
from brain_research.benchmark.report import (
    BenchmarkComparisonReport,
    HoldoutValidationReport,
    Phase5AblationReport,
    ScientificBenchmarkReport,
    evaluate_scientific_verdict,
)
from brain_research.benchmark.scenarios import (
    BenchmarkPartition,
    BenchmarkScenario,
    get_all_scenarios,
    get_scenario,
)
from brain_research.benchmark.verdict import ScientificVerdictEngine
from brain_research.domain.alpha import BrainCatalog, default_catalog


class BenchmarkSuite:
    """Partitioned benchmark scenario suite container with safeguards against partition mixing."""

    def __init__(
        self,
        partition: BenchmarkPartition = BenchmarkPartition.DEVELOPMENT,
        scenarios: Sequence[BenchmarkScenario] | None = None,
        catalog: BrainCatalog | None = None,
        seed: int = 42,
    ) -> None:
        self.partition = partition
        self.catalog = catalog or default_catalog()
        if scenarios:
            self.scenarios = list(scenarios)
        else:
            self.scenarios = get_all_scenarios(
                catalog=self.catalog, seed=seed, partition=partition
            )

        # Safeguard: Verify partition matching
        for s in self.scenarios:
            if s.partition != self.partition:
                raise ValueError(
                    f"Partition mismatch error: scenario '{s.scenario_id}' has partition '{s.partition.value}', "
                    f"which does not match suite partition '{self.partition.value}'."
                )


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
        partition: BenchmarkPartition | None = None,
    ) -> BenchmarkComparisonReport:
        """Run full benchmark suite across scenarios and seeds, returning aggregated report."""
        eval_seeds = list(seeds) if seeds else [seed]
        target_scenarios: list[BenchmarkScenario] = []

        if scenario_ids:
            for sid in scenario_ids:
                scen = get_scenario(sid, catalog=self.catalog, seed=seed)
                if partition is not None and scen.partition != partition:
                    raise ValueError(
                        f"Partition safeguard error: scenario '{sid}' has partition '{scen.partition.value}', "
                        f"which does not match requested partition '{partition.value}'."
                    )
                target_scenarios.append(scen)
        else:
            target_scenarios = get_all_scenarios(
                catalog=self.catalog, seed=seed, partition=partition
            )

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

        reports_by_strategy = {
            strat_name: [r for r in all_reports if r.strategy == strat_name]
            for strat_name in strategies_set
        }
        three_layer_comp = compare_strategies_three_layers(reports_by_strategy)

        return BenchmarkComparisonReport(
            reports=all_reports,
            aggregates=aggregates,
            comparisons=comparisons,
            three_layer_comparison=three_layer_comp,
        )

    def run_budget_sweep(
        self,
        budgets: Sequence[int] = (10, 15, 30, 50, 100),
        seeds: Sequence[int] = (42, 101),
        scenario_ids: Sequence[str] | None = None,
        partition: BenchmarkPartition | None = None,
    ) -> dict[int, BenchmarkComparisonReport]:
        """Run benchmark suite across multiple budget thresholds to detect performance crossovers."""
        results: dict[int, BenchmarkComparisonReport] = {}
        for b in budgets:
            comp = self.run_benchmark_suite(
                budget=b,
                seeds=seeds,
                scenario_ids=scenario_ids,
                compare_memory=True,
                partition=partition,
            )
            results[b] = comp
        return results

    def run_memory_counterfactual_evaluation(
        self,
        scenario_id: str = "MOMENTUM_FRIENDLY",
        seed: int = 42,
        budget: int = 30,
    ) -> MemoryCounterfactualReport:
        """Run controlled 3-branch counterfactual memory evaluation.

        Branch A: Memory enabled
        Branch B: Memory masked
        Branch C: Memory retrieved, planner influence masked
        """
        scen_obj = get_scenario(scenario_id, catalog=self.catalog, seed=seed)

        # Branch A: Full Memory
        l_a = SyntheticAlphaLandscape(
            catalog=self.catalog, seed=seed, scenario=scen_obj
        )
        agent_a = AutonomousResearchAgent(
            catalog=self.catalog, enable_memory=True, mask_planner_influence=False
        )
        res_a = agent_a.run(l_a, budget=budget)
        rep_a = BenchmarkMetricsCalculator(l_a).calculate_metrics(res_a, seed=seed)

        # Branch B: Memory Masked
        l_b = SyntheticAlphaLandscape(
            catalog=self.catalog, seed=seed, scenario=scen_obj
        )
        agent_b = AutonomousResearchAgent(
            catalog=self.catalog, enable_memory=False, mask_planner_influence=False
        )
        res_b = agent_b.run(l_b, budget=budget)
        rep_b = BenchmarkMetricsCalculator(l_b).calculate_metrics(res_b, seed=seed)

        # Branch C: Memory Retrieved but Planner Masked
        l_c = SyntheticAlphaLandscape(
            catalog=self.catalog, seed=seed, scenario=scen_obj
        )
        agent_c = AutonomousResearchAgent(
            catalog=self.catalog, enable_memory=True, mask_planner_influence=True
        )
        res_c = agent_c.run(l_c, budget=budget)
        rep_c = BenchmarkMetricsCalculator(l_c).calculate_metrics(res_c, seed=seed)

        pos_cnt = 0
        neg_cnt = 0
        neu_cnt = 0
        unc_cnt = 0
        details = []

        rob_a = rep_a.robust_discoveries_count
        rob_b = rep_b.robust_discoveries_count
        rob_c = rep_c.robust_discoveries_count
        wasted_a = rep_a.failure_diagnostics.wasted_simulations
        wasted_b = rep_b.failure_diagnostics.wasted_simulations

        if rob_a > rob_b or (rob_a == rob_b and wasted_a < wasted_b):
            pos_cnt += 1
            details.append(
                {
                    "branch": "Branch A vs B",
                    "outcome": "POSITIVE",
                    "reason": "Memory enabled achieved higher robust discoveries or lower waste than memory masked.",
                }
            )
        elif rob_a < rob_b or (rob_a == rob_b and wasted_a > wasted_b):
            neg_cnt += 1
            details.append(
                {
                    "branch": "Branch A vs B",
                    "outcome": "NEGATIVE",
                    "reason": "Memory enabled achieved lower robust discoveries or higher waste than memory masked.",
                }
            )
        else:
            neu_cnt += 1
            details.append(
                {
                    "branch": "Branch A vs B",
                    "outcome": "NEUTRAL",
                    "reason": "Branch A and Branch B outcomes were identical.",
                }
            )

        if rob_c != rob_a:
            unc_cnt += 1
            details.append(
                {
                    "branch": "Branch C vs A",
                    "outcome": "UNCERTAIN",
                    "reason": "Planner influence masking produced divergent trajectory from full memory.",
                }
            )

        net_causal = float(pos_cnt - neg_cnt)

        return MemoryCounterfactualReport(
            strategy_name="Autonomous Research Agent",
            positive_contributions=pos_cnt,
            negative_contributions=neg_cnt,
            neutral_contributions=neu_cnt,
            uncertain_contributions=unc_cnt,
            net_causal_value=net_causal,
            details=details,
        )

    def run_ablation_suite(
        self,
        budget: int = 30,
        seed: int = 42,
        scenario_id: str = "MOMENTUM_FRIENDLY",
    ) -> dict[str, StrategyAggregateMetrics]:
        """Run single-scenario ablation suite for legacy compatibility."""
        scen = get_scenario(scenario_id, catalog=self.catalog, seed=seed)
        full = self.run_full_component_ablation(
            scenarios=[scen], seeds=[seed], budget=budget
        )
        return {k: v for k, v in full.items() if not k.startswith("6.")}

    def run_full_component_ablation(
        self,
        scenarios: Sequence[BenchmarkScenario] | None = None,
        seeds: Sequence[int] = (42, 101),
        budget: int = 30,
    ) -> dict[str, StrategyAggregateMetrics]:
        """Multi-scenario multi-seed ablation evaluating 5 strategy configurations."""
        target_scenarios = (
            list(scenarios)
            if scenarios
            else get_all_scenarios(catalog=self.catalog, seed=42)
        )

        configs: dict[str, dict[str, bool]] = {
            "1. Autonomous Full System": {
                "enable_memory": True,
                "enable_deterministic_rules": True,
                "enable_robustness": True,
                "enable_contextual_memory": True,
                "enable_portfolio_awareness": True,
            },
            "2. Autonomous without Memory": {
                "enable_memory": False,
                "enable_deterministic_rules": True,
                "enable_robustness": True,
                "enable_contextual_memory": False,
                "enable_portfolio_awareness": True,
            },
            "3. Autonomous without Deterministic Rules": {
                "enable_memory": True,
                "enable_deterministic_rules": False,
                "enable_robustness": True,
                "enable_contextual_memory": True,
                "enable_portfolio_awareness": True,
            },
            "4. Autonomous without Robustness Layer": {
                "enable_memory": True,
                "enable_deterministic_rules": True,
                "enable_robustness": False,
                "enable_contextual_memory": True,
                "enable_portfolio_awareness": True,
            },
            "5. Autonomous Legacy (Un-contextualized Memory)": {
                "enable_memory": True,
                "enable_deterministic_rules": True,
                "enable_robustness": True,
                "enable_contextual_memory": False,
                "enable_portfolio_awareness": True,
            },
            "6. Autonomous without Portfolio Awareness": {
                "enable_memory": True,
                "enable_deterministic_rules": True,
                "enable_robustness": True,
                "enable_contextual_memory": True,
                "enable_portfolio_awareness": False,
            },
        }

        ablation_aggs: dict[str, StrategyAggregateMetrics] = {}

        for cfg_name, kwargs in configs.items():
            reports: list[ResearchIntelligenceReport] = []
            for scen in target_scenarios:
                for s in seeds:
                    ls = SyntheticAlphaLandscape(
                        catalog=self.catalog, seed=s, scenario=scen.scenario_id
                    )
                    agent = AutonomousResearchAgent(catalog=self.catalog, **kwargs)
                    res = agent.run(ls, budget=budget)
                    rep = BenchmarkMetricsCalculator(ls).calculate_metrics(res, seed=s)
                    reports.append(rep)

            agg = aggregate_strategy_reports(cfg_name, reports)
            ablation_aggs[cfg_name] = agg

        return ablation_aggs

    def run_holdout_validation_suite(
        self,
        protocol: PreRegisteredProtocol = PRE_REGISTERED_PROTOCOL,
        *,
        fast_acceptance: bool = False,
    ) -> HoldoutValidationReport:
        """Run the pre-registered holdout protocol.

        ``fast_acceptance`` preserves every report section while bounding secondary
        ablation and curve matrices for contract-level acceptance tests. Full
        scientific runs retain the complete protocol matrix.
        """
        if not protocol.seeds:
            raise ValueError("Holdout validation requires at least one seed")
        if not protocol.budgets:
            raise ValueError("Holdout validation requires at least one budget")
        target_budget = protocol.budgets[0]
        dev_suite = BenchmarkSuite(
            partition=BenchmarkPartition.DEVELOPMENT,
            catalog=self.catalog,
            seed=protocol.seeds[0],
        )
        hold_suite = BenchmarkSuite(
            partition=BenchmarkPartition.HOLDOUT,
            catalog=self.catalog,
            seed=protocol.seeds[0],
        )

        dev_comp = self.run_benchmark_suite(
            budget=target_budget,
            seeds=protocol.seeds,
            scenario_ids=protocol.development_scenarios,
            compare_memory=True,
            partition=BenchmarkPartition.DEVELOPMENT,
        )

        hold_comp = self.run_benchmark_suite(
            budget=target_budget,
            seeds=protocol.seeds,
            scenario_ids=protocol.holdout_scenarios,
            compare_memory=True,
            partition=BenchmarkPartition.HOLDOUT,
        )

        # Generalization Gaps
        gaps: list[GeneralizationGap] = []
        dev_auto_agg = next(
            (
                a
                for a in dev_comp.aggregates
                if a.strategy == "Autonomous Research Agent"
            ),
            None,
        )
        hold_auto_agg = next(
            (
                a
                for a in hold_comp.aggregates
                if a.strategy == "Autonomous Research Agent"
            ),
            None,
        )

        if dev_auto_agg and hold_auto_agg:
            gaps.append(
                compute_generalization_gap(
                    dev_auto_agg.robust_discoveries_mean,
                    hold_auto_agg.robust_discoveries_mean,
                    "robust_discoveries",
                )
            )
            gaps.append(
                compute_generalization_gap(
                    dev_auto_agg.discovery_efficiency_mean,
                    hold_auto_agg.discovery_efficiency_mean,
                    "discovery_efficiency",
                )
            )
            gaps.append(
                compute_generalization_gap(
                    dev_auto_agg.false_discovery_rate_mean,
                    hold_auto_agg.false_discovery_rate_mean,
                    "false_discovery_rate",
                )
            )
            gaps.append(
                compute_generalization_gap(
                    dev_auto_agg.oracle_regret_mean,
                    hold_auto_agg.oracle_regret_mean,
                    "oracle_regret",
                )
            )

        counterfactual = self.run_memory_counterfactual_evaluation(
            scenario_id=protocol.development_scenarios[0],
            seed=protocol.seeds[0],
            budget=target_budget,
        )

        if fast_acceptance:
            ablation_scenarios = [
                get_scenario(
                    protocol.development_scenarios[0],
                    catalog=self.catalog,
                    seed=protocol.seeds[0],
                ),
                get_scenario(
                    protocol.holdout_scenarios[0],
                    catalog=self.catalog,
                    seed=protocol.seeds[0],
                ),
            ]
            secondary_seeds = protocol.seeds[:1]
            development_curve_scenarios = protocol.development_scenarios[:1]
            holdout_curve_scenarios = protocol.holdout_scenarios[:1]
        else:
            ablation_scenarios = dev_suite.scenarios[:2] + hold_suite.scenarios[:2]
            secondary_seeds = protocol.seeds[:2]
            development_curve_scenarios = protocol.development_scenarios[:2]
            holdout_curve_scenarios = protocol.holdout_scenarios[:2]

        ablation = self.run_full_component_ablation(
            scenarios=ablation_scenarios,
            seeds=secondary_seeds,
            budget=target_budget,
        )

        # Performance curves across budgets
        perf_curves: dict[str, dict[int, BenchmarkComparisonReport]] = {
            "DEVELOPMENT": self.run_budget_sweep(
                budgets=protocol.budgets,
                seeds=secondary_seeds,
                scenario_ids=development_curve_scenarios,
                partition=BenchmarkPartition.DEVELOPMENT,
            ),
            "HOLDOUT": self.run_budget_sweep(
                budgets=protocol.budgets,
                seeds=secondary_seeds,
                scenario_ids=holdout_curve_scenarios,
                partition=BenchmarkPartition.HOLDOUT,
            ),
        }

        # Failure distribution comparison
        dev_fails: dict[str, int] = {}
        hold_fails: dict[str, int] = {}
        for r in dev_comp.reports:
            for k, v in asdict(r.failure_diagnostics).items():
                dev_fails[k] = dev_fails.get(k, 0) + int(v)
        for r in hold_comp.reports:
            for k, v in asdict(r.failure_diagnostics).items():
                hold_fails[k] = hold_fails.get(k, 0) + int(v)

        failure_dist = {"development": dev_fails, "holdout": hold_fails}
        verdict, justification = evaluate_scientific_verdict(dev_comp, hold_comp, gaps)

        return HoldoutValidationReport(
            strategy_fingerprint=FROZEN_STRATEGY_FINGERPRINT,
            protocol=protocol,
            development_comparison=dev_comp,
            holdout_comparison=hold_comp,
            generalization_gaps=gaps,
            memory_counterfactual_report=counterfactual,
            ablation_results=ablation,
            performance_curves=perf_curves,
            failure_distribution_comparison=failure_dist,
            verdict=verdict,
            verdict_justification=justification,
        )

    def run_pilot_benchmark_matrix(
        self,
        protocol: PreRegisteredProtocol | None = None,
    ) -> ScientificBenchmarkReport:
        """Run pilot benchmark matrix (2 scenarios x 2 seeds x 2 budgets x 3 strategies = 24 runs).

        Marked as PILOT_ONLY and explicitly isolated from the final superiority verdict.
        """
        proto = protocol or PRE_REGISTERED_PROTOCOL
        pilot_scenarios = proto.development_scenarios[:1]
        pilot_seeds = proto.seeds[:1]
        pilot_budgets = [10]
        pilot_strategies = proto.strategies

        manifest = ExperimentManifest.create(
            scenarios=pilot_scenarios,
            seeds=pilot_seeds,
            budgets=pilot_budgets,
            strategies=pilot_strategies,
            protocol=proto,
            is_pilot=True,
        )

        return self.run_scientific_benchmark_suite(
            protocol=proto,
            manifest=manifest,
            strategies=pilot_strategies,
            seeds=pilot_seeds,
            scenarios=pilot_scenarios,
            budgets=pilot_budgets,
            is_pilot=True,
        )

    def run_scientific_benchmark_suite(
        self,
        protocol: PreRegisteredProtocol | None = None,
        manifest: ExperimentManifest | None = None,
        strategies: Sequence[str] | None = None,
        seeds: Sequence[int] | None = None,
        scenarios: Sequence[str] | None = None,
        budgets: Sequence[int] | None = None,
        is_pilot: bool = False,
        compare_memory: bool = False,
    ) -> ScientificBenchmarkReport:
        """Run multi-seed experiment matrix and return pre-registered scientific report."""
        start_time = time.monotonic()
        proto = protocol or PRE_REGISTERED_PROTOCOL

        eval_strats = list(strategies) if strategies else proto.strategies
        eval_seeds = list(seeds) if seeds else proto.seeds
        eval_scenarios = list(scenarios) if scenarios else proto.development_scenarios
        eval_budgets = list(budgets) if budgets else [10, 15]

        manifest_obj = manifest or ExperimentManifest.create(
            scenarios=eval_scenarios,
            seeds=eval_seeds,
            budgets=eval_budgets,
            strategies=eval_strats,
            protocol=proto,
            is_pilot=is_pilot,
        )

        matrix = ExperimentMatrix(
            strategies=eval_strats,
            seeds=eval_seeds,
            scenarios=eval_scenarios,
            budgets=eval_budgets,
        )

        orchestrator = ExperimentOrchestrator(catalog=self.catalog)
        runs = orchestrator.execute_matrix(matrix)
        completion_stats = ExperimentOrchestrator.summarize_matrix_completion(
            matrix, runs
        )

        completed_reports = [
            r.metrics_report for r in runs if r.metrics_report is not None
        ]

        auto_reports = [r for r in completed_reports if "Autonomous" in r.strategy]
        fair_baseline_reports = [
            r
            for r in completed_reports
            if "SimpleHeuristic" in r.strategy or "Simple Heuristic" in r.strategy
        ]
        sanity_baseline_reports = [
            r
            for r in completed_reports
            if "RandomSearch" in r.strategy or "Random Search" in r.strategy
        ]

        verdict_engine = ScientificVerdictEngine(protocol=proto)
        primary_paired_comp = verdict_engine.compare_paired_runs(
            auto_reports=auto_reports, baseline_reports=fair_baseline_reports
        )
        verdict, reasons = verdict_engine.evaluate_verdict(primary_paired_comp)

        sanity_paired_comp = verdict_engine.compare_paired_runs(
            auto_reports=auto_reports, baseline_reports=sanity_baseline_reports
        )

        mem_counterfactual_comp = None
        if compare_memory and not is_pilot and "AutonomousResearchAgent" in eval_strats:
            mem_auto_reports: list[ResearchIntelligenceReport] = []
            no_mem_auto_reports: list[ResearchIntelligenceReport] = []
            for scen in eval_scenarios[:1]:
                for s in eval_seeds[:2]:
                    mem_run, no_mem_run = self.run_organic_memory_benchmark(
                        scenario=scen, seed=s, budget=10
                    )
                    mem_auto_reports.append(mem_run)
                    no_mem_auto_reports.append(no_mem_run)
            mem_counterfactual_comp = verdict_engine.compare_paired_runs(
                auto_reports=mem_auto_reports, baseline_reports=no_mem_auto_reports
            )

        censored_count = completion_stats["censored_runs"]

        return ScientificBenchmarkReport(
            protocol_fingerprint=proto.protocol_fingerprint,
            protocol=proto,
            manifest=manifest_obj,
            matrix_id=matrix.matrix_id,
            is_pilot=is_pilot,
            sample_size=primary_paired_comp.sample_size,
            censored_observations_count=censored_count,
            primary_baseline_strategy="SimpleHeuristicAgent",
            paired_comparison=primary_paired_comp,
            sanity_baseline_comparison=sanity_paired_comp,
            memory_counterfactual_comparison=mem_counterfactual_comp,
            completion_statistics=completion_stats,
            verdict=verdict.value,
            verdict_reasons=reasons,
            execution_time_seconds=round(time.monotonic() - start_time, 4),
        )

    def run_phase5_ablation_suite(
        self,
        seeds: Sequence[int] = (42, 43, 44, 45, 46, 47, 48, 49, 50, 51),
        scenarios: Sequence[str] = (
            "MOMENTUM_FRIENDLY",
            "MEAN_REVERSION_FRIENDLY",
            "NONLINEAR_INTERACTION",
        ),
        budgets: Sequence[int] = (10, 30, 100),
    ) -> dict[str, Any]:
        """Execute pre-registered Phase 5 Ablation Suite (A0-A5 vs SimpleHeuristicAgent)."""
        from brain_research.benchmark.diagnosis import (
            BottleneckDiagnosticMetrics,
        )
        from brain_research.benchmark.protocol import PHASE5_ABLATION_VARIANTS

        results: dict[str, Any] = {}
        verdict_engine = ScientificVerdictEngine(
            protocol=self.catalog.protocol
            if hasattr(self.catalog, "protocol")
            else None
        )

        # 1. Run Baseline (SimpleHeuristicAgent) across matrix
        baseline_reports: list[ResearchIntelligenceReport] = []
        for scen_id in scenarios:
            for s in seeds:
                for b in budgets:
                    ls_b = SyntheticAlphaLandscape(
                        catalog=self.catalog, seed=s, scenario=scen_id
                    )
                    base_agent = SimpleHeuristicAgent(catalog=self.catalog)
                    res = base_agent.run(ls_b, budget=b)
                    rep = BenchmarkMetricsCalculator(ls_b).calculate_metrics(
                        res, seed=s
                    )
                    baseline_reports.append(rep)

        # 2. Run each Ablation Variant (A0 - A5)
        for var_id, spec in PHASE5_ABLATION_VARIANTS.items():
            variant_reports: list[ResearchIntelligenceReport] = []
            variant_exec_results = []
            b10_rates, b30_rates, b100_rates = [], [], []

            for scen_id in scenarios:
                for s in seeds:
                    for b in budgets:
                        ls_v = SyntheticAlphaLandscape(
                            catalog=self.catalog, seed=s, scenario=scen_id
                        )
                        auto_agent = AutonomousResearchAgent(
                            catalog=self.catalog, **spec.kwargs
                        )
                        res = auto_agent.run(ls_v, budget=b)
                        variant_exec_results.append(res)
                        rep = BenchmarkMetricsCalculator(ls_v).calculate_metrics(
                            res, seed=s
                        )
                        variant_reports.append(rep)

                        rate = (
                            rep.viable_alpha_discovery_rate.rate
                            if rep.viable_alpha_discovery_rate
                            else 0.0
                        )
                        if b == 10:
                            b10_rates.append(rate)
                        elif b == 30:
                            b30_rates.append(rate)
                        elif b == 100:
                            b100_rates.append(rate)

            # Statistical paired comparison vs SimpleHeuristicAgent
            paired_comp = verdict_engine.compare_paired_runs(
                auto_reports=variant_reports, baseline_reports=baseline_reports
            )
            verdict, reasons = verdict_engine.evaluate_verdict(paired_comp)

            # Compute Diagnostic Bottleneck Metrics from actual execution trace
            mean_b10 = sum(b10_rates) / max(1, len(b10_rates)) if b10_rates else 0.0
            mean_b30 = sum(b30_rates) / max(1, len(b30_rates)) if b30_rates else 0.0
            mean_b100 = sum(b100_rates) / max(1, len(b100_rates)) if b100_rates else 0.0
            slope = (mean_b100 - mean_b10) / 90.0

            # Trace-derived over-filtering rate: (raw viable discoveries - selected portfolio discoveries) / raw viable
            portfolio_enabled = spec.kwargs.get("enable_portfolio_awareness", True)
            if not portfolio_enabled:
                over_filt = 0.0
            else:
                total_raw_viable = sum(
                    len(r.raw_phase1_discoveries or r.accepted_discoveries)
                    for r in variant_exec_results
                )
                total_selected = sum(
                    len(r.extra_metrics.get("portfolio_selected_discoveries", []))
                    for r in variant_exec_results
                )
                over_filt = (
                    max(
                        0.0,
                        float(total_raw_viable - total_selected)
                        / float(total_raw_viable),
                    )
                    if total_raw_viable > 0
                    else 0.0
                )

            # Trace-derived catalog/family-driven theme exploration HHI
            from collections import Counter

            from brain_research.benchmark.diagnosis import (
                DecisionSource,
                compute_theme_hhi,
            )

            theme_counts: Counter[str] = Counter()
            catalog_ops = (
                {op.lower() for op in self.catalog.operator_map.keys()}
                if hasattr(self.catalog, "operator_map") and self.catalog.operator_map
                else set()
            )
            standard_ops = {
                "ts_rank",
                "rank",
                "ts_decay_linear",
                "group_neutralize",
                "stddev",
                "group_rank",
                "ts_mean",
                "abs",
                "log",
                "sign",
                "scale",
                "ts_delay",
                "correlation",
                "product",
                "sum",
                "min",
                "max",
            }
            operators_set = catalog_ops | standard_ops
            structural_groups = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "group",
                "all",
            }

            for r in variant_exec_results:
                # Check for evaluation records with matched_family_id
                for t in r.extra_metrics.get("decision_traces", []):
                    expr = getattr(t, "candidate_expression", "")
                    tokens = (
                        expr.replace("(", " ")
                        .replace(")", " ")
                        .replace(",", " ")
                        .replace("+", " ")
                        .replace("-", " ")
                        .replace("*", " ")
                        .replace("/", " ")
                        .split()
                    )
                    for tok in tokens:
                        tok_clean = tok.strip().lower()
                        if not tok_clean or tok_clean.replace(".", "").isdigit():
                            continue
                        if (
                            tok_clean not in operators_set
                            and tok_clean not in structural_groups
                        ):
                            theme_counts[tok_clean] += 1
            hhi = compute_theme_hhi(theme_counts)

            # Trace-derived search overhead ratio: robustness verification simulations / total simulations
            total_rob_sims = sum(
                sum(
                    1
                    for t in r.extra_metrics.get("decision_traces", [])
                    if getattr(t, "source", None) == DecisionSource.ROBUSTNESS_FOLLOWUP
                    or "rob" in getattr(t, "experiment_id", "")
                )
                for r in variant_exec_results
            )
            total_sims = sum(r.simulations_conducted for r in variant_exec_results)
            overhead = (
                (float(total_rob_sims) / float(total_sims)) if total_sims > 0 else 0.0
            )

            diag_metrics = BottleneckDiagnosticMetrics(
                variant_id=var_id,
                sample_size=paired_comp.sample_size,
                over_filtering_rate=over_filt,
                theme_exploration_hhi=hhi,
                search_overhead_ratio=overhead,
                budget_regime_slope=slope,
                viable_discovery_b10=mean_b10,
                viable_discovery_b30=mean_b30,
                viable_discovery_b100=mean_b100,
            )

            # Compute aggregated pre/post portfolio endpoint summary
            pre_rates = [
                rep.pre_portfolio_discovery_rate
                for rep in variant_reports
                if rep.pre_portfolio_discovery_rate is not None
            ]
            post_rates = [
                rep.post_portfolio_selected_rate
                for rep in variant_reports
                if rep.post_portfolio_selected_rate is not None
            ]
            excl_rates = [
                rep.portfolio_exclusion_rate
                for rep in variant_reports
                if rep.portfolio_exclusion_rate is not None
            ]
            raw_sims_vals = [
                rep.simulations_to_first_viable.simulations
                for rep in variant_reports
                if rep.simulations_to_first_viable
                and rep.simulations_to_first_viable.simulations is not None
            ]
            sel_sims_vals = [
                rep.simulations_to_first_selected_viable.simulations
                for rep in variant_reports
                if rep.simulations_to_first_selected_viable
                and rep.simulations_to_first_selected_viable.simulations is not None
            ]
            raw_fdr_vals = [
                rep.false_discovery_rate_p2.rate
                for rep in variant_reports
                if rep.false_discovery_rate_p2
                and rep.false_discovery_rate_p2.rate is not None
            ]
            post_fdr_vals = [
                rep.post_portfolio_fdr.rate
                for rep in variant_reports
                if rep.post_portfolio_fdr and rep.post_portfolio_fdr.rate is not None
            ]
            diversity_vals = [
                rep.diversity_metrics.unique_expressions_ratio
                for rep in variant_reports
                if rep.diversity_metrics
                and rep.diversity_metrics.unique_expressions_ratio is not None
            ]

            endpoint_summary = {
                "pre_portfolio_rate": sum(pre_rates) / len(pre_rates)
                if pre_rates
                else None,
                "post_portfolio_rate": sum(post_rates) / len(post_rates)
                if post_rates
                else None,
                "exclusion_rate": sum(excl_rates) / len(excl_rates)
                if excl_rates
                else None,
                "sims_to_first_raw": sum(raw_sims_vals) / len(raw_sims_vals)
                if raw_sims_vals
                else None,
                "sims_to_first_selected": sum(sel_sims_vals) / len(sel_sims_vals)
                if sel_sims_vals
                else None,
                "raw_fdr": sum(raw_fdr_vals) / len(raw_fdr_vals)
                if raw_fdr_vals
                else None,
                "post_fdr": sum(post_fdr_vals) / len(post_fdr_vals)
                if post_fdr_vals
                else None,
                "portfolio_diversity": sum(diversity_vals) / len(diversity_vals)
                if diversity_vals
                else None,
            }

            results[var_id] = {
                "spec": asdict(spec),
                "paired_comparison": paired_comp.to_dict(),
                "verdict": verdict.value,
                "reasons": reasons,
                "diagnostics": diag_metrics.to_dict(),
                "endpoint_summary": endpoint_summary,
            }

        return results


def run_full_phase5_ablation_pipeline(
    output_dir: str = "reports",
    seed: int = 42,
    seeds: Sequence[int] | None = None,
    scenarios: Sequence[str] | None = None,
    budgets: Sequence[int] | None = None,
) -> Any:
    """Execute complete Phase 5 Ablation Pipeline & Persist Scientific Artifacts."""
    import os

    os.makedirs(output_dir, exist_ok=True)
    runner = BenchmarkRunner()
    results = runner.run_phase5_ablation_suite(
        seeds=seeds if seeds is not None else list(range(seed, seed + 10)),
        scenarios=(
            scenarios
            if scenarios is not None
            else [
                "MOMENTUM_FRIENDLY",
                "MEAN_REVERSION_FRIENDLY",
                "NONLINEAR_INTERACTION",
            ]
        ),
        budgets=budgets if budgets is not None else [10, 30, 100],
    )

    report_obj = Phase5AblationReport.create(results)
    json_path = os.path.join(output_dir, "scientific_benchmark_phase5_report.json")
    md_path = os.path.join(output_dir, "scientific_benchmark_phase5_report.md")

    with open(json_path, "w", encoding="utf-8") as f:
        f.write(report_obj.to_json())

    with open(md_path, "w", encoding="utf-8") as f:
        f.write(report_obj.to_markdown())

    return report_obj


def run_full_empirical_benchmark(
    output_dir: str = "reports",
    seed: int = 42,
) -> tuple[ScientificBenchmarkReport, ScientificBenchmarkReport]:
    """Execute complete Phase 4 empirical benchmark pipeline (Pilot -> Full Matrix -> Artifact Persistence)."""
    import os

    os.makedirs(output_dir, exist_ok=True)
    runner = BenchmarkRunner()

    # 1. Run Pilot Matrix (marked PILOT_ONLY)
    pilot_report = runner.run_pilot_benchmark_matrix()
    pilot_json_path = os.path.join(output_dir, "pilot_benchmark_report.json")
    with open(pilot_json_path, "w", encoding="utf-8") as f:
        f.write(pilot_report.to_json())

    # 2. Run Replication Matrix Execution (1 scenario x 10 seeds x 1 budget [10] = 10 paired runs >= N_min=10)
    full_report = runner.run_scientific_benchmark_suite(
        seeds=list(range(seed, seed + 10)),
        scenarios=PRE_REGISTERED_PROTOCOL.development_scenarios[:1],
        budgets=[10],
        is_pilot=False,
        compare_memory=False,
    )

    full_json_path = os.path.join(output_dir, "scientific_benchmark_phase4_report.json")
    full_md_path = os.path.join(output_dir, "scientific_benchmark_phase4_report.md")

    with open(full_json_path, "w", encoding="utf-8") as f:
        f.write(full_report.to_json())

    with open(full_md_path, "w", encoding="utf-8") as f:
        f.write(full_report.to_markdown())

    return (pilot_report, full_report)
