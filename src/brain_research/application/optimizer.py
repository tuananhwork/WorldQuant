"""Post-IS Alpha Optimization Engine.

Provides iterative Pareto hill-climbing optimization for alphas that passed
in-sample evaluation criteria, maximizing composite quality (Sharpe, Fitness, Turnover, Margin)
before final submission while breaking promotion deadlocks via pass-first prioritization.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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

    def generate_optimization_variants(
        self,
        expression: str,
        failing_checks: list[str] | None = None,
        rejection_reasons: list[str] | None = None,
        observed_turnover: float | None = None,
        max_variants: int | None = None,
    ) -> list[str]:
        """Generate a curated set of valid AST mutations prioritized by diagnostic signals."""
        priority_variants: list[str] = []
        secondary_variants: list[str] = []

        val = self.compiler.validate(expression)
        if not val.valid:
            return []

        norm_expr = val.normalized_expression
        try:
            from brain_research.application.context_compiler import parse_fast_expr
            from brain_research.domain.transformations import unwrap_outer_groups

            core_expr = unwrap_outer_groups(parse_fast_expr(norm_expr)).to_expr()
        except Exception:
            core_expr = norm_expr

        # Diagnose active failure modes
        all_diagnostics = [str(r).upper() for r in (failing_checks or []) + (rejection_reasons or [])]
        has_concentrated_weight = any(
            "CONCENTRATED" in d or "WEIGHT" in d for d in all_diagnostics
        )
        has_low_fitness = any(
            "FITNESS" in d or "TURNOVER" in d or "HIGH_TURNOVER" in d for d in all_diagnostics
        )
        has_sub_universe = any(
            "SUB_UNIVERSE" in d or "SUBUNIVERSE" in d for d in all_diagnostics
        )

        # Detect active grouping & smoothing context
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
            except (ValueError, IndexError):
                detected_decay = 4

        # ADR-127: Prioritize detected_group, subindustry, and industry; do not inject redundant sector unless in base
        target_groups = list(dict.fromkeys([detected_group, "subindustry", "industry"]))[:2]

        # ADR-127: Adaptive monotonic decay grid based on observed_turnover
        if observed_turnover is not None:
            if observed_turnover > 0.45:
                adaptive_decays = [8, 12, 16]
            elif observed_turnover >= 0.25:
                adaptive_decays = [5, 8, 10]
            elif observed_turnover < 0.15:
                adaptive_decays = [2, 4]
            else:
                adaptive_decays = [5, 10, 20]
        else:
            adaptive_decays = [5, 10, 20]

        # -------------------------------------------------------------------------
        # 1. Weight Bounding & Distribution Re-Uniformization (Remediates CONCENTRATED_WEIGHT)
        # -------------------------------------------------------------------------
        for grp in target_groups:
            # Clamped distribution at +/- 2.5 sigma
            clamped_core = f"min(max({core_expr}, -2.5), 2.5)"
            neut_clamped = f"group_neutralize({clamped_core}, {grp})"
            if self.compiler.validate(neut_clamped).valid:
                (priority_variants if has_concentrated_weight else secondary_variants).append(neut_clamped)

            # Re-uniformization via group_rank
            uniform_rank = f"group_neutralize(group_rank({core_expr}, {grp}), {grp})"
            if self.compiler.validate(uniform_rank).valid:
                (priority_variants if has_concentrated_weight else secondary_variants).append(uniform_rank)

            # Decay-smoothed uniform rank
            for dec in adaptive_decays:
                decay_uniform = f"ts_decay_linear(group_neutralize(group_rank({core_expr}, {grp}), {grp}), {dec})"
                if self.compiler.validate(decay_uniform).valid:
                    (priority_variants if has_concentrated_weight or has_low_fitness else secondary_variants).append(decay_uniform)

                decay_clamped = f"ts_decay_linear(group_neutralize(min(max({core_expr}, -2.5), 2.5), {grp}), {dec})"
                if self.compiler.validate(decay_clamped).valid:
                    (priority_variants if has_concentrated_weight or has_low_fitness else secondary_variants).append(decay_clamped)

        # Unwrapping standalone scale at root
        if norm_expr.startswith("scale("):
            unscaled = norm_expr[6:-1] if norm_expr.endswith(")") else norm_expr[6:]
            for grp in target_groups[:2]:
                unscaled_var = f"group_neutralize(group_rank({unscaled}, {grp}), {grp})"
                if self.compiler.validate(unscaled_var).valid:
                    priority_variants.append(unscaled_var)

        # -------------------------------------------------------------------------
        # 2. Multi-Step Decay & Turnover Calibration (Remediates LOW_FITNESS & HIGH_TURNOVER)
        # -------------------------------------------------------------------------
        decay_grid = adaptive_decays
        if smooth_call is not None:
            for target_decay in decay_grid:
                if target_decay != detected_decay:
                    tuned = self.transformer.apply_decay_tuning(norm_expr, target_decay)
                    if tuned != norm_expr and self.compiler.validate(tuned).valid:
                        (priority_variants if has_low_fitness else secondary_variants).append(tuned)
        elif "ts_decay_linear" in self.catalog.operator_map:
            for target_decay in decay_grid:
                tuned = f"ts_decay_linear({norm_expr}, {target_decay})"
                if self.compiler.validate(tuned).valid:
                    (priority_variants if has_low_fitness else secondary_variants).append(tuned)

        # -------------------------------------------------------------------------
        # 3. Fundamental Step-Function Smoothing (mitigate step jumps in ts_backfill)
        # -------------------------------------------------------------------------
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
                priority_variants.append(zscore_smoothed)

            rank_smoothed = re.sub(
                r"ts_backfill\s*\(\s*([a-zA-Z0-9_]+)\s*,\s*([0-9]+)\s*\)",
                _replace_with_rank,
                norm_expr,
            )
            if rank_smoothed != norm_expr and self.compiler.validate(rank_smoothed).valid:
                priority_variants.append(rank_smoothed)

        # -------------------------------------------------------------------------
        # 4. Subindustry Neutralization & Conditional Gating (Remediates LOW_SUB_UNIVERSE_SHARPE)
        # -------------------------------------------------------------------------
        for grp in ("subindustry", "industry"):
            if grp != detected_group or group_call is None:
                wrapped_neut = f"group_neutralize({core_expr}, {grp})"
                if self.compiler.validate(wrapped_neut).valid:
                    (priority_variants if has_sub_universe else secondary_variants).append(wrapped_neut)

        # Liquidity gating via trade_when if available in catalog
        if "trade_when" in self.catalog.operator_map and "volume" in self.catalog.field_map and "adv20" in self.catalog.field_map:
            gated = f"trade_when(volume > adv20, {core_expr}, -1)"
            if self.compiler.validate(gated).valid:
                (priority_variants if has_sub_universe or has_low_fitness else secondary_variants).append(gated)

        # -------------------------------------------------------------------------
        # 5. Universal Orthogonal Transforms (Liquidity Weighting, Volatility Normalization)
        # -------------------------------------------------------------------------
        vol_weighted = self.transformer.apply_volume_weighting(norm_expr, window=5)
        if vol_weighted != norm_expr and self.compiler.validate(vol_weighted).valid:
            secondary_variants.append(vol_weighted)

        vol_normed = self.transformer.apply_volatility_normalization(norm_expr, window=20)
        if vol_normed != norm_expr and self.compiler.validate(vol_normed).valid:
            secondary_variants.append(vol_normed)

        # Nonlinear return amplification if signed_power available
        if "signed_power" in self.catalog.operator_map:
            amplified = f"signed_power({core_expr}, 1.25)"
            if self.compiler.validate(amplified).valid:
                secondary_variants.append(amplified)

        # ADR-127: Deduplicate while strictly preserving diagnostic priority order and capping at limit
        from brain_research.config import load_settings
        app_settings = load_settings()
        limit = max_variants or getattr(app_settings, "optimizer_max_variants_per_step", 12)

        unique_variants: list[str] = []
        seen = {norm_expr, expression}
        for var in priority_variants + secondary_variants:
            clean_var = self.compiler.validate(var).normalized_expression
            if clean_var not in seen:
                seen.add(clean_var)
                unique_variants.append(clean_var)
                if len(unique_variants) >= limit:
                    break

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
        parallel_workers: int | None = None,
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
        best_score = calculate_composite_fitness_score(
            initial_metrics, passed=initial_evaluation.passed
        )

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
            f"(Initial Score: {best_score:.4f}, Passed: {initial_evaluation.passed}, "
            f"Sharpe: {initial_metrics.get('sharpe', 0.0):.2f})"
        )

        for step in range(1, self.max_steps + 1):
            iterations_run = step

            # Dynamically extract current failure diagnostics to guide variant generation
            curr_rejections = getattr(best_eval, "rejection_reasons", []) or []
            curr_checks = getattr(best_sim, "checks", []) or []
            if isinstance(curr_checks, list):
                curr_failing_checks = [
                    str(c.get("name"))
                    for c in curr_checks
                    if "FAIL" in str(c.get("result", "")).upper()
                ]
            elif isinstance(curr_checks, dict):
                curr_failing_checks = [
                    str(k)
                    for k, v in curr_checks.items()
                    if "FAIL" in str(v.get("result") if isinstance(v, dict) else v).upper()
                ]
            else:
                curr_failing_checks = []

            # Invoke variant generation gracefully supporting single-arg monkey patches and adaptive turnover pruning (ADR-127)
            curr_to = float(best_metrics.get("turnover", 0.0) or 0.0)
            try:
                variants = self.generate_optimization_variants(
                    best_cand.expression,
                    curr_failing_checks,
                    curr_rejections,
                    observed_turnover=curr_to,
                )
            except TypeError:
                variants = self.generate_optimization_variants(best_cand.expression)

            if not variants:
                logger.info(
                    f"[Optimizer] No new variants could be generated at step {step}."
                )
                break

            logger.info(
                "[Optimizer] Step %d/%d: evaluating %d prioritized variants for candidate %s (best score: %.4f)",
                step,
                self.max_steps,
                len(variants),
                best_cand.candidate_id,
                best_score,
            )
            step_improved = False
            step_best_score = best_score
            step_best_cand = best_cand
            step_best_sim = best_sim
            step_best_eval = best_eval
            step_best_metrics = best_metrics

            from brain_research.config import load_settings
            app_settings = load_settings()
            batch_size = parallel_workers if parallel_workers is not None else getattr(app_settings, "optimizer_parallel_simulations", 4)

            with LangfuseTracer.trace_span(
                name=f"optimizer:step:{step}",
                input_data={
                    "candidate_id": best_cand.candidate_id,
                    "step": step,
                    "max_steps": self.max_steps,
                    "variant_count": len(variants),
                    "current_score": best_score,
                    "failing_checks": curr_failing_checks,
                    "batch_size": batch_size,
                },
                metadata={
                    "run_id": run_id,
                    "iteration_id": iteration_id,
                    "optimizer_step": step,
                    "variant_count": len(variants),
                    "batch_size": batch_size,
                },
            ) as step_obs:
                # 1. Compile and gate candidate variants
                prepared_variants: list[tuple[int, str, AlphaCandidate, dict[str, Any], SimulationRequest]] = []
                for var_idx, var_expr in enumerate(variants):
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

                    # Build simulation settings with Decay Coherence Gate
                    req_settings = dict(
                        base_settings
                        or initial_simulation.settings
                        or DEFAULT_SIMULATION_SETTINGS
                    )
                    cand_pnl = float(initial_metrics.get("pnl", 0.0) or 0.0)
                    cand_turnover = float(initial_metrics.get("turnover", 1.0) or 1.0)
                    has_concentrated = any(
                        "CONCENTRATED_WEIGHT" in str(r).upper()
                        or "WEIGHT_CONCENTRATION" in str(r).upper()
                        for r in (getattr(initial_evaluation, "rejection_reasons", []) or [])
                    )
                    cand_sharpe = float(initial_metrics.get("sharpe", 0.0) or 0.0)
                    if (
                        cand_pnl > 200000.0
                        or cand_turnover < 0.10
                        or has_concentrated
                        or cand_sharpe >= 1.25
                    ) and str(req_settings.get("universe", "")).upper() in (
                        "TOP500",
                        "TOP1000",
                        "",
                    ):
                        req_settings["universe"] = "TOP3000"
                        req_settings["truncation"] = "0.05"
                        req_settings["pasteurization"] = "ON"
                        req_settings["nan_handling"] = "OFF"
                        req_settings["nanHandling"] = "OFF"
                        req_settings["neutralization"] = "SUBINDUSTRY"

                    # DECAY COHERENCE GATE: Avoid double-decay lag if AST already has smoothing
                    ast_smoothing = _find_smoothing_call(var_expr)
                    if ast_smoothing is not None:
                        req_settings["decay"] = "0"
                    elif "decay" not in req_settings or req_settings["decay"] == "0":
                        req_settings["decay"] = "4"

                    req = SimulationRequest(
                        operation_key=f"sim-opt-{run_id}-{iteration_id}-{var_cand_id}",
                        candidate_id=var_cand_id,
                        expression=var_expr,
                        settings=req_settings,
                    )
                    prepared_variants.append((var_idx, var_expr, var_cand, req_settings, req))

                # 2. Chunk into parallel simulation batches respecting max_simulations and deadline
                early_exit_triggered = False
                var_ptr = 0

                while var_ptr < len(prepared_variants):
                    if deadline_reached():
                        deadline_exceeded = True
                        termination_reason = "DEADLINE_EXCEEDED"
                        variants_skipped += len(prepared_variants) - var_ptr
                        break
                    if max_simulations is not None and simulations_run >= max_simulations:
                        break

                    remaining_quota = (
                        max_simulations - simulations_run
                        if max_simulations is not None
                        else len(prepared_variants) - var_ptr
                    )
                    curr_batch_size = max(1, min(batch_size, remaining_quota, len(prepared_variants) - var_ptr))
                    batch = prepared_variants[var_ptr : var_ptr + curr_batch_size]
                    var_ptr += curr_batch_size

                    batch_requests = [item[4] for item in batch]
                    batch_sim_results: list[SimulationResult | None] = []

                    # Fast-path: Use browser.simulate_batch if available and returns list
                    if hasattr(browser, "simulate_batch") and callable(getattr(browser, "simulate_batch")) and len(batch) > 1:
                        try:
                            res = browser.simulate_batch(batch_requests)
                            if isinstance(res, list) and len(res) == len(batch_requests):
                                simulations_run += len(batch_requests)
                                batch_sim_results = res
                        except Exception as batch_exc:
                            logger.warning(
                                f"[Optimizer] simulate_batch failed, falling back: {batch_exc}"
                            )
                            batch_sim_results = []

                    if not batch_sim_results:
                        if len(batch) > 1 and batch_size > 1:
                            with ThreadPoolExecutor(max_workers=min(batch_size, len(batch))) as executor:
                                def _run_single(r: SimulationRequest) -> SimulationResult | None:
                                    if deadline_reached():
                                        return None
                                    try:
                                        return browser.simulate(r)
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

                                futures = [executor.submit(_run_single, r) for r in batch_requests]
                                for f in futures:
                                    res = f.result()
                                    if res is None:
                                        variants_skipped += 1
                                    else:
                                        simulations_run += 1
                                    batch_sim_results.append(res)
                        else:
                            for r in batch_requests:
                                if deadline_reached():
                                    deadline_exceeded = True
                                    termination_reason = "DEADLINE_EXCEEDED"
                                    variants_skipped += len(batch_requests) - len(batch_sim_results)
                                    break
                                if max_simulations is not None and simulations_run >= max_simulations:
                                    break
                                try:
                                    simulations_run += 1
                                    batch_sim_results.append(browser.simulate(r))
                                except BrowserOperationTimeoutError as ex:
                                    logger.warning(
                                        f"[Optimizer] Simulation timed out for {r.candidate_id}: {ex}"
                                    )
                                    variants_skipped += 1
                                    batch_sim_results.append(None)
                                except Exception as exc:
                                    logger.warning(
                                        f"[Optimizer] Simulation failed for {r.candidate_id}: {exc}"
                                    )
                                    variants_skipped += 1
                                    batch_sim_results.append(None)

                    # 3. Process simulation results and update metrics
                    for (var_idx, var_expr, var_cand, req_settings, req), sim_res in zip(batch, batch_sim_results):
                        var_cand_id = var_cand.candidate_id
                        if sim_res is None or not isinstance(sim_res, SimulationResult):
                            continue
                        if sim_res.status != ExternalOperationStatus.SUCCEEDED:
                            continue

                        # Evaluate simulation against policy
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
                        var_score = calculate_composite_fitness_score(
                            var_metrics, passed=eval_res.passed
                        )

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

                        # PASS-FIRST PROMOTION LOGIC:
                        is_base_unpassed = not step_best_eval.passed
                        is_variant_passed = eval_res.passed

                        if is_base_unpassed and is_variant_passed:
                            variant_improved = True
                        elif is_variant_passed and var_score >= (step_best_score * (1.0 + self.min_improvement)):
                            variant_improved = True
                        elif is_base_unpassed and not is_variant_passed and var_score >= (step_best_score * (1.0 + self.min_improvement)):
                            variant_improved = True
                        else:
                            variant_improved = False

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
                                            "status": "EVALUATED",
                                            "candidate_id": var_cand_id,
                                            "score": var_score,
                                            "passed": eval_res.passed,
                                            "improved": variant_improved,
                                            "sharpe": var_metrics.get("sharpe", 0.0),
                                            "fitness": var_metrics.get("fitness", 0.0),
                                        }
                                    )
                                except Exception:
                                    pass

                            # Record Root Trace Evaluation Scores in Langfuse
                            try:
                                verdict_str = "PASSED" if eval_res.passed else "REJECTED"
                                obs_id = (
                                    getattr(variant_obs, "id", None)
                                    or getattr(variant_obs, "observation_id", None)
                                    if variant_obs is not None
                                    else None
                                )
                                target_trace_id = (
                                    getattr(variant_obs, "trace_id", None)
                                    if variant_obs is not None
                                    else None
                                ) or run_id

                                LangfuseTracer.record_score(
                                    name="evaluation_passed",
                                    value=bool(eval_res.passed),
                                    data_type="BOOLEAN",
                                    metadata={
                                        "candidate_id": var_cand_id,
                                        "optimizer_step": step,
                                        "stage": "optimizer",
                                    },
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                                LangfuseTracer.record_score(
                                    name="evaluation_verdict",
                                    value=verdict_str,
                                    data_type="CATEGORICAL",
                                    metadata={
                                        "candidate_id": var_cand_id,
                                        "optimizer_step": step,
                                        "stage": "optimizer",
                                    },
                                    trace_id=target_trace_id,
                                    observation_id=obs_id,
                                )
                                if var_metrics.get("sharpe") is not None:
                                    sh_val = float(var_metrics["sharpe"])
                                    LangfuseTracer.record_score(
                                        name="sharpe",
                                        value=sh_val,
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": var_cand_id,
                                            "optimizer_step": step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=target_trace_id,
                                        observation_id=obs_id,
                                    )
                                    LangfuseTracer.record_score(
                                        name="sharpe_ratio",
                                        value=sh_val,
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": var_cand_id,
                                            "optimizer_step": step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=target_trace_id,
                                        observation_id=obs_id,
                                    )
                                if var_metrics.get("fitness") is not None:
                                    LangfuseTracer.record_score(
                                        name="fitness",
                                        value=float(var_metrics["fitness"]),
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": var_cand_id,
                                            "optimizer_step": step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=target_trace_id,
                                        observation_id=obs_id,
                                    )
                                if var_metrics.get("turnover") is not None:
                                    LangfuseTracer.record_score(
                                        name="turnover",
                                        value=float(var_metrics["turnover"]),
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": var_cand_id,
                                            "optimizer_step": step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=target_trace_id,
                                        observation_id=obs_id,
                                    )
                                if variant_improved:
                                    LangfuseTracer.record_score(
                                        name="optimizer_winner",
                                        value=1.0,
                                        data_type="NUMERIC",
                                        metadata={
                                            "candidate_id": var_cand_id,
                                            "optimizer_step": step,
                                            "stage": "optimizer",
                                        },
                                        trace_id=target_trace_id,
                                        observation_id=obs_id,
                                    )
                            except Exception as score_exc:
                                logger.debug(
                                    "Failed recording optimizer variant Langfuse score: %s",
                                    score_exc,
                                )

                            LangfuseTracer.flush()

                        if variant_improved:
                            logger.info(
                                f"[Optimizer] Step {step} variant {var_cand_id} improved: "
                                f"Passed={eval_res.passed} (from {step_best_eval.passed}), "
                                f"Score: {step_best_score:.4f} -> {var_score:.4f} (Sharpe: {var_metrics.get('sharpe', 0.0):.2f})"
                            )
                            step_best_score = var_score
                            step_best_cand = var_cand
                            step_best_sim = sim_res
                            step_best_eval = eval_res
                            step_best_metrics = var_metrics
                            step_improved = True

                            is_elite_peak = bool(
                                getattr(app_settings, "optimizer_elite_fast_track_enabled", True)
                                and eval_res.passed
                                and float(var_metrics.get("sharpe", 0.0) or 0.0)
                                >= getattr(app_settings, "optimizer_elite_sharpe_threshold", 2.50)
                                and float(var_metrics.get("fitness", 0.0) or 0.0)
                                >= getattr(app_settings, "optimizer_elite_fitness_threshold", 1.30)
                                and (float(var_metrics.get("margin", 0.0) or 0.0) * 10000)
                                >= getattr(app_settings, "optimizer_elite_margin_bps_threshold", 10.0)
                            )
                            if is_elite_peak:
                                logger.info(
                                    f"[Optimizer] Elite peak reached by variant {var_cand_id}: "
                                    f"Sharpe={var_metrics.get('sharpe', 0.0):.2f}, Fitness={var_metrics.get('fitness', 0.0):.2f}, "
                                    f"Margin={(var_metrics.get('margin', 0.0) or 0.0)*10000:.1f} bps. Triggering Fast-Track Early Exit."
                                )
                                termination_reason = "ELITE_PEAK_REACHED"
                                early_exit_triggered = True

                            # ADR-127 / ADR-129: Pass-First Step Early Exit (Stop remaining batches for this step)
                            is_pass_step_exit = bool(
                                getattr(app_settings, "optimizer_pass_early_exit_enabled", True)
                                and eval_res.passed
                                and float(var_metrics.get("sharpe", 0.0) or 0.0)
                                >= getattr(app_settings, "optimizer_pass_early_exit_sharpe", 1.70)
                                and float(var_metrics.get("fitness", 0.0) or 0.0)
                                >= getattr(app_settings, "optimizer_pass_early_exit_fitness", 1.00)
                                and (float(var_metrics.get("margin", 0.0) or 0.0) * 10000)
                                >= getattr(app_settings, "optimizer_pass_early_exit_margin_bps", 5.0)
                            )
                            if is_pass_step_exit:
                                logger.info(
                                    f"[Optimizer] Step {step} reached pass early exit hurdle with variant {var_cand_id}: "
                                    f"Sharpe={var_metrics.get('sharpe', 0.0):.2f}, Fitness={var_metrics.get('fitness', 0.0):.2f}, "
                                    f"Margin={(var_metrics.get('margin', 0.0) or 0.0)*10000:.1f} bps. Terminating remaining batches for this step."
                                )
                                early_exit_triggered = True

                    # ADR-129: Complete evaluating all simulated variants in the active batch before terminating subsequent batches
                    if early_exit_triggered:
                        variants_skipped += len(prepared_variants) - var_ptr
                        break

                if deadline_exceeded:
                    break

                if step_improved:
                    best_cand = step_best_cand
                    best_score = step_best_score
                    best_sim = step_best_sim
                    best_eval = step_best_eval
                    best_metrics = step_best_metrics
                    improved = True
                    if step_obs is not None and hasattr(step_obs, "update"):
                        try:
                            step_obs.update(
                                output={
                                    "status": "COMPLETED",
                                    "improved": True,
                                    "best_candidate_id": best_cand.candidate_id,
                                    "best_score": best_score,
                                    "sharpe": best_metrics.get("sharpe", 0.0),
                                    "fitness": best_metrics.get("fitness", 0.0),
                                }
                            )
                        except Exception:
                            pass
                else:
                    logger.info(
                        f"[Optimizer] Early stopping at step {step}: No variant improved score over {best_score:.4f}"
                    )
                    if step_obs is not None and hasattr(step_obs, "update"):
                        try:
                            step_obs.update(
                                output={
                                    "status": "EARLY_STOPPED",
                                    "improved": False,
                                    "best_score": best_score,
                                }
                            )
                        except Exception:
                            pass
                    break

                if max_simulations is not None and simulations_run >= max_simulations:
                    break

        return OptimizationResult(
            initial_candidate=candidate,
            initial_metrics=initial_metrics,
            initial_score=calculate_composite_fitness_score(
                initial_metrics, passed=initial_evaluation.passed
            ),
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
