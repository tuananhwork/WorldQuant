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
            max_variants
            or getattr(app_settings, "optimizer_max_variants_per_step", 6)
            or 6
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

        # [POLICY:check-repair] Deterministic settings ladder before any LLM step.
        repair_failed = only_wq_checks_failed(
            getattr(initial_evaluation, "rejection_reasons", []) or []
        )
        if repair_failed and not deadline_reached():
            ladder_settings = self._check_repair_ladder(
                repair_failed,
                dict(
                    base_settings
                    or initial_simulation.settings
                    or DEFAULT_SIMULATION_SETTINGS
                ),
            )
            for fix_idx, fix_settings in enumerate(ladder_settings, start=1):
                if deadline_reached():
                    deadline_exceeded = True
                    termination_reason = "DEADLINE_EXCEEDED"
                    variants_skipped += len(ladder_settings) - fix_idx + 1
                    break
                if max_simulations is not None and simulations_run >= max_simulations:
                    break
                fix_id = f"{candidate.candidate_id}-opt-fix{fix_idx}"
                try:
                    fix_cand = self.compiler.compile(
                        candidate_id=fix_id,
                        expression=best_cand.expression,
                        lineage=[*candidate.lineage, candidate.candidate_id, "opt-fix"],
                        hypothesis_id=candidate.hypothesis_id,
                    )
                except ValueError as ex:
                    logger.warning(f"[Optimizer] Failed to compile fix {fix_id}: {ex}")
                    continue
                if candidate_gate is not None:
                    gated = candidate_gate(fix_cand)
                    if gated is None:
                        continue
                    fix_cand = gated
                fix_req = SimulationRequest(
                    operation_key=f"sim-opt-{run_id}-{iteration_id}-{fix_id}",
                    candidate_id=fix_id,
                    expression=fix_cand.expression,
                    settings=fix_settings,
                )
                try:
                    simulations_run += 1
                    fix_sim = browser.simulate(fix_req)
                except Exception as exc:
                    logger.warning(
                        f"[Optimizer] Fix simulation failed for {fix_id}: {exc}"
                    )
                    variants_skipped += 1
                    continue
                if (
                    not isinstance(fix_sim, SimulationResult)
                    or fix_sim.status != ExternalOperationStatus.SUCCEEDED
                ):
                    continue
                if not fix_sim.settings:
                    fix_sim = fix_sim.model_copy(update={"settings": fix_settings})
                fix_eval = evaluate_simulation(
                    policy=eval_policy,
                    metrics=fix_sim.metrics,
                    metric_sets=fix_sim.metric_sets,
                    metrics_source=fix_sim.metrics_source,
                    quality_grade=fix_sim.quality_grade,
                    checks=fix_sim.checks,
                    candidate_id=fix_id,
                    provenance=fix_sim.provenance,
                    fitness_mode=fix_sim.fitness_mode,
                    train_dataset_id=fix_sim.train_dataset_id,
                    test_dataset_id=fix_sim.test_dataset_id,
                    holdout_is_derived=fix_sim.holdout_is_derived,
                )
                fix_metrics = fix_sim.metrics.copy()
                if fix_eval.scorecard:
                    fix_metrics.update(fix_eval.scorecard)
                fix_score = calculate_composite_fitness_score(
                    fix_metrics, passed=fix_eval.passed
                )
                history.append(
                    {
                        "step": 0,
                        "phase": "check_repair",
                        "candidate_id": fix_id,
                        "expression": fix_cand.expression,
                        "settings": fix_settings,
                        "score": fix_score,
                        "metrics": fix_metrics,
                        "passed": fix_eval.passed,
                    }
                )
                beats = (fix_eval.passed and not best_eval.passed) or (
                    fix_eval.passed == best_eval.passed
                    and fix_score >= best_score * (1.0 + self.min_improvement)
                )
                if beats:
                    best_cand, best_sim, best_eval = fix_cand, fix_sim, fix_eval
                    best_metrics, best_score = fix_metrics, fix_score
                    improved = True
                if fix_eval.passed:
                    break
            if best_eval.passed and improved:
                from brain_research.config import load_settings

                cfg = load_settings()
                if (
                    getattr(cfg, "optimizer_pass_early_exit_enabled", True)
                    and float(best_metrics.get("sharpe", 0.0) or 0.0)
                    >= getattr(cfg, "optimizer_pass_early_exit_sharpe", 1.70)
                    and float(best_metrics.get("fitness", 0.0) or 0.0)
                    >= getattr(cfg, "optimizer_pass_early_exit_fitness", 1.00)
                    and float(best_metrics.get("margin", 0.0) or 0.0) * 10000
                    >= getattr(cfg, "optimizer_pass_early_exit_margin_bps", 5.0)
                ):
                    termination_reason = "CHECK_REPAIR_PASSED"
                    max_steps_eff = 0
                else:
                    max_steps_eff = self.max_steps
            else:
                max_steps_eff = self.max_steps
        else:
            max_steps_eff = self.max_steps
        if deadline_exceeded:
            max_steps_eff = 0

        for step in range(1, max_steps_eff + 1):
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
                    if "FAIL"
                    in str(v.get("result") if isinstance(v, dict) else v).upper()
                ]
            else:
                curr_failing_checks = []

            # ADR-180: Use pre-computed refined variants from decision node at Step 1 to prevent double Modeler invocation
            variants: list[str] = []
            if step == 1 and initial_variants:
                for iv in initial_variants:
                    expr_str = getattr(iv, "expression", str(iv)).strip()
                    if expr_str and expr_str not in variants:
                        variants.append(expr_str)
                if variants:
                    logger.info(
                        "[Optimizer] Step 1: Inherited %d refined variants from decision node (ADR-180); skipping duplicate Modeler invocation.",
                        len(variants),
                    )

            if not variants:
                # Invoke variant generation gracefully supporting single-arg monkey patches and adaptive turnover pruning (ADR-127)
                curr_to = float(best_metrics.get("turnover", 0.0) or 0.0)
                curr_sh = float(best_metrics.get("sharpe", 0.0) or 0.0)
                try:
                    variants = self.generate_optimization_variants(
                        best_cand.expression,
                        curr_failing_checks,
                        curr_rejections,
                        observed_turnover=curr_to,
                        observed_sharpe=curr_sh,
                        candidate=best_cand,
                        simulation=best_sim,
                        evaluation=best_eval,
                        hypothesis=hypothesis,
                        packet=packet,
                        policy=eval_policy,
                    )
                except TypeError:
                    try:
                        variants = self.generate_optimization_variants(
                            best_cand.expression,
                            curr_failing_checks,
                            curr_rejections,
                            observed_turnover=curr_to,
                            observed_sharpe=curr_sh,
                        )
                    except TypeError:
                        variants = self.generate_optimization_variants(
                            best_cand.expression
                        )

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
            batch_size = (
                parallel_workers
                if parallel_workers is not None
                else getattr(app_settings, "optimizer_parallel_simulations", 4)
            )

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
                prepared_variants: list[
                    tuple[int, str, AlphaCandidate, dict[str, Any], SimulationRequest]
                ] = []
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
                        for r in (
                            getattr(initial_evaluation, "rejection_reasons", []) or []
                        )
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

                    # DECAY COHERENCE GATE: Inherit parent decay setting if specified,
                    # avoiding double-decay lag only when decay is unspecified.
                    parent_decay = None
                    if base_settings and "decay" in base_settings:
                        parent_decay = base_settings["decay"]
                    elif (
                        initial_simulation.settings
                        and "decay" in initial_simulation.settings
                    ):
                        parent_decay = initial_simulation.settings["decay"]

                    if parent_decay is not None:
                        req_settings["decay"] = str(parent_decay)
                    else:
                        ast_smoothing = _find_smoothing_call(var_expr)
                        if ast_smoothing is not None:
                            req_settings["decay"] = "0"
                        elif (
                            "decay" not in req_settings
                            or str(req_settings["decay"]) == "0"
                        ):
                            req_settings["decay"] = "4"

                    req = SimulationRequest(
                        operation_key=f"sim-opt-{run_id}-{iteration_id}-{var_cand_id}",
                        candidate_id=var_cand_id,
                        expression=var_expr,
                        settings=req_settings,
                    )
                    prepared_variants.append(
                        (var_idx, var_expr, var_cand, req_settings, req)
                    )

                # 2. Chunk into parallel simulation batches respecting max_simulations and deadline
                early_exit_triggered = False
                var_ptr = 0

                while var_ptr < len(prepared_variants):
                    if deadline_reached():
                        deadline_exceeded = True
                        termination_reason = "DEADLINE_EXCEEDED"
                        variants_skipped += len(prepared_variants) - var_ptr
                        break
                    if (
                        max_simulations is not None
                        and simulations_run >= max_simulations
                    ):
                        break

                    remaining_quota = (
                        max_simulations - simulations_run
                        if max_simulations is not None
                        else len(prepared_variants) - var_ptr
                    )
                    curr_batch_size = max(
                        1,
                        min(
                            batch_size,
                            remaining_quota,
                            len(prepared_variants) - var_ptr,
                        ),
                    )
                    batch = prepared_variants[var_ptr : var_ptr + curr_batch_size]
                    var_ptr += curr_batch_size

                    batch_requests = [item[4] for item in batch]
                    batch_sim_results: list[SimulationResult | None] = []

                    # Fast-path: Use browser.simulate_batch if available and returns list
                    if hasattr(browser, "simulate_batch") and callable(
                        getattr(browser, "simulate_batch")
                    ):
                        try:
                            res = browser.simulate_batch(batch_requests)
                            if isinstance(res, list) and len(res) == len(
                                batch_requests
                            ):
                                simulations_run += len(batch_requests)
                                batch_sim_results = res
                        except Exception as batch_exc:
                            logger.warning(
                                f"[Optimizer] simulate_batch failed, falling back: {batch_exc}"
                            )
                            batch_sim_results = []

                    if not batch_sim_results:
                        if len(batch) > 1 and batch_size > 1:
                            with ThreadPoolExecutor(
                                max_workers=min(batch_size, len(batch))
                            ) as executor:

                                def _run_single(
                                    r: SimulationRequest,
                                ) -> SimulationResult | None:
                                    if deadline_reached():
                                        return None
                                    try:
                                        sim_res: SimulationResult | None = (
                                            browser.simulate(r)
                                        )
                                        return sim_res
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

                                futures = [
                                    executor.submit(_run_single, r)
                                    for r in batch_requests
                                ]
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
                                    variants_skipped += len(batch_requests) - len(
                                        batch_sim_results
                                    )
                                    break
                                if (
                                    max_simulations is not None
                                    and simulations_run >= max_simulations
                                ):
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
                    for (
                        var_idx,
                        var_expr,
                        var_cand,
                        req_settings,
                        req,
                    ), sim_res in zip(batch, batch_sim_results):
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
                        elif is_variant_passed and var_score >= (
                            step_best_score * (1.0 + self.min_improvement)
                        ):
                            variant_improved = True
                        elif (
                            is_base_unpassed
                            and not is_variant_passed
                            and var_score
                            >= (step_best_score * (1.0 + self.min_improvement))
                        ):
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
                            if variant_obs is not None and hasattr(
                                variant_obs, "update"
                            ):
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
                                            "returns": var_metrics.get("returns", 0.0),
                                            "turnover": var_metrics.get(
                                                "turnover", 0.0
                                            ),
                                            "margin": var_metrics.get("margin", 0.0),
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
                                verdict_str = (
                                    "PASSED" if eval_res.passed else "REJECTED"
                                )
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
                                getattr(
                                    app_settings,
                                    "optimizer_elite_fast_track_enabled",
                                    True,
                                )
                                and eval_res.passed
                                and float(var_metrics.get("sharpe", 0.0) or 0.0)
                                >= getattr(
                                    app_settings,
                                    "optimizer_elite_sharpe_threshold",
                                    2.50,
                                )
                                and float(var_metrics.get("fitness", 0.0) or 0.0)
                                >= getattr(
                                    app_settings,
                                    "optimizer_elite_fitness_threshold",
                                    1.30,
                                )
                                and (
                                    float(var_metrics.get("margin", 0.0) or 0.0) * 10000
                                )
                                >= getattr(
                                    app_settings,
                                    "optimizer_elite_margin_bps_threshold",
                                    10.0,
                                )
                            )
                            if is_elite_peak:
                                logger.info(
                                    f"[Optimizer] Elite peak reached by variant {var_cand_id}: "
                                    f"Sharpe={var_metrics.get('sharpe', 0.0):.2f}, Fitness={var_metrics.get('fitness', 0.0):.2f}, "
                                    f"Margin={(var_metrics.get('margin', 0.0) or 0.0) * 10000:.1f} bps. Triggering Fast-Track Early Exit."
                                )
                                termination_reason = "ELITE_PEAK_REACHED"
                                early_exit_triggered = True

                            # ADR-127 / ADR-129: Pass-First Step Early Exit (Stop remaining batches for this step)
                            is_pass_step_exit = bool(
                                getattr(
                                    app_settings,
                                    "optimizer_pass_early_exit_enabled",
                                    True,
                                )
                                and eval_res.passed
                                and float(var_metrics.get("sharpe", 0.0) or 0.0)
                                >= getattr(
                                    app_settings,
                                    "optimizer_pass_early_exit_sharpe",
                                    1.70,
                                )
                                and float(var_metrics.get("fitness", 0.0) or 0.0)
                                >= getattr(
                                    app_settings,
                                    "optimizer_pass_early_exit_fitness",
                                    1.00,
                                )
                                and (
                                    float(var_metrics.get("margin", 0.0) or 0.0) * 10000
                                )
                                >= getattr(
                                    app_settings,
                                    "optimizer_pass_early_exit_margin_bps",
                                    5.0,
                                )
                            )
                            if is_pass_step_exit:
                                logger.info(
                                    f"[Optimizer] Step {step} reached pass early exit hurdle with variant {var_cand_id}: "
                                    f"Sharpe={var_metrics.get('sharpe', 0.0):.2f}, Fitness={var_metrics.get('fitness', 0.0):.2f}, "
                                    f"Margin={(var_metrics.get('margin', 0.0) or 0.0) * 10000:.1f} bps. Terminating remaining batches for this step."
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
                            logger.debug(
                                "Suppressed exception in optimize()", exc_info=True
                            )
                            pass
                else:
                    # ADR-186: Do NOT early-stop at Step 1 if the only evaluated variants were inherited initial_variants!
                    # Initial variants are pre-existing siblings from the previous batch; if they do not beat the champion,
                    # the champion must NOT be abandoned—we must proceed to active parametric and structural mutation.
                    used_inherited_only = bool(step == 1 and initial_variants)
                    if used_inherited_only and step < self.max_steps:
                        logger.info(
                            f"[Optimizer] Step {step}: Inherited variants did not improve baseline score {best_score:.4f}. "
                            f"Continuing to active optimization sweep (ADR-186)."
                        )
                        if step_obs is not None and hasattr(step_obs, "update"):
                            try:
                                step_obs.update(
                                    output={
                                        "status": "INHERITED_VARIANTS_UNIMPROVED",
                                        "improved": False,
                                        "best_score": best_score,
                                    }
                                )
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in optimize()", exc_info=True
                                )
                                pass
                        continue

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
                            logger.debug(
                                "Suppressed exception in optimize()", exc_info=True
                            )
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
