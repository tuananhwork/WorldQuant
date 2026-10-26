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
        self.sim_res: SimulationResult
        self.best_cand: AlphaCandidate
        self.best_metrics: dict[str, float]
        self.best_sim: SimulationResult
        self.best_eval: EvaluationDecision
        self.best_score: float
        self.improved: bool
        self.simulations_run: int
        self.variants_skipped: int
        self.batch_size: int
        self.var_idx: int
        self.var_expr: str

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
        self._initialize_state()

        # [POLICY:check-repair] Deterministic settings ladder before any LLM step.
        self._run_repair_ladder()
        if self.deadline_exceeded:
            self.max_steps_eff = 0

        for self.step in range(1, self.max_steps_eff + 1):
            if self._run_optimizer_step():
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

    def _run_optimizer_step(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self._inspect_best_state()

        # ADR-180: Use pre-computed refined variants from decision node at Step 1 to prevent double Modeler invocation
        early = self._select_step_variants()
        if early is not None:
            return early

        self._start_step()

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
            self._prepare_variant_requests()

            # 2. Chunk into parallel simulation batches respecting max_simulations and deadline
            early = self._run_variant_batches()
            if early is not None:
                return early

            early = self._finish_step()
            if early is not None:
                return early
        return False

    def _inspect_best_state(self) -> None:
        """Record the step and collect rejection/check state of the incumbent."""
        self.iterations_run = self.step

        # Dynamically extract current failure diagnostics to guide variant generation
        self.curr_rejections = getattr(self.best_eval, "rejection_reasons", []) or []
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
                if "FAIL" in str(v.get("result") if isinstance(v, dict) else v).upper()
            ]
        else:
            self.curr_failing_checks = []

    def _select_step_variants(self) -> bool | None:
        """Choose the variants for this step (inherited, generated or none)."""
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
            return True
        return None

    def _start_step(self) -> None:
        """Log the step and snapshot the incumbent as the step best."""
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

    def _harden_settings_for_concentration(self) -> None:
        """Widen universe and truncation when the incumbent is concentrated or illiquid."""
        self.cand_pnl = float(self.initial_metrics.get("pnl", 0.0) or 0.0)
        self.cand_turnover = float(self.initial_metrics.get("turnover", 1.0) or 1.0)
        self.has_concentrated = any(
            "CONCENTRATED_WEIGHT" in str(r).upper()
            or "WEIGHT_CONCENTRATION" in str(r).upper()
            for r in (getattr(self.initial_evaluation, "rejection_reasons", []) or [])
        )
        self.cand_sharpe = float(self.initial_metrics.get("sharpe", 0.0) or 0.0)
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

    def _prepare_one_variant(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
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
            return False

        if self.candidate_gate is not None:
            self.bound_candidate = self.candidate_gate(self.var_cand)
            if self.bound_candidate is None:
                logger.info(
                    "[Optimizer] Skipping variant %s: active semantic contract rejected it",
                    self.var_cand_id,
                )
                return False
            self.var_cand = self.bound_candidate
            self.var_expr = self.var_cand.expression

        # Build simulation settings with Decay Coherence Gate
        self.req_settings = dict(
            self.base_settings
            or self.initial_simulation.settings
            or DEFAULT_SIMULATION_SETTINGS
        )
        self._harden_settings_for_concentration()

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
        return False

    def _prepare_variant_requests(self) -> None:
        """Gate each variant and build its simulation request."""
        self.prepared_variants: list[
            tuple[int, str, AlphaCandidate, dict[str, Any], SimulationRequest]
        ] = []
        for self.var_idx, self.var_expr in enumerate(self.variants):
            if self._prepare_one_variant():
                break

    def _run_variant_batches(self) -> bool | None:
        """Simulate prepared variants in batches and score them."""
        self.early_exit_triggered = False
        self.var_ptr = 0

        while self.var_ptr < len(self.prepared_variants):
            if self._process_variant_batch():
                break
        return None

    def _finish_step(self) -> bool | None:
        """Adopt the step best or stop early when nothing improved."""
        if self.deadline_exceeded:
            return True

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
                    logger.debug("Suppressed exception in optimize()", exc_info=True)
                    pass
        else:
            # ADR-186: Do NOT early-stop at Step 1 if the only evaluated variants were inherited initial_variants!
            # Initial variants are pre-existing siblings from the previous batch; if they do not beat the champion,
            # the champion must NOT be abandoned—we must proceed to active parametric and structural mutation.
            self.used_inherited_only = bool(self.step == 1 and self.initial_variants)
            if self.used_inherited_only and self.step < self.owner.max_steps:
                logger.info(
                    f"[Optimizer] Step {self.step}: Inherited variants did not improve baseline score {self.best_score:.4f}. "
                    f"Continuing to active optimization sweep (ADR-186)."
                )
                if self.step_obs is not None and hasattr(self.step_obs, "update"):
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
                return False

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
                    logger.debug("Suppressed exception in optimize()", exc_info=True)
                    pass
            return True

        if (
            self.max_simulations is not None
            and self.simulations_run >= self.max_simulations
        ):
            return True
        return None

    def _process_variant_batch(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        if self.deadline_reached():
            self.deadline_exceeded = True
            self.termination_reason = "DEADLINE_EXCEEDED"
            self.variants_skipped += len(self.prepared_variants) - self.var_ptr
            return True
        if (
            self.max_simulations is not None
            and self.simulations_run >= self.max_simulations
        ):
            return True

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
        self._simulate_batch_via_adapter()

        early = self._simulate_batch_individually()
        if early is not None:
            return early

        # 3. Process simulation results and update metrics
        for (
            self.var_idx,
            self.var_expr,
            self.var_cand,
            self.req_settings,
            self.req,
        ), batch_result in zip(self.batch, self.batch_sim_results):
            if batch_result is None or not isinstance(batch_result, SimulationResult):
                continue
            self.sim_res = batch_result
            if self._score_variant_result():
                break

        # ADR-129: Complete evaluating all simulated variants in the active batch before terminating subsequent batches
        if self.early_exit_triggered:
            self.variants_skipped += len(self.prepared_variants) - self.var_ptr
            return True
        return False

    def _score_variant_result(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self.var_cand_id = self.var_cand.candidate_id
        if self.sim_res is None or not isinstance(self.sim_res, SimulationResult):
            return False
        if self.sim_res.status != ExternalOperationStatus.SUCCEEDED:
            return False

        # Evaluate simulation against policy
        self._evaluate_variant()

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
            self._annotate_variant_span()

            # Record Root Trace Evaluation Scores in Langfuse
            self._record_variant_scores()

            LangfuseTracer.flush()

        self._adopt_improved_variant()
        return False

    def _simulate_batch_via_adapter(self) -> None:
        """Use the adapter's native batch simulation when available."""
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

    def _simulate_batch_individually(self) -> bool | None:
        """Simulate the batch request by request (threaded when allowed)."""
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
                        self.variants_skipped += len(self.batch_requests) - len(
                            self.batch_sim_results
                        )
                        break
                    if (
                        self.max_simulations is not None
                        and self.simulations_run >= self.max_simulations
                    ):
                        break
                    try:
                        self.simulations_run += 1
                        self.batch_sim_results.append(self.browser.simulate(r))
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
        return None

    def _evaluate_variant(self) -> None:
        """Evaluate the variant against the policy and decide whether it improved."""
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
            >= (self.step_best_score * (1.0 + self.owner.min_improvement))
        ):
            self.variant_improved = True
        else:
            self.variant_improved = False

    def _annotate_variant_span(self) -> None:
        """Attach the variant outcome to its trace span."""
        if self.variant_obs is not None and hasattr(self.variant_obs, "update"):
            try:
                self.variant_obs.update(
                    output={
                        "status": "EVALUATED",
                        "candidate_id": self.var_cand_id,
                        "score": self.var_score,
                        "passed": self.eval_res.passed,
                        "improved": self.variant_improved,
                        "sharpe": self.var_metrics.get("sharpe", 0.0),
                        "fitness": self.var_metrics.get("fitness", 0.0),
                        "returns": self.var_metrics.get("returns", 0.0),
                        "turnover": self.var_metrics.get("turnover", 0.0),
                        "margin": self.var_metrics.get("margin", 0.0),
                    }
                )
            except Exception:
                logger.debug(
                    "Suppressed exception in optimize()",
                    exc_info=True,
                )
                pass

    def _record_variant_scores(self) -> None:
        """Publish the variant verdict and metrics as trace scores."""
        try:
            self.verdict_str = "PASSED" if self.eval_res.passed else "REJECTED"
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

            def record(name: str, value: bool | float | str, data_type: str) -> None:
                LangfuseTracer.record_score(
                    name=name,
                    value=value,
                    data_type=data_type,
                    metadata={
                        "candidate_id": self.var_cand_id,
                        "optimizer_step": self.step,
                        "stage": "optimizer",
                    },
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )

            record("evaluation_passed", bool(self.eval_res.passed), "BOOLEAN")
            record("evaluation_verdict", self.verdict_str, "CATEGORICAL")
            if self.var_metrics.get("sharpe") is not None:
                sharpe = float(self.var_metrics["sharpe"])
                record("sharpe", sharpe, "NUMERIC")
                record("sharpe_ratio", sharpe, "NUMERIC")
            for metric in ("fitness", "turnover"):
                if self.var_metrics.get(metric) is not None:
                    record(metric, float(self.var_metrics[metric]), "NUMERIC")
            if self.variant_improved:
                record("optimizer_winner", 1.0, "NUMERIC")
        except Exception as score_exc:
            logger.debug(
                "Failed recording optimizer variant Langfuse score: %s",
                score_exc,
            )

    def _adopt_improved_variant(self) -> None:
        """Promote an improving variant to the step best and check early exits."""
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
                and (float(self.var_metrics.get("margin", 0.0) or 0.0) * 10000)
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
                and (float(self.var_metrics.get("margin", 0.0) or 0.0) * 10000)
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

    def _initialize_state(self) -> None:
        """Snapshot the incumbent, counters and history before optimizing."""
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

    def _simulate_repair_setting(self) -> bool | None:
        """Build and simulate the candidate with the repair settings."""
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
            logger.warning(f"[Optimizer] Failed to compile fix {self.fix_id}: {ex}")
            return False
        if self.candidate_gate is not None:
            self.gated = self.candidate_gate(self.fix_cand)
            if self.gated is None:
                return False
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
            return False
        return None

    def _score_repair_attempt(self) -> None:
        """Score the repair attempt and record it in the history."""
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
            and self.fix_score >= self.best_score * (1.0 + self.owner.min_improvement)
        )

    def _try_repair_setting(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        if self.deadline_reached():
            self.deadline_exceeded = True
            self.termination_reason = "DEADLINE_EXCEEDED"
            self.variants_skipped += len(self.ladder_settings) - self.fix_idx + 1
            return True
        if (
            self.max_simulations is not None
            and self.simulations_run >= self.max_simulations
        ):
            return True
        self.fix_id = f"{self.candidate.candidate_id}-opt-fix{self.fix_idx}"
        early = self._simulate_repair_setting()
        if early is not None:
            return early
        if (
            not isinstance(self.fix_sim, SimulationResult)
            or self.fix_sim.status != ExternalOperationStatus.SUCCEEDED
        ):
            return False
        if not self.fix_sim.settings:
            self.fix_sim = self.fix_sim.model_copy(
                update={"settings": self.fix_settings}
            )
        self._score_repair_attempt()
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
            return True
        return False

    def _run_repair_ladder(self) -> None:
        """Try the check-repair settings ladder when only WQ checks failed."""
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
                if self._try_repair_setting():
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


class _VariantGeneration:
    """Method-object form of `AlphaOptimizerEngine.generate_optimization_variants`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaOptimizerEngine") -> None:
        self.owner = owner

    def _collect_diagnostic_metrics(self) -> None:
        """Merge simulation, observed and scorecard metrics for diagnostics."""
        from brain_research.config import load_settings

        self.app_settings = load_settings()
        self.limit_val: int = int(
            self.max_variants or self.app_settings.optimizer_max_variants_per_step
        )

        self.unique_variants: list[str] = []
        self.seen = {self.val.normalized_expression, self.expression}

        # Extract observed metrics for diagnostic-informed allocation
        self.sim_metrics: dict[str, Any] = {}
        if self.simulation is not None and self.simulation.metrics:
            self.sim_metrics.update(self.simulation.metrics)
        if self.observed_sharpe is not None:
            self.sim_metrics["sharpe"] = self.observed_sharpe
        if self.observed_turnover is not None:
            self.sim_metrics["turnover"] = self.observed_turnover
        if self.evaluation is not None and self.evaluation.scorecard:
            self.sim_metrics.update(self.evaluation.scorecard)
        self.cur_sh = float(self.sim_metrics.get("sharpe", 0.0) or 0.0)
        self.cur_to = float(self.sim_metrics.get("turnover", 0.0) or 0.0)

    def _prepare_candidate_and_checks(self) -> None:
        """Resolve the candidate and normalize its failing checks."""
        if self.candidate is not None:
            self.cand = self.candidate
        else:
            self.cand = self.owner.compiler.compile(
                candidate_id="cand-opt",
                expression=self.val.normalized_expression,
                hypothesis_id=getattr(self.hypothesis, "hypothesis_id", "hyp-opt")
                if self.hypothesis
                else "hyp-opt",
                lineage=["opt"],
            )

        # Prepare checks list
        self.checks_list: list[dict[str, Any]] = []
        if self.simulation is not None and self.simulation.checks:
            if isinstance(self.simulation.checks, list):
                self.checks_list = [
                    dict(c) for c in self.simulation.checks if isinstance(c, dict)
                ]
            elif isinstance(self.simulation.checks, dict):
                self.checks_list = [
                    {
                        "name": str(k),
                        "result": "FAIL" if "FAIL" in str(v).upper() else "PASS",
                    }
                    for k, v in self.simulation.checks.items()
                ]
        else:
            for self.fc in self.failing_checks or []:
                self.checks_list.append({"name": str(self.fc), "result": "FAIL"})

    def _collect_rejection_reasons(self) -> None:
        """Collect evaluation rejection reasons and the turnover/fitness observation."""
        self.eval_reasons: list[str] = []
        if self.evaluation is not None:
            self.eval_reasons = list(self.evaluation.rejection_reasons or [])
        if self.rejection_reasons:
            for self.rr in self.rejection_reasons:
                if self.rr not in self.eval_reasons:
                    self.eval_reasons.append(self.rr)

        # ADR-207: report turnover-driven fitness suppression for policy-passing Sharpe
        if (
            self.cur_sh >= resolve_policy_thresholds().min_sharpe
            and self.cur_to > TURNOVER_FITNESS_SUPPRESSION_THRESHOLD
        ):
            self.compression_hint = (
                f"HIGH_TURNOVER_FITNESS_SUPPRESSION: Sharpe {self.cur_sh:.2f} meets the policy "
                f"minimum but turnover {self.cur_to:.2f} exceeds {TURNOVER_FITNESS_SUPPRESSION_THRESHOLD:.2f}, "
                "which suppresses Fitness."
            )
            if self.compression_hint not in self.eval_reasons:
                self.eval_reasons.append(self.compression_hint)

    def _build_diagnostic_objects(self) -> None:
        """Build the simulation/evaluation diagnostics passed to the modeler."""
        from brain_research.domain.models import (
            CandidateEvaluation,
            CandidateSimulation,
            ExecutionMode,
            ExternalOperationStatus,
        )

        self.float_metrics: dict[str, float] = {}
        for k, v in self.sim_metrics.items():
            if isinstance(v, (int, float)):
                self.float_metrics[k] = float(v)
            elif isinstance(v, str):
                try:
                    self.float_metrics[k] = float(v)
                except ValueError:
                    pass

        self.sim_obj = CandidateSimulation(
            operation_key="op-opt-diag",
            candidate_id=self.cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics=self.float_metrics,
            checks=self.checks_list,
        )
        self.eval_obj = CandidateEvaluation(
            candidate_id=self.cand.candidate_id,
            policy_version=getattr(self.policy, "version", "default")
            if self.policy
            else "default",
            passed=bool(self.evaluation.passed if self.evaluation else False),
            scorecard=self.float_metrics,
            rejection_reasons=self.eval_reasons,
        )

    def _refine_with_modeler(self) -> None:
        """Ask the modeler for refinements and keep valid, unseen variants."""
        self.remaining_slots = self.limit_val - len(self.unique_variants)
        assert self.active_modeler is not None
        try:
            self.refined = self.active_modeler.refine_candidate_with_llm(
                candidate=self.cand,
                simulation=self.sim_obj,
                evaluation=self.eval_obj,
                failed_checks=self.checks_list,
                rejection_reasons=self.eval_reasons,
                hypothesis=self.hypothesis,
                packet=self.packet,
                policy=self.policy,
                limit=self.remaining_slots,
            )
        except Exception as exc:
            logger.warning(
                "[Optimizer] Modeler refinement failed (%s); falling back to deterministic parameter grid sweep",
                exc,
            )
            self.refined = []

        for c in self.refined:
            # [GUARD:PURE_LLM] Validate refined expression without mechanical AST depth pruning (ADR-212)
            self.expr_to_validate = c.expression
            self.val_res = self.owner.compiler.validate(self.expr_to_validate)
            if not self.val_res.valid or self.val_res.operator_depth > 9:
                continue
            self.clean_var = self.val_res.normalized_expression
            if self.clean_var not in self.seen:
                self.seen.add(self.clean_var)
                self.unique_variants.append(self.clean_var)
                if len(self.unique_variants) >= self.limit_val:
                    break

    def _append_grid_variants(self) -> None:
        """Supplement with the deterministic parameter grid sweep (ADR-216)."""
        from brain_research.domain.transformations import (
            generate_near_miss_parameter_variants,
        )

        if not self.unique_variants:
            self.grid_variants = generate_near_miss_parameter_variants(
                self.val.normalized_expression,
                catalog=self.owner.catalog,
                decays=(3, 5, 8, 10, 12, 15, 20),
                groups=("subindustry", "industry"),
            )
            for self.gv in self.grid_variants:
                self.val_gv = self.owner.compiler.validate(self.gv)
                if not self.val_gv.valid or self.val_gv.operator_depth > 9:
                    continue
                self.clean_gv = self.val_gv.normalized_expression
                if self.clean_gv not in self.seen:
                    self.seen.add(self.clean_gv)
                    self.unique_variants.append(self.clean_gv)
                    if len(self.unique_variants) >= self.limit_val:
                        break

    def run(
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
        self.expression = expression
        self.failing_checks = failing_checks
        self.rejection_reasons = rejection_reasons
        self.observed_turnover = observed_turnover
        self.max_variants = max_variants
        self.observed_sharpe = observed_sharpe
        self.candidate = candidate
        self.simulation = simulation
        self.evaluation = evaluation
        self.hypothesis = hypothesis
        self.packet = packet
        self.policy = policy
        self.modeler = modeler
        self.val = self.owner.compiler.validate(self.expression)
        if not self.val.valid:
            return []

        self._collect_diagnostic_metrics()

        # ADR-158 & ADR-212: Prioritize 100% LLM structural refinement variants when Modeler is active
        self.active_modeler = self.modeler or self.owner.modeler
        if self.active_modeler is not None and hasattr(
            self.active_modeler, "refine_candidate_with_llm"
        ):
            # Prepare Candidate object
            self._prepare_candidate_and_checks()

            # Prepare evaluation reasons
            self._collect_rejection_reasons()

            self._build_diagnostic_objects()

            self._refine_with_modeler()

        # ADR-216: Deterministic AST Parameter Grid Sweep (Zero Hallucination, 100% Valid AST)
        # When modeler is omitted or produced zero variants, supplement with parameter sweep
        self._append_grid_variants()

        return self.unique_variants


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
        return _VariantGeneration(self).run(
            expression=expression,
            failing_checks=failing_checks,
            rejection_reasons=rejection_reasons,
            observed_turnover=observed_turnover,
            max_variants=max_variants,
            observed_sharpe=observed_sharpe,
            candidate=candidate,
            simulation=simulation,
            evaluation=evaluation,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            modeler=modeler,
        )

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
