"""Search agent strategies operating under equal experiment budget B."""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from typing import Any

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.robustness import RobustnessService
from brain_research.benchmark.adapter import (
    BenchmarkBrowserAdapter,
    BudgetExhaustedError,
)
from brain_research.benchmark.landscape import SyntheticAlphaLandscape
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    Experiment,
    HypothesisStatus,
    ResearchFinding,
    ResearchHypothesis,
    SimulationRequest,
)
from brain_research.domain.robustness import (
    RobustnessStatus,
    RobustnessTestType,
)


@dataclass
class AgentExecutionResult:
    """Standardized output from a benchmark strategy run."""

    strategy_name: str
    budget: int
    simulations_conducted: int
    simulated_candidates: list[dict[str, Any]]
    accepted_discoveries: list[dict[str, Any]]
    abandoned_hypotheses: list[ResearchHypothesis]
    memory: ResearchMemory
    history: list[dict[str, Any]]
    extra_metrics: dict[str, Any] = field(default_factory=dict)


class BaseSearchAgent:
    """Base class for search agent strategies under equal budget B."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def run(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        raise NotImplementedError


class RandomSearchAgent(BaseSearchAgent):
    """Random search baseline sampling expressions uniformly from allowed catalog."""

    def run(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        adapter = BenchmarkBrowserAdapter(landscape, budget=budget)
        active_memory = memory or ResearchMemory()
        rng = random.Random(landscape.seed + 101)

        simulated: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []

        fields = [
            f.name
            for f in self.catalog.fields
            if f.category in {"price", "fundamental", "volume"}
        ]
        lookbacks = [3, 5, 10, 15, 20, 30, 60]
        ops = ["ts_rank", "rank", "ts_decay_linear", "stddev", "group_rank"]

        while adapter.simulation_count < budget:
            field_name = rng.choice(fields)
            lookback = rng.choice(lookbacks)
            op = rng.choice(ops)

            if op == "rank":
                expr = f"rank({field_name})"
            elif op == "stddev":
                expr = f"stddev({field_name}, {lookback})"
            elif op == "group_rank":
                expr = f"group_rank({field_name}, subindustry)"
            else:
                expr = f"{op}({field_name}, {lookback})"

            cand_id = f"cand-rand-{uuid.uuid4().hex[:6]}"
            req = SimulationRequest(
                operation_key=f"op-{cand_id}",
                candidate_id=cand_id,
                expression=expr,
                settings={"truncation": "100"},
            )

            try:
                sim_res = adapter.simulate(req)
                sim_record = adapter.simulation_history[-1]
                simulated.append(sim_record)

                sim_s = (sim_res.metrics or {}).get("sharpe", 0.0)
                sim_t = (sim_res.metrics or {}).get("turnover", 1.0)
                if sim_s >= 1.25 and sim_t <= 0.70:
                    accepted.append(sim_record)
            except BudgetExhaustedError:
                break

        return AgentExecutionResult(
            strategy_name="Random Search Baseline",
            budget=budget,
            simulations_conducted=adapter.simulation_count,
            simulated_candidates=simulated,
            accepted_discoveries=accepted,
            abandoned_hypotheses=[],
            memory=active_memory,
            history=adapter.simulation_history,
        )


class SimpleHeuristicAgent(BaseSearchAgent):
    """Simple Heuristic search baseline mutating promising candidates with expert rules."""

    def run(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        adapter = BenchmarkBrowserAdapter(landscape, budget=budget)
        active_memory = memory or ResearchMemory()
        rng = random.Random(landscape.seed + 202)

        simulated: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []

        fields = ["close", "open", "volume", "returns", "pe", "roe"]
        lookbacks = [5, 10, 20, 30]

        promising_seeds: list[tuple[str, int, str]] = []

        while adapter.simulation_count < budget:
            if not promising_seeds or rng.random() < 0.35:
                f_name = rng.choice(fields)
                lb = rng.choice(lookbacks)
                expr = f"ts_rank({f_name}, {lb})"
            else:
                f_name, lb, _ = rng.choice(promising_seeds)
                new_lb = max(2, lb + rng.choice([-3, -2, 2, 3]))
                expr = f"ts_decay_linear(ts_rank({f_name}, {new_lb}), 5)"

            cand_id = f"cand-heur-{uuid.uuid4().hex[:6]}"
            req = SimulationRequest(
                operation_key=f"op-{cand_id}",
                candidate_id=cand_id,
                expression=expr,
                settings={"truncation": "100"},
            )

            try:
                sim_res = adapter.simulate(req)
                sim_record = adapter.simulation_history[-1]
                simulated.append(sim_record)

                sim_s = (sim_res.metrics or {}).get("sharpe", 0.0)
                sim_t = (sim_res.metrics or {}).get("turnover", 1.0)
                if sim_s >= 1.25 and sim_t <= 0.70:
                    accepted.append(sim_record)
                    promising_seeds.append((f_name, lb, expr))
            except BudgetExhaustedError:
                break

        return AgentExecutionResult(
            strategy_name="Simple Heuristic Search",
            budget=budget,
            simulations_conducted=adapter.simulation_count,
            simulated_candidates=simulated,
            accepted_discoveries=accepted,
            abandoned_hypotheses=[],
            memory=active_memory,
            history=adapter.simulation_history,
        )


class AutonomousResearchAgent(BaseSearchAgent):
    """Closed-loop autonomous research agent using production planner, robustness checks, portfolio intelligence, and memory."""

    def run(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        adapter = BenchmarkBrowserAdapter(landscape, budget=budget)

        active_memory = memory if memory is not None else ResearchMemory()
        planner = ResearchPlanner(active_memory)
        exp_planner = ExperimentPlanner(self.catalog, active_memory)

        robustness_svc = RobustnessService(self.catalog)
        portfolio_svc = PortfolioIntelligence()
        evaluator = EvaluationAgent(policy=EvaluationPolicy(version="benchmark-policy"))
        opportunity_engine = ResearchOpportunityEngine()

        goal = planner.initialize_goal(
            topic="market-neutral price and fundamental signals",
            max_hypotheses=5,
            max_experiments_per_hypothesis=4,
        )

        opportunities = opportunity_engine.discover_and_rank(
            cartography=active_memory.cartography, memory=active_memory
        )
        hypotheses: list[ResearchHypothesis] = []
        for opp in opportunities[:4]:
            hyp = planner.formulate_hypothesis_from_opportunity(
                goal=goal, opportunity=opp
            )
            hypotheses.append(hyp)

        if not hypotheses:
            hypotheses.append(
                planner.formulate_hypothesis(
                    goal=goal,
                    statement="Short-term price reversal with decay smoothing",
                )
            )

        simulated: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []
        abandoned_hypotheses: list[ResearchHypothesis] = []
        families_explored: set[str] = set()

        existing_portfolio_exprs: list[str] = [
            a for a in active_memory.promising_alphas
        ]

        try:
            for hyp in hypotheses:
                if adapter.simulation_count >= budget:
                    break

                hyp_exps: list[CandidateExperiment] = []
                hyp_consecutive_failures = 0

                for exp_idx in range(4):
                    if adapter.simulation_count >= budget:
                        break

                    if hyp_consecutive_failures >= 2 and len(hyp_exps) >= 2:
                        hyp.status = HypothesisStatus.ABANDONED
                        abandoned_hypotheses.append(hyp)
                        break

                    prior_experiments_list: list[Experiment] = list(hyp_exps)

                    plan = exp_planner.plan_next_experiment(
                        hypothesis=hyp,
                        prior_experiments=prior_experiments_list,
                        cartography=active_memory.cartography,
                    )

                    expr_to_test = plan.proposed_expression
                    if not expr_to_test:
                        # Derive from hypothesis or memory if plan proposal is empty
                        target_field = "close" if exp_idx % 2 == 0 else "volume"
                        expr_to_test = f"ts_rank({target_field}, 5)"

                    val = self.compiler.validate(expr_to_test)
                    if not val.valid:
                        expr_to_test = "rank(close)"
                        val = self.compiler.validate(expr_to_test)

                    cand_id = f"cand-auto-{uuid.uuid4().hex[:6]}"
                    cand = AlphaCandidate(
                        candidate_id=cand_id,
                        hypothesis_id=hyp.hypothesis_id,
                        expression=expr_to_test,
                        fingerprint=f"fp-{cand_id}",
                    )

                    req = SimulationRequest(
                        operation_key=f"op-auto-{cand.candidate_id}",
                        candidate_id=cand.candidate_id,
                        expression=cand.expression,
                        settings={"truncation": "100"},
                    )

                    sim_res = adapter.simulate(req)
                    sim_record = adapter.simulation_history[-1]
                    simulated.append(sim_record)

                    eval_res = sim_record["evaluation"]
                    if eval_res.matched_family_id:
                        families_explored.add(eval_res.matched_family_id)

                    eval_dec = evaluator.evaluate(
                        candidate_id=cand.candidate_id,
                        simulation=sim_res,
                        expression=cand.expression,
                    )

                    exp = CandidateExperiment(
                        experiment_id=f"exp-{cand.candidate_id}",
                        hypothesis_id=hyp.hypothesis_id,
                        candidate=cand,
                        simulation=sim_res,
                        evaluation=eval_dec,
                    )
                    hyp_exps.append(exp)

                    # Update memory with raw experiment details
                    active_memory.add_experiment(exp)

                    if eval_dec.passed:
                        rob_vars = robustness_svc.generate_perturbation_suite(cand)
                        var_cands = rob_vars[:2]
                        suite_exps = [exp]

                        for var_idx, var_cand in enumerate(var_cands):
                            if adapter.simulation_count >= budget:
                                break
                            var_req = SimulationRequest(
                                operation_key=(
                                    f"auto-rob-{req.candidate_id}-{var_idx}"
                                ),
                                candidate_id=var_cand.candidate_id,
                                expression=var_cand.expression,
                                settings={
                                    "is_robustness": "true",
                                    "perturbation": ("0.8" if var_idx == 0 else "1.2"),
                                },
                            )
                            var_sim = adapter.simulate(var_req)
                            suite_exps.append(
                                CandidateExperiment(
                                    experiment_id=f"exp-rob-{var_idx}",
                                    candidate=var_cand,
                                    simulation=var_sim,
                                    evaluation=EvaluationDecision(
                                        candidate_id=var_cand.candidate_id,
                                        passed=True,
                                        policy_version="benchmark-policy",
                                    ),
                                )
                            )

                        rob_report = robustness_svc.evaluate_results(
                            candidate_id=cand.candidate_id,
                            base_expression=cand.expression,
                            test_type=RobustnessTestType.PARAMETER_PERTURBATION,
                            experiments=suite_exps,
                        )

                        if (
                            rob_report.status == RobustnessStatus.ROBUST
                            or rob_report.confidence >= 0.7
                        ):
                            port_assess = portfolio_svc.assess_candidate(
                                candidate=cand,
                                existing_portfolio=existing_portfolio_exprs,
                                candidate_sharpe=(sim_res.metrics or {}).get(
                                    "sharpe", 0.0
                                ),
                            )
                            if (
                                port_assess.is_portfolio_ready
                                or port_assess.is_structurally_novel
                            ):
                                accepted.append(sim_record)
                                existing_portfolio_exprs.append(cand.expression)
                                active_memory.add_finding(
                                    ResearchFinding(
                                        finding_id=(f"find-robust-{cand.candidate_id}"),
                                        hypothesis_id=hyp.hypothesis_id,
                                        conclusion=(f"ROBUST_ALPHA: {cand.expression}"),
                                        confidence=rob_report.confidence,
                                    )
                                )
                                active_memory.record_promising_alpha(cand.expression)
                            else:
                                hyp_consecutive_failures += 1
                                active_memory.record_rejected_pattern(
                                    f"PORTFOLIO_CORRELATION_TOO_HIGH: {cand.expression}"
                                )
                        else:
                            hyp_consecutive_failures += 1
                            active_memory.record_rejected_pattern(
                                f"FRAGILE_SIGNAL: {cand.expression}"
                            )
                            active_memory.add_finding(
                                ResearchFinding(
                                    finding_id=(f"find-fragile-{cand.candidate_id}"),
                                    hypothesis_id=hyp.hypothesis_id,
                                    conclusion=f"FRAGILE: {cand.expression}",
                                    confidence=0.5,
                                )
                            )
                    else:
                        hyp_consecutive_failures += 1
                        for r_reason in eval_dec.rejection_reasons:
                            active_memory.record_rejected_pattern(r_reason)

        except BudgetExhaustedError:
            pass

        strategy_title = (
            "Autonomous Agent (Accumulated Memory)"
            if memory is not None
            else "Autonomous Research Agent"
        )

        return AgentExecutionResult(
            strategy_name=strategy_title,
            budget=budget,
            simulations_conducted=adapter.simulation_count,
            simulated_candidates=simulated,
            accepted_discoveries=accepted,
            abandoned_hypotheses=abandoned_hypotheses,
            memory=active_memory,
            history=adapter.simulation_history,
            extra_metrics={
                "families_explored_count": len(families_explored),
            },
        )
