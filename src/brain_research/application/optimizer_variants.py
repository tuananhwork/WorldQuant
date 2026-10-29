"""Optimizer variants: _OptimizeRunVariants."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from brain_research.application.contracts import BrowserOperationTimeoutError
from brain_research.application.optimizer_base import _OptimizeRunBase
from brain_research.application.optimizer_support import (
    calculate_composite_fitness_score,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import (
    OBS_OPTIMIZER_VARIANT,
    SCORE_OPTIMIZER_WINNER,
    SCORE_STAGE_OPTIMIZER,
    stage_score_name,
)
from brain_research.application.tracing_scores import (
    record_candidate_scores,
    verdict_status,
)
from brain_research.domain.evaluation_submission import (
    EvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    ExternalOperationStatus,
    utc_now,
)
from brain_research.domain.models_execution import SimulationRequest, SimulationResult
from brain_research.domain.transformations import (
    _find_smoothing_call,
)

logger = logging.getLogger(__name__)


class _OptimizeRunVariants(_OptimizeRunBase):
    def deadline_reached(self) -> bool:
        return self.deadline_at is not None and utc_now() >= self.deadline_at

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
                        status_message=(
                            f"step {self.step} improved: {self.best_cand.candidate_id} "
                            f"score={self.best_score:.3f}"
                        ),
                        output={
                            "status": "COMPLETED",
                            "improved": True,
                            "best_candidate_id": self.best_cand.candidate_id,
                            "best_score": self.best_score,
                            "sharpe": self.best_metrics.get("sharpe", 0.0),
                            "fitness": self.best_metrics.get("fitness", 0.0),
                        },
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
                            status_message=f"step {self.step}: inherited variants did not improve",
                            output={
                                "status": "INHERITED_VARIANTS_UNIMPROVED",
                                "improved": False,
                                "best_score": self.best_score,
                            },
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
            name=OBS_OPTIMIZER_VARIANT,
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
                "candidate_id": self.var_cand_id,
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
                "fingerprint": self.var_cand.fingerprint,
                "lineage": list(self.var_cand.lineage),
                "hypothesis_id": self.var_cand.hypothesis_id,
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
                status = verdict_status(
                    self.var_cand_id,
                    bool(self.eval_res.passed),
                    self.var_metrics,
                    list(self.eval_res.rejection_reasons or []),
                )
                if self.variant_improved:
                    status["status_message"] = f"WINNER {status['status_message']}"
                self.variant_obs.update(
                    **status,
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
                    },
                )
            except Exception:
                logger.debug(
                    "Suppressed exception in optimize()",
                    exc_info=True,
                )
                pass

    def _record_variant_scores(self) -> None:
        """Publish the variant verdict and metrics as ``optimizer.*`` trace scores."""
        obs = self.variant_obs
        trace_id = getattr(obs, "trace_id", None) if obs is not None else None
        obs_id = getattr(obs, "id", None) if obs is not None else None
        record_candidate_scores(
            stage=SCORE_STAGE_OPTIMIZER,
            candidate_id=self.var_cand_id,
            passed=bool(self.eval_res.passed),
            metrics=self.var_metrics,
            rejection_reasons=list(self.eval_res.rejection_reasons or []),
            composite_score=self.var_score,
            trace_id=str(trace_id) if trace_id else None,
            observation_id=str(obs_id) if obs_id else None,
            extra_metadata={"optimizer_step": self.step},
        )
        if self.variant_improved and trace_id:
            LangfuseTracer.record_score(
                name=stage_score_name(SCORE_STAGE_OPTIMIZER, SCORE_OPTIMIZER_WINNER),
                value=1.0,
                data_type="NUMERIC",
                metadata={
                    "candidate_id": self.var_cand_id,
                    "optimizer_step": self.step,
                    "stage": SCORE_STAGE_OPTIMIZER,
                },
                comment=self.var_cand_id,
                trace_id=str(trace_id),
                observation_id=str(obs_id) if obs_id else None,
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
