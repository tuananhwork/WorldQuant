"""Post-IS Alpha Optimization Engine.

Provides iterative Pareto hill-climbing optimization for alphas that passed
in-sample evaluation criteria, maximizing composite quality (Sharpe, Fitness, Turnover, Margin)
before final submission while breaking promotion deadlocks via pass-first prioritization.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from brain_research.application.contracts import BrowserOperationTimeoutError
from brain_research.application.routing_policy import only_wq_checks_failed
from brain_research.application.tracing import LangfuseTracer
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.evaluation import EvaluationPolicy, evaluate_simulation
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
    EvaluationDecision,
    ExternalOperationStatus,
    SimulationRequest,
    SimulationResult,
    StrictModel,
    utc_now,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.transformations import (
    TransformationLibrary,
    _find_smoothing_call,
)

# [POLICY:ADR-207] Turnover above which a policy-passing Sharpe is reported as fitness-suppressed.
TURNOVER_FITNESS_SUPPRESSION_THRESHOLD = 0.20

logger = logging.getLogger(__name__)


def calculate_composite_fitness_score(
    metrics: dict[str, float], passed: bool = False
) -> float:
    """Calculate multi-objective composite fitness score for alpha ranking.

    - Higher Sharpe and square root of Fitness scale the score.
    - Trade margin >= 10 bps yields positive scaling bonus.
    - Passing 100% of platform criteria provides a decisive multiplier.
    - Turnover scaling applies gentle penalization for high churn (> 35%).
    """
    sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    if sharpe <= 0.0:
        return 0.0
    fitness = max(float(metrics.get("fitness", 0.0) or 0.0), 0.0)
    turnover = max(float(metrics.get("turnover", 0.0) or 0.0), 0.01)
    margin_bps = float(metrics.get("margin", 0.0) or 0.0) * 10000.0

    margin_bonus = (
        1.0 + min(max(margin_bps / 10.0, 0.0), 0.5) if margin_bps > 0 else 0.8
    )
    turnover_scaling = 1.0 / (1.0 + 0.25 * max(turnover - 0.125, 0.0))
    base_score = sharpe * (fitness**0.5) * margin_bonus * turnover_scaling
    return float(max(base_score * 1.5 if passed else base_score, 0.0))


class OptimizationResult(StrictModel):
    """Result summary of a post-IS optimization run."""

    initial_candidate: AlphaCandidate
    initial_metrics: dict[str, float]
    initial_score: float
    best_candidate: AlphaCandidate
    best_metrics: dict[str, float]
    best_score: float
    best_simulation: SimulationResult | None = None
    best_evaluation: EvaluationDecision | None = None
    improved: bool
    iterations_run: int
    simulations_run: int = 0
    history: list[dict[str, Any]] = []
    termination_reason: str = "COMPLETED"
    deadline_exceeded: bool = False
    variants_skipped: int = 0
    deadline_at: datetime | None = None


class _OptimizeRun:
    """Method-object form of `AlphaOptimizerEngine.optimize`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaOptimizerEngine") -> None:
        self.owner = owner

    def run(
        self,
        candidate: AlphaCandidate,
        initial_evaluation: EvaluationDecision,
        initial_simulation: SimulationResult,
        browser: Any,
        evaluation_policy: EvaluationPolicy | None = None,
        base_settings: dict[str, Any] | None = None,
        run_id: str = "run-opt",
        iteration_id: str = "iter-0",
        max_simulations: int | None = None,
        candidate_gate: Callable[[AlphaCandidate], AlphaCandidate | None] | None = None,
        deadline_at: datetime | None = None,
        parallel_workers: int | None = None,
        hypothesis: Any | None = None,
        packet: Any | None = None,
        initial_variants: Sequence[str | AlphaCandidate] | None = None,
    ) -> OptimizationResult:
        self.candidate = candidate
        self.initial_evaluation = initial_evaluation
        self.initial_simulation = initial_simulation
        self.browser = browser
        self.evaluation_policy = evaluation_policy
        self.base_settings = base_settings
        self.run_id = run_id
        self.iteration_id = iteration_id
        self.max_simulations = max_simulations
        self.candidate_gate = candidate_gate
        self.deadline_at = deadline_at
        self.parallel_workers = parallel_workers
        self.hypothesis = hypothesis
        self.packet = packet
        self.initial_variants = initial_variants
        self.eval_policy = self.evaluation_policy or EvaluationPolicy(
            version="default-optimizer"
        )
        self.initial_metrics = self.initial_simulation.metrics.copy()
        if self.initial_evaluation.scorecard:
            self.initial_metrics.update(self.initial_evaluation.scorecard)

        self.best_cand = self.candidate
        self.best_metrics = self.initial_metrics
        self.best_sim = self.initial_simulation
        self.best_eval = self.initial_evaluation
        self.best_score = calculate_composite_fitness_score(
            self.initial_metrics, passed=self.initial_evaluation.passed
        )

        self.improved = False
        self.iterations_run = 0
        self.simulations_run = 0
        self.deadline_exceeded = False
        self.variants_skipped = 0
        self.termination_reason = "COMPLETED"

        self.history: list[dict[str, Any]] = [
            {
                "step": 0,
                "candidate_id": self.candidate.candidate_id,
                "expression": self.candidate.expression,
                "score": self.best_score,
                "metrics": self.initial_metrics,
                "passed": self.initial_evaluation.passed,
            }
        ]

        logger.info(
            f"[Optimizer] Starting Post-IS Optimization for candidate {self.candidate.candidate_id} "
            f"(Initial Score: {self.best_score:.4f}, Passed: {self.initial_evaluation.passed}, "
            f"Sharpe: {self.initial_metrics.get('sharpe', 0.0):.2f})"
        )

        # [POLICY:check-repair] Deterministic settings ladder before any LLM step.
        self.repair_failed = only_wq_checks_failed(
            getattr(self.initial_evaluation, "rejection_reasons", []) or []
        )
        if self.repair_failed and not self.deadline_reached():
            self.ladder_settings = self.owner._check_repair_ladder(
                self.repair_failed,
                dict(
                    self.base_settings
                    or self.initial_simulation.settings
                    or DEFAULT_SIMULATION_SETTINGS
                ),
            )
            for self.fix_idx, self.fix_settings in enumerate(
                self.ladder_settings, start=1
            ):
                if self.deadline_reached():
                    self.deadline_exceeded = True
                    self.termination_reason = "DEADLINE_EXCEEDED"
                    self.variants_skipped += (
                        len(self.ladder_settings) - self.fix_idx + 1
                    )
                    break
                if (
                    self.max_simulations is not None
                    and self.simulations_run >= self.max_simulations
                ):
                    break
                self.fix_id = f"{self.candidate.candidate_id}-opt-fix{self.fix_idx}"
                try:
                    self.fix_cand = self.owner.compiler.compile(
                        candidate_id=self.fix_id,
                        expression=self.best_cand.expression,
                        lineage=[
                            *self.candidate.lineage,
                            self.candidate.candidate_id,
                            "opt-fix",
                        ],
                        hypothesis_id=self.candidate.hypothesis_id,
                    )
                except ValueError as ex:
                    logger.warning(
                        f"[Optimizer] Failed to compile fix {self.fix_id}: {ex}"
                    )
                    continue
                if self.candidate_gate is not None:
                    self.gated = self.candidate_gate(self.fix_cand)
                    if self.gated is None:
                        continue
                    self.fix_cand = self.gated
                self.fix_req = SimulationRequest(
                    operation_key=f"sim-opt-{self.run_id}-{self.iteration_id}-{self.fix_id}",
                    candidate_id=self.fix_id,
                    expression=self.fix_cand.expression,
                    settings=self.fix_settings,
                )
                try:
                    self.simulations_run += 1
                    self.fix_sim = self.browser.simulate(self.fix_req)
                except Exception as exc:
                    logger.warning(
                        f"[Optimizer] Fix simulation failed for {self.fix_id}: {exc}"
                    )
                    self.variants_skipped += 1
                    continue
                if (
                    not isinstance(self.fix_sim, SimulationResult)
                    or self.fix_sim.status != ExternalOperationStatus.SUCCEEDED
                ):
                    continue
                if not self.fix_sim.settings:
                    self.fix_sim = self.fix_sim.model_copy(
                        update={"settings": self.fix_settings}
                    )
                self.fix_eval = evaluate_simulation(
                    policy=self.eval_policy,
                    metrics=self.fix_sim.metrics,
                    metric_sets=self.fix_sim.metric_sets,
                    metrics_source=self.fix_sim.metrics_source,
                    quality_grade=self.fix_sim.quality_grade,
                    checks=self.fix_sim.checks,
                    candidate_id=self.fix_id,
                    provenance=self.fix_sim.provenance,
                    fitness_mode=self.fix_sim.fitness_mode,
                    train_dataset_id=self.fix_sim.train_dataset_id,
                    test_dataset_id=self.fix_sim.test_dataset_id,
                    holdout_is_derived=self.fix_sim.holdout_is_derived,
                )
                self.fix_metrics = self.fix_sim.metrics.copy()
                if self.fix_eval.scorecard:
                    self.fix_metrics.update(self.fix_eval.scorecard)
                self.fix_score = calculate_composite_fitness_score(
                    self.fix_metrics, passed=self.fix_eval.passed
                )
                self.history.append(
                    {
                        "step": 0,
                        "phase": "check_repair",
                        "candidate_id": self.fix_id,
                        "expression": self.fix_cand.expression,
                        "settings": self.fix_settings,
                        "score": self.fix_score,
                        "metrics": self.fix_metrics,
                        "passed": self.fix_eval.passed,
                    }
                )
                self.beats = (self.fix_eval.passed and not self.best_eval.passed) or (
                    self.fix_eval.passed == self.best_eval.passed
                    and self.fix_score
                    >= self.best_score * (1.0 + self.owner.min_improvement)
                )
                if self.beats:
                    self.best_cand, self.best_sim, self.best_eval = (
                        self.fix_cand,
                        self.fix_sim,
                        self.fix_eval,
                    )
                    self.best_metrics, self.best_score = (
                        self.fix_metrics,
                        self.fix_score,
                    )
                    self.improved = True
                if self.fix_eval.passed:
                    break
            if self.best_eval.passed and self.improved:
                from brain_research.config import load_settings

                self.cfg = load_settings()
                if (
                    getattr(self.cfg, "optimizer_pass_early_exit_enabled", True)
                    and float(self.best_metrics.get("sharpe", 0.0) or 0.0)
                    >= getattr(self.cfg, "optimizer_pass_early_exit_sharpe", 1.70)
                    and float(self.best_metrics.get("fitness", 0.0) or 0.0)
                    >= getattr(self.cfg, "optimizer_pass_early_exit_fitness", 1.00)
                    and float(self.best_metrics.get("margin", 0.0) or 0.0) * 10000
                    >= getattr(self.cfg, "optimizer_pass_early_exit_margin_bps", 5.0)
                ):
                    self.termination_reason = "CHECK_REPAIR_PASSED"
                    self.max_steps_eff = 0
                else:
                    self.max_steps_eff = self.owner.max_steps
            else:
                self.max_steps_eff = self.owner.max_steps
        else:
            self.max_steps_eff = self.owner.max_steps
        if self.deadline_exceeded:
            self.max_steps_eff = 0

        for self.step in range(1, self.max_steps_eff + 1):
            self.iterations_run = self.step

            # Dynamically extract current failure diagnostics to guide variant generation
            self.curr_rejections = (
                getattr(self.best_eval, "rejection_reasons", []) or []
            )
            self.curr_checks = getattr(self.best_sim, "checks", []) or []
            if isinstance(self.curr_checks, list):
                self.curr_failing_checks = [
                    str(c.get("name"))
                    for c in self.curr_checks
                    if "FAIL" in str(c.get("result", "")).upper()
                ]
            elif isinstance(self.curr_checks, dict):
                self.curr_failing_checks = [
                    str(k)
                    for k, v in self.curr_checks.items()
                    if "FAIL"
                    in str(v.get("result") if isinstance(v, dict) else v).upper()
                ]
            else:
                self.curr_failing_checks = []

            # ADR-180: Use pre-computed refined variants from decision node at Step 1 to prevent double Modeler invocation
            self.variants: list[str] = []
            if self.step == 1 and self.initial_variants:
                for self.iv in self.initial_variants:
                    self.expr_str = getattr(self.iv, "expression", str(self.iv)).strip()
                    if self.expr_str and self.expr_str not in self.variants:
                        self.variants.append(self.expr_str)
                if self.variants:
                    logger.info(
                        "[Optimizer] Step 1: Inherited %d refined variants from decision node (ADR-180); skipping duplicate Modeler invocation.",
                        len(self.variants),
                    )

            if not self.variants:
                # Invoke variant generation gracefully supporting single-arg monkey patches and adaptive turnover pruning (ADR-127)
                self.curr_to = float(self.best_metrics.get("turnover", 0.0) or 0.0)
                self.curr_sh = float(self.best_metrics.get("sharpe", 0.0) or 0.0)
                try:
                    self.variants = self.owner.generate_optimization_variants(
                        self.best_cand.expression,
                        self.curr_failing_checks,
                        self.curr_rejections,
                        observed_turnover=self.curr_to,
                        observed_sharpe=self.curr_sh,
                        candidate=self.best_cand,
                        simulation=self.best_sim,
                        evaluation=self.best_eval,
                        hypothesis=self.hypothesis,
                        packet=self.packet,
                        policy=self.eval_policy,
                    )
                except TypeError:
                    try:
                        self.variants = self.owner.generate_optimization_variants(
                            self.best_cand.expression,
                            self.curr_failing_checks,
                            self.curr_rejections,
                            observed_turnover=self.curr_to,
                            observed_sharpe=self.curr_sh,
                        )
                    except TypeError:
                        self.variants = self.owner.generate_optimization_variants(
                            self.best_cand.expression
                        )

            if not self.variants:
                logger.info(
                    f"[Optimizer] No new variants could be generated at step {self.step}."
                )
                break

            logger.info(
                "[Optimizer] Step %d/%d: evaluating %d prioritized variants for candidate %s (best score: %.4f)",
                self.step,
                self.owner.max_steps,
                len(self.variants),
                self.best_cand.candidate_id,
                self.best_score,
            )
            self.step_improved = False
            self.step_best_score = self.best_score
            self.step_best_cand = self.best_cand
            self.step_best_sim = self.best_sim
            self.step_best_eval = self.best_eval
            self.step_best_metrics = self.best_metrics

            from brain_research.config import load_settings

            self.app_settings = load_settings()
            self.batch_size = (
                self.parallel_workers
                if self.parallel_workers is not None
                else self.app_settings.optimizer_parallel_simulations
            )

            with LangfuseTracer.trace_span(
                name=f"optimizer:step:{self.step}",
                input_data={
                    "candidate_id": self.best_cand.candidate_id,
                    "step": self.step,
                    "max_steps": self.owner.max_steps,
                    "variant_count": len(self.variants),
                    "current_score": self.best_score,
                    "failing_checks": self.curr_failing_checks,
                    "batch_size": self.batch_size,
                },
                metadata={
                    "run_id": self.run_id,
                    "iteration_id": self.iteration_id,
                    "optimizer_step": self.step,
                    "variant_count": len(self.variants),
                    "batch_size": self.batch_size,
                },
            ) as self.step_obs:
                # 1. Compile and gate candidate variants
                self.prepared_variants: list[
                    tuple[int, str, AlphaCandidate, dict[str, Any], SimulationRequest]
                ] = []
                for self.var_idx, self.var_expr in enumerate(self.variants):
                    self.var_cand_id = (
                        f"{self.candidate.candidate_id}-opt-s{self.step}v{self.var_idx}"
                    )
                    try:
                        self.var_cand = self.owner.compiler.compile(
                            candidate_id=self.var_cand_id,
                            expression=self.var_expr,
                            lineage=[
                                *self.candidate.lineage,
                                self.candidate.candidate_id,
                                f"opt-s{self.step}",
                            ],
                            hypothesis_id=self.candidate.hypothesis_id,
                        )
                    except ValueError as ex:
                        logger.warning(
                            f"[Optimizer] Failed to compile variant {self.var_cand_id}: {ex}"
                        )
                        continue

                    if self.candidate_gate is not None:
                        self.bound_candidate = self.candidate_gate(self.var_cand)
                        if self.bound_candidate is None:
                            logger.info(
                                "[Optimizer] Skipping variant %s: active semantic contract rejected it",
                                self.var_cand_id,
                            )
                            continue
                        self.var_cand = self.bound_candidate
                        self.var_expr = self.var_cand.expression

                    # Build simulation settings with Decay Coherence Gate
                    self.req_settings = dict(
                        self.base_settings
                        or self.initial_simulation.settings
                        or DEFAULT_SIMULATION_SETTINGS
                    )
                    self.cand_pnl = float(self.initial_metrics.get("pnl", 0.0) or 0.0)
                    self.cand_turnover = float(
                        self.initial_metrics.get("turnover", 1.0) or 1.0
                    )
                    self.has_concentrated = any(
                        "CONCENTRATED_WEIGHT" in str(r).upper()
                        or "WEIGHT_CONCENTRATION" in str(r).upper()
                        for r in (
                            getattr(self.initial_evaluation, "rejection_reasons", [])
                            or []
                        )
                    )
                    self.cand_sharpe = float(
                        self.initial_metrics.get("sharpe", 0.0) or 0.0
                    )
                    if (
                        self.cand_pnl > 200000.0
                        or self.cand_turnover < 0.10
                        or self.has_concentrated
                        or self.cand_sharpe >= 1.25
                    ) and str(self.req_settings.get("universe", "")).upper() in (
                        "TOP500",
                        "TOP1000",
                        "",
                    ):
                        self.req_settings["universe"] = "TOP3000"
                        self.req_settings["truncation"] = "0.05"
                        self.req_settings["pasteurization"] = "ON"
                        self.req_settings["nan_handling"] = "OFF"
                        self.req_settings["nanHandling"] = "OFF"
                        self.req_settings["neutralization"] = "SUBINDUSTRY"

                    # DECAY COHERENCE GATE: Inherit parent decay setting if specified,
                    # avoiding double-decay lag only when decay is unspecified.
                    self.parent_decay = None
                    if self.base_settings and "decay" in self.base_settings:
                        self.parent_decay = self.base_settings["decay"]
                    elif (
                        self.initial_simulation.settings
                        and "decay" in self.initial_simulation.settings
                    ):
                        self.parent_decay = self.initial_simulation.settings["decay"]

                    if self.parent_decay is not None:
                        self.req_settings["decay"] = str(self.parent_decay)
                    else:
                        self.ast_smoothing = _find_smoothing_call(self.var_expr)
                        if self.ast_smoothing is not None:
                            self.req_settings["decay"] = "0"
                        elif (
                            "decay" not in self.req_settings
                            or str(self.req_settings["decay"]) == "0"
                        ):
                            self.req_settings["decay"] = "4"

                    self.req = SimulationRequest(
                        operation_key=f"sim-opt-{self.run_id}-{self.iteration_id}-{self.var_cand_id}",
                        candidate_id=self.var_cand_id,
                        expression=self.var_expr,
                        settings=self.req_settings,
                    )
                    self.prepared_variants.append(
                        (
                            self.var_idx,
                            self.var_expr,
                            self.var_cand,
                            self.req_settings,
                            self.req,
                        )
                    )

                # 2. Chunk into parallel simulation batches respecting max_simulations and deadline
                self.early_exit_triggered = False
                self.var_ptr = 0

                while self.var_ptr < len(self.prepared_variants):
                    if self.deadline_reached():
                        self.deadline_exceeded = True
                        self.termination_reason = "DEADLINE_EXCEEDED"
                        self.variants_skipped += (
                            len(self.prepared_variants) - self.var_ptr
                        )
                        break
                    if (
                        self.max_simulations is not None
                        and self.simulations_run >= self.max_simulations
                    ):
                        break

                    self.remaining_quota = (
                        self.max_simulations - self.simulations_run
                        if self.max_simulations is not None
                        else len(self.prepared_variants) - self.var_ptr
                    )
                    self.curr_batch_size = max(
                        1,
                        min(
                            self.batch_size,
                            self.remaining_quota,
                            len(self.prepared_variants) - self.var_ptr,
                        ),
                    )
                    self.batch = self.prepared_variants[
                        self.var_ptr : self.var_ptr + self.curr_batch_size
                    ]
                    self.var_ptr += self.curr_batch_size

                    self.batch_requests = [item[4] for item in self.batch]
                    self.batch_sim_results: list[SimulationResult | None] = []

                    # Fast-path: Use browser.simulate_batch if available and returns list
                    if hasattr(self.browser, "simulate_batch") and callable(
                        getattr(self.browser, "simulate_batch")
                    ):
                        try:
                            self.res = self.browser.simulate_batch(self.batch_requests)
                            if isinstance(self.res, list) and len(self.res) == len(
                                self.batch_requests
                            ):
                                self.simulations_run += len(self.batch_requests)
                                self.batch_sim_results = self.res
                        except Exception as batch_exc:
                            logger.warning(
                                f"[Optimizer] simulate_batch failed, falling back: {batch_exc}"
                            )
                            self.batch_sim_results = []

                    if not self.batch_sim_results:
                        if len(self.batch) > 1 and self.batch_size > 1:
                            with ThreadPoolExecutor(
                                max_workers=min(self.batch_size, len(self.batch))
                            ) as self.executor:

                                def _run_single(
                                    r: SimulationRequest,
                                ) -> SimulationResult | None:
                                    if self.deadline_reached():
                                        return None
                                    try:
                                        # Local result: this runs on pool threads.
                                        single_result: SimulationResult | None = (
                                            self.browser.simulate(r)
                                        )
                                        return single_result
                                    except BrowserOperationTimeoutError as ex:
                                        logger.warning(
                                            f"[Optimizer] Simulation timed out for {r.candidate_id}: {ex}"
                                        )
                                        return None
                                    except Exception as exc:
                                        logger.warning(
                                            f"[Optimizer] Simulation failed for {r.candidate_id}: {exc}"
                                        )
                                        return None

                                self.futures = [
                                    self.executor.submit(_run_single, r)
                                    for r in self.batch_requests
                                ]
                                for self.f in self.futures:
                                    self.res = self.f.result()
                                    if self.res is None:
                                        self.variants_skipped += 1
                                    else:
                                        self.simulations_run += 1
                                    self.batch_sim_results.append(self.res)
                        else:
                            for r in self.batch_requests:
                                if self.deadline_reached():
                                    self.deadline_exceeded = True
                                    self.termination_reason = "DEADLINE_EXCEEDED"
                                    self.variants_skipped += len(
                                        self.batch_requests
                                    ) - len(self.batch_sim_results)
                                    break
                                if (
                                    self.max_simulations is not None
                                    and self.simulations_run >= self.max_simulations
                                ):
                                    break
                                try:
                                    self.simulations_run += 1
                                    self.batch_sim_results.append(
                                        self.browser.simulate(r)
                                    )
                                except BrowserOperationTimeoutError as ex:
                                    logger.warning(
                                        f"[Optimizer] Simulation timed out for {r.candidate_id}: {ex}"
                                    )
                                    self.variants_skipped += 1
                                    self.batch_sim_results.append(None)
                                except Exception as exc:
                                    logger.warning(
                                        f"[Optimizer] Simulation failed for {r.candidate_id}: {exc}"
                                    )
                                    self.variants_skipped += 1
                                    self.batch_sim_results.append(None)

                    # 3. Process simulation results and update metrics
                    for (
                        self.var_idx,
                        self.var_expr,
                        self.var_cand,
                        self.req_settings,
                        self.req,
                    ), self.sim_res in zip(self.batch, self.batch_sim_results):
                        self.var_cand_id = self.var_cand.candidate_id
                        if self.sim_res is None or not isinstance(
                            self.sim_res, SimulationResult
                        ):
                            continue
                        if self.sim_res.status != ExternalOperationStatus.SUCCEEDED:
                            continue

                        # Evaluate simulation against policy
                        self.eval_res = evaluate_simulation(
                            policy=self.eval_policy,
                            metrics=self.sim_res.metrics,
                            metric_sets=self.sim_res.metric_sets,
                            metrics_source=self.sim_res.metrics_source,
                            quality_grade=self.sim_res.quality_grade,
                            checks=self.sim_res.checks,
                            candidate_id=self.var_cand_id,
                            provenance=self.sim_res.provenance,
                            fitness_mode=self.sim_res.fitness_mode,
                            train_dataset_id=self.sim_res.train_dataset_id,
                            test_dataset_id=self.sim_res.test_dataset_id,
                            holdout_is_derived=self.sim_res.holdout_is_derived,
                        )

                        self.var_metrics = self.sim_res.metrics.copy()
                        if self.eval_res.scorecard:
                            self.var_metrics.update(self.eval_res.scorecard)
                        self.var_score = calculate_composite_fitness_score(
                            self.var_metrics, passed=self.eval_res.passed
                        )

                        self.history.append(
                            {
                                "step": self.step,
                                "candidate_id": self.var_cand_id,
                                "expression": self.var_expr,
                                "score": self.var_score,
                                "metrics": self.var_metrics,
                                "passed": self.eval_res.passed,
                            }
                        )

                        # PASS-FIRST PROMOTION LOGIC:
                        self.is_base_unpassed = not self.step_best_eval.passed
                        self.is_variant_passed = self.eval_res.passed

                        if self.is_base_unpassed and self.is_variant_passed:
                            self.variant_improved = True
                        elif self.is_variant_passed and self.var_score >= (
                            self.step_best_score * (1.0 + self.owner.min_improvement)
                        ):
                            self.variant_improved = True
                        elif (
                            self.is_base_unpassed
                            and not self.is_variant_passed
                            and self.var_score
                            >= (
                                self.step_best_score
                                * (1.0 + self.owner.min_improvement)
                            )
                        ):
                            self.variant_improved = True
                        else:
                            self.variant_improved = False

                        with LangfuseTracer.trace_span(
                            name=f"optimizer:variant:{self.var_cand_id}",
                            input_data={
                                "candidate_id": self.var_cand_id,
                                "step": self.step,
                                "variant_index": self.var_idx,
                                "variant_count": len(self.variants),
                                "expression": self.var_expr,
                                "settings": self.req_settings,
                            },
                            metadata={
                                "run_id": self.run_id,
                                "iteration_id": self.iteration_id,
                                "optimizer_step": self.step,
                                "variant_index": self.var_idx,
                                "variant_count": len(self.variants),
                            },
                        ) as self.variant_obs:
                            if self.variant_obs is not None and hasattr(
                                self.variant_obs, "update"
                            ):
                                try:
                                    self.variant_obs.update(
                                        output={
                                            "status": "EVALUATED",
                                            "candidate_id": self.var_cand_id,
                                            "score": self.var_score,
                                            "passed": self.eval_res.passed,
                                            "improved": self.variant_improved,
                                            "sharpe": self.var_metrics.get(
                                                "sharpe", 0.0
                                            ),
                                            "fitness": self.var_metrics.get(
                                                "fitness", 0.0
                                            ),
                                            "returns": self.var_metrics.get(
                                                "returns", 0.0
                                            ),
                                            "turnover": self.var_metrics.get(
                                                "turnover", 0.0
                                            ),
                                            "margin": self.var_metrics.get(
                                                "margin", 0.0
                                            ),
                                        }
                                    )
                                except Exception:
                                    logger.debug(
                                        "Suppressed exception in optimize()",
                                        exc_info=True,
                                    )
                                    pass

                            # Record Root Trace Evaluation Scores in Langfuse
                            try:
                                self.verdict_str = (
                                    "PASSED" if self.eval_res.passed else "REJECTED"
                                )
                                self.obs_id = (
                                    getattr(self.variant_obs, "id", None)
                                    or getattr(self.variant_obs, "observation_id", None)
                                    if self.variant_obs is not None
                                    else None
                                )
                                self.target_trace_id = (
                                    getattr(self.variant_obs, "trace_id", None)
                                    if self.variant_obs is not None
                                    else None
                                ) or self.run_id

                                LangfuseTracer.record_score(
                                    name="evaluation_passed",
                                    value=bool(self.eval_res.passed),
                                    data_type="BOOLEAN",
                                    metadata={
                                        "candidate_id": self.var_cand_id,
                                        "optimizer_step": self.step,
                                        "stage": "optimizer",
                                    },
                                    trace_id=self.target_trace_id,
                                    observation_id=self.obs_id,
                                )
                                LangfuseTracer.record_score(
                                    name="evaluation_verdict",
                                    value=self.verdict_str,
                                    data_type="CATEGORICAL",
                                    metadata={
                                        "candidate_id": self.var_cand_id,
                                        "optimizer_step": self.step,
                                        "stage": "optimizer",
                                    },
                                    trace_id=self.target_trace_id,
                                    observation_id=self.obs_id,
                                )
                                if self.var_metrics.get("sharpe") is not None:
                                    self.sh_val = float(self.var_metrics["sharpe"])
                                    LangfuseTracer.record_score(
                                        name="sharpe",
                                        value=self.sh_val,
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": self.var_cand_id,
                                            "optimizer_step": self.step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=self.target_trace_id,
                                        observation_id=self.obs_id,
                                    )
                                    LangfuseTracer.record_score(
                                        name="sharpe_ratio",
                                        value=self.sh_val,
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": self.var_cand_id,
                                            "optimizer_step": self.step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=self.target_trace_id,
                                        observation_id=self.obs_id,
                                    )
                                if self.var_metrics.get("fitness") is not None:
                                    LangfuseTracer.record_score(
                                        name="fitness",
                                        value=float(self.var_metrics["fitness"]),
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": self.var_cand_id,
                                            "optimizer_step": self.step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=self.target_trace_id,
                                        observation_id=self.obs_id,
                                    )
                                if self.var_metrics.get("turnover") is not None:
                                    LangfuseTracer.record_score(
                                        name="turnover",
                                        value=float(self.var_metrics["turnover"]),
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": self.var_cand_id,
                                            "optimizer_step": self.step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=self.target_trace_id,
                                        observation_id=self.obs_id,
                                    )
                                if self.variant_improved:
                                    LangfuseTracer.record_score(
                                        name="optimizer_winner",
                                        value=1.0,
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": self.var_cand_id,
                                            "optimizer_step": self.step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=self.target_trace_id,
                                        observation_id=self.obs_id,
                                    )
                            except Exception as score_exc:
                                logger.debug(
                                    "Failed recording optimizer variant Langfuse score: %s",
                                    score_exc,
                                )

                            LangfuseTracer.flush()

                        if self.variant_improved:
                            logger.info(
                                f"[Optimizer] Step {self.step} variant {self.var_cand_id} improved: "
                                f"Passed={self.eval_res.passed} (from {self.step_best_eval.passed}), "
                                f"Score: {self.step_best_score:.4f} -> {self.var_score:.4f} (Sharpe: {self.var_metrics.get('sharpe', 0.0):.2f})"
                            )
                            self.step_best_score = self.var_score
                            self.step_best_cand = self.var_cand
                            self.step_best_sim = self.sim_res
                            self.step_best_eval = self.eval_res
                            self.step_best_metrics = self.var_metrics
                            self.step_improved = True

                            self.is_elite_peak = bool(
                                getattr(
                                    self.app_settings,
                                    "optimizer_elite_fast_track_enabled",
                                    True,
                                )
                                and self.eval_res.passed
                                and float(self.var_metrics.get("sharpe", 0.0) or 0.0)
                                >= getattr(
                                    self.app_settings,
                                    "optimizer_elite_sharpe_threshold",
                                    2.50,
                                )
                                and float(self.var_metrics.get("fitness", 0.0) or 0.0)
                                >= getattr(
                                    self.app_settings,
                                    "optimizer_elite_fitness_threshold",
                                    1.30,
                                )
                                and (
                                    float(self.var_metrics.get("margin", 0.0) or 0.0)
                                    * 10000
                                )
                                >= getattr(
                                    self.app_settings,
                                    "optimizer_elite_margin_bps_threshold",
                                    10.0,
                                )
                            )
                            if self.is_elite_peak:
                                logger.info(
                                    f"[Optimizer] Elite peak reached by variant {self.var_cand_id}: "
                                    f"Sharpe={self.var_metrics.get('sharpe', 0.0):.2f}, Fitness={self.var_metrics.get('fitness', 0.0):.2f}, "
                                    f"Margin={(self.var_metrics.get('margin', 0.0) or 0.0) * 10000:.1f} bps. Triggering Fast-Track Early Exit."
                                )
                                self.termination_reason = "ELITE_PEAK_REACHED"
                                self.early_exit_triggered = True

                            # ADR-127 / ADR-129: Pass-First Step Early Exit (Stop remaining batches for this step)
                            self.is_pass_step_exit = bool(
                                getattr(
                                    self.app_settings,
                                    "optimizer_pass_early_exit_enabled",
                                    True,
                                )
                                and self.eval_res.passed
                                and float(self.var_metrics.get("sharpe", 0.0) or 0.0)
                                >= getattr(
                                    self.app_settings,
                                    "optimizer_pass_early_exit_sharpe",
                                    1.70,
                                )
                                and float(self.var_metrics.get("fitness", 0.0) or 0.0)
                                >= getattr(
                                    self.app_settings,
                                    "optimizer_pass_early_exit_fitness",
                                    1.00,
                                )
                                and (
                                    float(self.var_metrics.get("margin", 0.0) or 0.0)
                                    * 10000
                                )
                                >= getattr(
                                    self.app_settings,
                                    "optimizer_pass_early_exit_margin_bps",
                                    5.0,
                                )
                            )
                            if self.is_pass_step_exit:
                                logger.info(
                                    f"[Optimizer] Step {self.step} reached pass early exit hurdle with variant {self.var_cand_id}: "
                                    f"Sharpe={self.var_metrics.get('sharpe', 0.0):.2f}, Fitness={self.var_metrics.get('fitness', 0.0):.2f}, "
                                    f"Margin={(self.var_metrics.get('margin', 0.0) or 0.0) * 10000:.1f} bps. Terminating remaining batches for this step."
                                )
                                self.early_exit_triggered = True

                    # ADR-129: Complete evaluating all simulated variants in the active batch before terminating subsequent batches
                    if self.early_exit_triggered:
                        self.variants_skipped += (
                            len(self.prepared_variants) - self.var_ptr
                        )
                        break

                if self.deadline_exceeded:
                    break

                if self.step_improved:
                    self.best_cand = self.step_best_cand
                    self.best_score = self.step_best_score
                    self.best_sim = self.step_best_sim
                    self.best_eval = self.step_best_eval
                    self.best_metrics = self.step_best_metrics
                    self.improved = True
                    if self.step_obs is not None and hasattr(self.step_obs, "update"):
                        try:
                            self.step_obs.update(
                                output={
                                    "status": "COMPLETED",
                                    "improved": True,
                                    "best_candidate_id": self.best_cand.candidate_id,
                                    "best_score": self.best_score,
                                    "sharpe": self.best_metrics.get("sharpe", 0.0),
                                    "fitness": self.best_metrics.get("fitness", 0.0),
                                }
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in optimize()", exc_info=True
                            )
                            pass
                else:
                    # ADR-186: Do NOT early-stop at Step 1 if the only evaluated variants were inherited initial_variants!
                    # Initial variants are pre-existing siblings from the previous batch; if they do not beat the champion,
                    # the champion must NOT be abandoned—we must proceed to active parametric and structural mutation.
                    self.used_inherited_only = bool(
                        self.step == 1 and self.initial_variants
                    )
                    if self.used_inherited_only and self.step < self.owner.max_steps:
                        logger.info(
                            f"[Optimizer] Step {self.step}: Inherited variants did not improve baseline score {self.best_score:.4f}. "
                            f"Continuing to active optimization sweep (ADR-186)."
                        )
                        if self.step_obs is not None and hasattr(
                            self.step_obs, "update"
                        ):
                            try:
                                self.step_obs.update(
                                    output={
                                        "status": "INHERITED_VARIANTS_UNIMPROVED",
                                        "improved": False,
                                        "best_score": self.best_score,
                                    }
                                )
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in optimize()", exc_info=True
                                )
                                pass
                        continue

                    logger.info(
                        f"[Optimizer] Early stopping at step {self.step}: No variant improved score over {self.best_score:.4f}"
                    )
                    if self.step_obs is not None and hasattr(self.step_obs, "update"):
                        try:
                            self.step_obs.update(
                                output={
                                    "status": "EARLY_STOPPED",
                                    "improved": False,
                                    "best_score": self.best_score,
                                }
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in optimize()", exc_info=True
                            )
                            pass
                    break

                if (
                    self.max_simulations is not None
                    and self.simulations_run >= self.max_simulations
                ):
                    break

        return OptimizationResult(
            initial_candidate=self.candidate,
            initial_metrics=self.initial_metrics,
            initial_score=calculate_composite_fitness_score(
                self.initial_metrics, passed=self.initial_evaluation.passed
            ),
            best_candidate=self.best_cand,
            best_metrics=self.best_metrics,
            best_score=self.best_score,
            best_simulation=self.best_sim,
            best_evaluation=self.best_eval,
            improved=self.improved,
            iterations_run=self.iterations_run,
            simulations_run=self.simulations_run,
            history=self.history,
            termination_reason=self.termination_reason,
            deadline_exceeded=self.deadline_exceeded,
            variants_skipped=self.variants_skipped,
            deadline_at=self.deadline_at,
        )

    def deadline_reached(self) -> bool:
        return self.deadline_at is not None and utc_now() >= self.deadline_at


