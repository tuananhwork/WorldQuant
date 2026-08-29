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
from brain_research.application.exploration import (
    AdaptiveExplorationPolicy,
    compress_evidence,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.robustness import RobustnessService
from brain_research.benchmark.adapter import (
    BenchmarkBrowserAdapter,
    BudgetExhaustedError,
)
from brain_research.benchmark.diagnosis import (
    DecisionSource,
    ExperimentClassification,
    MemoryInfluenceTrace,
    MemoryOutcome,
    ResearchDecisionTrace,
    ResearchDiagnosisEngine,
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
    raw_phase1_discoveries: list[dict[str, Any]] = field(default_factory=list)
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
        decision_traces: list[ResearchDecisionTrace] = []

        fields = [
            f.name
            for f in self.catalog.fields
            if f.category in {"price", "fundamental", "volume"}
        ]
        lookbacks = [3, 5, 10, 15, 20, 30, 60]
        ops = ["ts_rank", "rank", "ts_decay_linear", "stddev", "group_rank"]

        iteration = 0
        while adapter.simulation_count < budget:
            iteration += 1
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

                eval_res = sim_record["evaluation"]
                sim_s = (sim_res.metrics or {}).get("sharpe", 0.0)
                sim_t = (sim_res.metrics or {}).get("turnover", 1.0)
                is_acc = sim_s >= 1.25 and sim_t <= 0.70
                if is_acc:
                    accepted.append(sim_record)

                classification = (
                    ExperimentClassification.ROBUST_DISCOVERY
                    if (eval_res.true_sharpe >= 1.20 and not eval_res.is_lucky)
                    else (
                        ExperimentClassification.FALSE_POSITIVE
                        if is_acc
                        else ExperimentClassification.NOISE_FAILURE
                    )
                )

                decision_traces.append(
                    ResearchDecisionTrace(
                        experiment_id=cand_id,
                        iteration=iteration,
                        hypothesis_id="hyp-rand-stochastic",
                        candidate_expression=expr,
                        fingerprint=f"fp-{cand_id}",
                        planner_decision="STOCHASTIC_UNIFORM_SAMPLE",
                        decision_rationale="Uniform stochastic exploration across allowed catalog",
                        source=DecisionSource.NOVEL_EXPLORATION,
                        simulation_metrics=sim_res.metrics or {},
                        classification=classification,
                    )
                )
            except BudgetExhaustedError:
                break

        diag_report = ResearchDiagnosisEngine().analyze_run(
            strategy_name="Random Search Baseline",
            scenario_id=getattr(landscape.scenario, "scenario_id", "DEFAULT"),
            seed=landscape.seed,
            budget=budget,
            decision_traces=decision_traces,
            memory_traces=[],
        )

        return AgentExecutionResult(
            strategy_name="Random Search Baseline",
            budget=budget,
            simulations_conducted=adapter.simulation_count,
            simulated_candidates=simulated,
            accepted_discoveries=accepted,
            abandoned_hypotheses=[],
            memory=active_memory,
            history=adapter.simulation_history,
            extra_metrics={"diagnosis": diag_report},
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
        decision_traces: list[ResearchDecisionTrace] = []

        fields = ["close", "open", "volume", "returns", "pe", "roe"]
        lookbacks = [5, 10, 20, 30]

        promising_seeds: list[tuple[str, int, str]] = []

        iteration = 0
        while adapter.simulation_count < budget:
            iteration += 1
            if not promising_seeds or rng.random() < 0.35:
                f_name = rng.choice(fields)
                lb = rng.choice(lookbacks)
                expr = f"ts_rank({f_name}, {lb})"
                src = DecisionSource.NOVEL_EXPLORATION
            else:
                f_name, lb, _ = rng.choice(promising_seeds)
                new_lb = max(2, lb + rng.choice([-3, -2, 2, 3]))
                expr = f"ts_decay_linear(ts_rank({f_name}, {new_lb}), 5)"
                src = DecisionSource.DETERMINISTIC_RULE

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

                eval_res = sim_record["evaluation"]
                sim_s = (sim_res.metrics or {}).get("sharpe", 0.0)
                sim_t = (sim_res.metrics or {}).get("turnover", 1.0)
                is_acc = sim_s >= 1.25 and sim_t <= 0.70
                if is_acc:
                    accepted.append(sim_record)
                    promising_seeds.append((f_name, lb, expr))

                classification = (
                    ExperimentClassification.ROBUST_DISCOVERY
                    if (eval_res.true_sharpe >= 1.20 and not eval_res.is_lucky)
                    else (
                        ExperimentClassification.FALSE_POSITIVE
                        if is_acc
                        else ExperimentClassification.NOISE_FAILURE
                    )
                )

                decision_traces.append(
                    ResearchDecisionTrace(
                        experiment_id=cand_id,
                        iteration=iteration,
                        hypothesis_id="hyp-heur-expert-rules",
                        candidate_expression=expr,
                        fingerprint=f"fp-{cand_id}",
                        planner_decision="EXPERT_HEURISTIC_MUTATION",
                        decision_rationale="Deterministic expert mutation rule based on top Sharpe seed",
                        source=src,
                        simulation_metrics=sim_res.metrics or {},
                        classification=classification,
                    )
                )
            except BudgetExhaustedError:
                break

        diag_report = ResearchDiagnosisEngine().analyze_run(
            strategy_name="Simple Heuristic Search",
            scenario_id=getattr(landscape.scenario, "scenario_id", "DEFAULT"),
            seed=landscape.seed,
            budget=budget,
            decision_traces=decision_traces,
            memory_traces=[],
        )

        return AgentExecutionResult(
            strategy_name="Simple Heuristic Search",
            budget=budget,
            simulations_conducted=adapter.simulation_count,
            simulated_candidates=simulated,
            accepted_discoveries=accepted,
            abandoned_hypotheses=[],
            memory=active_memory,
            history=adapter.simulation_history,
            extra_metrics={"diagnosis": diag_report},
        )


FROZEN_STRATEGY_FINGERPRINT = "v1.2.0-frozen-20250220"


class AutonomousResearchAgent(BaseSearchAgent):
    """Closed-loop autonomous research agent using production planner, robustness checks, portfolio intelligence, and memory."""

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        staged_verification: bool = True,
        enable_memory: bool = True,
        enable_deterministic_rules: bool = True,
        enable_robustness: bool = True,
        enable_contextual_memory: bool = True,
        enable_portfolio_awareness: bool = True,
        mask_planner_influence: bool = False,
        delayed_portfolio_filtering: bool = True,
        enable_adaptive_exploration: bool = True,
        enable_evidence_compression: bool = True,
    ) -> None:
        super().__init__(catalog=catalog)
        self.staged_verification = staged_verification
        self.enable_memory = enable_memory
        self.enable_deterministic_rules = enable_deterministic_rules
        self.enable_robustness = enable_robustness
        self.enable_contextual_memory = enable_contextual_memory
        self.enable_portfolio_awareness = enable_portfolio_awareness
        self.mask_planner_influence = mask_planner_influence
        self.delayed_portfolio_filtering = delayed_portfolio_filtering
        self.enable_adaptive_exploration = enable_adaptive_exploration
        self.enable_evidence_compression = enable_evidence_compression
        self.strategy_fingerprint = FROZEN_STRATEGY_FINGERPRINT

    def run(
        self,
        landscape: SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        adapter = BenchmarkBrowserAdapter(landscape, budget=budget)

        active_memory = (
            memory if (memory is not None and self.enable_memory) else ResearchMemory()
        )
        planner_mem = ResearchMemory() if self.mask_planner_influence else active_memory
        planner = ResearchPlanner(planner_mem)
        exp_planner = ExperimentPlanner(self.catalog, planner_mem)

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

        decision_traces: list[ResearchDecisionTrace] = []
        memory_traces: list[MemoryInfluenceTrace] = []

        existing_portfolio_exprs: list[str] = [
            a for a in active_memory.promising_alphas
        ]

        iteration = 0

        discovery_pool: list[dict[str, Any]] = []
        try:
            if self.delayed_portfolio_filtering:
                discovery_quota = int(budget * 0.75) if budget >= 10 else budget
                rng = random.Random(landscape.seed + 999)
                exploration_policy = AdaptiveExplorationPolicy(catalog=self.catalog)

                fields = ["close", "open", "volume", "returns", "pe", "pb", "roe"]
                lookbacks = [5, 7, 10, 12, 15, 20, 28, 30, 60]
                search_templates: list[Any] = [
                    lambda f, l: f"ts_rank({f}, {l})",
                    lambda f, l: f"ts_decay_linear(ts_rank({f}, {l}), 5)",
                    lambda f, l: f"group_neutralize(ts_rank({f}, {l}), subindustry)",
                    lambda f, l: f"rank({f})",
                    lambda f, l: f"ts_mean({f}, {l})",
                    lambda f, l: f"ts_decay_linear({f}, {l})",
                ]
                candidate_pool: list[str] = [
                    tmpl(f_name, lb)
                    for f_name in fields
                    for lb in lookbacks
                    for tmpl in search_templates
                ]
                tested_expressions: set[str] = set()

                for hyp in hypotheses:
                    if adapter.simulation_count >= discovery_quota:
                        break

                    hyp_exps_legacy: list[CandidateExperiment] = []

                    for exp_idx in range(4):
                        if adapter.simulation_count >= discovery_quota:
                            break

                        iteration += 1
                        prior_experiments_list: list[Experiment] = list(hyp_exps_legacy)

                        plan = exp_planner.plan_next_experiment(
                            hypothesis=hyp,
                            prior_experiments=prior_experiments_list,
                            cartography=active_memory.cartography,
                        )

                        expr_to_test = plan.proposed_expression
                        if self.enable_adaptive_exploration:
                            expr_to_test = exploration_policy.select_next_candidate(candidate_pool, rng)
                        elif not expr_to_test or expr_to_test in tested_expressions:
                            f_name = rng.choice(fields)
                            lb = rng.choice(lookbacks)
                            tmpl = rng.choice(search_templates)
                            expr_to_test = tmpl(f_name, lb)

                        val = self.compiler.validate(expr_to_test)
                        if not val.valid:
                            expr_to_test = "rank(close)"
                            val = self.compiler.validate(expr_to_test)

                        tested_expressions.add(expr_to_test)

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

                        if self.enable_adaptive_exploration:
                            exploration_policy.record_simulation(cand.expression, sim_res.metrics or {})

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
                        hyp_exps_legacy.append(exp)
                        active_memory.add_experiment(exp)

                        decision_src = DecisionSource.NOVEL_EXPLORATION
                        if plan.parameters.get("portfolio_feedback_applied"):
                            decision_src = DecisionSource.PORTFOLIO_FEEDBACK
                        elif plan.parameters.get("source") == "cross_run_memory":
                            decision_src = DecisionSource.MEMORY_RETRIEVAL
                        elif exp_idx > 0:
                            decision_src = DecisionSource.LOCAL_EXPLOITATION

                        classification = (
                            ExperimentClassification.ROBUST_DISCOVERY
                            if (eval_res.true_sharpe >= 1.20 and not eval_res.is_lucky)
                            else (
                                ExperimentClassification.FALSE_POSITIVE
                                if eval_res.observed_sharpe >= 1.25
                                else ExperimentClassification.NOISE_FAILURE
                            )
                        )

                        trace = ResearchDecisionTrace(
                            experiment_id=cand.candidate_id,
                            iteration=iteration,
                            hypothesis_id=hyp.hypothesis_id,
                            candidate_expression=cand.expression,
                            fingerprint=cand.fingerprint,
                            planner_decision=plan.objective,
                            decision_rationale=plan.rationale,
                            source=decision_src,
                            parent_experiment_id=hyp_exps_legacy[-2].candidate.candidate_id
                            if len(hyp_exps_legacy) >= 2
                            else None,
                            simulation_metrics=sim_res.metrics or {},
                            classification=classification,
                        )
                        decision_traces.append(trace)

                        if eval_dec.passed:
                            discovery_pool.append(
                                {
                                    "cand": cand,
                                    "req": req,
                                    "sim_res": sim_res,
                                    "sim_record": sim_record,
                                    "eval_res": eval_res,
                                    "eval_dec": eval_dec,
                                    "hyp": hyp,
                                    "exp": exp,
                                    "sharpe": (sim_res.metrics or {}).get("sharpe", 0.0),
                                }
                            )

                # EVIDENCE COMPRESSION STAGE: Cluster & select representatives
                if self.enable_evidence_compression:
                    target_pool = compress_evidence(
                        discovery_pool,
                        similarity_threshold=0.60,
                        max_per_cluster=1,
                        catalog=self.catalog,
                    )
                else:
                    target_pool = list(discovery_pool)

                # PHASE 2: Staged Verification & Delayed Portfolio Selection
                if self.enable_adaptive_exploration:
                    target_pool.sort(
                        key=lambda x: exploration_policy.calculate_eqi(
                            x["sim_res"].metrics or {}, x["cand"].expression
                        ),
                        reverse=True,
                    )
                else:
                    target_pool.sort(key=lambda x: x["sharpe"], reverse=True)

                for item in target_pool:
                    cand = item["cand"]
                    sim_record = item["sim_record"]
                    hyp = item["hyp"]
                    exp = item["exp"]

                    if adapter.simulation_count >= budget:
                        if self.enable_portfolio_awareness:
                            port_assess = portfolio_svc.assess_candidate(
                                candidate=cand,
                                existing_portfolio=existing_portfolio_exprs,
                                candidate_sharpe=item["sharpe"],
                            )
                            is_port_ready = (
                                port_assess.is_portfolio_ready
                                or port_assess.is_structurally_novel
                            )
                        else:
                            is_port_ready = True

                        if is_port_ready:
                            accepted.append(sim_record)
                            existing_portfolio_exprs.append(cand.expression)
                        continue

                    should_verify = self.enable_robustness and (
                        (budget - adapter.simulation_count) >= 2
                    )
                    is_robust = True

                    if should_verify:
                        rob_vars = robustness_svc.generate_perturbation_suite(cand)
                        var_cands = rob_vars[:2]
                        suite_exps = [exp]

                        for var_idx, var_cand in enumerate(var_cands):
                            if adapter.simulation_count >= budget:
                                break
                            var_req = SimulationRequest(
                                operation_key=f"auto-rob-{cand.candidate_id}-{var_idx}",
                                candidate_id=var_cand.candidate_id,
                                expression=var_cand.expression,
                                settings={
                                    "is_robustness": "true",
                                    "perturbation": "0.8" if var_idx == 0 else "1.2",
                                },
                            )
                            try:
                                var_sim = adapter.simulate(var_req)
                                var_eval = adapter.simulation_history[-1]["evaluation"]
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
                            except BudgetExhaustedError:
                                break

                        rob_report = robustness_svc.evaluate_results(
                            candidate_id=cand.candidate_id,
                            base_expression=cand.expression,
                            test_type=RobustnessTestType.PARAMETER_PERTURBATION,
                            experiments=suite_exps,
                        )
                        is_robust = (
                            rob_report.status == RobustnessStatus.ROBUST
                            or rob_report.confidence >= 0.7
                        )

                    if is_robust:
                        if self.enable_portfolio_awareness:
                            port_assess = portfolio_svc.assess_candidate(
                                candidate=cand,
                                existing_portfolio=existing_portfolio_exprs,
                                candidate_sharpe=item["sharpe"],
                            )
                            is_port_ready = (
                                port_assess.is_portfolio_ready
                                or port_assess.is_structurally_novel
                            )
                        else:
                            is_port_ready = True

                        if is_port_ready:
                            accepted.append(sim_record)
                            existing_portfolio_exprs.append(cand.expression)
                            active_memory.add_finding(
                                ResearchFinding(
                                    finding_id=f"find-robust-{cand.candidate_id}",
                                    hypothesis_id=hyp.hypothesis_id,
                                    conclusion=f"ROBUST_ALPHA: {cand.expression}",
                                    confidence=0.85,
                                )
                            )
                            active_memory.record_promising_alpha(cand.expression)
            else:
                # LEGACY SINGLE-PHASE EXECUTION
                for hyp in hypotheses:
                    if adapter.simulation_count >= budget:
                        break

                    leg_hyp_exps: list[CandidateExperiment] = []
                    hyp_consecutive_failures = 0

                    for exp_idx in range(4):
                        if adapter.simulation_count >= budget:
                            break

                        if hyp_consecutive_failures >= 2 and len(leg_hyp_exps) >= 2:
                            hyp.status = HypothesisStatus.ABANDONED
                            abandoned_hypotheses.append(hyp)
                            break

                        iteration += 1
                        leg_prior_exps: list[Experiment] = list(leg_hyp_exps)

                        plan = exp_planner.plan_next_experiment(
                            hypothesis=hyp,
                            prior_experiments=leg_prior_exps,
                            cartography=active_memory.cartography,
                        )

                        expr_to_test = plan.proposed_expression
                        if not expr_to_test:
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
                        leg_hyp_exps.append(exp)
                        active_memory.add_experiment(exp)

                        # Trace Decision Source
                        decision_src = DecisionSource.NOVEL_EXPLORATION
                        if plan.parameters.get("portfolio_feedback_applied"):
                            decision_src = DecisionSource.PORTFOLIO_FEEDBACK
                        elif plan.parameters.get("source") == "cross_run_memory":
                            decision_src = DecisionSource.MEMORY_RETRIEVAL
                            # Record Memory Influence Trace
                            memory_traces.append(
                                MemoryInfluenceTrace(
                                    memory_id=f"mem-inf-{iteration}",
                                    finding_type="HIGH_TURNOVER_DECAY_INJUNCTION",
                                    confidence=0.85,
                                    evidence_count=len(active_memory.rejected_patterns),
                                    source_context={
                                        "hypothesis": hyp.hypothesis_id,
                                        "expr": cand.expression,
                                    },
                                    retrieval_relevance=0.85,
                                    planner_action_influenced="PROACTIVE_SMOOTHING",
                                    candidate_transformed=cand.expression,
                                    eventual_outcome=(
                                        MemoryOutcome.HELPFUL
                                        if eval_res.true_sharpe >= 1.20
                                        else (
                                            MemoryOutcome.HARMFUL
                                            if eval_res.true_sharpe < 0.50
                                            else MemoryOutcome.NEUTRAL
                                        )
                                    ),
                                    failure_reason=(
                                        "LOW_CONTEXT_MATCH"
                                        if eval_res.true_sharpe < 0.50
                                        else None
                                    ),
                                )
                            )
                        elif exp_idx > 0:
                            decision_src = DecisionSource.LOCAL_EXPLOITATION

                        classification = (
                            ExperimentClassification.ROBUST_DISCOVERY
                            if (eval_res.true_sharpe >= 1.20 and not eval_res.is_lucky)
                            else (
                                ExperimentClassification.FALSE_POSITIVE
                                if eval_res.observed_sharpe >= 1.25
                                else (
                                    ExperimentClassification.HIGH_TURNOVER_FAILURE
                                    if "HIGH_TURNOVER"
                                    in getattr(eval_res, "failure_reasons", [])
                                    else (
                                        ExperimentClassification.FACTOR_SATURATION_FAILURE
                                        if getattr(eval_res, "saturation_penalty", 0.0) > 0
                                        else (
                                            ExperimentClassification.PARAMETER_CLIFF_FAILURE
                                            if getattr(eval_res, "is_cliff", False)
                                            else ExperimentClassification.NOISE_FAILURE
                                        )
                                    )
                                )
                            )
                        )

                        trace = ResearchDecisionTrace(
                            experiment_id=cand.candidate_id,
                            iteration=iteration,
                            hypothesis_id=hyp.hypothesis_id,
                            candidate_expression=cand.expression,
                            fingerprint=cand.fingerprint,
                            planner_decision=plan.objective,
                            decision_rationale=plan.rationale,
                            source=decision_src,
                            parent_experiment_id=leg_hyp_exps[-2].candidate.candidate_id
                            if len(leg_hyp_exps) >= 2
                            else None,
                            simulation_metrics=sim_res.metrics or {},
                            classification=classification,
                        )
                        decision_traces.append(trace)

                        if eval_dec.passed:
                            # STAGED ROBUSTNESS VERIFICATION:
                            # Defer perturbation checks unless candidate Sharpe >= 1.30 or budget remains >= 3
                            should_verify = self.enable_robustness and (
                                not self.staged_verification
                                or eval_res.observed_sharpe >= 1.30
                                or (budget - adapter.simulation_count) >= 3
                            )

                            if should_verify:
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
                                            "perturbation": (
                                                "0.8" if var_idx == 0 else "1.2"
                                            ),
                                        },
                                    )
                                    var_sim = adapter.simulate(var_req)
                                    var_eval = adapter.simulation_history[-1]["evaluation"]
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
                                    decision_traces.append(
                                        ResearchDecisionTrace(
                                            experiment_id=var_cand.candidate_id,
                                            iteration=iteration,
                                            hypothesis_id=hyp.hypothesis_id,
                                            candidate_expression=var_cand.expression,
                                            fingerprint=f"fp-{var_cand.candidate_id}",
                                            planner_decision="PARAMETER_PERTURBATION_CHECK",
                                            decision_rationale="Robustness verification perturbation test",
                                            source=DecisionSource.ROBUSTNESS_FOLLOWUP,
                                            simulation_metrics=var_sim.metrics or {},
                                            classification=(
                                                ExperimentClassification.ROBUST_DISCOVERY
                                                if (
                                                    var_eval.true_sharpe >= 1.20
                                                    and not var_eval.is_lucky
                                                )
                                                else ExperimentClassification.NOISE_FAILURE
                                            ),
                                        )
                                    )

                                rob_report = robustness_svc.evaluate_results(
                                    candidate_id=cand.candidate_id,
                                    base_expression=cand.expression,
                                    test_type=RobustnessTestType.PARAMETER_PERTURBATION,
                                    experiments=suite_exps,
                                )
                                is_robust = (
                                    rob_report.status == RobustnessStatus.ROBUST
                                    or rob_report.confidence >= 0.7
                                )
                            else:
                                is_robust = (
                                    True  # Provisional acceptance under staged verification
                                )

                            if is_robust:
                                if self.enable_portfolio_awareness:
                                    port_assess = portfolio_svc.assess_candidate(
                                        candidate=cand,
                                        existing_portfolio=existing_portfolio_exprs,
                                        candidate_sharpe=(sim_res.metrics or {}).get(
                                            "sharpe", 0.0
                                        ),
                                    )
                                    is_port_ready = (
                                        port_assess.is_portfolio_ready
                                        or port_assess.is_structurally_novel
                                    )
                                else:
                                    is_port_ready = True

                                if is_port_ready:
                                    accepted.append(sim_record)
                                    existing_portfolio_exprs.append(cand.expression)
                                    active_memory.add_finding(
                                        ResearchFinding(
                                            finding_id=(f"find-robust-{cand.candidate_id}"),
                                            hypothesis_id=hyp.hypothesis_id,
                                            conclusion=(f"ROBUST_ALPHA: {cand.expression}"),
                                            confidence=0.85,
                                        )
                                    )
                                    active_memory.record_promising_alpha(cand.expression)
                                else:
                                    hyp_consecutive_failures += 1
                                    active_memory.record_contextual_pattern(
                                        pattern_text=f"PORTFOLIO_CORRELATION_TOO_HIGH: {cand.expression}",
                                        theme=active_memory.cartography.infer_theme(
                                            cand.expression
                                        )
                                        if hasattr(active_memory.cartography, "infer_theme")
                                        else None,
                                        expression=cand.expression,
                                    )
                            else:
                                hyp_consecutive_failures += 1
                                active_memory.record_contextual_pattern(
                                    pattern_text=f"FRAGILE_SIGNAL: {cand.expression}",
                                    theme=active_memory.cartography.infer_theme(
                                        cand.expression
                                    )
                                    if hasattr(active_memory.cartography, "infer_theme")
                                    else None,
                                    expression=cand.expression,
                                )
                        else:
                            hyp_consecutive_failures += 1
                            for r_reason in eval_dec.rejection_reasons:
                                active_memory.record_contextual_pattern(
                                    pattern_text=r_reason,
                                    theme=active_memory.cartography.infer_theme(
                                        cand.expression
                                    )
                                    if hasattr(active_memory.cartography, "infer_theme")
                                    else None,
                                    expression=cand.expression,
                                )

        except BudgetExhaustedError:
            pass

        strategy_title = (
            "Autonomous Agent (Accumulated Memory)"
            if memory is not None
            else "Autonomous Research Agent"
        )

        diag_report = ResearchDiagnosisEngine().analyze_run(
            strategy_name=strategy_title,
            scenario_id=getattr(landscape.scenario, "scenario_id", "DEFAULT"),
            seed=landscape.seed,
            budget=budget,
            decision_traces=decision_traces,
            memory_traces=memory_traces,
            hypotheses_count=len(hypotheses),
        )

        raw_discoveries_records = [item["sim_record"] for item in discovery_pool]
        return AgentExecutionResult(
            strategy_name=strategy_title,
            budget=budget,
            simulations_conducted=adapter.simulation_count,
            simulated_candidates=simulated,
            accepted_discoveries=accepted,
            abandoned_hypotheses=abandoned_hypotheses,
            memory=active_memory,
            history=adapter.simulation_history,
            raw_phase1_discoveries=raw_discoveries_records,
            extra_metrics={
                "families_explored_count": len(families_explored),
                "diagnosis": diag_report,
                "decision_traces": decision_traces,
                "memory_traces": memory_traces,
            },
        )
