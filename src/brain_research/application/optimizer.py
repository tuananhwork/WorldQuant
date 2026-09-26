"""Post-IS Alpha Optimization Engine.

Provides iterative Pareto hill-climbing optimization for alphas that passed
in-sample evaluation criteria, maximizing composite quality (Sharpe, Fitness, Turnover)
before final submission.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from brain_research.application.contracts import BrowserOperationTimeoutError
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
from brain_research.domain.transformations import (
    TransformationLibrary,
    _detect_group_call,
    _find_smoothing_call,
)

logger = logging.getLogger(__name__)


def calculate_composite_fitness_score(metrics: dict[str, float]) -> float:
    """Calculate multi-objective composite fitness score for alpha ranking.

    Higher Sharpe and Fitness increase the score, while higher Turnover penalizes it.
    Score = (Sharpe * sqrt(max(Fitness, 0.0))) / (1.0 + 0.5 * max(Turnover, 0.01))
    """
    sharpe = float(metrics.get("sharpe", 0.0))
    if sharpe <= 0.0:
        return 0.0
    fitness = max(float(metrics.get("fitness", 0.0)), 0.0)
    turnover = max(float(metrics.get("turnover", 0.0)), 0.01)

    score = (sharpe * (fitness**0.5)) / (1.0 + 0.5 * turnover)
    return float(max(score, 0.0))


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


class AlphaOptimizerEngine:
    """Engine for optimizing candidate expressions after passing initial IS evaluation."""

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        max_steps: int = 3,
        min_improvement: float = 0.02,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.transformer = TransformationLibrary(self.catalog)
        self.max_steps = max_steps
        self.min_improvement = min_improvement

    def generate_optimization_variants(self, expression: str) -> list[str]:
        """Generate a curated set of valid AST mutations for local parameter & operator tuning."""
        variants: list[str] = []
        val = self.compiler.validate(expression)
        if not val.valid:
            return variants

        norm_expr = val.normalized_expression
        try:
            from brain_research.application.context_compiler import parse_fast_expr
            from brain_research.domain.transformations import (
                convert_subtractions_to_financial_ratios,
                normalize_financial_ratio_expression,
                unwrap_outer_groups,
            )

            core_expr = unwrap_outer_groups(parse_fast_expr(norm_expr)).to_expr()
        except Exception:
            core_expr = norm_expr
            from brain_research.domain.transformations import (
                convert_subtractions_to_financial_ratios,
                normalize_financial_ratio_expression,
            )

        norm_ratio = normalize_financial_ratio_expression(
            norm_expr, catalog=self.catalog
        )
        if norm_ratio != norm_expr and self.compiler.validate(norm_ratio).valid:
            variants.append(norm_ratio)

        # ADR-112: Dynamicize grouping field and decay lookback from candidate AST rather than hardcoding subindustry/4
        group_call = _detect_group_call(norm_expr)
        detected_group = "subindustry"
        if group_call is not None:
            _, _, _, (_, curr_grp) = group_call
            if curr_grp:
                detected_group = str(curr_grp).strip().lower()

        smooth_call = _find_smoothing_call(norm_expr)
        detected_decay = 4
        if smooth_call is not None:
            _, _, _, args = smooth_call
            try:
                detected_decay = int(args[1])
            except ValueError, IndexError:
                detected_decay = 4

        ratio_core = convert_subtractions_to_financial_ratios(
            core_expr, catalog=self.catalog
        )
        target_groups = list(
            dict.fromkeys([detected_group, "sector", "industry", "subindustry"])
        )
        for grp in target_groups:
            smoothed_ratio = f"ts_decay_linear(group_neutralize(group_rank({ratio_core}, {grp}), {grp}), {detected_decay})"
            if (
                smoothed_ratio != norm_expr
                and smoothed_ratio not in variants
                and self.compiler.validate(smoothed_ratio).valid
            ):
                variants.append(smoothed_ratio)

            group_neut = f"group_neutralize(group_rank({core_expr}, {grp}), {grp})"
            if (
                group_neut != norm_expr
                and group_neut not in variants
                and self.compiler.validate(group_neut).valid
            ):
                variants.append(group_neut)

            smoothed_neut = f"ts_decay_linear(group_neutralize(group_rank({core_expr}, {grp}), {grp}), {detected_decay})"
            if (
                smoothed_neut != norm_expr
                and smoothed_neut not in variants
                and self.compiler.validate(smoothed_neut).valid
            ):
                variants.append(smoothed_neut)

        # 1. Decay and Lookback Tuning
        smooth_call = _find_smoothing_call(norm_expr)
        if smooth_call is not None:
            _, _, _, args = smooth_call
            try:
                curr_decay = int(args[1])
            except ValueError, IndexError:
                curr_decay = 5
            candidate_decays = [
                d
                for d in (
                    max(2, curr_decay - 3),
                    max(2, curr_decay - 1),
                    curr_decay + 2,
                    curr_decay + 4,
                    curr_decay + 8,
                )
                if d != curr_decay and 2 <= d <= 30
            ]
            for target_decay in candidate_decays:
                tuned = self.transformer.apply_decay_tuning(norm_expr, target_decay)
                if tuned != norm_expr and self.compiler.validate(tuned).valid:
                    variants.append(tuned)
        elif "ts_decay_linear" in self.compiler.catalog.operator_map:
            # A raw expression can still have a strong but unstable signal. In
            # that case the old optimizer generated no decay candidates at all,
            # so LOW_FITNESS/LOW_SUB_UNIVERSE_SHARPE feedback could not produce
            # the most direct risk-control intervention. Keep this bounded and
            # catalog-validated: the graph budget remains the outer limit.
            for target_decay in (2, 4, 5, 10, 20):
                tuned = f"ts_decay_linear({norm_expr},{target_decay})"
                if tuned != norm_expr and self.compiler.validate(tuned).valid:
                    variants.append(tuned)
        # 2. Group Neutralization & Grouping Tuning
        group_call = _detect_group_call(norm_expr)
        if group_call is not None:
            curr_op, _, _, (_, curr_group) = group_call
            # Test alternate grouping levels (sector, industry, subindustry)
            for grp in ("sector", "industry", "subindustry"):
                if grp != curr_group:
                    alt_expr = self.transformer.apply_factor_interaction(
                        norm_expr, group=grp
                    )
                    if alt_expr != norm_expr and self.compiler.validate(alt_expr).valid:
                        variants.append(alt_expr)
            # Test group operator variations (group_zscore, group_scale, group_rank)
            for g_op in ("group_zscore", "group_rank", "group_scale"):
                if g_op != curr_op:
                    alt_op_expr = norm_expr.replace(f"{curr_op}(", f"{g_op}(")
                    if (
                        alt_op_expr != norm_expr
                        and self.compiler.validate(alt_op_expr).valid
                    ):
                        variants.append(alt_op_expr)
        else:
            # If not yet group-neutralized, test wrapping with group_neutralize
            for grp in ("subindustry", "sector"):
                wrapped = f"group_neutralize({norm_expr}, {grp})"
                v = self.compiler.validate(wrapped)
                if v.valid:
                    variants.append(v.normalized_expression)

        # 3. Dynamic Liquidity Weighting
        vol_weighted = self.transformer.apply_volume_weighting(norm_expr, window=5)
        if vol_weighted != norm_expr and self.compiler.validate(vol_weighted).valid:
            variants.append(vol_weighted)

        # 4. Volatility Normalization
        vol_normed = self.transformer.apply_volatility_normalization(
            norm_expr, window=20
        )
        if vol_normed != norm_expr and self.compiler.validate(vol_normed).valid:
            variants.append(vol_normed)

        # 5. Fundamental Step-Function Smoothing (mitigate CONCENTRATED_WEIGHT)
        if "ts_backfill(" in norm_expr:
            import re

            def _replace_with_zscore(match: re.Match[str]) -> str:
                inner_field = match.group(1)
                window = match.group(2)
                return f"ts_zscore(ts_backfill({inner_field}, {window}), {window})"

            def _replace_with_rank(match: re.Match[str]) -> str:
                inner_field = match.group(1)
                window = match.group(2)
                return f"ts_rank(ts_backfill({inner_field}, {window}), {window})"

            zscore_smoothed = re.sub(
                r"ts_backfill\s*\(\s*([a-zA-Z0-9_]+)\s*,\s*([0-9]+)\s*\)",
                _replace_with_zscore,
                norm_expr,
            )
            if zscore_smoothed != norm_expr and self.compiler.validate(zscore_smoothed).valid:
                variants.append(zscore_smoothed)

            rank_smoothed = re.sub(
                r"ts_backfill\s*\(\s*([a-zA-Z0-9_]+)\s*,\s*([0-9]+)\s*\)",
                _replace_with_rank,
                norm_expr,
            )
            if rank_smoothed != norm_expr and self.compiler.validate(rank_smoothed).valid:
                variants.append(rank_smoothed)

        # Deduplicate while preserving order and excluding original expression
        unique_variants: list[str] = []
        seen = {norm_expr, expression}
        for var in variants:
            clean_var = self.compiler.validate(var).normalized_expression
            if clean_var not in seen:
                seen.add(clean_var)
                unique_variants.append(clean_var)

        return unique_variants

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
    ) -> OptimizationResult:
        """Run iterative Pareto hill-climbing optimization on the candidate."""
        eval_policy = evaluation_policy or EvaluationPolicy(version="default-optimizer")
        initial_metrics = initial_simulation.metrics.copy()
        if initial_evaluation.scorecard:
            initial_metrics.update(initial_evaluation.scorecard)

        best_cand = candidate
        best_metrics = initial_metrics
        best_sim = initial_simulation
        best_eval = initial_evaluation
        best_score = calculate_composite_fitness_score(initial_metrics)

        improved = False
        iterations_run = 0
        simulations_run = 0
        deadline_exceeded = False
        variants_skipped = 0
        termination_reason = "COMPLETED"

        def deadline_reached() -> bool:
            return deadline_at is not None and utc_now() >= deadline_at

        history: list[dict[str, Any]] = [
            {
                "step": 0,
                "candidate_id": candidate.candidate_id,
                "expression": candidate.expression,
                "score": best_score,
                "metrics": initial_metrics,
                "passed": initial_evaluation.passed,
            }
        ]

        logger.info(
            f"[Optimizer] Starting Post-IS Optimization for candidate {candidate.candidate_id} "
            f"(Initial Score: {best_score:.4f}, Sharpe: {initial_metrics.get('sharpe', 0.0):.2f})"
        )

        for step in range(1, self.max_steps + 1):
            iterations_run = step
            variants = self.generate_optimization_variants(best_cand.expression)
            if not variants:
                logger.info(
                    f"[Optimizer] No new variants could be generated at step {step}."
                )
                break

            logger.info(
                "[Optimizer] Step %d/%d: evaluating %d variants for candidate %s (best score: %.4f)",
                step,
                self.max_steps,
                len(variants),
                best_cand.candidate_id,
                best_score,
            )
            # Emit a short-lived progress observation immediately so the UI can see
            # the step before a long external simulation begins.
            with LangfuseTracer.trace_span(
                name=f"optimizer:step:{step}",
                input_data={
                    "candidate_id": best_cand.candidate_id,
                    "step": step,
                    "max_steps": self.max_steps,
                    "variant_count": len(variants),
                    "current_score": best_score,
                },
                metadata={
                    "run_id": run_id,
                    "iteration_id": iteration_id,
                    "optimizer_step": step,
                    "variant_count": len(variants),
                },
            ) as step_obs:
                if step_obs is not None and hasattr(step_obs, "update"):
                    try:
                        step_obs.update(
                            output={
                                "status": "STARTED",
                                "step": step,
                                "variant_count": len(variants),
                            }
                        )
                    except Exception:
                        pass
                LangfuseTracer.flush()

            step_improved = False
            step_best_score = best_score
            step_best_cand = best_cand
            step_best_sim = best_sim
            step_best_eval = best_eval
            step_best_metrics = best_metrics

            for var_idx, var_expr in enumerate(variants):
                if deadline_reached():
                    deadline_exceeded = True
                    termination_reason = "DEADLINE_EXCEEDED"
                    variants_skipped += len(variants) - var_idx
                    break
                if max_simulations is not None and simulations_run >= max_simulations:
                    break
                var_cand_id = f"{candidate.candidate_id}-opt-s{step}v{var_idx}"
                try:
                    var_cand = self.compiler.compile(
                        candidate_id=var_cand_id,
                        expression=var_expr,
                        lineage=[
                            *candidate.lineage,
                            candidate.candidate_id,
                            f"opt-s{step}",
                        ],
                        hypothesis_id=candidate.hypothesis_id,
                    )
                except ValueError as ex:
                    logger.warning(
                        f"[Optimizer] Failed to compile variant {var_cand_id}: {ex}"
                    )
                    continue

                if candidate_gate is not None:
                    bound_candidate = candidate_gate(var_cand)
                    if bound_candidate is None:
                        logger.info(
                            "[Optimizer] Skipping variant %s: active semantic contract rejected it",
                            var_cand_id,
                        )
                        continue
                    var_cand = bound_candidate
                    var_expr = var_cand.expression

                if deadline_reached():
                    deadline_exceeded = True
                    termination_reason = "DEADLINE_EXCEEDED"
                    variants_skipped += len(variants) - var_idx
                    break

                logger.info(
                    "[Optimizer] Step %d variant %d/%d: evaluating %s",
                    step,
                    var_idx + 1,
                    len(variants),
                    var_cand_id,
                )

                # Build the request before entering the long-lived child span so
                # Langfuse exposes the exact external simulation that is running.
                req_settings = dict(
                    base_settings
                    or initial_simulation.settings
                    or DEFAULT_SIMULATION_SETTINGS
                )
                cand_pnl = float(initial_metrics.get("pnl", 0.0) or 0.0)
                cand_turnover = float(initial_metrics.get("turnover", 1.0) or 1.0)
                rejection_reasons = (
                    getattr(initial_evaluation, "rejection_reasons", []) or []
                )
                has_concentrated = any(
                    "CONCENTRATED_WEIGHT" in str(r).upper()
                    or "WEIGHT_CONCENTRATION" in str(r).upper()
                    for r in rejection_reasons
                )
                cand_sharpe = float(initial_metrics.get("sharpe", 0.0) or 0.0)
                if (
                    cand_pnl > 200000.0
                    or cand_pnl > 1000000.0
                    or cand_turnover < 0.10
                    or has_concentrated
                    or cand_sharpe >= 1.25
                ) and str(req_settings.get("universe", "")).upper() in (
                    "TOP500",
                    "TOP1000",
                    "",
                ):
                    req_settings["universe"] = "TOP3000"
                    req_settings["decay"] = "4"
                    req_settings["truncation"] = "0.05"
                    req_settings["pasteurization"] = "ON"
                    req_settings["nan_handling"] = "OFF"
                    req_settings["nanHandling"] = "OFF"
                    req_settings["neutralization"] = "SUBINDUSTRY"
                req = SimulationRequest(
                    operation_key=f"sim-opt-{run_id}-{iteration_id}-{var_cand_id}",
                    candidate_id=var_cand_id,
                    expression=var_expr,
                    settings=req_settings,
                )
                with LangfuseTracer.trace_span(
                    name=f"optimizer:variant:{var_cand_id}",
                    input_data={
                        "candidate_id": var_cand_id,
                        "step": step,
                        "variant_index": var_idx,
                        "variant_count": len(variants),
                        "expression": var_expr,
                        "settings": req_settings,
                    },
                    metadata={
                        "run_id": run_id,
                        "iteration_id": iteration_id,
                        "optimizer_step": step,
                        "variant_index": var_idx,
                        "variant_count": len(variants),
                    },
                ) as variant_obs:
                    if variant_obs is not None and hasattr(variant_obs, "update"):
                        try:
                            variant_obs.update(
                                output={
                                    "status": "RUNNING",
                                    "step": step,
                                    "variant_index": var_idx,
                                }
                            )
                        except Exception:
                            pass
                    # Push the RUNNING marker before the external call starts so
                    # Langfuse can show which variant is currently in flight.
                    LangfuseTracer.flush()
                    with LangfuseTracer.trace_span(
                        name=f"optimizer:variant:simulation:{var_cand_id}",
                        input_data={
                            "candidate_id": var_cand_id,
                            "step": step,
                            "variant_index": var_idx,
                            "settings": req_settings,
                        },
                        metadata={
                            "run_id": run_id,
                            "iteration_id": iteration_id,
                            "optimizer_step": step,
                            "variant_index": var_idx,
                            "operation": "simulation",
                        },
                    ) as simulation_obs:
                        try:
                            simulations_run += 1
                            sim_res = browser.simulate(req)
                            if simulation_obs is not None and hasattr(
                                simulation_obs, "update"
                            ):
                                try:
                                    simulation_obs.update(
                                        output={
                                            "status": sim_res.status.value
                                            if hasattr(sim_res.status, "value")
                                            else str(sim_res.status),
                                            "candidate_id": var_cand_id,
                                            "metrics": sim_res.metrics,
                                        }
                                    )
                                except Exception:
                                    pass
                        except BrowserOperationTimeoutError as ex:
                            logger.warning(
                                f"[Optimizer] Simulation timed out for variant {var_cand_id}: {ex}; skipping variant"
                            )
                            variants_skipped += 1
                            continue
                        except Exception as ex:
                            logger.warning(
                                f"[Optimizer] Simulation failed for variant {var_cand_id}: {ex}"
                            )
                            continue

                if deadline_reached():
                    deadline_exceeded = True
                    termination_reason = "DEADLINE_EXCEEDED"
                    variants_skipped += len(variants) - var_idx
                    break

                if sim_res.status != ExternalOperationStatus.SUCCEEDED:
                    if variant_obs is not None and hasattr(variant_obs, "update"):
                        try:
                            variant_obs.update(
                                output={
                                    "status": "SKIPPED",
                                    "reason": "SIMULATION_NOT_SUCCEEDED",
                                    "candidate_id": var_cand_id,
                                }
                            )
                        except Exception:
                            pass
                    LangfuseTracer.flush()
                    continue

                # Evaluate simulation
                eval_res = evaluate_simulation(
                    policy=eval_policy,
                    metrics=sim_res.metrics,
                    metric_sets=sim_res.metric_sets,
                    metrics_source=sim_res.metrics_source,
                    quality_grade=sim_res.quality_grade,
                    checks=sim_res.checks,
                    candidate_id=var_cand_id,
                    provenance=sim_res.provenance,
                    fitness_mode=sim_res.fitness_mode,
                    train_dataset_id=sim_res.train_dataset_id,
                    test_dataset_id=sim_res.test_dataset_id,
                    holdout_is_derived=sim_res.holdout_is_derived,
                )

                var_metrics = sim_res.metrics.copy()
                if eval_res.scorecard:
                    var_metrics.update(eval_res.scorecard)
                var_score = calculate_composite_fitness_score(var_metrics)

                history.append(
                    {
                        "step": step,
                        "candidate_id": var_cand_id,
                        "expression": var_expr,
                        "score": var_score,
                        "metrics": var_metrics,
                        "passed": eval_res.passed,
                    }
                )

                # Must pass all hard IS criteria and exceed prior best score with margin
                variant_improved = bool(
                    eval_res.passed
                    and var_score >= (step_best_score * (1.0 + self.min_improvement))
                )
                if variant_obs is not None and hasattr(variant_obs, "update"):
                    try:
                        variant_obs.update(
                            output={
                                "status": "EVALUATED",
                                "candidate_id": var_cand_id,
                                "score": var_score,
                                "passed": eval_res.passed,
                                "improved": variant_improved,
                                "sharpe": var_metrics.get("sharpe", 0.0),
                            }
                        )
                    except Exception:
                        pass
                LangfuseTracer.flush()
                if variant_improved:
                    logger.info(
                        f"[Optimizer] Step {step} variant {var_cand_id} improved score: "
                        f"{step_best_score:.4f} -> {var_score:.4f} (Sharpe: {var_metrics.get('sharpe', 0.0):.2f})"
                    )
                    step_best_score = var_score
                    step_best_cand = var_cand
                    step_best_sim = sim_res
                    step_best_eval = eval_res
                    step_best_metrics = var_metrics
                    step_improved = True

            if deadline_exceeded:
                break

            if step_improved:
                best_cand = step_best_cand
                best_score = step_best_score
                best_sim = step_best_sim
                best_eval = step_best_eval
                best_metrics = step_best_metrics
                improved = True
            else:
                logger.info(
                    f"[Optimizer] Early stopping at step {step}: No variant improved score over {best_score:.4f}"
                )
                break

            if max_simulations is not None and simulations_run >= max_simulations:
                break

        return OptimizationResult(
            initial_candidate=candidate,
            initial_metrics=initial_metrics,
            initial_score=calculate_composite_fitness_score(initial_metrics),
            best_candidate=best_cand,
            best_metrics=best_metrics,
            best_score=best_score,
            best_simulation=best_sim,
            best_evaluation=best_eval,
            improved=improved,
            iterations_run=iterations_run,
            simulations_run=simulations_run,
            history=history,
            termination_reason=termination_reason,
            deadline_exceeded=deadline_exceeded,
            variants_skipped=variants_skipped,
            deadline_at=deadline_at,
        )