class AlphaOptimizerEngine:
    """Engine for optimizing candidate expressions via Pure LLM quantitative refinement."""

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        max_steps: int = 3,
        min_improvement: float = 0.02,
        modeler: Any | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.transformer = TransformationLibrary(self.catalog)
        self.max_steps = max_steps
        self.min_improvement = min_improvement
        self.modeler = modeler

    def generate_optimization_variants(
        self,
        expression: str,
        failing_checks: list[str] | None = None,
        rejection_reasons: list[str] | None = None,
        observed_turnover: float | None = None,
        max_variants: int | None = None,
        observed_sharpe: float | None = None,
        *,
        candidate: AlphaCandidate | None = None,
        simulation: SimulationResult | None = None,
        evaluation: EvaluationDecision | None = None,
        hypothesis: Any | None = None,
        packet: Any | None = None,
        policy: Any | None = None,
        modeler: Any | None = None,
    ) -> list[str]:
        """Generate refined AST candidate variants exclusively via LLM inference from quantitative diagnostics."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return []

        from brain_research.config import load_settings
        from brain_research.domain.transformations import (
            generate_near_miss_parameter_variants,
        )

        app_settings = load_settings()
        limit_val: int = int(
            max_variants or app_settings.optimizer_max_variants_per_step
        )

        unique_variants: list[str] = []
        seen = {val.normalized_expression, expression}

        # Extract observed metrics for diagnostic-informed allocation
        sim_metrics: dict[str, Any] = {}
        if simulation is not None and simulation.metrics:
            sim_metrics.update(simulation.metrics)
        if observed_sharpe is not None:
            sim_metrics["sharpe"] = observed_sharpe
        if observed_turnover is not None:
            sim_metrics["turnover"] = observed_turnover
        if evaluation is not None and evaluation.scorecard:
            sim_metrics.update(evaluation.scorecard)
        cur_sh = float(sim_metrics.get("sharpe", 0.0) or 0.0)
        cur_to = float(sim_metrics.get("turnover", 0.0) or 0.0)

        # ADR-158 & ADR-212: Prioritize 100% LLM structural refinement variants when Modeler is active
        active_modeler = modeler or self.modeler
        if active_modeler is not None and hasattr(
            active_modeler, "refine_candidate_with_llm"
        ):
            # Prepare Candidate object
            if candidate is not None:
                cand = candidate
            else:
                cand = self.compiler.compile(
                    candidate_id="cand-opt",
                    expression=val.normalized_expression,
                    hypothesis_id=getattr(hypothesis, "hypothesis_id", "hyp-opt")
                    if hypothesis
                    else "hyp-opt",
                    lineage=["opt"],
                )

            # Prepare checks list
            checks_list: list[dict[str, Any]] = []
            if simulation is not None and simulation.checks:
                if isinstance(simulation.checks, list):
                    checks_list = [
                        dict(c) for c in simulation.checks if isinstance(c, dict)
                    ]
                elif isinstance(simulation.checks, dict):
                    checks_list = [
                        {
                            "name": str(k),
                            "result": "FAIL" if "FAIL" in str(v).upper() else "PASS",
                        }
                        for k, v in simulation.checks.items()
                    ]
            else:
                for fc in failing_checks or []:
                    checks_list.append({"name": str(fc), "result": "FAIL"})

            # Prepare evaluation reasons
            eval_reasons: list[str] = []
            if evaluation is not None:
                eval_reasons = list(evaluation.rejection_reasons or [])
            if rejection_reasons:
                for rr in rejection_reasons:
                    if rr not in eval_reasons:
                        eval_reasons.append(rr)

            # ADR-207: report turnover-driven fitness suppression for policy-passing Sharpe
            if (
                cur_sh >= resolve_policy_thresholds().min_sharpe
                and cur_to > TURNOVER_FITNESS_SUPPRESSION_THRESHOLD
            ):
                compression_hint = (
                    f"HIGH_TURNOVER_FITNESS_SUPPRESSION: Sharpe {cur_sh:.2f} meets the policy "
                    f"minimum but turnover {cur_to:.2f} exceeds {TURNOVER_FITNESS_SUPPRESSION_THRESHOLD:.2f}, "
                    "which suppresses Fitness."
                )
                if compression_hint not in eval_reasons:
                    eval_reasons.append(compression_hint)

            from brain_research.domain.models import (
                CandidateEvaluation,
                CandidateSimulation,
                ExecutionMode,
                ExternalOperationStatus,
            )

            float_metrics: dict[str, float] = {}
            for k, v in sim_metrics.items():
                if isinstance(v, (int, float)):
                    float_metrics[k] = float(v)
                elif isinstance(v, str):
                    try:
                        float_metrics[k] = float(v)
                    except ValueError:
                        pass

            sim_obj = CandidateSimulation(
                operation_key="op-opt-diag",
                candidate_id=cand.candidate_id,
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.SIMULATED,
                metrics=float_metrics,
                checks=checks_list,
            )
            eval_obj = CandidateEvaluation(
                candidate_id=cand.candidate_id,
                policy_version=getattr(policy, "version", "default")
                if policy
                else "default",
                passed=bool(evaluation.passed if evaluation else False),
                scorecard=float_metrics,
                rejection_reasons=eval_reasons,
            )

            remaining_slots = limit_val - len(unique_variants)
            try:
                refined = active_modeler.refine_candidate_with_llm(
                    candidate=cand,
                    simulation=sim_obj,
                    evaluation=eval_obj,
                    failed_checks=checks_list,
                    rejection_reasons=eval_reasons,
                    hypothesis=hypothesis,
                    packet=packet,
                    policy=policy,
                    limit=remaining_slots,
                )
            except Exception as exc:
                logger.warning(
                    "[Optimizer] Modeler refinement failed (%s); falling back to deterministic parameter grid sweep",
                    exc,
                )
                refined = []

            for c in refined:
                # [GUARD:PURE_LLM] Validate refined expression without mechanical AST depth pruning (ADR-212)
                expr_to_validate = c.expression
                val_res = self.compiler.validate(expr_to_validate)
                if not val_res.valid or val_res.operator_depth > 9:
                    continue
                clean_var = val_res.normalized_expression
                if clean_var not in seen:
                    seen.add(clean_var)
                    unique_variants.append(clean_var)
                    if len(unique_variants) >= limit_val:
                        break

        # ADR-216: Deterministic AST Parameter Grid Sweep (Zero Hallucination, 100% Valid AST)
        # When modeler is omitted or produced zero variants, supplement with parameter sweep
        if not unique_variants:
            grid_variants = generate_near_miss_parameter_variants(
                val.normalized_expression,
                catalog=self.catalog,
                decays=(3, 5, 8, 10, 12, 15, 20),
                groups=("subindustry", "industry"),
            )
            for gv in grid_variants:
                val_gv = self.compiler.validate(gv)
                if not val_gv.valid or val_gv.operator_depth > 9:
                    continue
                clean_gv = val_gv.normalized_expression
                if clean_gv not in seen:
                    seen.add(clean_gv)
                    unique_variants.append(clean_gv)
                    if len(unique_variants) >= limit_val:
                        break

        return unique_variants

    @staticmethod
    def _check_repair_ladder(
        failed_checks: list[str], base: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Deterministic settings variants addressing the failing WQ checks (max 4)."""
        try:
            decay = int(float(str(base.get("decay", 0) or 0)))
        except ValueError:
            decay = 0
        names = {c.upper() for c in failed_checks}
        patches: list[dict[str, Any]] = []
        if "CONCENTRATED_WEIGHT" in names:
            patches += [
                {"truncation": "0.03"},
                {"truncation": "0.01"},
                {"decay": str(decay + 4)},
            ]
        if "HIGH_TURNOVER" in names:
            patches += [{"decay": str(decay + 4)}, {"decay": str(decay + 8)}]
        if "LOW_TURNOVER" in names:
            patches += [{"decay": str(max(0, decay - 4))}, {"decay": "0"}]
        ladder: list[dict[str, Any]] = []
        for patch in patches:
            settings = {**base, **patch}
            if settings != base and settings not in ladder:
                ladder.append(settings)
        return ladder[:4]

    def optimize(
        self,
        candidate: AlphaCandidate,
        initial_evaluation: EvaluationDecision,
        initial_simulation: SimulationResult,
        browser: Any,
        evaluation_policy: EvaluationPolicy | None = None,
        base_settings: dict[str, Any] | None = None,
        run_id: str = "run-opt",
        iteration_id: str = "iter-0",
        max_simulations: int | None = None,
        candidate_gate: Callable[[AlphaCandidate], AlphaCandidate | None] | None = None,
        deadline_at: datetime | None = None,
        parallel_workers: int | None = None,
        hypothesis: Any | None = None,
        packet: Any | None = None,
        initial_variants: Sequence[str | AlphaCandidate] | None = None,
    ) -> OptimizationResult:
        """Run iterative Pareto hill-climbing optimization on the candidate (ADR-180)."""
        return _OptimizeRun(self).run(
            candidate=candidate,
            initial_evaluation=initial_evaluation,
            initial_simulation=initial_simulation,
            browser=browser,
            evaluation_policy=evaluation_policy,
            base_settings=base_settings,
            run_id=run_id,
            iteration_id=iteration_id,
            max_simulations=max_simulations,
            candidate_gate=candidate_gate,
            deadline_at=deadline_at,
            parallel_workers=parallel_workers,
            hypothesis=hypothesis,
            packet=packet,
            initial_variants=initial_variants,
        )
