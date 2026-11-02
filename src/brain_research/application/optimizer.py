"""Post-IS Alpha Optimization Engine.

Provides iterative Pareto hill-climbing optimization for alphas that passed
in-sample evaluation criteria, maximizing composite quality (Sharpe, Fitness, Turnover, Margin)
before final submission while breaking promotion deadlocks via pass-first prioritization.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from brain_research.application.dynamic_diagnostic import FITNESS_TURNOVER_FLOOR
from brain_research.application.optimizer_support import (
    calculate_composite_fitness_score,
)
from brain_research.application.optimizer_variant_generation import (
    _VariantGeneration,
)
from brain_research.application.optimizer_variants import _OptimizeRunVariants
from brain_research.application.routing_policy import only_wq_checks_failed
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_OPTIMIZER_STEP
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    ExternalOperationStatus,
    StrictModel,
)
from brain_research.domain.models_execution import (
    EvaluationDecision,
    SimulationRequest,
    SimulationResult,
)
from brain_research.domain.run_events import PROGRESS_LOGGER_NAME

logger = logging.getLogger(__name__)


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


class _OptimizeRun(_OptimizeRunVariants):
    """Method-object form of `AlphaOptimizerEngine.optimize`: locals become attributes, phases become methods."""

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

    def _run_optimizer_step(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        self._inspect_best_state()

        # ADR-180: Use pre-computed refined variants from decision node at Step 1 to prevent double Modeler invocation
        early = self._select_step_variants()
        if early is not None:
            return early

        self._start_step()

        with LangfuseTracer.trace_span(
            name=OBS_OPTIMIZER_STEP,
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
            sims_before_step = self.simulations_run

            # 2. Chunk into parallel simulation batches respecting max_simulations and deadline
            early = self._run_variant_batches()
            logging.getLogger(PROGRESS_LOGGER_NAME).info(
                "Optimizer step %d/%d: %d variants proposed, %d rejected by the contract gate, %d simulated",
                self.step,
                self.max_steps_eff,
                len(self.variants),
                len(self.variants) - len(self.prepared_variants),
                self.simulations_run - sims_before_step,
            )
            if early is not None:
                return early

            early = self._finish_step()
            if early is not None:
                return early
        return False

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

    def _run_variant_batches(self) -> bool | None:
        """Simulate prepared variants in batches and score them."""
        self.early_exit_triggered = False
        self.var_ptr = 0

        while self.var_ptr < len(self.prepared_variants):
            if self._process_variant_batch():
                break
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
                "fingerprint": self.fix_cand.fingerprint,
                "lineage": list(self.fix_cand.lineage),
                "hypothesis_id": self.fix_cand.hypothesis_id,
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

    def _turnover_bound_fitness_rung(self) -> list[dict[str, Any]]:
        """[POLICY:FITNESS_DECAY_RUNG] One decay+10 retry when only Fitness fails above
        the 0.125 turnover floor; below it smoothing cannot raise Fitness.

        Live: decay 10 -> 20 lifted Fitness 0.86 -> 0.98 and 0.79 -> 0.92 for two of three
        turnover-bound alphas; lower decay below the floor hurt three of six.
        """
        reasons = [
            str(r).upper()
            for r in getattr(self.initial_evaluation, "rejection_reasons", []) or []
        ]
        if not reasons or not all("FITNESS" in r for r in reasons):
            return []
        # The decay coherence gate keeps settings decay at 0 for self-smoothed expressions.
        if "ts_decay_linear" in str(getattr(self.candidate, "expression", "")):
            return []
        turnover = (self.initial_simulation.metrics or {}).get("turnover")
        if turnover is None or float(turnover) <= FITNESS_TURNOVER_FLOOR:
            return []
        try:
            decay = int(float(str(self.ladder_base.get("decay", 0) or 0)))
        except ValueError:
            decay = 0
        return [{**self.ladder_base, "decay": str(decay + 10)}]

    def _run_repair_ladder(self) -> None:
        """Try the check-repair settings ladder when only WQ checks failed."""
        self.repair_failed = only_wq_checks_failed(
            getattr(self.initial_evaluation, "rejection_reasons", []) or []
        )
        self.ladder_base = dict(
            self.base_settings
            or self.initial_simulation.settings
            or DEFAULT_SIMULATION_SETTINGS
        )
        self.fitness_rung = self._turnover_bound_fitness_rung()
        if (self.repair_failed or self.fitness_rung) and not self.deadline_reached():
            self.ladder_settings = (
                self.owner._check_repair_ladder(self.repair_failed, self.ladder_base)
                if self.repair_failed
                else self.fitness_rung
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
            from brain_research.config import load_settings

            cfg = load_settings()
            # Observed on the live platform: narrow universes never pass this check,
            # so widening to the optimizer universe is tried before truncation tweaks.
            if str(base.get("universe", "")).upper() != cfg.optimized_universe.upper():
                patches.append(
                    {
                        "universe": cfg.optimized_universe,
                        "truncation": str(cfg.optimized_truncation),
                    }
                )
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
