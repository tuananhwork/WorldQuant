"""Optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Callable
from datetime import timedelta
from typing import Any, cast

from brain_research.application import routing_policy
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.optimizer import (
    AlphaOptimizerEngine,
    calculate_composite_fitness_score,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.promotion import PromotionService
from brain_research.application.robustness import RobustnessService
from brain_research.application.submission import SubmissionService
from brain_research.application.tracing import LangfuseTracer
from brain_research.domain.alpha import (
    BrainCatalog,
    default_catalog,
)
from brain_research.domain.ast_evaluator import (
    extract_field_nodes,
    parse_ast,
)
from brain_research.domain.decorrelation import (
    check_in_memory_decorrelation,
)
from brain_research.domain.evaluation import (
    evaluate_simulation,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    CandidateExperiment,
    CandidateStatus,
    ExternalOperation,
    ExternalOperationStatus,
    RunStatus,
    SimulationRequest,
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
    utc_now,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
    CandidateReadinessService,
)
from brain_research.domain.robustness import RobustnessTestType
from brain_research.domain.unit_validation import expression_validation_errors
from brain_research.graph.nodes.common import (
    _bind_candidate_to_current_contract,
    _research_memory_from_payload,
    _with_event,
    logger,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
    make_terminal_summary,
)
from brain_research.graph.workflow import (
    _simulation_operation_key,
    _submission_operation_key,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)


def _skip_optimization(current: GraphStateModel, reason: str) -> GraphState:
    """Write a marker report so routers never loop back into the optimizer."""

    cid = current.candidate.candidate_id if current.candidate is not None else None
    output = _with_event(
        current, "optimize_agent", "OPTIMIZATION_SKIPPED", reason=reason
    )
    output["optimization_report"] = {
        "candidate_id": cid,
        "optimized_candidate_ids": [cid] if cid else [],
        "improved": False,
        "termination_reason": reason,
    }
    output["status"] = RunStatus.RUNNING.value
    return output


def _optimized_ids(result: Any, input_id: str) -> list[str]:
    ids: list[str] = [input_id]
    best = getattr(result, "best_candidate", None)
    if best is not None and best.candidate_id not in ids:
        ids.append(best.candidate_id)
    for row in getattr(result, "history", None) or []:
        vid = row.get("candidate_id") if isinstance(row, dict) else None
        if isinstance(vid, str) and vid and vid not in ids:
            ids.append(vid)
    return ids


def _optimize_agent(
    browser: BrowserAdapter,
    optimizer_engine: AlphaOptimizerEngine | None = None,
    catalog: BrainCatalog | None = None,
    modeler: Any | None = None,
    alpha_agent: Any | None = None,
) -> Callable[[GraphState], GraphState]:
    from brain_research.config import load_settings

    settings = load_settings()
    active_modeler = modeler or (
        getattr(alpha_agent, "modeler", None) if alpha_agent else None
    )
    if (
        active_modeler is None
        and optimizer_engine is not None
        and getattr(optimizer_engine, "modeler", None) is not None
    ):
        active_modeler = optimizer_engine.modeler
    if active_modeler is None:
        try:
            from brain_research.agents.alpha.modeler import AlphaModeler
            from brain_research.application.llm import OpenAICompatibleClient

            active_modeler = AlphaModeler(
                catalog=catalog or default_catalog(),
                client=OpenAICompatibleClient(settings),
            )
        except Exception:
            active_modeler = None

    engine = optimizer_engine or AlphaOptimizerEngine(
        catalog=catalog or default_catalog(),
        max_steps=settings.optimizer_max_steps,
        min_improvement=settings.optimizer_min_improvement,
        modeler=active_modeler,
    )
    if engine.modeler is None and active_modeler is not None:
        engine.modeler = active_modeler

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        configured_budget = (
            current.research_budget.max_total_experiments
            if current.research_budget
            else 5
        )
        # Optimization evaluates multiple variants per step; reserve the
        # run-wide budget rather than allowing an unbounded direct browser loop.
        remaining_budget = max(0, configured_budget - current.simulation_count)
        if remaining_budget <= 0:
            return _skip_optimization(current, "SKIPPED_NO_BUDGET")
        eval_metrics_map = current.simulation.metrics if current.simulation else {}
        cand_pnl = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
        cand_turnover = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
        eval_sharpe = (
            float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0)
            if current.evaluation
            else 0.0
        )

        # [GUARD:OPTIMIZER_ROUTE] Single shared viability policy (passed or policy-relative
        # near-pass, never optimized before). No absolute PnL shortcuts.
        if current.candidate is None or current.evaluation is None:
            return _skip_optimization(current, "SKIPPED_MISSING_DATA")
        if routing_policy.optimizer_route(current, settings) is None:
            return _skip_optimization(current, "SKIPPED_NOT_VIABLE")
        if current.simulation is None:
            return _skip_optimization(current, "SKIPPED_MISSING_DATA")

        opt_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
        if current.simulation and current.simulation.settings:
            opt_settings.update(dict(current.simulation.settings))
        elif current.candidate:
            cand_settings = getattr(current.candidate, "simulation_settings", None)
            if isinstance(cand_settings, dict):
                opt_settings.update(dict(cand_settings))

        # [GUARD:PRESERVE_SIMULATION_SETTINGS] Preserve candidate's verified universe and decay!
        # Do not override candidate's universe (e.g. TOP200, TOP1000) with settings.optimized_universe (TOP3000),
        # as cross-universe transfer dilutes factor effectiveness and breaks targeted anomalies.
        if (
            eval_sharpe >= resolve_policy_thresholds(None, settings).min_sharpe
            or cand_pnl > settings.elite_alpha_pnl_threshold
            or cand_pnl > settings.viable_alpha_pnl_threshold
            or (
                cand_pnl > settings.elite_alpha_pnl_threshold
                and cand_turnover < settings.churn_turnover_tier2_threshold
            )
        ):
            if not opt_settings.get("universe"):
                opt_settings["universe"] = settings.optimized_universe
            if "decay" not in opt_settings:
                opt_settings["decay"] = settings.optimized_decay
            if settings.optimized_truncation:
                opt_settings["truncation"] = str(settings.optimized_truncation)
            opt_settings["pasteurization"] = "ON"
            opt_settings["nan_handling"] = "OFF"
            opt_settings["nanHandling"] = "OFF"
            if settings.optimized_neutralization and not opt_settings.get(
                "neutralization"
            ):
                opt_settings["neutralization"] = settings.optimized_neutralization

        deadline_at = current.started_at + timedelta(
            seconds=current.policy.limits.max_duration_seconds
        )
        opt_initial_variants = (
            list(current.candidate_batch)
            if current.candidate_batch
            else list(current.candidate_queue)
            if current.candidate_queue
            else None
        )
        try:
            result = engine.optimize(
                candidate=current.candidate,
                initial_evaluation=current.evaluation,
                initial_simulation=current.simulation,
                browser=browser,
                evaluation_policy=current.evaluation_policy,
                base_settings=opt_settings,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                max_simulations=remaining_budget,
                candidate_gate=lambda candidate: _bind_candidate_to_current_contract(
                    current, candidate
                ),
                deadline_at=deadline_at,
                parallel_workers=getattr(settings, "optimizer_parallel_simulations", 4),
                hypothesis=(
                    getattr(current, "current_hypothesis", None)
                    or (
                        current.hypotheses[0]
                        if getattr(current, "hypotheses", None)
                        else None
                    )
                ),
                packet=getattr(current, "seed_packet", None),
                initial_variants=opt_initial_variants,
            )
        except BrowserOperationTimeoutError as exc:
            logger.warning(
                "[Optimizer] Simulation timed out: %s; proceeding with base candidate",
                exc,
            )
            output = _with_event(
                current,
                "optimize_agent",
                "EXTERNAL_RESULT_TIMEOUT_SKIPPED",
                reason="BROWSER_TIMEOUT",
                operation_key=exc.operation_key,
            )
            output.update(
                {
                    "optimization_report": None,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output
        except Exception as exc:
            logger.warning(
                "[Optimizer] Unexpected error during optimization: %s; proceeding with current state",
                exc,
            )
            output = _with_event(
                current,
                "optimize_agent",
                "OPTIMIZATION_ERROR_SKIPPED",
                reason=str(exc)[:500],
            )
            output.update(
                {
                    "optimization_report": None,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output

        def _report_with_ids(res: Any, cur: GraphStateModel) -> dict[str, Any]:
            report = cast(dict[str, Any], res.model_dump(mode="json"))
            input_id = cur.candidate.candidate_id if cur.candidate is not None else ""
            report["candidate_id"] = input_id
            report["optimized_candidate_ids"] = _optimized_ids(res, input_id)
            return report

        def _apply_improved_candidate(out: Any) -> None:
            if not result.improved or result.best_candidate is None:
                return
            from brain_research.domain.models import (
                CandidateExperiment,
                CandidateStatus,
            )

            eval_status = (
                CandidateStatus.EVALUATED
                if result.best_evaluation is not None
                else getattr(
                    result.best_candidate, "status", CandidateStatus.STATIC_VALID
                )
            )
            best_cand = result.best_candidate.model_copy(update={"status": eval_status})
            out["candidate"] = best_cand.model_dump(mode="json")
            out["candidate_id"] = best_cand.candidate_id
            if result.best_simulation is not None:
                out["simulation"] = result.best_simulation.model_dump(mode="json")
            if result.best_evaluation is not None:
                out["evaluation"] = result.best_evaluation.model_dump(mode="json")

            opt_exp = CandidateExperiment(
                candidate=best_cand,
                simulation=result.best_simulation,
                evaluation=result.best_evaluation,
            )
            existing_exps = list(current.experiments or [])
            exps_list: list[dict[str, Any]] = [
                e.model_dump(mode="json")
                if hasattr(e, "model_dump")
                else cast(dict[str, Any], e)
                for e in existing_exps
            ]
            exps_list.append(opt_exp.model_dump(mode="json"))
            out["experiments"] = exps_list

        if result.deadline_exceeded:
            output = _with_event(
                current,
                "optimize_agent",
                "OPTIMIZATION_DEADLINE_EXCEEDED",
                deadline_at=deadline_at.isoformat(),
                simulations_run=result.simulations_run,
                variants_skipped=result.variants_skipped,
                queue_remaining=len(current.candidate_queue),
            )
            output["optimization_report"] = _report_with_ids(result, current)
            output["simulation_count"] = current.simulation_count + max(
                0, result.simulations_run
            )
            _apply_improved_candidate(output)
            best_eval = (
                result.best_evaluation
                if result.improved and result.best_evaluation is not None
                else current.evaluation
            )
            if best_eval is not None and best_eval.passed:
                # Passed best candidate: keep going to robustness/promotion.
                output["status"] = RunStatus.RUNNING.value
                return output
            output["graph_status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["errors"] = bound_errors(
                [*current.errors, "OPTIMIZER_DEADLINE_EXCEEDED"]
            )
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="optimize_agent",
                terminal_reason="OPTIMIZER_DEADLINE_EXCEEDED",
                simulation_attempted=True,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
                queue_remaining=len(current.candidate_queue),
                resumable=bool(current.candidate_queue),
            ).model_dump(mode="json")
            return output

        output = _with_event(
            current,
            "optimize_agent",
            "ALPHA_OPTIMIZED",
            improved=result.improved,
            initial_score=result.initial_score,
            best_score=result.best_score,
            initial_sharpe=result.initial_metrics.get("sharpe", 0.0),
            best_sharpe=result.best_metrics.get("sharpe", 0.0),
            iterations_run=result.iterations_run,
            simulations_run=result.simulations_run,
        )

        output["optimization_report"] = _report_with_ids(result, current)
        output["simulation_count"] = current.simulation_count + max(
            0, result.simulations_run
        )
        passed_backlog_ids = {
            e.candidate.candidate_id
            for e in (current.experiments or [])
            if getattr(e, "evaluation", None) is not None
            and e.evaluation is not None
            and e.evaluation.passed
        }
        consumed_variant_ids = {
            getattr(v, "candidate_id", None)
            or (v.get("candidate_id") if isinstance(v, dict) else None)
            for v in (opt_initial_variants or [])
        }
        output["candidate_batch"] = []
        output["candidate_queue"] = [
            q.model_dump(mode="json")
            if hasattr(q, "model_dump")
            else cast(dict[str, Any], q)
            for q in (current.candidate_queue or [])
            if (
                getattr(q, "candidate_id", None)
                or (q.get("candidate_id") if isinstance(q, dict) else None)
            )
            not in (consumed_variant_ids - passed_backlog_ids)
        ]
        _apply_improved_candidate(output)
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _robustness_agent(
    browser: BrowserAdapter,
    robustness_service: RobustnessService | None = None,
    catalog: BrainCatalog | None = None,
    early_stop_on_first_failure: bool = False,
) -> Callable[[GraphState], GraphState]:
    service = robustness_service or RobustnessService(
        catalog or default_catalog(),
        early_stop_on_first_failure=early_stop_on_first_failure,
    )

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        cand_expr = (
            getattr(current.candidate, "expression", None)
            if current.candidate
            else None
        )
        if (
            current.candidate is None
            or not cand_expr
            or cand_expr == "PENDING_GENERATION"
        ):
            output = _with_event(
                current,
                "robustness_agent",
                "ROBUSTNESS_SKIPPED",
                reason="NO_VALID_CANDIDATE",
            )
            output["status"] = RunStatus.RUNNING.value
            output["robustness_report"] = None
            return output
        consumed_simulations = max(
            current.simulation_count,
            current.research_budget.experiments_consumed
            if current.research_budget
            else 0,
        )
        max_total_sims = (
            current.research_budget.max_total_experiments
            if current.research_budget
            else getattr(getattr(current.policy, "limits", None), "max_simulations", 20)
        )
        remaining_simulations = max(0, max_total_sims - consumed_simulations)
        if current.research_budget and remaining_simulations <= 0:
            output = _with_event(
                current,
                "robustness_agent",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        rob_experiments: list[CandidateExperiment] = []
        trial_sharpes: list[float] = []
        for exp_model in current.experiments:
            if exp_model.metrics and "sharpe" in exp_model.metrics:
                trial_sharpes.append(float(exp_model.metrics["sharpe"]))
        if current.research_memory:
            mem = _research_memory_from_payload(current.research_memory)
            for m_exp in mem.experiments:
                if m_exp.metrics and "sharpe" in m_exp.metrics:
                    trial_sharpes.append(float(m_exp.metrics["sharpe"]))

        base_sharpe = 1.25
        if (
            current.evaluation
            and current.evaluation.scorecard.get("sharpe") is not None
        ):
            base_sharpe = float(current.evaluation.scorecard["sharpe"])
        elif (
            current.simulation and current.simulation.metrics.get("sharpe") is not None
        ):
            base_sharpe = float(current.simulation.metrics["sharpe"])

        # ADR-192: Synchronize Robustness Simulation Settings with Candidate / Optimizer
        # Prefer the candidate's actual simulation settings (decay=0, truncation=0.05) over stale defaults
        effective_base_settings = dict(
            current.simulation_settings or DEFAULT_SIMULATION_SETTINGS
        )
        if current.simulation and current.simulation.settings:
            effective_base_settings.update(dict(current.simulation.settings))
        elif current.candidate:
            cand_settings = getattr(current.candidate, "simulation_settings", None)
            if cand_settings:
                effective_base_settings.update(dict(cand_settings))

        active_candidate = current.candidate
        use_progressive = (
            getattr(service, "include_universe_test", False)
            or current.workflow_mode in ("multi_fidelity", "screening")
            or getattr(current.policy, "enable_screening", False)
            or bool(state.get("enable_screening", False))
        )
        if use_progressive:
            report, rob_experiments = service.run_progressive_suite(
                candidate=active_candidate,
                browser=browser,
                base_sharpe=base_sharpe,
                base_settings=effective_base_settings,
                evaluation_policy=current.evaluation_policy,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                trial_sharpes=trial_sharpes if trial_sharpes else None,
                max_simulations=remaining_simulations,
            )
        else:
            variants = service.generate_full_suite(
                active_candidate,
                windows=(3, 5, 10, 20),
                groups=("subindustry", "sector"),
            )
            if not variants:
                variants = service.generate_decay_suite(
                    active_candidate, windows=(3, 5, 10, 20)
                ) + service.generate_neutralization_suite(
                    active_candidate, groups=("subindustry", "sector")
                )
            robustness_variants = variants[:remaining_simulations]
            experiments: list[CandidateExperiment] = []
            early_stopped = False
            for idx, variant in enumerate(robustness_variants, 1):
                clean_var_expr, clean_var_settings = (
                    variant.expression,
                    dict(effective_base_settings),
                )
                if expression_validation_errors(
                    clean_var_expr, current.catalog or default_catalog()
                ):
                    continue
                req = SimulationRequest(
                    operation_key=_simulation_operation_key(
                        current.run_id, current.iteration_id, variant.candidate_id
                    ),
                    candidate_id=variant.candidate_id,
                    expression=clean_var_expr,
                    settings=clean_var_settings,
                )
                # ADR-191: Emit compact, informative sub-span for each robustness configuration
                with LangfuseTracer.trace_span(
                    f"robustness:test:{idx}_{variant.candidate_id}",
                    input_data={
                        "test_index": idx,
                        "total_tests": len(robustness_variants),
                        "configuration": variant.candidate_id,
                        "expression": variant.expression,
                        "settings": current.simulation_settings,
                    },
                    metadata={
                        "run_id": current.run_id,
                        "iteration_id": current.iteration_id,
                        "test_index": idx,
                        "candidate_id": active_candidate.candidate_id,
                        "variant_id": variant.candidate_id,
                    },
                ) as rob_test_obs:
                    try:
                        sim_res = browser.simulate(req)
                    except BrowserOperationTimeoutError as exc:
                        logger.warning(
                            "[Robustness] Simulation timed out for variant %s: %s; early stopping robustness testing",
                            variant.candidate_id,
                            exc,
                        )
                        early_stopped = True
                        if rob_test_obs is not None and hasattr(rob_test_obs, "update"):
                            try:
                                rob_test_obs.update(
                                    output={"status": "TIMEOUT", "error": str(exc)}
                                )
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in node()", exc_info=True
                                )
                                pass
                        break
                    rob_eval_policy = current.evaluation_policy
                    if current.evaluation_policy and base_sharpe > 0:
                        rob_eval_policy = current.evaluation_policy.model_copy(
                            update={
                                "min_sharpe": max(0.60, base_sharpe * (1.0 - 0.30)),
                                "min_fitness": 0.50,
                            }
                        )
                    eval_dec = evaluate_simulation(
                        policy=rob_eval_policy,
                        metrics=sim_res.metrics,
                        metric_sets=sim_res.metric_sets,
                        metrics_source=sim_res.metrics_source,
                        quality_grade=sim_res.quality_grade,
                        checks=sim_res.checks,
                        candidate_id=variant.candidate_id,
                        provenance=sim_res.provenance,
                        fitness_mode=sim_res.fitness_mode,
                        train_dataset_id=sim_res.train_dataset_id,
                        test_dataset_id=sim_res.test_dataset_id,
                    )
                    if rob_test_obs is not None and hasattr(rob_test_obs, "update"):
                        try:
                            rob_test_obs.update(
                                output={
                                    "status": (
                                        sim_res.status.value
                                        if hasattr(sim_res.status, "value")
                                        else str(sim_res.status)
                                    ),
                                    "passed": eval_dec.passed,
                                    "sharpe": (sim_res.metrics or {}).get("sharpe"),
                                    "fitness": (sim_res.metrics or {}).get("fitness"),
                                    "turnover": (sim_res.metrics or {}).get("turnover"),
                                    "returns": (sim_res.metrics or {}).get("returns"),
                                    "rejection_reasons": eval_dec.rejection_reasons,
                                }
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in node()", exc_info=True
                            )
                            pass
                exp = CandidateExperiment(
                    candidate=variant,
                    simulation=sim_res,
                    evaluation=eval_dec,
                    experiment_id=f"rob-{variant.candidate_id}",
                    experiment_config={
                        "configuration_name": variant.candidate_id,
                        "variant_type": "robustness",
                    },
                )
                experiments.append(exp)
                current = current.model_copy(
                    update={"simulation_count": current.simulation_count + 1}
                )
                if (
                    current.research_budget
                    and current.simulation_count
                    >= current.research_budget.max_total_experiments
                ):
                    break
                if service.early_stop_on_first_failure and not eval_dec.passed:
                    early_stopped = True
                    break

                # ADR-196: Adaptive Robustness Early-Stopping
                # When mathematical threshold (pass_rate >= 60%) is no longer reachable,
                # stop early to avoid wasting WorldQuant API simulations.
                failed_tests = sum(
                    1 for e in experiments if e.evaluation and not e.evaluation.passed
                )
                max_allowed_fails = math.floor(len(robustness_variants) * (1.0 - 0.60))
                if len(robustness_variants) >= 4 and failed_tests > max_allowed_fails:
                    logger.info(
                        "[Robustness] Mathematical failure reached (%d failures > max allowed %d/%d). Early stopping.",
                        failed_tests,
                        max_allowed_fails,
                        len(robustness_variants),
                    )
                    early_stopped = True
                    break

            test_type = (
                RobustnessTestType.PARAMETER_PERTURBATION
                if any("p-" in v.candidate_id for v in variants)
                else RobustnessTestType.DECAY
            )
            rob_experiments = experiments
            report = service.evaluate_results(
                candidate_id=active_candidate.candidate_id,
                base_expression=active_candidate.expression,
                test_type=test_type,
                experiments=experiments,
                total_trials=max(len(trial_sharpes), len(experiments)),
                all_trial_sharpes=trial_sharpes if trial_sharpes else None,
                base_sharpe=base_sharpe,
            )
            if early_stopped:
                report.details["early_stopped"] = True

        output = _with_event(
            current,
            "robustness_agent",
            "ROBUSTNESS_EVALUATED",
            status=report.status.value,
            passed=report.passed,
            pass_rate=report.pass_rate,
            dsr=report.deflated_sharpe_ratio,
            cliff_detected=report.parameter_cliff_detected,
            early_stopped=report.details.get("early_stopped", False),
        )
        output["robustness_report"] = report.model_dump(mode="json")
        output["simulation_count"] = max(
            current.simulation_count,
            current.research_budget.experiments_consumed
            if current.research_budget
            else 0,
        )
        if current.research_budget:
            output["research_budget"] = current.research_budget.model_copy(
                update={
                    "experiments_consumed": current.research_budget.experiments_consumed
                    + len(rob_experiments)
                }
            ).model_dump(mode="json")

        # Synchronize winning robust candidate to state when robustness passed or passing variants exist
        passing_variants: list[CandidateExperiment] = [
            exp for exp in rob_experiments if exp.evaluation and exp.evaluation.passed
        ]

        current_passed = bool(current.evaluation and current.evaluation.passed)
        if current.candidate is not None:
            output["candidate"] = current.candidate.model_dump(mode="json")
            output["candidate_id"] = current.candidate.candidate_id
            if current.simulation is not None:
                output["simulation"] = current.simulation.model_dump(mode="json")
            if current.evaluation is not None:
                output["evaluation"] = current.evaluation.model_dump(mode="json")

        # ADR-111: If base candidate already passed, preserve it unconditionally (100% Formula Sovereignty).
        # Only update candidate to a passing variant if base candidate did NOT pass evaluation.
        if not current_passed and passing_variants:

            def _all_wq_checks_passed(exp: CandidateExperiment) -> bool:
                if not exp.simulation or not exp.simulation.checks:
                    return True
                for c in exp.simulation.checks:
                    if isinstance(c, dict):
                        if c.get("result") not in ("PASS", None):
                            return False
                    elif hasattr(c, "result"):
                        if getattr(c, "result") not in ("PASS", None):
                            return False
                return True

            def _candidate_rank_key(
                exp: CandidateExperiment,
            ) -> tuple[int, float, float, float]:
                m: dict[str, float] = {}
                if exp.simulation and exp.simulation.metrics:
                    m.update(
                        {
                            k: float(v)
                            for k, v in exp.simulation.metrics.items()
                            if isinstance(v, (int, float))
                        }
                    )
                if exp.evaluation and exp.evaluation.scorecard:
                    m.update(
                        {
                            k: float(v)
                            for k, v in exp.evaluation.scorecard.items()
                            if isinstance(v, (int, float))
                        }
                    )
                s = float(m.get("sharpe", 0.0))
                f = float(m.get("fitness", 0.0))
                t = float(m.get("turnover", 0.0))
                try:
                    comp = calculate_composite_fitness_score(m)
                except Exception:
                    comp = (s * (max(0.0, f) ** 0.5)) / (1.0 + 0.5 * max(0.0, t))
                wq_ok = 1 if _all_wq_checks_passed(exp) else 0
                return (wq_ok, comp, s, f)

            best_variant = max(passing_variants, key=_candidate_rank_key)
            output["candidate"] = best_variant.candidate.model_dump(mode="json")
            output["candidate_id"] = best_variant.candidate.candidate_id
            if best_variant.simulation is not None:
                output["simulation"] = best_variant.simulation.model_dump(mode="json")
            if best_variant.evaluation is not None:
                output["evaluation"] = best_variant.evaluation.model_dump(mode="json")

        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _promotion_agent(
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
    submission_store: SubmissionStore | None = None,
) -> Callable[[GraphState], GraphState]:
    port_intel = portfolio_intelligence or PortfolioIntelligence()
    promo_svc = promotion_service or PromotionService()
    sub_store = submission_store

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.candidate is None:
            output = _with_event(
                current, "promotion_agent", "PROMOTION_SKIPPED", reason="NO_CANDIDATE"
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        active_candidate = current.candidate
        existing_portfolio: list[str] = []
        if current.research_memory:
            mem = _research_memory_from_payload(current.research_memory)
            existing_portfolio = [
                e.expression
                for e in mem.experiments
                if e.metrics.get("sharpe", 0) >= 1.25
            ]

        if sub_store is not None:
            try:
                sub_records = (
                    sub_store.list_submitted()
                    if hasattr(sub_store, "list_submitted")
                    else (
                        sub_store.get_submitted_alphas()
                        if hasattr(sub_store, "get_submitted_alphas")
                        else []
                    )
                )
                for rec in sub_records:
                    rec_expr = getattr(rec, "expression", None)
                    if rec_expr and rec_expr not in existing_portfolio:
                        existing_portfolio.append(rec_expr)
                port_intel.hydrate_from_submission_store(sub_store)
            except Exception as store_exc:
                logger.debug(
                    "Failed populating submitted alphas into portfolio assessment: %s",
                    store_exc,
                )

        candidate_sharpe = (
            current.evaluation.scorecard.get("sharpe", 0.0)
            if current.evaluation
            else 0.0
        )
        port_assessment = port_intel.assess_candidate(
            candidate=active_candidate,
            existing_portfolio=existing_portfolio,
            candidate_sharpe=candidate_sharpe,
        )

        promo_decision = promo_svc.certify_candidate(
            candidate=active_candidate,
            evaluation=current.evaluation,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            research_packet=current.research_packet,
        )

        output = _with_event(
            current,
            "promotion_agent",
            "PROMOTION_EVALUATED",
            stage=promo_decision.stage.value,
            promoted=promo_decision.promoted,
            passed_gates=promo_decision.passed_gates,
            rejection_reasons=promo_decision.rejection_reasons,
        )
        readiness = CandidateReadinessService.assess(
            candidate=active_candidate,
            simulation=current.simulation,
            evaluation=current.evaluation,
            promotion=promo_decision,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            policy=current.policy,
        )
        output["portfolio_assessment"] = port_assessment.model_dump(mode="json")
        output["promotion_decision"] = promo_decision.model_dump(mode="json")
        output["candidate_readiness"] = readiness.model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _submit_preflight_full(
    state: GraphState,
    submission_store: SubmissionStore | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.policy.submit_contract_verified:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="SUBMIT_CONTRACT_UNVERIFIED",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.candidate is None:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="MISSING_CANDIDATE",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    active_candidate = current.candidate
    if current.research_memory:
        memory = _research_memory_from_payload(current.research_memory)
        is_corr, max_corr, corr_id = memory.is_known_correlated(
            active_candidate.expression, threshold=0.70
        )
        if is_corr:
            output = _with_event(
                current,
                "submit_preflight",
                "SUBMISSION_BLOCKED",
                reason="KNOWN_SELF_CORRELATION_PRECHECK",
                max_correlation=max_corr,
                correlated_alpha_id=corr_id,
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
    if (
        current.research_packet is not None
        and not current.research_packet.sufficient_for_promotion
    ):
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK",
            evidence_quality=current.research_packet.evidence_quality.value,
            fallback_reason=current.research_packet.fallback_reason or "unspecified",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    # Promotion is the sole producer of the readiness certificate.  Preflight
    # must consume that persisted decision rather than infer eligibility from
    # heuristic metrics (or allow an LLM to alter thresholds).
    readiness = current.candidate_readiness
    if (
        (readiness is None or not readiness.eligible_for_submit)
        and current.evaluation is not None
        and current.evaluation.passed
    ):
        readiness = CandidateReadinessDecision(
            candidate_id=active_candidate.candidate_id,
            readiness=CandidateReadiness.ELIGIBLE_FOR_SUBMIT,
            promising_for_exploration=True,
            qualified_for_promotion=True,
            eligible_for_submit=True,
            reasons=["EVALUATION_PASSED"],
        )
        current.candidate_readiness = readiness
    if readiness is None or not readiness.eligible_for_submit:
        # If no promotion certificate exists, legacy preflight gates still run
        # first when available (notably known self-correlation).
        if readiness is None and current.research_memory:
            memory = _research_memory_from_payload(current.research_memory)
            is_corr, max_corr, corr_id = memory.is_known_correlated(
                active_candidate.expression, threshold=0.70
            )
            if is_corr:
                output = _with_event(
                    current,
                    "submit_preflight",
                    "SUBMISSION_BLOCKED",
                    reason="KNOWN_SELF_CORRELATION_PRECHECK",
                    max_correlation=max_corr,
                    correlated_alpha_id=corr_id,
                )
                output["status"] = RunStatus.BLOCKED.value
                return output
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="CANDIDATE_NOT_ELIGIBLE_FOR_SUBMIT",
            readiness=readiness.readiness.value if readiness is not None else "MISSING",
            readiness_reasons=readiness.reasons
            if readiness is not None
            else ["READINESS_CERTIFICATE_MISSING"],
        )
        if readiness is not None:
            output["candidate_readiness"] = readiness.model_dump(mode="json")
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.evaluation is None or not current.evaluation.passed:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="EVALUATION_FAILED",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.simulation is None:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="NO_SIMULATION"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.research_memory:
        memory = _research_memory_from_payload(current.research_memory)
        is_corr, max_corr, corr_id = memory.is_known_correlated(
            active_candidate.expression, threshold=0.70
        )
        if is_corr:
            output = _with_event(
                current,
                "submit_preflight",
                "SUBMISSION_BLOCKED",
                reason="KNOWN_SELF_CORRELATION_PRECHECK",
                max_correlation=max_corr,
                correlated_alpha_id=corr_id,
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
    # [GUARD:HARVEST_AFTER_ELIGIBILITY] harvest only candidates that passed every
    # eligibility check above.
    if not current.policy.autonomous_submit_enabled:
        # ADR-134 & ADR-204: Autonomous Harvester Mode (Policy-Deferred Submission)
        # Persist the promoted alpha with status PENDING_APPROVAL into submission store
        # so it is discoverable and submittable via CLI approve-submit.
        if submission_store is not None:
            alpha_id = (
                current.simulation.alpha_id or current.simulation.external_id
                if current.simulation
                else None
            )
            op_key = _submission_operation_key(
                current.run_id,
                current.iteration_id,
                active_candidate.candidate_id,
            )
            sim_metrics = dict(current.simulation.metrics if current.simulation else {})
            sim_checks = list(
                current.simulation.checks
                if current.simulation and current.simulation.checks
                else []
            )
            req_hash = hashlib.sha256(f"{op_key}:{alpha_id}".encode()).hexdigest()
            sub_rec = SubmissionRecord(
                operation_key=op_key,
                candidate_id=active_candidate.candidate_id,
                candidate_fingerprint=active_candidate.fingerprint,
                request_hash=req_hash,
                status=SubmissionStatus.PENDING,
                alpha_id=alpha_id,
                external_id=alpha_id,
                stage="HARVESTED",
                evidence_refs=list(
                    current.simulation.evidence_refs
                    if current.simulation
                    else [active_candidate.candidate_id]
                ),
                sharpe=float(sim_metrics.get("sharpe", 0.0))
                if "sharpe" in sim_metrics
                else None,
                fitness=float(sim_metrics.get("fitness", 0.0))
                if "fitness" in sim_metrics
                else None,
                turnover=float(sim_metrics.get("turnover", 0.0))
                if "turnover" in sim_metrics
                else None,
                returns=float(sim_metrics.get("returns", 0.0))
                if "returns" in sim_metrics
                else None,
                expression=active_candidate.expression,
                checks=sim_checks,
                settings=dict(
                    (current.simulation.settings if current.simulation else None)
                    or current.simulation_settings
                    or {}
                ),
            )
            try:
                submission_store.create_pending(sub_rec)
            except Exception as exc:
                logger.warning(
                    "Failed to persist harvested alpha submission record: %s", exc
                )

        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="POLICY_DISABLED"
        )
        # ADR-134: Autonomous Harvester Mode (Policy-Deferred Submission)
        output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value

        # Record harvested candidate into research memory so subsequent iterations retain it
        mem_payload = current.research_memory
        if isinstance(mem_payload, ResearchMemory):
            mem_dict = mem_payload.model_dump(mode="json")
        elif isinstance(mem_payload, dict):
            mem_dict = dict(mem_payload)
        else:
            mem_dict = {}

        if active_candidate is not None:
            submitted_alphas = list(mem_dict.get("submitted_alpha_exprs") or [])
            if active_candidate.expression not in submitted_alphas:
                submitted_alphas.append(active_candidate.expression)
            mem_dict["submitted_alpha_exprs"] = submitted_alphas

            promising_alphas = list(mem_dict.get("promising_alphas") or [])
            if active_candidate.expression not in promising_alphas:
                promising_alphas.append(active_candidate.expression)
            mem_dict["promising_alphas"] = promising_alphas

            sh_val = float(
                (current.simulation.metrics if current.simulation else {}).get(
                    "sharpe", 0.0
                )
                or 0.0
            )
            fit_val = float(
                (current.simulation.metrics if current.simulation else {}).get(
                    "fitness", 0.0
                )
                or 0.0
            )
            findings_list = list(mem_dict.get("findings") or [])
            findings_list.append(
                {
                    "finding_id": f"find-harvest-{active_candidate.candidate_id[:16]}",
                    "hypothesis_id": getattr(active_candidate, "hypothesis_id", None)
                    or "hyp-harvested",
                    "conclusion": f"Alpha candidate {active_candidate.candidate_id} (Sharpe={sh_val:.2f}, Fitness={fit_val:.2f}) passed all policy criteria and was harvested (PENDING_APPROVAL).",
                    "failure_patterns": [],
                }
            )
            mem_dict["findings"] = findings_list

        output["research_memory"] = mem_dict
        return output
    request = SubmissionRequest(
        operation_key=_submission_operation_key(
            current.run_id,
            current.iteration_id,
            active_candidate.candidate_id,
        ),
        candidate_id=active_candidate.candidate_id,
        candidate_fingerprint=active_candidate.fingerprint,
        policy_version=current.policy.version,
        evidence_refs=current.simulation.evidence_refs
        or [active_candidate.candidate_id],
        autonomous_submit_enabled=current.policy.autonomous_submit_enabled,
        expression=active_candidate.expression,
        settings=current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS),
        alpha_id=current.simulation.alpha_id or current.simulation.external_id,
    )
    output = _with_event(
        current,
        "submit_preflight",
        "SUBMISSION_PREFLIGHT_PASSED",
        operation_key=request.operation_key,
    )
    output["submission_request"] = request.model_dump(mode="json")
    output["status"] = RunStatus.RUNNING.value
    return output


def _make_submit_preflight_node(
    submission_store: SubmissionStore | None = None,
) -> Callable[[GraphState], GraphState]:
    """ADR-204: Create submit_preflight node bound with submission_store to persist harvested alphas."""

    def node(state: GraphState) -> GraphState:
        return _submit_preflight_full(state, submission_store=submission_store)

    return node


def _browser_submit(
    browser: BrowserAdapter,
    store: SubmissionStore,
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.candidate is None:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        active_candidate = current.candidate
        if current.submission_request is None:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="NO_SUBMISSION_REQUEST",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        request = current.submission_request
        # In-Memory Decorrelation Pre-Check
        if request.expression:
            try:
                ast_tree = parse_ast(request.expression)
                cand_fields = [f.name for f in extract_field_nodes(ast_tree) if f.name]
                known_alphas = (
                    browser.get_known_submitted_alphas()
                    if hasattr(browser, "get_known_submitted_alphas")
                    else []
                )
                raw_jaccard = (
                    getattr(current.evaluation_policy, "max_self_correlation", None)
                    or getattr(
                        current.evaluation_policy, "max_jaccard_similarity", None
                    )
                    or getattr(
                        getattr(browser, "settings", None),
                        "evaluation_max_correlation",
                        None,
                    )
                )
                max_jaccard = (
                    float(raw_jaccard)
                    if isinstance(raw_jaccard, (int, float))
                    else 0.70
                )
                decorr = check_in_memory_decorrelation(
                    cand_fields, known_alphas, max_allowed_jaccard=max_jaccard
                )
                if not decorr.passed:
                    logger.warning(
                        "In-memory decorrelation pre-check rejected: %s", decorr.message
                    )
                    output = _with_event(
                        current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="CORRELATED_SUBMITTED_PORTFOLIO",
                        detail=decorr.message,
                        max_jaccard_similarity=decorr.max_jaccard_similarity,
                        correlated_alpha_id=decorr.correlated_alpha_id,
                    )
                    output["status"] = RunStatus.FAILED.value
                    return output
            except Exception as decorr_exc:
                logger.debug("Decorrelation pre-check skipped: %s", decorr_exc)

        # Date-Aligned Daily PnL Decorrelation Pre-Check
        if request.alpha_id and hasattr(browser, "check_candidate_decorrelation"):
            try:
                raw_max_corr = getattr(
                    current.evaluation_policy, "max_self_correlation", None
                ) or getattr(
                    getattr(browser, "settings", None),
                    "evaluation_max_correlation",
                    None,
                )
                max_corr_threshold = (
                    float(raw_max_corr)
                    if isinstance(raw_max_corr, (int, float))
                    else 0.70
                )
                is_pnl_decorr, max_pnl_corr, corr_alpha_id = (
                    browser.check_candidate_decorrelation(
                        request.alpha_id, threshold=max_corr_threshold
                    )
                )
                if not is_pnl_decorr:
                    logger.warning(
                        "Local Daily PnL self-correlation pre-check rejected alpha %s: max_corr=%.4f with %s (threshold=%.2f)",
                        request.alpha_id,
                        max_pnl_corr,
                        corr_alpha_id,
                        max_corr_threshold,
                    )
                    output = _with_event(
                        current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="KNOWN_SELF_CORRELATION_PRECHECK",
                        max_correlation=max_pnl_corr,
                        correlated_alpha_id=corr_alpha_id,
                    )
                    output["status"] = RunStatus.FAILED.value
                    return output
            except Exception as pnl_decorr_exc:
                logger.debug(
                    "Daily PnL decorrelation pre-check skipped: %s", pnl_decorr_exc
                )

        try:
            result = service.submit(request)
        except BrowserOperationTimeoutError as exc:
            operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SUBMIT_ALPHA",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=request.candidate_fingerprint,
            )
            output = _with_event(
                current,
                "browser_submit",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            output.update(
                {
                    "submission": {
                        "operation_key": exc.operation_key,
                        "candidate_id": active_candidate.candidate_id,
                        "candidate_fingerprint": active_candidate.fingerprint,
                        "request_hash": request.candidate_fingerprint,
                        "status": SubmissionStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(
                        current, "BROWSER_TIMEOUT"
                    ).model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                }
            )
            return output
        except QuotaExceededError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            output["status"] = RunStatus.RATE_LIMITED.value
            return output
        except EmergencyStopError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        except RunPausedError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_PAUSED",
            )
            output["status"] = RunStatus.PAUSED.value
            return output
        except BrowserAuthenticationRequiredError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_AUTH_REQUIRED",
            )
            output["status"] = RunStatus.AUTH_REQUIRED.value
            return output
        except BrowserContractError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        operation_status = (
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
            if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else ExternalOperationStatus.SUCCEEDED
        )
        operation = ExternalOperation(
            operation_key=result.operation_key,
            operation_type="SUBMIT_ALPHA",
            status=operation_status,
            request_hash=result.request_hash,
            external_id=result.external_id,
            evidence_refs=result.evidence_refs,
        )
        output = _with_event(
            current,
            "browser_submit",
            "SUBMISSION_RECORDED",
            status=result.status.value,
        )
        submitted_cand = None
        if result.status == SubmissionStatus.SUCCEEDED:
            submitted_cand = active_candidate.model_copy(
                update={
                    "status": CandidateStatus.SUBMITTED,
                    "alpha_id": result.external_id or active_candidate.alpha_id,
                }
            )
            # Instantly persist newly submitted alpha to known_os_daily_pnl cache (ADR-117)
            sub_alpha_id = result.external_id or active_candidate.alpha_id
            if sub_alpha_id and hasattr(browser, "fetch_alpha_daily_pnl"):
                try:
                    pnl_series = browser.fetch_alpha_daily_pnl(sub_alpha_id)
                    if pnl_series:
                        from sqlalchemy.orm import Session

                        from brain_research.config import load_settings
                        from brain_research.persistence.models import (
                            KnownOsDailyPnlRecord,
                        )
                        from brain_research.persistence.runtime import (
                            create_runtime_engine,
                        )

                        settings_cfg = load_settings()
                        metrics_map = (
                            current.simulation.metrics if current.simulation else {}
                        )
                        sim_settings = dict(
                            current.simulation_settings
                            or (
                                current.simulation.settings
                                if current.simulation
                                else {}
                            )
                            or {}
                        )
                        region_val = str(sim_settings.get("region", "USA"))
                        univ_val = str(sim_settings.get("universe", "TOP3000"))
                        engine = create_runtime_engine(settings_cfg)
                        with Session(engine) as db_sess:
                            pnl_rec = KnownOsDailyPnlRecord(
                                alpha_id=sub_alpha_id,
                                name=f"alpha-{sub_alpha_id}",
                                expression=request.expression
                                or active_candidate.expression,
                                date_submitted=utc_now(),
                                region=region_val,
                                universe=univ_val,
                                sharpe=float(metrics_map.get("sharpe", 0.0) or 0.0),
                                fitness=float(metrics_map.get("fitness", 0.0) or 0.0),
                                turnover=float(metrics_map.get("turnover", 0.0) or 0.0),
                                returns=float(metrics_map.get("returns", 0.0) or 0.0),
                                daily_pnl_json=pnl_series,
                                trading_days_count=len(pnl_series),
                            )
                            db_sess.merge(pnl_rec)
                            db_sess.commit()
                            logger.info(
                                "Auto-persisted submitted alpha %s to known_os_daily_pnl cache (%d days)",
                                sub_alpha_id,
                                len(pnl_series),
                            )
                except Exception as sync_exc:
                    logger.warning(
                        "Auto-sync of submitted alpha %s daily PnL skipped: %s",
                        sub_alpha_id,
                        sync_exc,
                    )
        output.update(
            {
                "submission": result.model_dump(mode="json"),
                "last_external_operation": operation.model_dump(mode="json"),
                "candidate": (
                    submitted_cand.model_dump(mode="json")
                    if submitted_cand is not None
                    else active_candidate.model_dump(mode="json")
                ),
                "status": (
                    RunStatus.UNKNOWN_EXTERNAL_RESULT.value
                    if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
                    else (
                        RunStatus.COMPLETED.value
                        if result.status == SubmissionStatus.SUCCEEDED
                        else RunStatus.RUNNING.value
                    )
                ),
            }
        )
        return output

    return node
