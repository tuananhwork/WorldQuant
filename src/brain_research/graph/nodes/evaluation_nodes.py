"""Evaluation and performance analysis nodes."""

from __future__ import annotations

import hashlib
import logging
import re
from collections.abc import Callable
from typing import Any, cast

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.analysis import ExperimentAnalyzer
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.application.tracing import (
    LangfuseTracer,
    get_active_trace_context,
)
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.evaluation import (
    ScreeningEvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.field_roles import (
    PROTECTED_STRUCTURAL_FIELDS,
    UNNORMALIZED_ACCOUNTING_FIELDS,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExperimentType,
    ExternalOperationStatus,
    ResearchFinding,
    RunStatus,
    SimulationResult,
)
from brain_research.domain.transformations import (
    has_division_operator,
)
from brain_research.graph.nodes.common import (
    _with_event,
    extract_quarantine_culprits,
    is_quarantine_trigger_failure,
)
from brain_research.graph.nodes.evaluation_nodes_batch_assembly import (
    _EvaluateStageBatchAssembly,
)
from brain_research.graph.nodes.evaluation_nodes_support import (
    _build_evaluation_failure_context,
    _metric_quality_issue,
    build_evaluation_reflection_feedback,
    compute_candidate_composite_score,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
)

logger = logging.getLogger(__name__)


def _screening_failure_output(
    current: GraphStateModel, candidate: AlphaCandidate, reason: str
) -> GraphState:
    """Build the output for a screening stage that produced no usable result."""
    output = _with_event(
        current,
        "screening_evaluate",
        "SCREENING_EVALUATION_FAILED",
        reason=reason,
    )
    fc = make_failure_context(current, reason)
    output["failure_context"] = fc.model_dump(mode="json")
    directives = list(current.reflection_directives)
    if reason not in directives:
        directives.append(reason)
    output["reflection_directives"] = directives
    output["candidate"] = candidate.model_copy(
        update={"status": CandidateStatus.REJECTED_EARLY}
    ).model_dump(mode="json")
    return output


def _screening_evaluate(
    screening_policy: ScreeningEvaluationPolicy | None = None,
) -> Callable[[GraphState], GraphState]:
    """Stage 1: Evaluate fast screening simulation with relaxed thresholds."""
    policy = screening_policy or ScreeningEvaluationPolicy()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.candidate is None:
            output = _with_event(
                current,
                "screening_evaluate",
                "SCREENING_EVALUATION_FAILED",
                reason="MISSING_CANDIDATE",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        active_candidate = current.candidate
        sim_data = state.get("screening_simulation")
        if not sim_data:
            return _screening_failure_output(
                current, active_candidate, "NO_SCREENING_RESULT"
            )

        sim_res = SimulationResult.model_validate(sim_data)
        if sim_res.status != ExternalOperationStatus.SUCCEEDED:
            return _screening_failure_output(
                current, active_candidate, f"SIMULATION_{sim_res.status.value}"
            )

        decision = evaluate_simulation(
            candidate_id=active_candidate.candidate_id,
            metrics=sim_res.metrics,
            metric_sets=sim_res.metric_sets,
            policy=policy,
            metrics_source=sim_res.metrics_source,
            quality_grade=sim_res.quality_grade,
            checks=sim_res.checks,
        )

        output = _with_event(
            current,
            "screening_evaluate",
            "SCREENING_EVALUATED",
            passed=decision.passed,
            rejection_reasons=decision.rejection_reasons,
        )
        output["screening_evaluation"] = decision.model_dump(mode="json")

        if not decision.passed:
            rej_candidate = active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            )
            output["candidate"] = rej_candidate.model_dump(mode="json")
            if not current.candidate_queue and not current.hypothesis_queue:
                output["status"] = RunStatus.BLOCKED.value

            fc = decision.failure_context or make_failure_context(
                current, "SCREENING_REJECTED"
            )
            output["failure_context"] = fc.model_dump(mode="json")

            directives = list(current.reflection_directives)
            for r in decision.rejection_reasons:
                r_clean = str(r).strip()
                if r_clean and r_clean not in directives:
                    directives.append(r_clean)
            if not directives and fc and fc.failure_code:
                directives.append(f"Screening rejected: {fc.failure_code}")
            output["reflection_directives"] = directives

        return output

    return node


class _EvaluateStage(_EvaluateStageBatchAssembly):
    """Phase state for one _evaluate_impl pass (method-object form of the former function)."""

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)

        if self.current.simulation_batch:
            return self._evaluate_batch()

        if self.current.simulation is None:
            self.output = _with_event(
                self.current, "evaluate", "EVALUATION_BLOCKED", reason="NO_RESULT"
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        if self.current.candidate is None:
            self.output = _with_event(
                self.current,
                "evaluate",
                "EVALUATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.active_candidate = self.current.candidate
        self.simulation: SimulationResult = self.current.simulation
        if self.simulation.status != ExternalOperationStatus.SUCCEEDED:
            self._build_failed_single()
            return self._emit_failed_single()
        self._evaluate_single()
        # ADR-199: Gated Self-Correlation Check for Single IS-Passed Candidate
        self._gate_single_self_correlation()

        self._build_single_output()
        self._record_single_rejection()
        return self._assemble_single_experiment()

    def _evaluate_batch_item(self) -> None:
        """Evaluate one simulation of the batch and record it in ``batch_evals``."""
        self.raw_cand = (
            self.cand_map.get(self.sim_res.candidate_id) or self.current.candidate
        )
        self.cand_id_str = (
            self.raw_cand.candidate_id
            if self.raw_cand
            else (
                self.current.candidate.candidate_id
                if self.current.candidate
                else self.sim_res.candidate_id
            )
        )
        self.cand_expr_str = (
            self.raw_cand.expression
            if self.raw_cand
            else (self.current.candidate.expression if self.current.candidate else "")
        )
        self.cand: AlphaCandidate = (
            self.raw_cand
            if self.raw_cand is not None
            else AlphaCandidate(
                candidate_id=self.cand_id_str,
                expression=self.cand_expr_str or "UNKNOWN",
                fingerprint=hashlib.sha256(
                    (self.cand_expr_str or self.cand_id_str).encode()
                ).hexdigest()[:16],
            )
        )

        with LangfuseTracer.trace_span(
            name=f"evaluate_alpha:{self.cand_id_str}",
            input_data={
                "candidate_id": self.cand_id_str,
                "expression": self.cand_expr_str,
                "simulation_status": self.sim_res.status.value
                if hasattr(self.sim_res.status, "value")
                else str(self.sim_res.status),
                "sim_metrics": self.sim_res.metrics,
            },
            metadata={
                "candidate_id": self.cand_id_str,
                "operation_key": self.sim_res.operation_key,
            },
            trace_context=self.eval_trace_ctx,
        ) as self.eval_span_obs:
            if self.sim_res.status != ExternalOperationStatus.SUCCEEDED:
                self._build_failed_batch_experiment()
                self._trace_failed_batch_item()
                return

            self._evaluate_batch_metrics()
            # ADR-199: Gated Self-Correlation Check for IS-Passed Alphas
            self._gate_batch_self_correlation()
            self._finalize_batch_experiment()
            self._close_batch_eval_span()

            self._record_batch_metric_scores()
            self._record_batch_summary_scores()

    def _trace_failed_batch_item(self) -> None:
        """Close the trace span and record scores for a failed batch simulation."""
        if self.eval_span_obs is not None and hasattr(self.eval_span_obs, "update"):
            try:
                self.eval_span_obs.update(
                    output={
                        "passed": False,
                        "verdict": "REJECTED",
                        "rejection_reasons": self.decision.rejection_reasons,
                    }
                )
            except Exception:
                logger.debug(
                    "Suppressed exception in _evaluate_impl()",
                    exc_info=True,
                )
                pass

        self.obs_id = (
            getattr(self.eval_span_obs, "id", None)
            if self.eval_span_obs is not None
            else None
        )
        self.target_trace_id = None
        if isinstance(self.eval_trace_ctx, dict):
            self.target_trace_id = self.eval_trace_ctx.get("trace_id")
        elif self.eval_trace_ctx is not None:
            self.target_trace_id = getattr(self.eval_trace_ctx, "trace_id", None)
        if not self.target_trace_id and self.eval_span_obs is not None:
            self.target_trace_id = getattr(self.eval_span_obs, "trace_id", None)

        LangfuseTracer.record_score(
            name="evaluation_passed",
            value=False,
            data_type="BOOLEAN",
            metadata={"candidate_id": self.cand_id_str},
            trace_id=self.target_trace_id,
            observation_id=self.obs_id,
        )
        LangfuseTracer.record_score(
            name="evaluation_verdict",
            value="REJECTED",
            data_type="CATEGORICAL",
            metadata={"candidate_id": self.cand_id_str},
            trace_id=self.target_trace_id,
            observation_id=self.obs_id,
        )

    def _evaluate_batch(self) -> GraphState:
        """Evaluate a simulation batch and select the best candidate."""
        self._prepare_batch()
        for self.sim_res in self.current.simulation_batch:
            self._evaluate_batch_item()

        if not self.batch_evals:
            self.output = _with_event(
                self.current,
                "evaluate",
                "EVALUATION_SKIPPED",
                status="NO_SUCCEEDED_SIMULATIONS",
            )
            if (
                not self.current.candidate_queue
                and not self.current.next_candidate_queued
            ):
                self.output["status"] = RunStatus.BLOCKED.value
            return self.output

        self._rank_batch()
        self._quarantine_batch_failures()
        if not self.best_dec.passed:
            self.best_fc = (
                self.best_dec.failure_context
                or _build_evaluation_failure_context(
                    self.current,
                    self.best_dec.rejection_reasons,
                    self.best_sim.metrics,
                    self.best_sim.checks,
                )
            )
            self.output["failure_context"] = self.best_fc.model_dump(mode="json")
            self.culprits = list(self.current.diagnostic_culprits or [])
            for self.r in self.best_dec.rejection_reasons:
                if self.r not in self.culprits:
                    self.culprits.append(self.r)
            if self.best_dec.diagnostic_feedback and getattr(
                self.best_dec.diagnostic_feedback, "fault_culprit", None
            ):
                self.fc_val = getattr(
                    self.best_dec.diagnostic_feedback, "fault_culprit"
                )
                if self.fc_val and self.fc_val not in self.culprits:
                    self.culprits.append(self.fc_val)
            self.output["diagnostic_culprits"] = self.culprits
        return self._finish_batch_output()

    def _evaluate_single(self) -> None:
        """Run the evaluation agent over the single simulation."""
        self.decision = (
            self.evaluation_agent.evaluate(
                candidate_id=self.active_candidate.candidate_id,
                simulation=self.simulation,
            )
            if self.evaluation_agent is not None
            else evaluate_simulation(
                candidate_id=self.active_candidate.candidate_id,
                metrics=self.simulation.metrics,
                metric_sets=self.simulation.metric_sets,
                policy=self.current.evaluation_policy,
                metrics_source=self.simulation.metrics_source,
                quality_grade=self.simulation.quality_grade,
                checks=self.simulation.checks,
                provenance=self.simulation.provenance,
                fitness_mode=self.simulation.fitness_mode,
                train_dataset_id=self.simulation.train_dataset_id,
                test_dataset_id=self.simulation.test_dataset_id,
                holdout_is_derived=self.simulation.holdout_is_derived,
            )
        )
        self.metric_quality_issue = _metric_quality_issue(self.simulation)
        if self.metric_quality_issue:
            self.decision = self.decision.model_copy(
                update={
                    "passed": False,
                    "rejection_reasons": [
                        *self.decision.rejection_reasons,
                        self.metric_quality_issue,
                    ],
                }
            )

    def _gate_single_self_correlation(self) -> None:
        """Fetch the remote self-correlation check for a passing candidate."""
        self.single_self_corr_val: float | None = None
        if (
            self.decision.passed
            and self.simulation
            and self.simulation.alpha_id
            and self.browser is not None
            and hasattr(self.browser, "fetch_alpha_check")
        ):
            try:
                self.remote_checks = self.browser.fetch_alpha_check(
                    self.simulation.alpha_id
                )
                if "SELF_CORRELATION" in self.remote_checks:
                    self.sc_chk = self.remote_checks["SELF_CORRELATION"]
                    if self.sc_chk.get("value") is not None:
                        try:
                            self.single_self_corr_val = float(self.sc_chk["value"])
                        except ValueError, TypeError:
                            pass
                    self.updated_sc = dict(self.decision.scorecard or {})
                    if self.single_self_corr_val is not None:
                        self.updated_sc["self_correlation"] = self.single_self_corr_val
                    if self.sc_chk.get("result") == "FAIL":
                        self.decision = self.decision.model_copy(
                            update={
                                "passed": False,
                                "scorecard": self.updated_sc,
                                "rejection_reasons": [
                                    *self.decision.rejection_reasons,
                                    f"WQ_CHECK_FAILED:SELF_CORRELATION (score={self.single_self_corr_val})",
                                ],
                            }
                        )
                    elif self.single_self_corr_val is not None:
                        self.decision = self.decision.model_copy(
                            update={"scorecard": self.updated_sc}
                        )
            except Exception as exc:
                logger.debug(
                    "Failed gated self-correlation check for single alpha %s: %s",
                    self.simulation.alpha_id,
                    exc,
                )

    def _record_single_rejection(self) -> None:
        """Record rejection culprits and quarantine triggers."""
        if not self.decision.passed:
            if self.decision.failure_context is not None:
                self.output["failure_context"] = (
                    self.decision.failure_context.model_dump(mode="json")
                )
            self.culprits = list(self.current.diagnostic_culprits or [])
            for self.r in self.decision.rejection_reasons:
                if self.r not in self.culprits:
                    self.culprits.append(self.r)
            if self.decision.diagnostic_feedback and getattr(
                self.decision.diagnostic_feedback, "fault_culprit", None
            ):
                self.fc_val = getattr(
                    self.decision.diagnostic_feedback, "fault_culprit"
                )
                if self.fc_val and self.fc_val not in self.culprits:
                    self.culprits.append(self.fc_val)
            self.output["diagnostic_culprits"] = self.culprits

            self.failed_chks = (
                [
                    str(chk.get("name", "")).upper()
                    for chk in self.simulation.checks
                    if chk.get("result") == "FAIL"
                ]
                if self.simulation and self.simulation.checks
                else []
            )
            self.sim_metrics = self.simulation.metrics if self.simulation else {}
            self.cand_pnl = float(self.sim_metrics.get("pnl", 0.0) or 0.0)
            self.cand_sharpe = (
                float(self.sim_metrics.get("sharpe", 0.0) or 0.0)
                if self.simulation
                else 0.0
            )
            if is_quarantine_trigger_failure(
                self.decision.rejection_reasons,
                self.failed_chks,
                pnl=self.cand_pnl,
                sharpe=self.cand_sharpe,
            ):
                self.q_culprits = extract_quarantine_culprits(
                    expression=self.active_candidate.expression,
                    fault_culprit=(
                        getattr(
                            self.decision.diagnostic_feedback, "fault_culprit", None
                        )
                        if self.decision.diagnostic_feedback
                        else None
                    ),
                    reasons=self.decision.rejection_reasons,
                    failed_checks=self.failed_chks,
                    catalog=self.current.catalog or default_catalog(),
                )
                if self.q_culprits:
                    self.existing_q = list(self.current.quarantined_fields or [])
                    self.new_q = [
                        c for c in self.q_culprits if c not in self.existing_q
                    ]
                    if self.new_q:
                        self.output["quarantined_fields"] = self.existing_q + self.new_q

    def _composite_rank(
        self,
        x: tuple[
            AlphaCandidate,
            SimulationResult,
            EvaluationDecision,
            CandidateExperiment,
        ],
    ) -> float:
        return compute_candidate_composite_score(
            x[1].metrics or {}, x[1].checks, bool(x[2].passed)
        )

    def _prepare_batch(self) -> None:
        """Resolve batch context (hypothesis, experiment lineage, trace)."""
        self.cand_map = {c.candidate_id: c for c in self.current.candidate_batch}
        if (
            self.current.candidate
            and self.current.candidate.candidate_id not in self.cand_map
        ):
            self.cand_map[self.current.candidate.candidate_id] = self.current.candidate

        self.hyp_id = (
            self.current.current_hypothesis.hypothesis_id
            if self.current.current_hypothesis
            else "default-hypothesis"
        )
        self.matching_exps = [
            e
            for e in self.current.experiments
            if getattr(e, "hypothesis_id", None) == self.hyp_id
        ]
        self.parent_exp_id = (
            self.current.experiment_plan.parent_experiment_id
            if self.current.experiment_plan
            and self.current.experiment_plan.parent_experiment_id
            else (self.matching_exps[-1].experiment_id if self.matching_exps else None)
        )
        self.exp_type = (
            self.current.experiment_plan.experiment_type
            if self.current.experiment_plan
            else ExperimentType.INITIAL_ALPHA
        )

        self.eval_trace_ctx = get_active_trace_context() or self.state.get(
            "trace_context"
        )
        self.batch_evals: list[
            tuple[
                AlphaCandidate,
                SimulationResult,
                EvaluationDecision,
                CandidateExperiment,
            ]
        ] = []

    def _rank_batch(self) -> None:
        """Rank evaluated batch items and start the batch output."""
        self.batch_summary: list[dict[str, Any]] = [
            {
                "candidate_id": item[0].candidate_id,
                "passed": item[2].passed,
                "sharpe": (item[1].metrics or {}).get("sharpe"),
                "fitness": (item[1].metrics or {}).get("fitness"),
                "turnover": (item[1].metrics or {}).get("turnover"),
                "rejection_reasons": item[2].rejection_reasons,
            }
            for item in self.batch_evals
        ]

        # [POLICY:BATCH_PRIMARY] Passed candidates first, ranked by composite score;
        # failed candidates are ranked by the same composite score (not raw Sharpe).

        self.passing_evals = [item for item in self.batch_evals if item[2].passed]
        self.ranked_pool = self.passing_evals or self.batch_evals
        self.best_item = max(self.ranked_pool, key=self._composite_rank)
        self.best_cand, self.best_sim, self.best_dec, self.best_exp = self.best_item
        self.backlog_passed_ids = {
            item[0].candidate_id
            for item in self.passing_evals
            if item is not self.best_item
        }

        self.batch_feedback = (
            build_evaluation_reflection_feedback(
                self.best_cand.expression,
                self.best_sim.metrics,
                self.best_dec.rejection_reasons,
                policy=self.current.evaluation_policy,
            )
            if not self.best_dec.passed
            else None
        )
        self.best_comp_score = round(
            compute_candidate_composite_score(
                self.best_sim.metrics or {},
                self.best_sim.checks,
                self.best_dec.passed,
            ),
            4,
        )
        self.output = _with_event(
            self.current,
            "evaluate",
            "EVALUATION_COMPLETED",
            passed=self.best_dec.passed,
            rejection_reasons=self.best_dec.rejection_reasons,
            batch_evaluated=len(self.batch_evals),
            passing_count=len(self.passing_evals),
            reflection_feedback=self.batch_feedback,
            composite_score=self.best_comp_score,
        )
        self.output["candidate"] = self.best_cand.model_dump(mode="json")
        self.output["candidate_id"] = self.best_cand.candidate_id
        self.output["simulation"] = self.best_sim.model_dump(mode="json")
        self.output["evaluation"] = self.best_dec.model_dump(mode="json")
        self.output["rejection_reasons"] = list(self.best_dec.rejection_reasons)
        self.output["evaluation_status"] = (
            "PASSED" if self.best_dec.passed else "FAILED"
        )
        self.output["reflection_feedback"] = self.batch_feedback
        self.output["batch_summary"] = self.batch_summary
        self.output["batch_overview"] = self.batch_summary
        self.output["best_composite_score"] = self.best_comp_score
        self.best_sc = getattr(self.best_dec, "scorecard", {}) or {}
        if self.best_sc.get("self_correlation") is not None:
            self.output["self_correlation"] = self.best_sc.get("self_correlation")
        self.output["batch_count"] = len(self.batch_evals)
        self.output["passing_count"] = len(self.passing_evals)

    def _quarantine_batch_failures(self) -> None:
        """Quarantine fields implicated in failed batch items."""
        self.batch_quarantined = list(self.current.quarantined_fields or [])
        for self.b_cand, self.b_sim, self.b_dec, self._ in self.batch_evals:
            if not self.b_dec.passed:
                self.b_checks = (
                    [
                        str(chk.get("name", "")).upper()
                        for chk in (self.b_sim.checks or [])
                        if chk.get("result") == "FAIL" or chk.get("passed") is False
                    ]
                    if self.b_sim and self.b_sim.checks
                    else []
                )
                self.b_metrics = self.b_sim.metrics if self.b_sim else {}
                self.b_pnl = float(self.b_metrics.get("pnl", 0.0) or 0.0)
                self.b_sharpe = (
                    float(self.b_metrics.get("sharpe", 0.0) or 0.0)
                    if self.b_sim
                    else 0.0
                )
                if (
                    is_quarantine_trigger_failure(
                        self.b_dec.rejection_reasons,
                        self.b_checks,
                        pnl=self.b_pnl,
                        sharpe=self.b_sharpe,
                    )
                    and self.b_cand
                ):
                    self.b_culprits = extract_quarantine_culprits(
                        expression=self.b_cand.expression,
                        fault_culprit=(
                            getattr(
                                self.b_dec.diagnostic_feedback,
                                "fault_culprit",
                                None,
                            )
                            if self.b_dec.diagnostic_feedback
                            else None
                        ),
                        reasons=self.b_dec.rejection_reasons,
                        failed_checks=self.b_checks,
                        catalog=self.current.catalog or default_catalog(),
                    )
                    for c in self.b_culprits:
                        if c not in self.batch_quarantined:
                            self.batch_quarantined.append(c)
        self.output["quarantined_fields"] = self.batch_quarantined

    def _finish_batch_output(self) -> GraphState:
        """Attach experiments and cleaned queues to the batch output."""
        self.output["current_experiment"] = self.best_exp.model_dump(mode="json")
        self.output["experiments"] = [
            *[e.model_dump(mode="json") for e in self.current.experiments],
            *[item[3].model_dump(mode="json") for item in self.batch_evals],
        ]
        # Clean candidate_queue: remove candidates already evaluated in this batch
        self.batch_evaluated_ids = {item[0].candidate_id for item in self.batch_evals}
        self.cleaned_queue: list[dict[str, Any]] = [
            q.model_dump(mode="json")
            for q in self.current.candidate_queue
            if q.candidate_id not in self.batch_evaluated_ids
        ]
        # Other passed batch members stay at the queue front (pre-evaluated backlog)
        # so persist_memory can restore them for optimize/robustness/promotion.
        self.passed_backlog = [
            item[0].model_dump(mode="json")
            for item in self.passing_evals
            if item[0].candidate_id in self.backlog_passed_ids
        ]
        self.cleaned_queue = [*self.passed_backlog, *self.cleaned_queue]
        self.output["candidate_queue"] = self.cleaned_queue
        # Preserve full candidate_batch and simulation_batch so LLM Strategist can inspect and evaluate all batch candidates
        self.output["candidate_batch"] = [
            item[0].model_dump(mode="json") for item in self.batch_evals
        ]
        self.output["simulation_batch"] = [
            item[1].model_dump(mode="json") for item in self.batch_evals
        ]
        self.output["status"] = RunStatus.RUNNING.value
        return self.output


def _evaluate_impl(
    state: GraphState,
    evaluation_agent: EvaluationAgent | None = None,
    browser: Any | None = None,
) -> GraphState:
    return _EvaluateStage(evaluation_agent, browser).run(state)


def _evaluate(
    state: GraphState,
    evaluation_agent: EvaluationAgent | None = None,
    browser: Any | None = None,
) -> GraphState:
    output = _evaluate_impl(state, evaluation_agent=evaluation_agent, browser=browser)
    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    return output


class _AnalyzeStage:
    """Phase state for one _analyze pass (method-object form of the former function)."""

    def __init__(self, generator: Any = None) -> None:
        self.generator = generator

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        if _run_budget_expired(self.current):
            self.output = _with_event(
                self.current,
                "analyze",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "run duration budget exceeded during analysis"]
            )
            return self.output
        if not self.current.experiments:
            return _with_event(
                self.current, "analyze", "ANALYSIS_SKIPPED", reason="NO_EXPERIMENTS"
            )

        self._analyze_latest_experiment()

        self._synthesize_findings()

        self._collect_reflection_directives()

        self._merge_directives_and_culprits()

        # Evaluation failure and offending unnormalized fields identification
        self._assess_evaluation_failure()

        if self.evaluation_failed:
            self._collect_reflection_offenders()
            self._collect_culprit_offender()

            # 3. From current candidate expression tokens if expression contains raw unnormalized fields
            self._collect_expression_offenders()

            self._apply_offenders()

        self._build_analysis_output()

        self._narrow_cartography_contract()

        if self.eval_passed and not self.evaluation_failed:
            self.output["workflow_mode"] = "exploitation"
            self.parent_cand = self.latest_exp.candidate or self.current.candidate
            if self.parent_cand:
                self.output["parent_candidate"] = (
                    self.parent_cand.model_dump(mode="json")
                    if hasattr(self.parent_cand, "model_dump")
                    else cast(dict[str, Any], self.parent_cand)
                )
        return self.output

    def _analyze_latest_experiment(self) -> None:
        """Select the latest experiment and run the experiment analyzer."""
        self.target_exp = None
        if self.current.current_experiment is not None:
            self.target_exp = self.current.current_experiment
        elif self.current.candidate is not None:
            self.matching_exps = [
                e
                for e in self.current.experiments
                if e.candidate
                and e.candidate.candidate_id == self.current.candidate.candidate_id
            ]
            if self.matching_exps:
                self.target_exp = self.matching_exps[-1]
        if self.target_exp is None:
            self.target_exp = self.current.experiments[-1]

        self.latest_exp = self.target_exp
        self.prior_exps = [
            e
            for e in self.current.experiments
            if e.experiment_id != self.latest_exp.experiment_id
        ]
        self.analyzer = ExperimentAnalyzer()
        self.analysis_res = self.analyzer.analyze(
            self.latest_exp,
            prior_experiments=self.prior_exps,
            hypothesis=self.current.current_hypothesis,
            policy=self.current.evaluation_policy,
        )

    def _synthesize_findings(self) -> None:
        """Synthesize a research finding for the current hypothesis."""
        self.findings = list(self.current.findings)
        self.synthesizer: FindingSynthesizer | None = None
        self.new_finding: ResearchFinding | None = None
        if self.current.current_hypothesis:
            self.active_policy = getattr(self.current, "policy", None) or getattr(
                self.current, "evaluation_policy", None
            )
            self.synthesizer = FindingSynthesizer(
                generator=self.generator, policy=self.active_policy
            )
            self.new_finding = self.synthesizer.synthesize(
                hypothesis=self.current.current_hypothesis,
                experiments=self.current.experiments,
                prior_findings=self.findings,
                policy=self.active_policy,
                trace_metadata={
                    "run_id": self.current.run_id,
                    "iteration_id": self.current.iteration_id,
                },
            )
            if self.new_finding:
                self.existing_idx = next(
                    (
                        i
                        for i, f in enumerate(self.findings)
                        if f.hypothesis_id == self.new_finding.hypothesis_id
                    ),
                    None,
                )
                if self.existing_idx is not None:
                    self.findings[self.existing_idx] = self.new_finding
                else:
                    self.findings.append(self.new_finding)

        # Extract reflection directives and diagnostic culprits to close the feedback loop
        self.curr_hyp_id = (
            self.current.current_hypothesis.hypothesis_id
            if self.current.current_hypothesis
            else None
        )
        self.exp_hyp_id = getattr(self.latest_exp, "hypothesis_id", None)
        if self.curr_hyp_id and self.exp_hyp_id and self.curr_hyp_id != self.exp_hyp_id:
            self.updated_directives = []
            self.updated_culprits = []
        else:
            self.updated_directives = list(self.current.reflection_directives)
            self.updated_culprits = list(self.current.diagnostic_culprits)

    def _collect_reflection_directives(self) -> None:
        """Collect next-step directives from the reflection or finding."""
        self.extracted_directives: list[str] = []
        if (
            self.synthesizer is not None
            and self.synthesizer.last_reflection is not None
        ):
            self.extracted_directives = list(
                self.synthesizer.last_reflection.next_actions
            )
            self.is_empty_or_fallback = not self.extracted_directives
            if self.is_empty_or_fallback:
                self.conclusion_directives: list[str] = []
                for self.text_source in (
                    self.synthesizer.last_reflection.conclusion,
                    self.synthesizer.last_reflection.evidence_summary,
                ):
                    if not self.text_source:
                        continue
                    self.sentences = re.split(
                        r"(?<=[.!?])\s+|\n+", str(self.text_source).strip()
                    )
                    for self.s in self.sentences:
                        self.clean = self.s.strip("- *•\t\r\n")
                        if (
                            len(self.clean) > 10
                            and self.clean not in self.conclusion_directives
                        ):
                            self.conclusion_directives.append(self.clean)
                if self.conclusion_directives:
                    self.extracted_directives = self.conclusion_directives
                elif (
                    not self.extracted_directives
                    and self.new_finding is not None
                    and self.new_finding.recommended_next_actions
                ):
                    self.extracted_directives = list(
                        self.new_finding.recommended_next_actions
                    )
        elif self.new_finding is not None and self.new_finding.recommended_next_actions:
            self.extracted_directives = list(self.new_finding.recommended_next_actions)

    def _merge_directives_and_culprits(self) -> None:
        """Merge new directives and fault culprits into the rolling lists."""
        for self.directive in self.extracted_directives:
            self.d_clean = str(self.directive).strip()
            if self.d_clean and self.d_clean not in self.updated_directives:
                self.updated_directives.append(self.d_clean)
        if len(self.updated_directives) > 4:
            self.updated_directives = self.updated_directives[-4:]

        self.extracted_culprit: str | None = None
        if (
            self.analysis_res.diagnostic_report is not None
            and self.analysis_res.diagnostic_report.fault_culprit
        ):
            self.extracted_culprit = self.analysis_res.diagnostic_report.fault_culprit
        elif (
            self.synthesizer is not None
            and self.synthesizer.last_diagnostic_report is not None
            and self.synthesizer.last_diagnostic_report.fault_culprit
        ):
            self.extracted_culprit = (
                self.synthesizer.last_diagnostic_report.fault_culprit
            )

        if self.extracted_culprit:
            self.c_clean = str(self.extracted_culprit).strip()
            if self.c_clean and self.c_clean not in self.updated_culprits:
                self.updated_culprits.append(self.c_clean)

    def _assess_evaluation_failure(self) -> None:
        """Derive failure indicators and metric flags from the evaluation."""
        self.eval_passed: bool = True
        if self.current.evaluation is not None:
            self.eval_passed = bool(self.current.evaluation.passed)
        elif self.latest_exp.passed is not None:
            self.eval_passed = bool(self.latest_exp.passed)
        elif self.analysis_res.passed is not None:
            self.eval_passed = bool(self.analysis_res.passed)

        self.failure_indicators: list[str] = []
        if self.current.evaluation and self.current.evaluation.rejection_reasons:
            self.failure_indicators.extend(self.current.evaluation.rejection_reasons)
        if self.latest_exp.rejection_reasons:
            self.failure_indicators.extend(self.latest_exp.rejection_reasons)
        if self.analysis_res.failure_modes:
            self.failure_indicators.extend(self.analysis_res.failure_modes)
        if self.analysis_res.diagnostic_report is not None:
            if self.analysis_res.diagnostic_report.stability_flag:
                self.failure_indicators.append(
                    self.analysis_res.diagnostic_report.stability_flag
                )
            if self.analysis_res.diagnostic_report.root_cause_attribution:
                self.failure_indicators.append(
                    self.analysis_res.diagnostic_report.root_cause_attribution
                )

        self.has_concentrated_weight = any(
            "CONCENTRATED_WEIGHT" in str(r).upper() for r in self.failure_indicators
        )

        self.eval_metrics: dict[str, float] = {}
        if self.latest_exp.metrics:
            self.eval_metrics.update(self.latest_exp.metrics)
        elif self.analysis_res.metrics:
            self.eval_metrics.update(self.analysis_res.metrics)
        if self.current.simulation and self.current.simulation.metrics:
            self.eval_metrics.update(self.current.simulation.metrics)
        if self.current.evaluation and getattr(
            self.current.evaluation, "scorecard", None
        ):
            self.eval_metrics.update(self.current.evaluation.scorecard)

        self.sharpe_metric = self.eval_metrics.get(
            "sharpe",
            self.eval_metrics.get("test_sharpe", self.eval_metrics.get("train_sharpe")),
        )
        self.has_severe_negative = False
        if self.sharpe_metric is not None:
            try:
                self.has_severe_negative = float(self.sharpe_metric) <= -0.50
            except TypeError, ValueError:
                pass

        self.evaluation_failed = (
            (not self.eval_passed)
            or self.has_concentrated_weight
            or self.has_severe_negative
        )

        self.updated_excluded_fields = list(
            getattr(self.current, "excluded_field_names", []) or []
        )
        self.offending_fields: list[str] = []

    def _collect_reflection_offenders(self) -> None:
        """Gather offending fields from reflection tags."""
        self.active_catalog = self.current.catalog or default_catalog()
        self.catalog_field_names_lower = (
            {f.name.lower(): f.name for f in self.active_catalog.fields}
            if self.active_catalog
            else {}
        )
        self.unnormalized_accounting_fields = UNNORMALIZED_ACCOUNTING_FIELDS
        self.all_target_field_names = (
            set(self.catalog_field_names_lower.keys())
            | self.unnormalized_accounting_fields
        )

        self.offending_fields = []

        # 1. From synthesizer.last_reflection.tags
        if (
            self.synthesizer is not None
            and self.synthesizer.last_reflection is not None
        ):
            for self.tag in self.synthesizer.last_reflection.tags:
                self.tag_clean = str(self.tag).strip().lower()
                if self.tag_clean in self.all_target_field_names:
                    self.canonical_name = self.catalog_field_names_lower.get(
                        self.tag_clean, self.tag_clean
                    )
                    if self.canonical_name not in self.offending_fields:
                        self.offending_fields.append(self.canonical_name)

        # 2. From analysis_res.diagnostic_report.fault_culprit
        self.fault_culprit = (
            self.analysis_res.diagnostic_report.fault_culprit
            if self.analysis_res.diagnostic_report
            else (
                self.synthesizer.last_diagnostic_report.fault_culprit
                if self.synthesizer and self.synthesizer.last_diagnostic_report
                else None
            )
        )

    def _collect_culprit_offender(self) -> None:
        """Resolve the diagnostic fault culprit into offending catalog fields."""
        if self.fault_culprit:
            self.culprit_str = str(self.fault_culprit).strip()
            self.culprit_lower = self.culprit_str.lower()
            if self.culprit_lower in self.all_target_field_names:
                self.canonical_name = self.catalog_field_names_lower.get(
                    self.culprit_lower, self.culprit_lower
                )
                if self.canonical_name not in self.offending_fields:
                    self.offending_fields.append(self.canonical_name)
            else:
                self._protected_group_and_market_fields = PROTECTED_STRUCTURAL_FIELDS
                self.culprit_tokens = re.findall(
                    r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", self.culprit_str
                )
                for self.tok in self.culprit_tokens:
                    self.tok_lower = self.tok.lower()
                    if (
                        self.tok_lower in self.all_target_field_names
                        and self.tok_lower
                        not in self._protected_group_and_market_fields
                    ):
                        self.canonical_name = self.catalog_field_names_lower.get(
                            self.tok_lower, self.tok_lower
                        )
                        if self.canonical_name not in self.offending_fields:
                            self.offending_fields.append(self.canonical_name)

    def _collect_expression_offenders(self) -> None:
        """Gather offending fields from the candidate expression tokens."""
        self.cand_expr = (
            self.current.candidate.expression
            if self.current.candidate and self.current.candidate.expression
            else (
                self.latest_exp.candidate.expression
                if self.latest_exp.candidate
                else ""
            )
        )
        if self.cand_expr and (
            self.has_concentrated_weight or self.has_severe_negative
        ):
            self._protected_group_and_market_fields = PROTECTED_STRUCTURAL_FIELDS
            self.is_scale_normalized = has_division_operator(self.cand_expr)
            self.tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", self.cand_expr)
            for self.tok in self.tokens:
                self.tok_lower = self.tok.lower()
                if (
                    self.tok_lower in self.unnormalized_accounting_fields
                    or (
                        not self.is_scale_normalized
                        and self.tok_lower in self.all_target_field_names
                    )
                ) and self.tok_lower not in self._protected_group_and_market_fields:
                    self.canonical_name = self.catalog_field_names_lower.get(
                        self.tok_lower, self.tok_lower
                    )
                    if self.canonical_name not in self.offending_fields:
                        self.offending_fields.append(self.canonical_name)

    def _apply_offenders(self) -> None:
        """Exclude offending fields and record them as culprits."""
        for f in self.offending_fields:
            self.f_clean = str(f).strip()
            self._protected_fields_lower = PROTECTED_STRUCTURAL_FIELDS
            if (
                self.f_clean
                and self.f_clean.lower() not in self._protected_fields_lower
            ):
                if self.f_clean not in self.updated_excluded_fields:
                    self.updated_excluded_fields.append(self.f_clean)
            if self.f_clean and self.f_clean not in self.updated_culprits:
                self.updated_culprits.append(self.f_clean)

    def _build_analysis_output(self) -> None:
        """Build the analysis output with experiments, findings and quarantine."""
        self.output = _with_event(
            self.current,
            "analyze",
            "EXPERIMENT_ANALYZED",
            experiment_id=self.latest_exp.experiment_id,
            analysis=self.analysis_res.analysis_summary,
            trend=self.analysis_res.trend_vs_parent,
            fault_culprit=self.analysis_res.diagnostic_report.fault_culprit
            if self.analysis_res.diagnostic_report
            else None,
            stability_flag=self.analysis_res.diagnostic_report.stability_flag
            if self.analysis_res.diagnostic_report
            else None,
        )
        self.updated_exp = self.latest_exp.model_copy(
            update={"analysis": self.analysis_res.analysis_summary}
        )
        self.output["experiments"] = [
            (
                self.updated_exp.model_dump(mode="json")
                if e.experiment_id == self.latest_exp.experiment_id
                else e.model_dump(mode="json")
            )
            for e in self.current.experiments
        ]
        self.output["candidate"] = (
            self.current.candidate.model_dump(mode="json")
            if self.current.candidate
            else None
        )
        if self.current.evaluation is not None:
            self.output["evaluation"] = self.current.evaluation.model_dump(mode="json")
        self.output["current_experiment"] = self.updated_exp.model_dump(mode="json")
        self.output["findings"] = [f.model_dump(mode="json") for f in self.findings]
        if self.analysis_res.diagnostic_report is not None:
            self.output["diagnostic_report"] = (
                self.analysis_res.diagnostic_report.model_dump(mode="json")
            )
        self.output["reflection_directives"] = self.updated_directives
        self.output["diagnostic_culprits"] = self.updated_culprits
        self.output["excluded_field_names"] = self.updated_excluded_fields

        self.suspect_quarantine = [
            f
            for f in self.offending_fields
            if any(
                pat in f.lower()
                for pat in (
                    "_derivative",
                    "_diff",
                    "_change",
                    "revision_rank",
                    "sparse",
                )
            )
        ]
        if self.suspect_quarantine:
            self.output["quarantined_fields"] = list(
                dict.fromkeys(
                    (self.current.quarantined_fields or []) + self.suspect_quarantine
                )
            )
        else:
            self.output["quarantined_fields"] = list(
                self.current.quarantined_fields or []
            )

    def _narrow_cartography_contract(self) -> None:
        """Remove restricted fields from the data cartography contract."""
        if (
            self.current.data_cartography_contract is not None
            and self.current.current_hypothesis is not None
        ):
            from brain_research.application.cartography_context import (
                cartography_context_identity,
            )
            from brain_research.domain.alpha import resolve_active_catalog

            self.active_cat = resolve_active_catalog(self.current.catalog)
            self.all_restricted = [
                *self.updated_excluded_fields,
                *self.output["quarantined_fields"],
            ]
            self.restricted_lower = {
                str(f).casefold() for f in self.all_restricted if f
            }
            self.rem_fields = [
                f
                for f in self.current.data_cartography_contract.final_selected_fields
                if f in self.active_cat.field_names
                and f.casefold() not in self.restricted_lower
            ]
            self.updated_mappings = [
                m.model_copy(
                    update={
                        "selected_fields": [
                            f for f in m.selected_fields if f in self.rem_fields
                        ]
                    }
                )
                for m in self.current.data_cartography_contract.mapped_concepts
            ]
            if self.rem_fields and all(
                m.selected_fields for m in self.updated_mappings
            ):
                self.updated_contract = self.current.data_cartography_contract.model_copy(
                    update={
                        "final_selected_fields": self.rem_fields,
                        "mapped_concepts": self.updated_mappings,
                        "field_specifications": {
                            k: v
                            for k, v in self.current.data_cartography_contract.field_specifications.items()
                            if k in self.rem_fields
                        },
                    }
                )
                self.output["data_cartography_contract"] = (
                    self.updated_contract.model_dump(mode="json")
                )
                self.output["selected_prompt_fields"] = list(self.rem_fields)
                self.output["cartography_context_hash"] = cartography_context_identity(
                    self.current.current_hypothesis,
                    self.current.hypothesis_card,
                    self.active_cat,
                    self.current.simulation_settings,
                    self.all_restricted,
                )


def _analyze(state: GraphState, generator: AlphaGenerator | None = None) -> GraphState:
    return _AnalyzeStage(generator).run(state)


def _analyze_node(
    generator: AlphaGenerator | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the analysis node with generator injected for dynamic reflection."""
    return lambda state: _analyze(state, generator=generator)
