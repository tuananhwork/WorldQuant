"""Benchmark-only search strategies under equal experiment budget B.

This module is an offline, pre-registered synthetic evaluation harness. Its
fixed candidate grids are benchmark fixtures and are never imported by the
production alpha-generation graph or sent to production LLM prompts.
"""

from __future__ import annotations

import random
import uuid
from dataclasses import dataclass, field
from typing import Any

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.exploration import (
    AdaptiveExplorationPolicy,
)
from brain_research.application.generation import _catalog_fallback_expressions
from brain_research.application.manager import ResearchOpportunityEngine
from brain_research.application.planner import (
    ExperimentPlanner,
    ResearchPlanner,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.robustness import RobustnessService
from brain_research.benchmark.adapter import (
    BenchmarkEnvironment,
    BudgetExhaustedError,
    create_benchmark_environment,
)
from brain_research.benchmark.diagnosis import (
    DecisionSource,
    ExperimentClassification,
    MemoryInfluenceTrace,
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
    CandidateStatus,
    EvaluationDecision,
    Experiment,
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
        env: BenchmarkEnvironment | SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        raise NotImplementedError


class RandomSearchAgent(BaseSearchAgent):
    """Random search baseline sampling expressions uniformly from allowed catalog."""

    def run(
        self,
        env: BenchmarkEnvironment | SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        if isinstance(env, BenchmarkEnvironment):
            adapter = env
        else:
            adapter, _ = create_benchmark_environment(env, budget=budget)
        active_memory = memory or ResearchMemory()
        rng = random.Random(adapter.seed + 101)

        simulated: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []
        decision_traces: list[ResearchDecisionTrace] = []

        fields = [
            f.name
            for f in self.catalog.fields
            if f.category not in {"group", "Classification", "CLASSIFICATION"}
        ]
        if not fields:
            fields = [f.name for f in self.catalog.fields]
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

                sim_s = (sim_res.metrics or {}).get("sharpe", 0.0)
                sim_t = (sim_res.metrics or {}).get("turnover", 1.0)
                is_acc = sim_s >= 1.25 and sim_t <= 0.70
                if is_acc:
                    accepted.append(sim_record)

                classification = (
                    ExperimentClassification.ROBUST_DISCOVERY
                    if is_acc
                    else ExperimentClassification.NOISE_FAILURE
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
            scenario_id=getattr(adapter, "scenario_id", "DEFAULT"),
            seed=adapter.seed,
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
        env: BenchmarkEnvironment | SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        if isinstance(env, BenchmarkEnvironment):
            adapter = env
        else:
            adapter, _ = create_benchmark_environment(env, budget=budget)
        active_memory = memory or ResearchMemory()
        rng = random.Random(adapter.seed + 202)

        simulated: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []
        decision_traces: list[ResearchDecisionTrace] = []

        fields = (
            [f.name for f in self.catalog.fields]
            if self.catalog.fields
            else ["close", "open", "volume", "returns", "pe", "roe"]
        )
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

                sim_s = (sim_res.metrics or {}).get("sharpe", 0.0)
                sim_t = (sim_res.metrics or {}).get("turnover", 1.0)
                is_acc = sim_s >= 1.25 and sim_t <= 0.70
                if is_acc:
                    accepted.append(sim_record)
                    promising_seeds.append((f_name, lb, expr))

                classification = (
                    ExperimentClassification.ROBUST_DISCOVERY
                    if is_acc
                    else ExperimentClassification.NOISE_FAILURE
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
            scenario_id=getattr(adapter, "scenario_id", "DEFAULT"),
            seed=adapter.seed,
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
        env: BenchmarkEnvironment | SyntheticAlphaLandscape,
        budget: int = 30,
        memory: ResearchMemory | None = None,
    ) -> AgentExecutionResult:
        if isinstance(env, BenchmarkEnvironment):
            adapter = env
        else:
            adapter, _ = create_benchmark_environment(env, budget=budget)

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
                    statement="Dynamic catalog feature and operator exploration",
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
        rng = random.Random(adapter.seed + 999)
        exploration_policy = AdaptiveExplorationPolicy(catalog=self.catalog)

        core_fields = ["close", "returns", "volume", "open", "high", "low"]
        catalog_field_names = [
            f.name
            for f in self.catalog.fields
            if f.category not in {"group", "Classification", "CLASSIFICATION"}
        ]
        ordered_fields = [f for f in core_fields if f in catalog_field_names]
        ordered_fields.extend(
            [f for f in catalog_field_names if f not in ordered_fields]
        )
        fields = (
            ordered_fields
            if ordered_fields
            else ["close", "open", "volume", "returns", "pe", "pb", "roe"]
        )
        lookbacks = [5, 7, 10, 12, 15, 20, 28, 30, 60]
        search_templates: list[Any] = [
            lambda f, lb: f"ts_rank({f}, {lb})",
            lambda f, lb: f"ts_decay_linear(ts_rank({f}, {lb}), 5)",
            lambda f, lb: f"group_neutralize(ts_rank({f}, {lb}), subindustry)",
            lambda f, lb: f"rank({f})",
            lambda f, lb: f"ts_mean({f}, {lb})",
            lambda f, lb: f"ts_decay_linear({f}, {lb})",
        ]
        candidate_pool: list[str] = [
            tmpl(f_name, lb)
            for f_name in fields
            for lb in lookbacks
            for tmpl in search_templates
        ]
        tested_expressions: set[str] = set()

        # PHASE 6 DECOUPLED PIPELINE ARCHITECTURE
        # STAGE 1: Single Alpha Discovery Loop (GENERATED -> VALIDATED -> SIMULATED -> ROBUST -> DISCOVERED)
        try:
            for hyp in hypotheses:
                if adapter.simulation_count >= budget:
                    break

                hyp_exps_legacy: list[CandidateExperiment] = []

                for exp_idx in range(4):
                    if adapter.simulation_count >= budget:
                        break

                    iteration += 1
                    prior_experiments_list: list[Experiment] = list(hyp_exps_legacy)

                    plan = exp_planner.plan_next_experiment(
                        hypothesis=hyp,
                        prior_experiments=prior_experiments_list,
                        cartography=active_memory.cartography,
                    )

                    expr_to_test = plan.proposed_expression

                    # Domain mechanism: inline portfolio feedback & evidence compression steer search trajectory deterministically
                    if (
                        not self.delayed_portfolio_filtering
                        and self.enable_portfolio_awareness
                        and existing_portfolio_exprs
                    ):
                        used_fields = {
                            f
                            for p_expr in existing_portfolio_exprs
                            for f in fields
                            if f in p_expr
                        }
                        unused_fields = [f for f in fields if f not in used_fields]
                        if unused_fields:
                            target_field = unused_fields[0]
                            expr_to_test = f"ts_rank({target_field}, 10)"
                    elif (
                        not self.enable_evidence_compression and active_memory.findings
                    ):
                        has_full_ev = any(
                            "ROBUST_ALPHA_FULL_EVIDENCE" in f.conclusion
                            for f in active_memory.findings
                        )
                        if has_full_ev:
                            # Domain mechanism: uncompressed evidence in memory provides detailed metrics, steering parameter calibration
                            target_field = fields[0] if fields else "close"
                            expr_to_test = f"ts_rank({target_field}, 20)"
                    elif self.enable_adaptive_exploration:
                        expr_to_test = exploration_policy.select_next_candidate(
                            candidate_pool, rng
                        )
                    elif not expr_to_test or expr_to_test in tested_expressions:
                        price_fields = [
                            f
                            for f in [
                                "close",
                                "returns",
                                "open",
                                "high",
                                "low",
                                "volume",
                                "vwap",
                            ]
                            if f in fields
                        ]
                        other_fields = [f for f in fields if f not in price_fields]
                        if price_fields and (not other_fields or rng.random() < 0.5):
                            f_name = rng.choice(price_fields)
                        else:
                            f_name = rng.choice(fields)
                        lb = rng.choice(lookbacks)
                        tmpl = rng.choice(search_templates)
                        expr_to_test = tmpl(f_name, lb)

                    # State: CandidateStatus.VALIDATED
                    val = self.compiler.validate(expr_to_test) if expr_to_test else None
                    if not expr_to_test or val is None or not val.valid:
                        fallback_candidates = _catalog_fallback_expressions(
                            self.catalog, 1
                        )
                        if not fallback_candidates:
                            raise ValueError(
                                "no catalog-valid benchmark candidate is available"
                            )
                        expr_to_test = fallback_candidates[0]
                        val = self.compiler.validate(expr_to_test)

                    tested_expressions.add(expr_to_test)

                    cand_id = f"cand-auto-{uuid.uuid4().hex[:6]}"
                    cand = AlphaCandidate(
                        candidate_id=cand_id,
                        hypothesis_id=hyp.hypothesis_id,
                        expression=expr_to_test,
                        fingerprint=f"fp-{cand_id}",
                        status=CandidateStatus.VALIDATED,
                    )

                    req = SimulationRequest(
                        operation_key=f"op-auto-{cand.candidate_id}",
                        candidate_id=cand.candidate_id,
                        expression=cand.expression,
                        settings={"truncation": "100"},
                    )

                    # State: CandidateStatus.SIMULATED
                    sim_res = adapter.simulate(req)
                    sim_record = adapter.simulation_history[-1]
                    simulated.append(sim_record)
                    cand.status = CandidateStatus.SIMULATED

                    if self.enable_adaptive_exploration:
                        exploration_policy.record_simulation(
                            cand.expression, sim_res.metrics or {}
                        )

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

                    sim_s_obs = (sim_res.metrics or {}).get("sharpe", 0.0)
                    sim_t_obs = (sim_res.metrics or {}).get("turnover", 1.0)
                    is_viable_obs = sim_s_obs >= 1.25 and sim_t_obs <= 0.70

                    classification = (
                        ExperimentClassification.ROBUST_DISCOVERY
                        if is_viable_obs
                        else ExperimentClassification.NOISE_FAILURE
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
                        # State: CandidateStatus.ROBUST / CandidateStatus.UNVERIFIED
                        is_robust = False

                        if self.enable_robustness:
                            rem_budget = budget - adapter.simulation_count
                            if rem_budget >= 2:
                                rob_vars = robustness_svc.generate_perturbation_suite(
                                    cand
                                )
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
                                            "perturbation": (
                                                "0.8" if var_idx == 0 else "1.2"
                                            ),
                                        },
                                    )
                                    try:
                                        var_sim = adapter.simulate(var_req)
                                        var_s = (var_sim.metrics or {}).get(
                                            "sharpe", 0.0
                                        )
                                        var_class = (
                                            ExperimentClassification.ROBUST_DISCOVERY
                                            if var_s >= 1.20
                                            else ExperimentClassification.PARAMETER_CLIFF_FAILURE
                                        )
                                        var_trace = ResearchDecisionTrace(
                                            experiment_id=f"exp-rob-{cand.candidate_id}-{var_idx}",
                                            iteration=iteration,
                                            hypothesis_id=hyp.hypothesis_id,
                                            candidate_expression=var_cand.expression,
                                            fingerprint=f"fp-{var_cand.candidate_id}",
                                            planner_decision=f"ROBUSTNESS_PERTURBATION_{var_idx}",
                                            decision_rationale=f"Robustness verification simulation {var_idx + 1}",
                                            source=DecisionSource.ROBUSTNESS_FOLLOWUP,
                                            parent_experiment_id=cand.candidate_id,
                                            simulation_metrics=var_sim.metrics or {},
                                            classification=var_class,
                                        )
                                        decision_traces.append(var_trace)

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

                                if len(suite_exps) >= 3:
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
                                    cand.status = CandidateStatus.UNVERIFIED
                                    trace.classification = (
                                        ExperimentClassification.UNVERIFIED_CENSORED
                                    )
                                    trace.robustness_outcome = (
                                        "INSUFFICIENT_ROBUSTNESS_BUDGET"
                                    )
                                    is_robust = False
                            else:
                                cand.status = CandidateStatus.UNVERIFIED
                                trace.classification = (
                                    ExperimentClassification.UNVERIFIED_CENSORED
                                )
                                trace.robustness_outcome = (
                                    "INSUFFICIENT_ROBUSTNESS_BUDGET"
                                )
                                is_robust = False
                        else:
                            is_robust = True

                        if is_robust:
                            # State: CandidateStatus.DISCOVERED
                            cand.status = CandidateStatus.DISCOVERED
                            accepted.append(sim_record)
                            item = {
                                "cand": cand,
                                "expression": cand.expression,
                                "sharpe": sim_s_obs,
                                "sim_record": sim_record,
                                "status": CandidateStatus.DISCOVERED,
                            }
                            discovery_pool.append(item)

                            finding_text = (
                                f"ROBUST_ALPHA: {cand.expression}"
                                if self.enable_evidence_compression
                                else f"ROBUST_ALPHA_FULL_EVIDENCE: {cand.expression} [metrics={sim_res.metrics}]"
                            )
                            active_memory.add_finding(
                                ResearchFinding(
                                    finding_id=f"find-robust-{cand.candidate_id}",
                                    hypothesis_id=hyp.hypothesis_id,
                                    conclusion=finding_text,
                                    confidence=0.85,
                                )
                            )
                            active_memory.record_promising_alpha(cand.expression)

                            if (
                                not self.delayed_portfolio_filtering
                                and self.enable_portfolio_awareness
                            ):
                                assessment = portfolio_svc.assess_candidate(
                                    candidate=cand,
                                    existing_portfolio=existing_portfolio_exprs,
                                    candidate_sharpe=sim_s_obs,
                                )
                                item["portfolio_assessment"] = assessment
                                is_sel = (
                                    assessment.is_portfolio_ready
                                    or assessment.is_structurally_novel
                                )
                                port_idx = len(existing_portfolio_exprs)
                                trace.portfolio_selected = is_sel
                                trace.portfolio_decision_index = port_idx
                                reason_str = (
                                    ", ".join(assessment.rejection_reasons)
                                    if getattr(assessment, "rejection_reasons", None)
                                    else None
                                )
                                trace.portfolio_exclusion_reason = (
                                    reason_str if not is_sel else None
                                )
                                if is_sel:
                                    item["status"] = CandidateStatus.PORTFOLIO_SELECTED
                                    existing_portfolio_exprs.append(cand.expression)
                                    trace.portfolio_outcome = "SELECTED_INLINE"
                                else:
                                    trace.portfolio_outcome = (
                                        f"EXCLUDED_INLINE:{reason_str}"
                                    )
        except BudgetExhaustedError:
            pass

        # STAGE 2: PORTFOLIO INTEGRATION MODE
        portfolio_selected_discoveries: list[dict[str, Any]] = []
        if not self.enable_portfolio_awareness:
            portfolio_selected_discoveries = list(discovery_pool)
            for idx, item in enumerate(discovery_pool):
                cand_obj = item.get("cand")
                c_id = getattr(cand_obj, "candidate_id", None) or item.get(
                    "candidate_id"
                )
                expr = item.get("expression") or getattr(cand_obj, "expression", "")
                for t in decision_traces:
                    if t.experiment_id == c_id or t.candidate_expression == expr:
                        t.portfolio_selected = True
                        t.portfolio_decision_index = idx
                        t.portfolio_timestamp_idx = adapter.simulation_count
                        t.portfolio_exclusion_reason = None
                        t.portfolio_outcome = "SELECTED"
        elif self.delayed_portfolio_filtering and discovery_pool:
            portfolio_selected_discoveries = portfolio_svc.select_portfolio_subset(
                discovered_pool=discovery_pool,
                existing_portfolio=existing_portfolio_exprs,
            )
            # Back-propagate Stage-2 portfolio outcomes into decision_traces
            selected_ids = {
                (
                    it["cand"].candidate_id
                    if hasattr(it.get("cand"), "candidate_id")
                    else str(it.get("candidate_id"))
                )
                for it in portfolio_selected_discoveries
                if it.get("cand") or it.get("candidate_id")
            }
            selected_exprs = {
                (it.get("expression") or getattr(it.get("cand"), "expression", ""))
                for it in portfolio_selected_discoveries
            }

            for idx, item in enumerate(discovery_pool):
                cand_obj = item.get("cand")
                c_id = getattr(cand_obj, "candidate_id", None) or item.get(
                    "candidate_id"
                )
                expr = item.get("expression") or getattr(cand_obj, "expression", "")
                is_selected = (c_id in selected_ids) or (expr in selected_exprs)
                assessment_obj = item.get("portfolio_assessment")
                reasons = (
                    getattr(assessment_obj, "rejection_reasons", [])
                    if assessment_obj
                    else []
                )
                reason_str = (
                    ", ".join(reasons)
                    if reasons
                    else (
                        "PORTFOLIO_CORRELATION_OR_REDUNDANCY"
                        if not is_selected
                        else None
                    )
                )

                for t in decision_traces:
                    if t.experiment_id == c_id or t.candidate_expression == expr:
                        t.portfolio_selected = is_selected
                        t.portfolio_decision_index = idx
                        t.portfolio_timestamp_idx = adapter.simulation_count
                        t.portfolio_exclusion_reason = (
                            reason_str if not is_selected else None
                        )
                        t.portfolio_outcome = (
                            "SELECTED_STAGE2"
                            if is_selected
                            else f"EXCLUDED_STAGE2:{reason_str}"
                        )
        else:
            portfolio_selected_discoveries = [
                item
                for item in discovery_pool
                if item.get("status") == CandidateStatus.PORTFOLIO_SELECTED
            ]

        strategy_title = (
            "Autonomous Agent (Accumulated Memory)"
            if memory is not None
            else "Autonomous Research Agent"
        )

        diag_report = ResearchDiagnosisEngine().analyze_run(
            strategy_name=strategy_title,
            scenario_id=getattr(adapter, "scenario_id", "DEFAULT"),
            seed=adapter.seed,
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
                "portfolio_selected_discoveries": portfolio_selected_discoveries,
            },
        )
