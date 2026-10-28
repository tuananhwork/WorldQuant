"""Evaluation and performance analysis nodes."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from typing import Any, cast

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.alpha_pass_report import (
    is_pass_payload,
    self_correlation_limit,
)
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.application.tracing import get_active_trace_context
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.evaluation import ScreeningEvaluationPolicy
from brain_research.domain.evaluation_submission import evaluate_simulation
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentType,
)
from brain_research.domain.models_core import (
    CandidateStatus,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
    make_failure_context,
)
from brain_research.graph.nodes.common import _with_event
from brain_research.graph.nodes.common_quarantine import (
    extract_quarantine_culprits,
    is_quarantine_trigger_failure,
)
from brain_research.graph.nodes.evaluation_analyze import (
    _AnalyzeStage,
)
from brain_research.graph.nodes.evaluation_nodes_batch_assembly import (
    _EvaluateStageBatchAssembly,
)
from brain_research.graph.nodes.evaluation_nodes_support import (
    _build_evaluation_failure_context,
    _metric_quality_issue,
    build_evaluation_reflection_feedback,
    compute_candidate_composite_score,
    sibling_support_for,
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
                logger.warning(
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
            **{
                "passed": self.best_dec.passed,
                "rejection_reasons": self.best_dec.rejection_reasons,
                "batch_evaluated": len(self.batch_evals),
                "passing_count": len(self.passing_evals),
                "reflection_feedback": self.batch_feedback,
                "composite_score": self.best_comp_score,
                **is_pass_payload(
                    self.best_dec,
                    self.best_sim.alpha_id,
                    self_correlation_limit(self.current.evaluation_policy),
                    sibling_support_for(self.current, self.best_cand.candidate_id),
                ),
            },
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


def _analyze(state: GraphState, generator: AlphaGenerator | None = None) -> GraphState:
    return _AnalyzeStage(generator).run(state)


def _analyze_node(
    generator: AlphaGenerator | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the analysis node with generator injected for dynamic reflection."""
    return lambda state: _analyze(state, generator=generator)
