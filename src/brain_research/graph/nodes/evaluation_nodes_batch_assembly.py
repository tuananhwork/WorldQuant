"""Evaluation nodes batch assembly: _EvaluateStageBatchAssembly."""

from __future__ import annotations

import logging
import uuid

from brain_research.application.alpha_pass_report import (
    is_pass_payload,
    self_correlation_limit,
)
from brain_research.application.dynamic_diagnostic import (
    build_simulation_diagnostics,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.domain.evaluation_submission import evaluate_simulation
from brain_research.domain.models import CandidateExperiment, ExperimentType
from brain_research.domain.models_core import CandidateStatus, RunStatus
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.run_state import (
    GraphState,
    make_failure_context,
)
from brain_research.graph.nodes.common import (
    _with_event,
)
from brain_research.graph.nodes.evaluation_nodes_base import _EvaluateStageBase
from brain_research.graph.nodes.evaluation_nodes_support import (
    _build_evaluation_failure_context,
    _metric_quality_issue,
    build_evaluation_reflection_feedback,
    compute_candidate_composite_score,
    sibling_support_for,
)

logger = logging.getLogger(__name__)


class _EvaluateStageBatchAssembly(_EvaluateStageBase):
    def _build_failed_batch_experiment(self) -> None:
        """Build the failed-simulation decision and experiment for a batch item."""
        self.failure_code = (
            self.sim_res.error_code or f"SIMULATION_{self.sim_res.status.value}"
        )
        self.fc = self.sim_res.failure_context or make_failure_context(
            self.current, self.failure_code
        )
        self.active_policy = self.current.evaluation_policy
        self.expr_str = self.cand.expression
        self.diagnostics = build_simulation_diagnostics(
            self.sim_res.checks,
            self.sim_res.metrics,
            self.expr_str,
            policy=self.active_policy,
        )
        self.pol_ver = (
            self.current.policy.version
            if (self.current.policy and self.current.policy.version)
            else "v1"
        )
        self.decision = EvaluationDecision(
            candidate_id=self.cand_id_str,
            policy_version=self.pol_ver,
            passed=False,
            rejection_reasons=[self.failure_code],
            failure_context=self.fc,
            diagnostic_feedback=self.diagnostics,
        )
        self.evaluated_candidate = self.cand.model_copy(
            update={"status": CandidateStatus.REJECTED_EARLY}
        )
        self.exp = CandidateExperiment(
            candidate=self.evaluated_candidate,
            simulation=self.sim_res,
            evaluation=self.decision,
            decision=self.decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=self.parent_exp_id,
            hypothesis_id=self.hyp_id,
            experiment_type=self.exp_type,
            metrics=dict(self.sim_res.metrics or {}),
            rejection_reasons=list(self.decision.rejection_reasons),
            lineage=list(self.evaluated_candidate.lineage),
        )
        self.batch_evals.append(
            (
                self.evaluated_candidate,
                self.sim_res,
                self.decision,
                self.exp,
            )
        )

    def _evaluate_batch_metrics(self) -> None:
        """Run the evaluation agent over a successful batch simulation."""
        self.metric_quality_issue = _metric_quality_issue(self.sim_res)
        self.decision = (
            self.evaluation_agent.evaluate(
                candidate_id=self.cand.candidate_id,
                simulation=self.sim_res,
            )
            if self.evaluation_agent is not None
            else evaluate_simulation(
                candidate_id=self.cand.candidate_id,
                metrics=self.sim_res.metrics,
                metric_sets=self.sim_res.metric_sets,
                policy=self.current.evaluation_policy,
                metrics_source=self.sim_res.metrics_source,
                quality_grade=self.sim_res.quality_grade,
                checks=self.sim_res.checks,
                provenance=self.sim_res.provenance,
                fitness_mode=self.sim_res.fitness_mode,
                train_dataset_id=self.sim_res.train_dataset_id,
                test_dataset_id=self.sim_res.test_dataset_id,
                holdout_is_derived=self.sim_res.holdout_is_derived,
            )
        )
        self.active_policy = self.current.evaluation_policy
        self.diagnostics = build_simulation_diagnostics(
            self.sim_res.checks,
            self.sim_res.metrics,
            self.cand.expression,
            policy=self.active_policy,
        )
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
        if self.diagnostics:
            self.decision = self.decision.model_copy(
                update={"diagnostic_feedback": self.diagnostics}
            )
        self.evaluated_candidate = self.cand.model_copy(
            update={"status": CandidateStatus.EVALUATED}
        )
        self.exp = CandidateExperiment(
            candidate=self.evaluated_candidate,
            simulation=self.sim_res,
            evaluation=self.decision,
            decision=self.decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=self.parent_exp_id,
            hypothesis_id=self.hyp_id,
            experiment_type=self.exp_type,
            metrics=dict(self.sim_res.metrics),
            rejection_reasons=list(self.decision.rejection_reasons),
            lineage=list(self.evaluated_candidate.lineage),
        )
        self.cand_checks_summary = {
            str(c.get("name", "")): str(c.get("result", ""))
            for c in (self.sim_res.checks or [])
            if isinstance(c, dict) and c.get("name")
        }

    def _gate_batch_self_correlation(self) -> None:
        """Fetch the remote self-correlation check for a passing batch candidate."""
        self.cand_self_corr_val: float | None = None
        if (
            self.decision.passed
            and self.cand_checks_summary.get("SELF_CORRELATION") == "PENDING"
            and self.sim_res.alpha_id
            and self.browser is not None
            and hasattr(self.browser, "fetch_alpha_check")
        ):
            try:
                self.remote_checks = self.browser.fetch_alpha_check(
                    self.sim_res.alpha_id
                )
                if "SELF_CORRELATION" in self.remote_checks:
                    self.sc_chk = self.remote_checks["SELF_CORRELATION"]
                    self.cand_checks_summary["SELF_CORRELATION"] = str(
                        self.sc_chk.get("result", "PENDING")
                    )
                    if self.sc_chk.get("value") is not None:
                        try:
                            self.cand_self_corr_val = float(self.sc_chk["value"])
                        except ValueError, TypeError:
                            pass
                    self.updated_scorecard = dict(self.decision.scorecard or {})
                    if self.cand_self_corr_val is not None:
                        self.updated_scorecard["self_correlation"] = (
                            self.cand_self_corr_val
                        )
                    if self.sc_chk.get("result") == "FAIL":
                        self.decision = self.decision.model_copy(
                            update={
                                "passed": False,
                                "scorecard": self.updated_scorecard,
                                "rejection_reasons": [
                                    *self.decision.rejection_reasons,
                                    f"WQ_CHECK_FAILED:SELF_CORRELATION (score={self.cand_self_corr_val})",
                                ],
                            }
                        )
                    elif self.cand_self_corr_val is not None:
                        self.decision = self.decision.model_copy(
                            update={"scorecard": self.updated_scorecard}
                        )
            except Exception as exc:
                logger.warning(
                    "Failed gated self-correlation check for alpha %s: %s",
                    self.sim_res.alpha_id,
                    exc,
                )

    def _finalize_batch_experiment(self) -> None:
        """Attach the decision to the experiment and queue it for ranking."""
        self.exp = self.exp.model_copy(
            update={
                "evaluation": self.decision,
                "decision": self.decision,
                "rejection_reasons": list(self.decision.rejection_reasons),
            }
        )
        self.batch_evals.append(
            (
                self.evaluated_candidate,
                self.sim_res,
                self.decision,
                self.exp,
            )
        )
        self.cand_units_msg = next(
            (
                c.get("message")
                for c in (self.sim_res.checks or [])
                if isinstance(c, dict) and c.get("name") == "UNITS" and c.get("message")
            ),
            None,
        )
        self.cand_comp_score = round(
            compute_candidate_composite_score(
                self.sim_res.metrics or {},
                self.sim_res.checks,
                self.decision.passed,
            ),
            4,
        )

    def _close_batch_eval_span(self) -> None:
        """Update the evaluation span with the verdict and metrics."""
        if self.eval_span_obs is not None and hasattr(self.eval_span_obs, "update"):
            try:
                self.eval_span_obs.update(
                    output={
                        "passed": self.decision.passed,
                        "verdict": "PASSED" if self.decision.passed else "REJECTED",
                        "sharpe": (self.sim_res.metrics or {}).get("sharpe"),
                        "fitness": (self.sim_res.metrics or {}).get("fitness"),
                        "turnover": (self.sim_res.metrics or {}).get("turnover"),
                        "returns": (self.sim_res.metrics or {}).get("returns"),
                        "pnl": (self.sim_res.metrics or {}).get("pnl"),
                        "composite_score": self.cand_comp_score,
                        "self_correlation": self.cand_self_corr_val,
                        "rejection_reasons": self.decision.rejection_reasons,
                        "checks_summary": self.cand_checks_summary,
                        "units_warning": self.cand_units_msg,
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

    def _record_batch_metric_scores(self) -> None:
        """Record per-metric trace scores for the batch item."""
        self.sim_m = self.sim_res.metrics or {}
        self.sharpe_val = self.sim_m.get("sharpe")
        self.fitness_val = self.sim_m.get("fitness")
        self.turnover_val = self.sim_m.get("turnover")
        self.margin_val = self.sim_m.get("margin")
        self.max_dd_val = (
            self.sim_m.get("drawdown")
            if self.sim_m.get("drawdown") is not None
            else self.sim_m.get("draw_down")
        )
        self.verdict_str = "PASSED" if self.decision.passed else "REJECTED"

        LangfuseTracer.record_score(
            name="evaluation_passed",
            value=bool(self.decision.passed),
            data_type="BOOLEAN",
            metadata={"candidate_id": self.cand_id_str},
            trace_id=self.target_trace_id,
            observation_id=self.obs_id,
        )
        LangfuseTracer.record_score(
            name="evaluation_verdict",
            value=self.verdict_str,
            data_type="CATEGORICAL",
            metadata={"candidate_id": self.cand_id_str},
            trace_id=self.target_trace_id,
            observation_id=self.obs_id,
        )
        if self.sharpe_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="sharpe_ratio",
                    value=float(self.sharpe_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass
        if self.fitness_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="fitness",
                    value=float(self.fitness_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass
        if self.turnover_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="turnover",
                    value=float(self.turnover_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass
        if self.margin_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="margin",
                    value=float(self.margin_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass
        if self.max_dd_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="max_drawdown",
                    value=float(self.max_dd_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass

    def _record_batch_summary_scores(self) -> None:
        """Record composite and rejection trace scores for the batch item."""
        self.returns_val = self.sim_m.get("returns")
        if self.returns_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="returns",
                    value=float(self.returns_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass

        LangfuseTracer.record_score(
            name="composite_score",
            value=self.cand_comp_score,
            data_type="NUMERIC",
            metadata={"candidate_id": self.cand_id_str},
            trace_id=self.target_trace_id,
            observation_id=self.obs_id,
        )

        if self.cand_self_corr_val is not None:
            try:
                LangfuseTracer.record_score(
                    name="self_correlation",
                    value=float(self.cand_self_corr_val),
                    data_type="NUMERIC",
                    metadata={"candidate_id": self.cand_id_str},
                    trace_id=self.target_trace_id,
                    observation_id=self.obs_id,
                )
            except ValueError, TypeError:
                pass

        if not self.decision.passed and self.decision.rejection_reasons:
            self.primary_fail = str(self.decision.rejection_reasons[0])
            LangfuseTracer.record_score(
                name="primary_failure_reason",
                value=self.primary_fail,
                data_type="CATEGORICAL",
                metadata={"candidate_id": self.cand_id_str},
                trace_id=self.target_trace_id,
                observation_id=self.obs_id,
            )

    def _build_failed_single(self) -> None:
        """Build the failed-simulation decision and experiment."""
        self.failure_code = (
            self.simulation.error_code or f"SIMULATION_{self.simulation.status.value}"
        )
        self.fc = self.simulation.failure_context or make_failure_context(
            self.current, self.failure_code
        )
        self.active_policy = self.current.evaluation_policy
        self.expr_str = self.active_candidate.expression
        self.single_diagnostics = build_simulation_diagnostics(
            self.simulation.checks,
            self.simulation.metrics,
            self.expr_str,
            policy=self.active_policy,
        )
        self.cand_id = self.active_candidate.candidate_id
        self.pol_ver = (
            self.current.policy.version
            if (self.current.policy and self.current.policy.version)
            else "v1"
        )
        self.decision = EvaluationDecision(
            candidate_id=self.cand_id,
            policy_version=self.pol_ver,
            passed=False,
            rejection_reasons=[self.failure_code],
            failure_context=self.fc,
            diagnostic_feedback=self.single_diagnostics,
        )
        self.single_feedback: str | None = build_evaluation_reflection_feedback(
            self.active_candidate.expression,
            self.simulation.metrics if self.simulation else {},
            self.decision.rejection_reasons,
            policy=self.current.evaluation_policy,
        )
        self.evaluated_candidate = self.active_candidate.model_copy(
            update={"status": CandidateStatus.REJECTED_EARLY}
        )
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
        self.exp = CandidateExperiment(
            candidate=self.evaluated_candidate,
            simulation=self.simulation,
            evaluation=self.decision,
            decision=self.decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=self.parent_exp_id,
            hypothesis_id=self.hyp_id,
            experiment_type=self.exp_type,
            metrics=dict(self.simulation.metrics or {}),
            rejection_reasons=list(self.decision.rejection_reasons),
            lineage=list(self.evaluated_candidate.lineage),
        )

    def _emit_failed_single(self) -> GraphState:
        """Emit the evaluation output for a failed single simulation."""
        self.output = _with_event(
            self.current,
            "evaluate",
            "EVALUATION_COMPLETED",
            **{
                "passed": False,
                "rejection_reasons": self.decision.rejection_reasons,
                "reflection_feedback": self.single_feedback,
                **is_pass_payload(
                    self.decision,
                    self.simulation.alpha_id if self.simulation else None,
                    self_correlation_limit(self.current.evaluation_policy),
                    sibling_support_for(self.current, self.decision.candidate_id),
                ),
            },
        )
        self.output["evaluation"] = self.decision.model_dump(mode="json")
        self.output["evaluation_status"] = "FAILED"
        self.output["reflection_feedback"] = self.single_feedback
        if self.decision.failure_context is not None:
            self.output["failure_context"] = self.decision.failure_context.model_dump(
                mode="json"
            )
        self.output["candidate"] = self.evaluated_candidate.model_dump(mode="json")
        self.output["current_experiment"] = self.exp.model_dump(mode="json")
        self.output["experiments"] = [
            *[e.model_dump(mode="json") for e in self.current.experiments],
            self.exp.model_dump(mode="json"),
        ]
        self.output["status"] = RunStatus.RUNNING.value
        self.directives = list(self.current.reflection_directives)
        if self.failure_code not in self.directives:
            self.directives.append(self.failure_code)
        self.output["reflection_directives"] = self.directives
        return self.output

    def _build_single_output(self) -> None:
        """Build the evaluation output with feedback and diagnostics."""
        self.single_feedback = (
            build_evaluation_reflection_feedback(
                self.active_candidate.expression,
                self.simulation.metrics if self.simulation else {},
                self.decision.rejection_reasons,
                policy=self.current.evaluation_policy,
            )
            if not self.decision.passed
            else None
        )
        self.active_policy = self.current.evaluation_policy
        self.single_diagnostics = build_simulation_diagnostics(
            self.simulation.checks,
            self.simulation.metrics,
            self.active_candidate.expression,
            policy=self.active_policy,
        )
        if self.single_diagnostics:
            self.decision = self.decision.model_copy(
                update={"diagnostic_feedback": self.single_diagnostics}
            )
        if not self.decision.passed and self.decision.failure_context is None:
            self.fc = _build_evaluation_failure_context(
                self.current,
                self.decision.rejection_reasons,
                self.simulation.metrics if self.simulation else {},
                self.simulation.checks if self.simulation else [],
            )
            self.decision = self.decision.model_copy(
                update={"failure_context": self.fc}
            )
        self.output = _with_event(
            self.current,
            "evaluate",
            "EVALUATION_COMPLETED",
            **{
                "passed": self.decision.passed,
                "rejection_reasons": self.decision.rejection_reasons,
                "reflection_feedback": self.single_feedback,
                **is_pass_payload(
                    self.decision,
                    self.simulation.alpha_id if self.simulation else None,
                    self_correlation_limit(self.current.evaluation_policy),
                    sibling_support_for(self.current, self.decision.candidate_id),
                ),
            },
        )
        self.output["evaluation"] = self.decision.model_dump(mode="json")
        self.output["evaluation_status"] = (
            "PASSED" if self.decision.passed else "FAILED"
        )
        self.output["reflection_feedback"] = self.single_feedback
        self.output["quarantined_fields"] = list(self.current.quarantined_fields or [])
        if self.single_self_corr_val is not None:
            self.output["self_correlation"] = self.single_self_corr_val

    def _assemble_single_experiment(self) -> GraphState:
        """Assemble the experiment and final output for a single candidate."""
        self.evaluated_candidate = self.active_candidate.model_copy(
            update={"status": CandidateStatus.EVALUATED}
        )
        self.output["candidate"] = self.evaluated_candidate.model_dump(mode="json")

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

        self.new_experiment = CandidateExperiment(
            candidate=self.evaluated_candidate,
            simulation=self.simulation,
            evaluation=self.decision,
            decision=self.decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=self.parent_exp_id,
            hypothesis_id=self.hyp_id,
            experiment_type=self.exp_type,
            metrics=dict(self.simulation.metrics),
            rejection_reasons=list(self.decision.rejection_reasons),
            lineage=list(self.evaluated_candidate.lineage),
        )

        self.output["experiments"] = [
            *[
                experiment.model_dump(mode="json")
                for experiment in self.current.experiments
            ],
            self.new_experiment.model_dump(mode="json"),
        ]
        self.output["current_experiment"] = self.new_experiment.model_dump(mode="json")
        self.output["candidate_batch"] = []
        self.output["simulation_batch"] = []
        self.output["status"] = RunStatus.RUNNING.value
        return self.output
