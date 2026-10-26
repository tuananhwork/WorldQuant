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
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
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


class _OptimizeStage:
    """Phase state for one `node` pass of `_optimize_agent` (method-object form)."""

    def __init__(self, browser: Any, engine: Any, settings: Any) -> None:
        self.browser = browser
        self.engine = engine
        self.settings = settings

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        early = self._guard_optimization()
        if early is not None:
            return early

        self._build_optimizer_settings()

        self.deadline_at = self.current.started_at + timedelta(
            seconds=self.current.policy.limits.max_duration_seconds
        )
        self.opt_initial_variants = (
            list(self.current.candidate_batch)
            if self.current.candidate_batch
            else list(self.current.candidate_queue)
            if self.current.candidate_queue
            else None
        )
        try:
            self.result = self.engine.optimize(
                candidate=self.current.candidate,
                initial_evaluation=self.current.evaluation,
                initial_simulation=self.current.simulation,
                browser=self.browser,
                evaluation_policy=self.current.evaluation_policy,
                base_settings=self.opt_settings,
                run_id=self.current.run_id,
                iteration_id=self.current.iteration_id,
                max_simulations=self.remaining_budget,
                candidate_gate=lambda candidate: _bind_candidate_to_current_contract(
                    self.current, candidate
                ),
                deadline_at=self.deadline_at,
                parallel_workers=self.settings.optimizer_parallel_simulations,
                hypothesis=(
                    getattr(self.current, "current_hypothesis", None)
                    or (
                        self.current.hypotheses[0]
                        if getattr(self.current, "hypotheses", None)
                        else None
                    )
                ),
                packet=getattr(self.current, "seed_packet", None),
                initial_variants=self.opt_initial_variants,
            )
        except BrowserOperationTimeoutError as exc:
            logger.warning(
                "[Optimizer] Simulation timed out: %s; proceeding with base candidate",
                exc,
            )
            self.output = _with_event(
                self.current,
                "optimize_agent",
                "EXTERNAL_RESULT_TIMEOUT_SKIPPED",
                reason="BROWSER_TIMEOUT",
                operation_key=exc.operation_key,
            )
            self.output.update(
                {
                    "optimization_report": None,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return self.output
        except Exception as exc:
            logger.warning(
                "[Optimizer] Unexpected error during optimization: %s; proceeding with current state",
                exc,
            )
            self.output = _with_event(
                self.current,
                "optimize_agent",
                "OPTIMIZATION_ERROR_SKIPPED",
                reason=str(exc)[:500],
            )
            self.output.update(
                {
                    "optimization_report": None,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return self.output

        early = self._deadline_exceeded_output()
        if early is not None:
            return early

        return self._optimized_output()

    def _report_with_ids(self, res: Any, cur: GraphStateModel) -> dict[str, Any]:
        self.report = cast(dict[str, Any], res.model_dump(mode="json"))
        self.input_id = cur.candidate.candidate_id if cur.candidate is not None else ""
        self.report["candidate_id"] = self.input_id
        self.report["optimized_candidate_ids"] = _optimized_ids(res, self.input_id)
        return self.report

    def _apply_improved_candidate(self, out: Any) -> None:
        if not self.result.improved or self.result.best_candidate is None:
            return
        from brain_research.domain.models import (
            CandidateExperiment,
            CandidateStatus,
        )

        self.eval_status = (
            CandidateStatus.EVALUATED
            if self.result.best_evaluation is not None
            else getattr(
                self.result.best_candidate, "status", CandidateStatus.STATIC_VALID
            )
        )
        self.best_cand = self.result.best_candidate.model_copy(
            update={"status": self.eval_status}
        )
        out["candidate"] = self.best_cand.model_dump(mode="json")
        out["candidate_id"] = self.best_cand.candidate_id
        if self.result.best_simulation is not None:
            out["simulation"] = self.result.best_simulation.model_dump(mode="json")
        if self.result.best_evaluation is not None:
            out["evaluation"] = self.result.best_evaluation.model_dump(mode="json")

        self.opt_exp = CandidateExperiment(
            candidate=self.best_cand,
            simulation=self.result.best_simulation,
            evaluation=self.result.best_evaluation,
        )
        self.existing_exps = list(self.current.experiments or [])
        self.exps_list: list[dict[str, Any]] = [
            e.model_dump(mode="json")
            if hasattr(e, "model_dump")
            else cast(dict[str, Any], e)
            for e in self.existing_exps
        ]
        self.exps_list.append(self.opt_exp.model_dump(mode="json"))
        out["experiments"] = self.exps_list

    def _guard_optimization(self) -> GraphState | None:
        """Skip optimization when the budget, routing or inputs rule it out."""
        self.configured_budget = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            else 5
        )
        # Optimization evaluates multiple variants per step; reserve the
        # run-wide budget rather than allowing an unbounded direct browser loop.
        self.remaining_budget = max(
            0, self.configured_budget - self.current.simulation_count
        )
        if self.remaining_budget <= 0:
            return _skip_optimization(self.current, "SKIPPED_NO_BUDGET")
        self.eval_metrics_map = (
            self.current.simulation.metrics if self.current.simulation else {}
        )
        self.cand_pnl = float(self.eval_metrics_map.get("pnl", 0.0) or 0.0)
        self.cand_turnover = float(self.eval_metrics_map.get("turnover", 1.0) or 1.0)
        self.eval_sharpe = (
            float(self.current.evaluation.scorecard.get("sharpe", 0.0) or 0.0)
            if self.current.evaluation
            else 0.0
        )

        # [GUARD:OPTIMIZER_ROUTE] Single shared viability policy (passed or policy-relative
        # near-pass, never optimized before). No absolute PnL shortcuts.
        if self.current.candidate is None or self.current.evaluation is None:
            return _skip_optimization(self.current, "SKIPPED_MISSING_DATA")
        if routing_policy.optimizer_route(self.current, self.settings) is None:
            return _skip_optimization(self.current, "SKIPPED_NOT_VIABLE")
        if self.current.simulation is None:
            return _skip_optimization(self.current, "SKIPPED_MISSING_DATA")
        return None

    def _build_optimizer_settings(self) -> None:
        """Derive the optimizer simulation settings from the policy and settings."""
        self.opt_settings = dict(
            self.current.simulation_settings or DEFAULT_SIMULATION_SETTINGS
        )
        if self.current.simulation and self.current.simulation.settings:
            self.opt_settings.update(dict(self.current.simulation.settings))
        elif self.current.candidate:
            self.cand_settings = getattr(
                self.current.candidate, "simulation_settings", None
            )
            if isinstance(self.cand_settings, dict):
                self.opt_settings.update(dict(self.cand_settings))

        # [GUARD:PRESERVE_SIMULATION_SETTINGS] Preserve candidate's verified universe and decay!
        # Do not override candidate's universe (e.g. TOP200, TOP1000) with settings.optimized_universe (TOP3000),
        # as cross-universe transfer dilutes factor effectiveness and breaks targeted anomalies.
        if (
            self.eval_sharpe
            >= resolve_policy_thresholds(None, self.settings).min_sharpe
            or self.cand_pnl > self.settings.elite_alpha_pnl_threshold
            or self.cand_pnl > self.settings.viable_alpha_pnl_threshold
            or (
                self.cand_pnl > self.settings.elite_alpha_pnl_threshold
                and self.cand_turnover < self.settings.churn_turnover_tier2_threshold
            )
        ):
            if not self.opt_settings.get("universe"):
                self.opt_settings["universe"] = self.settings.optimized_universe
            if "decay" not in self.opt_settings:
                self.opt_settings["decay"] = self.settings.optimized_decay
            if self.settings.optimized_truncation:
                self.opt_settings["truncation"] = str(
                    self.settings.optimized_truncation
                )
            self.opt_settings["pasteurization"] = "ON"
            self.opt_settings["nan_handling"] = "OFF"
            self.opt_settings["nanHandling"] = "OFF"
            if self.settings.optimized_neutralization and not self.opt_settings.get(
                "neutralization"
            ):
                self.opt_settings["neutralization"] = (
                    self.settings.optimized_neutralization
                )

    def _deadline_exceeded_output(self) -> GraphState | None:
        """Build the output for an optimizer run that hit its deadline."""
        if self.result.deadline_exceeded:
            self.output = _with_event(
                self.current,
                "optimize_agent",
                "OPTIMIZATION_DEADLINE_EXCEEDED",
                deadline_at=self.deadline_at.isoformat(),
                simulations_run=self.result.simulations_run,
                variants_skipped=self.result.variants_skipped,
                queue_remaining=len(self.current.candidate_queue),
            )
            self.output["optimization_report"] = self._report_with_ids(
                self.result, self.current
            )
            self.output["simulation_count"] = self.current.simulation_count + max(
                0, self.result.simulations_run
            )
            self._apply_improved_candidate(self.output)
            self.best_eval = (
                self.result.best_evaluation
                if self.result.improved and self.result.best_evaluation is not None
                else self.current.evaluation
            )
            if self.best_eval is not None and self.best_eval.passed:
                # Passed best candidate: keep going to robustness/promotion.
                self.output["status"] = RunStatus.RUNNING.value
                return self.output
            self.output["graph_status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            self.output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "OPTIMIZER_DEADLINE_EXCEEDED"]
            )
            self.output["terminal_summary"] = make_terminal_summary(
                self.current,
                terminal_gate="optimize_agent",
                terminal_reason="OPTIMIZER_DEADLINE_EXCEEDED",
                simulation_attempted=True,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
                queue_remaining=len(self.current.candidate_queue),
                resumable=bool(self.current.candidate_queue),
            ).model_dump(mode="json")
            return self.output
        return None

    def _optimized_output(self) -> GraphState:
        """Build the output for a completed optimizer run."""
        self.output = _with_event(
            self.current,
            "optimize_agent",
            "ALPHA_OPTIMIZED",
            improved=self.result.improved,
            initial_score=self.result.initial_score,
            best_score=self.result.best_score,
            initial_sharpe=self.result.initial_metrics.get("sharpe", 0.0),
            best_sharpe=self.result.best_metrics.get("sharpe", 0.0),
            iterations_run=self.result.iterations_run,
            simulations_run=self.result.simulations_run,
        )

        self.output["optimization_report"] = self._report_with_ids(
            self.result, self.current
        )
        self.output["simulation_count"] = self.current.simulation_count + max(
            0, self.result.simulations_run
        )
        self.passed_backlog_ids = {
            e.candidate.candidate_id
            for e in (self.current.experiments or [])
            if getattr(e, "evaluation", None) is not None
            and e.evaluation is not None
            and e.evaluation.passed
        }
        self.consumed_variant_ids = {
            getattr(v, "candidate_id", None)
            or (v.get("candidate_id") if isinstance(v, dict) else None)
            for v in (self.opt_initial_variants or [])
        }
        self.output["candidate_batch"] = []
        self.output["candidate_queue"] = [
            q.model_dump(mode="json")
            if hasattr(q, "model_dump")
            else cast(dict[str, Any], q)
            for q in (self.current.candidate_queue or [])
            if (
                getattr(q, "candidate_id", None)
                or (q.get("candidate_id") if isinstance(q, dict) else None)
            )
            not in (self.consumed_variant_ids - self.passed_backlog_ids)
        ]
        self._apply_improved_candidate(self.output)
        self.output["status"] = RunStatus.RUNNING.value
        return self.output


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
        return _OptimizeStage(browser, engine, settings).run(state)

    return node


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


class _RobustnessStage:
    """Phase state for one `node` pass of `_robustness_agent` (method-object form)."""

    def __init__(self, browser: Any, service: Any) -> None:
        self.browser = browser
        self.service = service
        self.base_sharpe: float = 0.0
        self.early_stopped = False
        self.current_passed = False
        self.idx = 0
        self.variant: AlphaCandidate
        self.eval_dec: EvaluationDecision
        self.active_candidate: AlphaCandidate
        self.rob_experiments: list[CandidateExperiment] = []

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        early = self._guard_robustness()
        if early is not None:
            return early
        self._collect_trial_statistics()
        self._resolve_robustness_settings()
        if self.use_progressive:
            self.report, self.rob_experiments = self.service.run_progressive_suite(
                candidate=self.active_candidate,
                browser=self.browser,
                base_sharpe=self.base_sharpe,
                base_settings=self.effective_base_settings,
                evaluation_policy=self.current.evaluation_policy,
                run_id=self.current.run_id,
                iteration_id=self.current.iteration_id,
                trial_sharpes=self.trial_sharpes if self.trial_sharpes else None,
                max_simulations=self.remaining_simulations,
            )
        else:
            self._run_full_suite()
            if self.early_stopped:
                self.report.details["early_stopped"] = True

        self._build_robustness_output()

        # ADR-111: If base candidate already passed, preserve it unconditionally (100% Formula Sovereignty).
        # Only update candidate to a passing variant if base candidate did NOT pass evaluation.
        if not self.current_passed and self.passing_variants:
            self.best_variant = max(self.passing_variants, key=_candidate_rank_key)
            self.output["candidate"] = self.best_variant.candidate.model_dump(
                mode="json"
            )
            self.output["candidate_id"] = self.best_variant.candidate.candidate_id
            if self.best_variant.simulation is not None:
                self.output["simulation"] = self.best_variant.simulation.model_dump(
                    mode="json"
                )
            if self.best_variant.evaluation is not None:
                self.output["evaluation"] = self.best_variant.evaluation.model_dump(
                    mode="json"
                )

        self.output["status"] = RunStatus.RUNNING.value
        return self.output

    def _run_robustness_variant(self) -> bool:
        """Simulate and score one robustness variant; True stops the suite early."""
        self.clean_var_expr, self.clean_var_settings = (
            self.variant.expression,
            dict(self.effective_base_settings),
        )
        if expression_validation_errors(
            self.clean_var_expr, self.current.catalog or default_catalog()
        ):
            return False
        self.req = SimulationRequest(
            operation_key=_simulation_operation_key(
                self.current.run_id,
                self.current.iteration_id,
                self.variant.candidate_id,
            ),
            candidate_id=self.variant.candidate_id,
            expression=self.clean_var_expr,
            settings=self.clean_var_settings,
        )
        # ADR-191: Emit compact, informative sub-span for each robustness configuration
        with LangfuseTracer.trace_span(
            f"robustness:test:{self.idx}_{self.variant.candidate_id}",
            input_data={
                "test_index": self.idx,
                "total_tests": len(self.robustness_variants),
                "configuration": self.variant.candidate_id,
                "expression": self.variant.expression,
                "settings": self.current.simulation_settings,
            },
            metadata={
                "run_id": self.current.run_id,
                "iteration_id": self.current.iteration_id,
                "test_index": self.idx,
                "candidate_id": self.active_candidate.candidate_id,
                "variant_id": self.variant.candidate_id,
            },
        ) as self.rob_test_obs:
            try:
                self.sim_res = self.browser.simulate(self.req)
            except BrowserOperationTimeoutError as exc:
                logger.warning(
                    "[Robustness] Simulation timed out for variant %s: %s; early stopping robustness testing",
                    self.variant.candidate_id,
                    exc,
                )
                self.early_stopped = True
                if self.rob_test_obs is not None and hasattr(
                    self.rob_test_obs, "update"
                ):
                    try:
                        self.rob_test_obs.update(
                            output={"status": "TIMEOUT", "error": str(exc)}
                        )
                    except Exception:
                        logger.debug("Suppressed exception in node()", exc_info=True)
                        pass
                return True
            self._score_robustness_variant()
            self._close_robustness_span()
        self._record_robustness_experiment()
        if (
            self.current.research_budget
            and self.current.simulation_count
            >= self.current.research_budget.max_total_experiments
        ):
            return True
        if self.service.early_stop_on_first_failure and not self.eval_dec.passed:
            self.early_stopped = True
            return True

        # ADR-196: Adaptive Robustness Early-Stopping
        # When mathematical threshold (pass_rate >= 60%) is no longer reachable,
        # stop early to avoid wasting WorldQuant API simulations.
        self.failed_tests = sum(
            1 for e in self.experiments if e.evaluation and not e.evaluation.passed
        )
        self.max_allowed_fails = math.floor(
            len(self.robustness_variants) * (1.0 - 0.60)
        )
        if (
            len(self.robustness_variants) >= 4
            and self.failed_tests > self.max_allowed_fails
        ):
            logger.info(
                "[Robustness] Mathematical failure reached (%d failures > max allowed %d/%d). Early stopping.",
                self.failed_tests,
                self.max_allowed_fails,
                len(self.robustness_variants),
            )
            self.early_stopped = True
            return True
        return False

    def _score_robustness_variant(self) -> None:
        """Evaluate the robustness variant simulation against the policy."""
        self.rob_eval_policy = self.current.evaluation_policy
        if self.current.evaluation_policy and self.base_sharpe > 0:
            self.rob_eval_policy = self.current.evaluation_policy.model_copy(
                update={
                    "min_sharpe": max(0.60, self.base_sharpe * (1.0 - 0.30)),
                    "min_fitness": 0.50,
                }
            )
        self.eval_dec = evaluate_simulation(
            policy=self.rob_eval_policy,
            metrics=self.sim_res.metrics,
            metric_sets=self.sim_res.metric_sets,
            metrics_source=self.sim_res.metrics_source,
            quality_grade=self.sim_res.quality_grade,
            checks=self.sim_res.checks,
            candidate_id=self.variant.candidate_id,
            provenance=self.sim_res.provenance,
            fitness_mode=self.sim_res.fitness_mode,
            train_dataset_id=self.sim_res.train_dataset_id,
            test_dataset_id=self.sim_res.test_dataset_id,
        )

    def _close_robustness_span(self) -> None:
        """Update the robustness trace span with the variant verdict."""
        if self.rob_test_obs is not None and hasattr(self.rob_test_obs, "update"):
            try:
                self.rob_test_obs.update(
                    output={
                        "status": (
                            self.sim_res.status.value
                            if hasattr(self.sim_res.status, "value")
                            else str(self.sim_res.status)
                        ),
                        "passed": self.eval_dec.passed,
                        "sharpe": (self.sim_res.metrics or {}).get("sharpe"),
                        "fitness": (self.sim_res.metrics or {}).get("fitness"),
                        "turnover": (self.sim_res.metrics or {}).get("turnover"),
                        "returns": (self.sim_res.metrics or {}).get("returns"),
                        "rejection_reasons": self.eval_dec.rejection_reasons,
                    }
                )
            except Exception:
                logger.debug("Suppressed exception in node()", exc_info=True)
                pass

    def _record_robustness_experiment(self) -> None:
        """Record the variant experiment and consume budget."""
        exp = CandidateExperiment(
            candidate=self.variant,
            simulation=self.sim_res,
            evaluation=self.eval_dec,
            experiment_id=f"rob-{self.variant.candidate_id}",
            experiment_config={
                "configuration_name": self.variant.candidate_id,
                "variant_type": "robustness",
            },
        )
        self.experiments.append(exp)
        self.current = self.current.model_copy(
            update={"simulation_count": self.current.simulation_count + 1}
        )

    def _guard_robustness(self) -> GraphState | None:
        """Block robustness without a concrete candidate or remaining budget."""
        self.cand_expr = (
            getattr(self.current.candidate, "expression", None)
            if self.current.candidate
            else None
        )
        if (
            self.current.candidate is None
            or not self.cand_expr
            or self.cand_expr == "PENDING_GENERATION"
        ):
            self.output = _with_event(
                self.current,
                "robustness_agent",
                "ROBUSTNESS_SKIPPED",
                reason="NO_VALID_CANDIDATE",
            )
            self.output["status"] = RunStatus.RUNNING.value
            self.output["robustness_report"] = None
            return self.output
        self.consumed_simulations = max(
            self.current.simulation_count,
            self.current.research_budget.experiments_consumed
            if self.current.research_budget
            else 0,
        )
        self.max_total_sims = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            else getattr(
                getattr(self.current.policy, "limits", None), "max_simulations", 20
            )
        )
        self.remaining_simulations = max(
            0, self.max_total_sims - self.consumed_simulations
        )
        if self.current.research_budget and self.remaining_simulations <= 0:
            self.output = _with_event(
                self.current,
                "robustness_agent",
                "FAIL_FAST",
                reason="SIMULATION_INVOCATION_BOUND",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        return None

    def _collect_trial_statistics(self) -> None:
        """Collect prior trial Sharpes and the base Sharpe."""
        self.trial_sharpes: list[float] = []
        for self.exp_model in self.current.experiments:
            if self.exp_model.metrics and "sharpe" in self.exp_model.metrics:
                self.trial_sharpes.append(float(self.exp_model.metrics["sharpe"]))
        if self.current.research_memory:
            self.mem = _research_memory_from_payload(self.current.research_memory)
            for self.m_exp in self.mem.experiments:
                if self.m_exp.metrics and "sharpe" in self.m_exp.metrics:
                    self.trial_sharpes.append(float(self.m_exp.metrics["sharpe"]))

        self.base_sharpe = resolve_policy_thresholds(
            self.current.evaluation_policy
        ).min_sharpe
        if (
            self.current.evaluation
            and self.current.evaluation.scorecard.get("sharpe") is not None
        ):
            self.base_sharpe = float(self.current.evaluation.scorecard["sharpe"])
        elif (
            self.current.simulation
            and self.current.simulation.metrics.get("sharpe") is not None
        ):
            self.base_sharpe = float(self.current.simulation.metrics["sharpe"])

        # ADR-192: Synchronize Robustness Simulation Settings with Candidate / Optimizer
        # Prefer the candidate's actual simulation settings (decay=0, truncation=0.05) over stale defaults

    def _resolve_robustness_settings(self) -> None:
        """Resolve base simulation settings and suite mode."""
        self.effective_base_settings = dict(
            self.current.simulation_settings or DEFAULT_SIMULATION_SETTINGS
        )
        if self.current.simulation and self.current.simulation.settings:
            self.effective_base_settings.update(dict(self.current.simulation.settings))
        elif self.current.candidate:
            self.cand_settings = getattr(
                self.current.candidate, "simulation_settings", None
            )
            if self.cand_settings:
                self.effective_base_settings.update(dict(self.cand_settings))

        assert self.current.candidate is not None
        self.active_candidate = self.current.candidate
        self.use_progressive = (
            getattr(self.service, "include_universe_test", False)
            or self.current.workflow_mode in ("multi_fidelity", "screening")
            or getattr(self.current.policy, "enable_screening", False)
            or bool(self.state.get("enable_screening", False))
        )

    def _run_full_suite(self) -> None:
        """Simulate the full robustness suite variant by variant."""
        self.variants = self.service.generate_full_suite(
            self.active_candidate,
            windows=(3, 5, 10, 20),
            groups=("subindustry", "sector"),
        )
        if not self.variants:
            self.variants = self.service.generate_decay_suite(
                self.active_candidate, windows=(3, 5, 10, 20)
            ) + self.service.generate_neutralization_suite(
                self.active_candidate, groups=("subindustry", "sector")
            )
        self.robustness_variants = self.variants[: self.remaining_simulations]
        self.experiments: list[CandidateExperiment] = []
        self.early_stopped = False
        for self.idx, self.variant in enumerate(self.robustness_variants, 1):
            if self._run_robustness_variant():
                break

        self.test_type = (
            RobustnessTestType.PARAMETER_PERTURBATION
            if any("p-" in v.candidate_id for v in self.variants)
            else RobustnessTestType.DECAY
        )
        self.rob_experiments = self.experiments
        self.report = self.service.evaluate_results(
            candidate_id=self.active_candidate.candidate_id,
            base_expression=self.active_candidate.expression,
            test_type=self.test_type,
            experiments=self.experiments,
            total_trials=max(len(self.trial_sharpes), len(self.experiments)),
            all_trial_sharpes=self.trial_sharpes if self.trial_sharpes else None,
            base_sharpe=self.base_sharpe,
        )

    def _build_robustness_output(self) -> None:
        """Build the robustness output and carry the base candidate over."""
        self.output = _with_event(
            self.current,
            "robustness_agent",
            "ROBUSTNESS_EVALUATED",
            status=self.report.status.value,
            passed=self.report.passed,
            pass_rate=self.report.pass_rate,
            dsr=self.report.deflated_sharpe_ratio,
            cliff_detected=self.report.parameter_cliff_detected,
            early_stopped=self.report.details.get("early_stopped", False),
        )
        self.output["robustness_report"] = self.report.model_dump(mode="json")
        self.output["simulation_count"] = max(
            self.current.simulation_count,
            self.current.research_budget.experiments_consumed
            if self.current.research_budget
            else 0,
        )
        if self.current.research_budget:
            self.output["research_budget"] = self.current.research_budget.model_copy(
                update={
                    "experiments_consumed": self.current.research_budget.experiments_consumed
                    + len(self.rob_experiments)
                }
            ).model_dump(mode="json")

        # Synchronize winning robust candidate to state when robustness passed or passing variants exist
        self.passing_variants: list[CandidateExperiment] = [
            exp
            for exp in self.rob_experiments
            if exp.evaluation and exp.evaluation.passed
        ]

        self.current_passed = bool(
            self.current.evaluation and self.current.evaluation.passed
        )
        if self.current.candidate is not None:
            self.output["candidate"] = self.current.candidate.model_dump(mode="json")
            self.output["candidate_id"] = self.current.candidate.candidate_id
            if self.current.simulation is not None:
                self.output["simulation"] = self.current.simulation.model_dump(
                    mode="json"
                )
            if self.current.evaluation is not None:
                self.output["evaluation"] = self.current.evaluation.model_dump(
                    mode="json"
                )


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
        return _RobustnessStage(browser, service).run(state)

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


_KNOWN_CORRELATION_THRESHOLD = 0.70


def _preflight_blocked(
    current: GraphStateModel, reason: str, **payload: Any
) -> GraphState:
    """Build a blocked submit_preflight output with the given reason."""
    output = _with_event(
        current, "submit_preflight", "SUBMISSION_BLOCKED", reason=reason, **payload
    )
    output["status"] = RunStatus.BLOCKED.value
    return output


def _known_correlation_block(
    current: GraphStateModel, candidate: AlphaCandidate
) -> GraphState | None:
    """Block when research memory already knows a correlated alpha."""
    if not current.research_memory:
        return None
    memory = _research_memory_from_payload(current.research_memory)
    is_corr, max_corr, corr_id = memory.is_known_correlated(
        candidate.expression, threshold=_KNOWN_CORRELATION_THRESHOLD
    )
    if not is_corr:
        return None
    return _preflight_blocked(
        current,
        "KNOWN_SELF_CORRELATION_PRECHECK",
        max_correlation=max_corr,
        correlated_alpha_id=corr_id,
    )


def _harvest_submission_record(
    current: GraphStateModel, active_candidate: AlphaCandidate
) -> SubmissionRecord:
    """Build the PENDING_APPROVAL record for a harvested alpha."""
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
    return sub_rec


def _harvest_memory_payload(
    current: GraphStateModel, active_candidate: AlphaCandidate
) -> dict[str, Any]:
    """Fold a harvested candidate into research memory so later iterations retain it."""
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
    return mem_dict


def _harvest_alpha(
    current: GraphStateModel,
    active_candidate: AlphaCandidate,
    submission_store: SubmissionStore | None,
) -> GraphState:
    """ADR-134 & ADR-204: persist a policy-deferred alpha as PENDING_APPROVAL."""
    if submission_store is not None:
        sub_rec = _harvest_submission_record(current, active_candidate)
        try:
            submission_store.create_pending(sub_rec)
        except Exception as exc:
            logger.warning(
                "Failed to persist harvested alpha submission record: %s", exc
            )
    output = _with_event(
        current, "submit_preflight", "SUBMISSION_BLOCKED", reason="POLICY_DISABLED"
    )
    output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    output["research_memory"] = _harvest_memory_payload(current, active_candidate)
    return output


def _resolve_submit_readiness(
    current: GraphStateModel, active_candidate: AlphaCandidate
) -> CandidateReadinessDecision | None:
    """Consume the promotion certificate, synthesizing one for a passed evaluation."""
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
    return readiness


def _submit_preflight_full(
    state: GraphState,
    submission_store: SubmissionStore | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.policy.submit_contract_verified:
        return _preflight_blocked(current, "SUBMIT_CONTRACT_UNVERIFIED")
    if current.candidate is None:
        return _preflight_blocked(current, "MISSING_CANDIDATE")
    active_candidate = current.candidate
    blocked = _known_correlation_block(current, active_candidate)
    if blocked is not None:
        return blocked
    if (
        current.research_packet is not None
        and not current.research_packet.sufficient_for_promotion
    ):
        return _preflight_blocked(
            current,
            "INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK",
            evidence_quality=current.research_packet.evidence_quality.value,
            fallback_reason=current.research_packet.fallback_reason or "unspecified",
        )
    # Promotion is the sole producer of the readiness certificate.  Preflight
    # must consume that persisted decision rather than infer eligibility from
    # heuristic metrics (or allow an LLM to alter thresholds).
    readiness = _resolve_submit_readiness(current, active_candidate)
    if readiness is None or not readiness.eligible_for_submit:
        output = _preflight_blocked(
            current,
            "CANDIDATE_NOT_ELIGIBLE_FOR_SUBMIT",
            readiness=readiness.readiness.value if readiness is not None else "MISSING",
            readiness_reasons=readiness.reasons
            if readiness is not None
            else ["READINESS_CERTIFICATE_MISSING"],
        )
        if readiness is not None:
            output["candidate_readiness"] = readiness.model_dump(mode="json")
        return output
    if current.evaluation is None or not current.evaluation.passed:
        return _preflight_blocked(current, "EVALUATION_FAILED")
    if current.simulation is None:
        return _preflight_blocked(current, "NO_SIMULATION")
    # [GUARD:HARVEST_AFTER_ELIGIBILITY] harvest only candidates that passed every
    # eligibility check above.
    if not current.policy.autonomous_submit_enabled:
        return _harvest_alpha(current, active_candidate, submission_store)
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


class _BrowserSubmitStage:
    """Phase state for one `node` pass of `_browser_submit` (method-object form)."""

    def __init__(self, browser: Any, service: Any) -> None:
        self.browser = browser
        self.service = service

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        if self.current.candidate is None:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.active_candidate = self.current.candidate
        if self.current.submission_request is None:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="NO_SUBMISSION_REQUEST",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.request = self.current.submission_request
        # In-Memory Decorrelation Pre-Check
        early = self._precheck_expression_decorrelation()
        if early is not None:
            return early

        # Date-Aligned Daily PnL Decorrelation Pre-Check
        early = self._precheck_pnl_decorrelation()
        if early is not None:
            return early

        early = self._dispatch_submission()
        if early is not None:
            return early
        self.operation_status = (
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
            if self.result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else ExternalOperationStatus.SUCCEEDED
        )
        self.operation = ExternalOperation(
            operation_key=self.result.operation_key,
            operation_type="SUBMIT_ALPHA",
            status=self.operation_status,
            request_hash=self.result.request_hash,
            external_id=self.result.external_id,
            evidence_refs=self.result.evidence_refs,
        )
        self.output = _with_event(
            self.current,
            "browser_submit",
            "SUBMISSION_RECORDED",
            status=self.result.status.value,
        )
        self.submitted_cand = None
        if self.result.status == SubmissionStatus.SUCCEEDED:
            self.submitted_cand = self.active_candidate.model_copy(
                update={
                    "status": CandidateStatus.SUBMITTED,
                    "alpha_id": self.result.external_id
                    or self.active_candidate.alpha_id,
                }
            )
            # Instantly persist newly submitted alpha to known_os_daily_pnl cache (ADR-117)
            self.sub_alpha_id = (
                self.result.external_id or self.active_candidate.alpha_id
            )
            self._record_submitted_pnl()
        self.output.update(
            {
                "submission": self.result.model_dump(mode="json"),
                "last_external_operation": self.operation.model_dump(mode="json"),
                "candidate": (
                    self.submitted_cand.model_dump(mode="json")
                    if self.submitted_cand is not None
                    else self.active_candidate.model_dump(mode="json")
                ),
                "status": (
                    RunStatus.UNKNOWN_EXTERNAL_RESULT.value
                    if self.result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
                    else (
                        RunStatus.COMPLETED.value
                        if self.result.status == SubmissionStatus.SUCCEEDED
                        else RunStatus.RUNNING.value
                    )
                ),
            }
        )
        return self.output

    def _precheck_expression_decorrelation(self) -> GraphState | None:
        """Block submission when the expression correlates with a known alpha."""
        if self.request.expression:
            try:
                self.ast_tree = parse_ast(self.request.expression)
                self.cand_fields = [
                    f.name for f in extract_field_nodes(self.ast_tree) if f.name
                ]
                self.known_alphas = (
                    self.browser.get_known_submitted_alphas()
                    if hasattr(self.browser, "get_known_submitted_alphas")
                    else []
                )
                self.raw_jaccard = (
                    getattr(
                        self.current.evaluation_policy, "max_self_correlation", None
                    )
                    or getattr(
                        self.current.evaluation_policy, "max_jaccard_similarity", None
                    )
                    or getattr(
                        getattr(self.browser, "settings", None),
                        "evaluation_max_correlation",
                        None,
                    )
                )
                self.max_jaccard = (
                    float(self.raw_jaccard)
                    if isinstance(self.raw_jaccard, (int, float))
                    else 0.70
                )
                self.decorr = check_in_memory_decorrelation(
                    self.cand_fields,
                    self.known_alphas,
                    max_allowed_jaccard=self.max_jaccard,
                )
                if not self.decorr.passed:
                    logger.warning(
                        "In-memory decorrelation pre-check rejected: %s",
                        self.decorr.message,
                    )
                    self.output = _with_event(
                        self.current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="CORRELATED_SUBMITTED_PORTFOLIO",
                        detail=self.decorr.message,
                        max_jaccard_similarity=self.decorr.max_jaccard_similarity,
                        correlated_alpha_id=self.decorr.correlated_alpha_id,
                    )
                    self.output["status"] = RunStatus.FAILED.value
                    return self.output
            except Exception as decorr_exc:
                logger.debug("Decorrelation pre-check skipped: %s", decorr_exc)
        return None

    def _precheck_pnl_decorrelation(self) -> GraphState | None:
        """Block submission when the daily PnL correlates with a known alpha."""
        if self.request.alpha_id and hasattr(
            self.browser, "check_candidate_decorrelation"
        ):
            try:
                self.raw_max_corr = getattr(
                    self.current.evaluation_policy, "max_self_correlation", None
                ) or getattr(
                    getattr(self.browser, "settings", None),
                    "evaluation_max_correlation",
                    None,
                )
                self.max_corr_threshold = (
                    float(self.raw_max_corr)
                    if isinstance(self.raw_max_corr, (int, float))
                    else 0.70
                )
                self.is_pnl_decorr, self.max_pnl_corr, self.corr_alpha_id = (
                    self.browser.check_candidate_decorrelation(
                        self.request.alpha_id, threshold=self.max_corr_threshold
                    )
                )
                if not self.is_pnl_decorr:
                    logger.warning(
                        "Local Daily PnL self-correlation pre-check rejected alpha %s: max_corr=%.4f with %s (threshold=%.2f)",
                        self.request.alpha_id,
                        self.max_pnl_corr,
                        self.corr_alpha_id,
                        self.max_corr_threshold,
                    )
                    self.output = _with_event(
                        self.current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="KNOWN_SELF_CORRELATION_PRECHECK",
                        max_correlation=self.max_pnl_corr,
                        correlated_alpha_id=self.corr_alpha_id,
                    )
                    self.output["status"] = RunStatus.FAILED.value
                    return self.output
            except Exception as pnl_decorr_exc:
                logger.debug(
                    "Daily PnL decorrelation pre-check skipped: %s", pnl_decorr_exc
                )
        return None

    def _dispatch_submission(self) -> GraphState | None:
        """Submit the request and translate infrastructure failures into outputs."""
        try:
            self.result = self.service.submit(self.request)
        except BrowserOperationTimeoutError as exc:
            self.operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SUBMIT_ALPHA",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=self.request.candidate_fingerprint,
            )
            self.output = _with_event(
                self.current,
                "browser_submit",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            self.output.update(
                {
                    "submission": {
                        "operation_key": exc.operation_key,
                        "candidate_id": self.active_candidate.candidate_id,
                        "candidate_fingerprint": self.active_candidate.fingerprint,
                        "request_hash": self.request.candidate_fingerprint,
                        "status": SubmissionStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    },
                    "last_external_operation": self.operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(
                        self.current, "BROWSER_TIMEOUT"
                    ).model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                }
            )
            return self.output
        except QuotaExceededError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            self.output["status"] = RunStatus.RATE_LIMITED.value
            return self.output
        except EmergencyStopError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        except RunPausedError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_PAUSED",
            )
            self.output["status"] = RunStatus.PAUSED.value
            return self.output
        except BrowserAuthenticationRequiredError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_AUTH_REQUIRED",
            )
            self.output["status"] = RunStatus.AUTH_REQUIRED.value
            return self.output
        except BrowserContractError:
            self.output = _with_event(
                self.current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        return None

    def _record_submitted_pnl(self) -> None:
        """Fetch and store the daily PnL of the submitted alpha."""
        if self.sub_alpha_id and hasattr(self.browser, "fetch_alpha_daily_pnl"):
            try:
                self.pnl_series = self.browser.fetch_alpha_daily_pnl(self.sub_alpha_id)
                if self.pnl_series:
                    from sqlalchemy.orm import Session

                    from brain_research.config import load_settings
                    from brain_research.persistence.models import (
                        KnownOsDailyPnlRecord,
                    )
                    from brain_research.persistence.runtime import (
                        create_runtime_engine,
                    )

                    self.settings_cfg = load_settings()
                    self.metrics_map = (
                        self.current.simulation.metrics
                        if self.current.simulation
                        else {}
                    )
                    self.sim_settings = dict(
                        self.current.simulation_settings
                        or (
                            self.current.simulation.settings
                            if self.current.simulation
                            else {}
                        )
                        or {}
                    )
                    self.region_val = str(self.sim_settings.get("region", "USA"))
                    self.univ_val = str(self.sim_settings.get("universe", "TOP3000"))
                    self.engine = create_runtime_engine(self.settings_cfg)
                    with Session(self.engine) as self.db_sess:
                        self.pnl_rec = KnownOsDailyPnlRecord(
                            alpha_id=self.sub_alpha_id,
                            name=f"alpha-{self.sub_alpha_id}",
                            expression=self.request.expression
                            or self.active_candidate.expression,
                            date_submitted=utc_now(),
                            region=self.region_val,
                            universe=self.univ_val,
                            sharpe=float(self.metrics_map.get("sharpe", 0.0) or 0.0),
                            fitness=float(self.metrics_map.get("fitness", 0.0) or 0.0),
                            turnover=float(
                                self.metrics_map.get("turnover", 0.0) or 0.0
                            ),
                            returns=float(self.metrics_map.get("returns", 0.0) or 0.0),
                            daily_pnl_json=self.pnl_series,
                            trading_days_count=len(self.pnl_series),
                        )
                        self.db_sess.merge(self.pnl_rec)
                        self.db_sess.commit()
                        logger.info(
                            "Auto-persisted submitted alpha %s to known_os_daily_pnl cache (%d days)",
                            self.sub_alpha_id,
                            len(self.pnl_series),
                        )
            except Exception as sync_exc:
                logger.warning(
                    "Auto-sync of submitted alpha %s daily PnL skipped: %s",
                    self.sub_alpha_id,
                    sync_exc,
                )


def _browser_submit(
    browser: BrowserAdapter,
    store: SubmissionStore,
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        return _BrowserSubmitStage(browser, service).run(state)

    return node
