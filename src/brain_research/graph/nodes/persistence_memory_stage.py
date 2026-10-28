"""Persistence memory stage: _passed_backlog_experiment, _harvest_blocked, _should_restore_passed_backlog, _PersistMemoryStage."""

from __future__ import annotations

import logging
from typing import Any, cast

from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_DB_CHECKPOINT_SAVE
from brain_research.config import load_settings
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import CandidateExperiment, ExperimentDecision
from brain_research.domain.models_core import (
    AuditEvent,
    CandidateStatus,
    ExternalOperationStatus,
    RunStatus,
    SubmissionStatus,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
    make_terminal_summary,
)
from brain_research.graph.nodes.common import (
    _with_event,
)
from brain_research.graph.operation_keys import _cap_to_cycle, _run_budget_expired

logger = logging.getLogger(__name__)


_RESTORED_BACKLOG_REASON = "RESTORED_PASSED_BACKLOG"


def _passed_backlog_experiment(current: GraphStateModel) -> CandidateExperiment | None:
    """First queued candidate that already has a passed evaluation in ``experiments``."""
    for queued in current.candidate_queue:
        for exp in current.experiments:
            if (
                exp.candidate.candidate_id == queued.candidate_id
                and exp.evaluation is not None
                and exp.evaluation.passed is True
            ):
                return exp
    return None


def _harvest_blocked(current: GraphStateModel) -> bool:
    for evt in current.audit_events:
        if (
            evt.event_type == "SUBMISSION_BLOCKED"
            and (evt.payload or {}).get("reason") == "POLICY_DISABLED"
        ):
            return True
    return False


def _should_restore_passed_backlog(current: GraphStateModel, status: RunStatus) -> bool:
    if _passed_backlog_experiment(current) is None or _run_budget_expired(current):
        return False
    if current.consecutive_duplicates >= 5:
        return False
    decision = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )
    if status == RunStatus.COMPLETED:
        return True
    if current.status in {
        RunStatus.COMPLETED_WITHOUT_SUBMISSION,
        RunStatus.BLOCKED,
    } and _harvest_blocked(current):
        return True
    return current.status == RunStatus.RUNNING and decision in {
        ExperimentDecision.PROMOTE.value,
        ExperimentDecision.PORTFOLIO_TEST.value,
    }


class _PersistMemoryStage:
    """Phase state for one `node` pass of `_persist_memory` (method-object form)."""

    def __init__(self, persist: Any) -> None:
        self.persist = persist
        self.restored = False
        self.final_budget_exhausted = False
        self.status = RunStatus.RUNNING
        self.output: GraphState = cast(GraphState, {})

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        self._mark_submission_succeeded()
        self._restore_passed_backlog()
        self._apply_experiment_cap()
        self._recover_blocked_run()
        self._update_research_memory()

        self._exclude_self_correlated_expression()

        self._decide_finish_without_submission()

        self._start_persist_output()
        self._apply_decision_flags()

        self._advance_candidate_queue()

        # Remediation BUG-02: Terminal State Guard at end of persist_memory
        if not self.restored and (
            self.final_budget_exhausted
            or self.status == RunStatus.COMPLETED_WITHOUT_SUBMISSION
        ):
            self.status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
            self.output["status"] = self.status.value
            self.output["graph_status"] = self.status.value
            self.output["next_candidate_queued"] = False
            self.terminal_reason = (
                "DUPLICATE_CIRCUIT_BREAKER"
                if self.current.consecutive_duplicates >= 5
                else "COMPLETED_WITHOUT_SUBMISSION"
            )
            self.output["terminal_summary"] = make_terminal_summary(
                self.current,
                terminal_gate="persist_memory",
                terminal_reason=self.terminal_reason,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
            ).model_dump(mode="json")

        self._save_checkpoint()
        return self.output

    def _mark_submission_succeeded(self) -> None:
        """Mark the candidate submitted when the submission succeeded."""
        self.status = (
            RunStatus.COMPLETED
            if self.current.submission is not None
            and self.current.submission.status == SubmissionStatus.SUCCEEDED
            else self.current.status
        )
        if (
            self.current.submission is not None
            and self.current.submission.status == SubmissionStatus.SUCCEEDED
        ):
            if (
                self.current.candidate
                and self.current.candidate.status != CandidateStatus.SUBMITTED
            ):
                self.current = self.current.model_copy(
                    update={
                        "candidate": self.current.candidate.model_copy(
                            update={
                                "status": CandidateStatus.SUBMITTED,
                                "alpha_id": self.current.submission.external_id
                                or self.current.candidate.alpha_id,
                            }
                        )
                    }
                )

    def _restore_passed_backlog(self) -> None:
        """Restore a passed backlog experiment as the active candidate."""
        self.restored_exp = (
            _passed_backlog_experiment(self.current)
            if _should_restore_passed_backlog(self.current, self.status)
            else None
        )
        self.restored_updates: dict[str, Any] = {}
        if self.restored_exp is not None:
            self.restored_cand = self.restored_exp.candidate.model_copy(
                update={"status": CandidateStatus.EVALUATED}
            )
            self.restored_updates = {
                "status": RunStatus.RUNNING,
                "candidate": self.restored_cand,
                "candidate_batch": [],
                "candidate_queue": [
                    q
                    for q in self.current.candidate_queue
                    if q.candidate_id != self.restored_cand.candidate_id
                ],
                "next_candidate_queued": False,
                "simulation": self.restored_exp.simulation,
                "evaluation": self.restored_exp.evaluation,
                "current_experiment": self.restored_exp,
                "optimization_report": None,
                "robustness_report": None,
                "promotion_decision": None,
                "candidate_readiness": None,
                "submission_request": None,
                "submission": None,
                "research_decision": None,
                "research_decision_reason": _RESTORED_BACKLOG_REASON,
            }
            self.restore_events = _with_event(
                self.current,
                "persist_memory",
                "PASSED_BACKLOG_RESTORED",
                candidate_id=self.restored_cand.candidate_id,
                remaining_queue=len(self.restored_updates["candidate_queue"]),
            )
            self.restored_updates["audit_events"] = [
                AuditEvent.model_validate(evt)
                for evt in self.restore_events["audit_events"]
            ]
            self.current = self.current.model_copy(update=self.restored_updates)
            self.status = RunStatus.RUNNING

    def _apply_experiment_cap(self) -> None:
        """Complete the run once the experiment cap is reached."""
        self.restored = self.restored_exp is not None
        self.exps_count = len(self.current.experiments)
        self.max_exps = _cap_to_cycle(
            self.current,
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            and self.current.research_budget.max_total_experiments > 0
            else max(self.current.policy.limits.max_iterations * 4, 4),
        )
        if (
            (self.status == RunStatus.RUNNING)
            and not self.restored
            and (
                self.exps_count >= self.max_exps
                or _run_budget_expired(self.current)
                or self.current.consecutive_duplicates >= 5
                or str(
                    getattr(
                        self.current.research_decision,
                        "value",
                        self.current.research_decision,
                    )
                ).upper()
                in ("ABANDON", "EXHAUSTED", "COMPLETED_WITHOUT_SUBMISSION")
            )
        ):
            self.status = RunStatus.COMPLETED_WITHOUT_SUBMISSION

    def _recover_blocked_run(self) -> None:
        """Resume a blocked run from the queued hypotheses when possible."""
        self._recoverable_block_events = {
            "GENERATION_BLOCKED",
            "GENERATION_FAILED",
            "DATA_CARTOGRAPHY_FAILED",
            "PLANNER_BLOCKED",
            "EXPRESSION_GATE_BLOCKED",
            "CARD_PARITY_BLOCKED",
            "TARGET_HYPOTHESIS_MISMATCH",
        }
        self._recovered_queued_hypothesis = False
        if (
            self.status
            in {
                RunStatus.BLOCKED,
                RunStatus.BLOCKED.value,
                RunStatus.FAILED,
                RunStatus.FAILED.value,
            }
            or str(self.status) in ("BLOCKED", "FAILED")
        ) and any(
            (
                isinstance(evt, dict)
                and evt.get("event_type") in self._recoverable_block_events
            )
            or getattr(evt, "event_type", None) in self._recoverable_block_events
            for evt in (self.current.audit_events or [])
        ):
            if self.current.hypothesis_queue and not (
                self.exps_count >= self.max_exps
                or _run_budget_expired(self.current)
                or self.current.consecutive_duplicates >= 5
            ):
                self.status = RunStatus.RUNNING
                self._recovered_queued_hypothesis = True
                self.current = self.current.model_copy(
                    update={
                        "status": RunStatus.RUNNING,
                        "research_decision": ExperimentDecision.NEW_HYPOTHESIS,
                        "current_hypothesis": None,
                        "data_cartography_contract": None,
                        "cartography_context_hash": None,
                        "selected_prompt_fields": [],
                        "candidate": None,
                        "candidate_queue": [],
                        "next_candidate_queued": False,
                    }
                )
            else:
                self.status = RunStatus.COMPLETED_WITHOUT_SUBMISSION

    def _update_research_memory(self) -> None:
        """Fold experiments, hypotheses and findings into research memory."""
        self.memory = (
            ResearchMemory.from_payload(self.current.research_memory)
            if self.current.research_memory
            else ResearchMemory()
        )
        for self.exp in self.current.experiments:
            if not any(
                e.experiment_id == self.exp.experiment_id
                for e in self.memory.experiments
            ):
                self.memory.add_experiment(self.exp)
        for self.hyp in self.current.hypotheses:
            self.memory.add_hypothesis(self.hyp)
        if self.current.current_hypothesis is not None:
            self.memory.add_hypothesis(self.current.current_hypothesis)
        for self.finding in self.current.findings:
            self.memory.add_finding(self.finding)

        if (
            self.current.promotion_decision is not None
            and self.current.promotion_decision.promoted
        ):
            self.expr = (
                self.current.candidate.expression if self.current.candidate else None
            )
            self.cat_val = (
                self.memory.cartography.infer_category(self.expr or "")
                if self.expr
                else "general"
            )
            self.memory.cartography.record_promoted_alpha(
                str(self.cat_val), expression=self.expr
            )

    def _exclude_self_correlated_expression(self) -> None:
        """Record self-correlation failures of a submitted alpha."""
        if (
            self.current.submission is not None
            and self.current.submission.status == SubmissionStatus.FAILED
        ):
            self.evidence_refs = self.current.submission.evidence_refs or []
            self.refs_str = " ".join(self.evidence_refs)
            self.is_self_corr = (
                "selfCorrelation" in self.refs_str
                or "SELF_CORRELATION" in self.refs_str
                or "self_correlation" in self.refs_str
                or any(
                    chk.get("name") in ("SELF_CORRELATION", "selfCorrelation")
                    and str(chk.get("result", "")).upper()
                    in ("FAIL", "FAILED", "ERROR", "WARNING")
                    for chk in (self.current.submission.checks or [])
                    if isinstance(chk, dict)
                )
                or (
                    self.current.submission.self_correlation is not None
                    and self.current.submission.self_correlation
                    >= load_settings().evaluation_max_correlation
                )
            )
            if self.is_self_corr:
                self.c_expr = (
                    self.current.candidate.expression
                    if self.current.candidate
                    else self.current.submission.expression
                )
                self.c_fp = (
                    self.current.candidate.fingerprint
                    if self.current.candidate
                    else self.current.submission.candidate_fingerprint
                )
                if self.c_expr:
                    self.corr_val = (
                        self.current.submission.self_correlation
                        if self.current.submission.self_correlation is not None
                        else 0.9855
                    )
                    self.corr_id = (
                        self.current.submission.alpha_id
                        or self.current.submission.external_id
                    )
                    self.toxic_denoms: list[str] = []
                    self.toxic_ops: list[str] = []
                    self.raw_payload = self.current.submission.raw_payload or {}
                    try:
                        from brain_research.application.evaluator import (
                            CorrelationFeedbackParser,
                        )

                        self.fb = CorrelationFeedbackParser.parse_submit_response(
                            alpha_id=self.corr_id or "unknown",
                            status_code=403,
                            response_json=self.raw_payload,
                            expression=self.c_expr,
                        )
                        if self.fb is not None:
                            if self.fb.max_correlation > 0:
                                self.corr_val = max(
                                    self.corr_val, self.fb.max_correlation
                                )
                            self.toxic_denoms = self.fb.detected_toxic_denominators
                            self.toxic_ops = self.fb.detected_toxic_operators
                            if self.fb.correlated_records and not self.corr_id:
                                self.corr_id = self.fb.correlated_records[
                                    0
                                ].target_alpha_id
                    except Exception:
                        logger.warning(
                            "Correlation feedback extraction failed", exc_info=True
                        )

                    self.memory.record_actual_correlation(
                        expression=self.c_expr,
                        max_correlation=self.corr_val,
                        correlated_alpha_id=self.corr_id,
                        fingerprint=self.c_fp,
                        toxic_denominators=self.toxic_denoms,
                        toxic_operators=self.toxic_ops,
                    )

    def _decide_finish_without_submission(self) -> None:
        """Decide whether the run finishes without a submission."""
        self.cand_status = (
            self.current.candidate.status if self.current.candidate else None
        )
        self.sim_status = (
            self.current.simulation.status if self.current.simulation else None
        )
        self.is_cand_done = self.cand_status in {
            CandidateStatus.BLOCKED,
            CandidateStatus.DUPLICATE,
            CandidateStatus.EVALUATED,
            CandidateStatus.REJECTED_EARLY,
            CandidateStatus.REJECTED_PREFLIGHT,
        } or self.sim_status in {
            ExternalOperationStatus.FAILED,
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            "FAILED",
            "UNKNOWN_EXTERNAL_RESULT",
        }
        self.decision_value = (
            self.current.research_decision.value
            if isinstance(self.current.research_decision, ExperimentDecision)
            else self.current.research_decision
        )
        self.can_finish_without_submission = (
            not self.restored
            and (self.is_cand_done or self.current.candidate is None)
            and not self.current.candidate_queue
            and not self.current.next_candidate_queued
            and (
                (
                    not self.current.hypothesis_queue
                    and (
                        self.exps_count >= self.max_exps
                        or _run_budget_expired(self.current)
                    )
                )
                or self.decision_value
                in {
                    ExperimentDecision.PROMOTE.value,
                    ExperimentDecision.PORTFOLIO_TEST.value,
                    ExperimentDecision.ABANDON.value,
                }
            )
            and (
                self.current.submission is None
                or self.current.submission.status != SubmissionStatus.SUCCEEDED
            )
            # Fixture workflows are used to exercise queue/routing behavior;
            # keep their final graph state exploratory so callers can inspect
            # the evaluated candidate instead of treating the adapter stub as
            # a completed production run.
            and self.current.adapter_mode != "fixture"
        )
        if self.can_finish_without_submission:
            self.status = RunStatus.COMPLETED_WITHOUT_SUBMISSION

    def _start_persist_output(self) -> None:
        """Start the persisted output and restored candidate payload."""
        self.output = _with_event(
            self.current, "persist_memory", "MEMORY_PERSISTED", status=self.status.value
        )
        self.output["status"] = self.status.value
        self.output["research_memory"] = self.memory.model_dump(mode="json")
        if self.restored and self.current.candidate is not None:
            self.output.update(
                {
                    "status": RunStatus.RUNNING.value,
                    "graph_status": RunStatus.RUNNING.value,
                    "candidate": self.current.candidate.model_dump(mode="json"),
                    "candidate_id": self.current.candidate.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in self.current.candidate_queue
                    ],
                    "next_candidate_queued": False,
                    "simulation": self.current.simulation.model_dump(mode="json")
                    if self.current.simulation is not None
                    else cast(Any, None),
                    "evaluation": self.current.evaluation.model_dump(mode="json")
                    if self.current.evaluation is not None
                    else cast(Any, None),
                    "current_experiment": self.current.current_experiment.model_dump(
                        mode="json"
                    )
                    if self.current.current_experiment is not None
                    else None,
                    "optimization_report": None,
                    "robustness_report": None,
                    "promotion_decision": None,
                    "candidate_readiness": None,
                    "submission_request": cast(Any, None),
                    "submission": None,
                    "research_decision_reason": _RESTORED_BACKLOG_REASON,
                }
            )

    def _apply_decision_flags(self) -> None:
        """Carry the research decision and hard-stop flags into the output."""
        if self._recovered_queued_hypothesis:
            self.output.update(
                {
                    "graph_status": RunStatus.RUNNING.value,
                    "current_hypothesis": None,
                    "data_cartography_contract": None,
                    "cartography_context_hash": None,
                    "selected_prompt_fields": [],
                    "candidate": None,
                    "candidate_queue": [],
                    "next_candidate_queued": False,
                }
            )
        # Remediation BUG-04: Preserve research_decision for downstream routing and history
        if self.current.research_decision is not None:
            self.output["research_decision"] = (
                self.current.research_decision.value
                if isinstance(self.current.research_decision, ExperimentDecision)
                else str(self.current.research_decision)
            )
        else:
            self.output["research_decision"] = None

        self.hard_system_stops = {
            RunStatus.PAUSED.value,
            RunStatus.BLOCKED.value,
            RunStatus.RATE_LIMITED.value,
            RunStatus.AUTH_REQUIRED.value,
        }
        # Remediation BUG-01: Tuyệt đối không chèn dummy experiment cho candidate mới tại đây.
        # Danh sách experiments chỉ được cập nhật bởi node evaluate_candidate khi mô phỏng hoàn tất.

        # Remediation BUG-02: Check budget exhausted status
        self.final_exps = self.current.experiments
        self.final_exps_count = len(self.final_exps)
        self.final_budget_exhausted = (
            (self.final_exps_count >= self.max_exps)
            or _run_budget_expired(self.current)
            or (self.current.consecutive_duplicates >= 5)
        )

    def _advance_candidate_queue(self) -> None:
        """Advance to the next queued candidate when the current one is done."""
        if (
            self.is_cand_done
            and not self.restored
            and not self.current.next_candidate_queued
            and self.current.candidate_queue
            and self.status.value not in self.hard_system_stops
            and self.status != RunStatus.COMPLETED_WITHOUT_SUBMISSION
            and self.status.value != RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            and not self.final_budget_exhausted
        ):
            self.next_cand = self.current.candidate_queue[0]
            self.remaining_queue = self.current.candidate_queue[1:]
            self.status = RunStatus.RUNNING
            self.output.update(
                {
                    "status": RunStatus.RUNNING.value,
                    "graph_status": RunStatus.RUNNING.value,
                    "candidate": self.next_cand.model_dump(mode="json"),
                    "candidate_id": self.next_cand.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in self.remaining_queue
                    ],
                    "next_candidate_queued": True,
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "failure_context": (
                        self.current.failure_context.model_dump(mode="json")
                        if self.current.failure_context is not None
                        else None
                    ),
                    "reflection_directives": list(
                        self.current.reflection_directives or []
                    ),
                    "diagnostic_culprits": list(self.current.diagnostic_culprits or []),
                }
            )

    def _save_checkpoint(self) -> None:
        """Persist the run state through the checkpoint callback."""
        if self.persist is not None:
            self.persisted_state = self.current.to_state()
            self.persisted_state.update(self.output)
            with LangfuseTracer.trace_span(
                OBS_DB_CHECKPOINT_SAVE,
                input_data={
                    "run_id": self.current.run_id,
                    "iteration_id": self.current.iteration_id,
                    "status": self.status.value,
                    "experiment_count": len(self.current.experiments),
                    "finding_count": len(self.current.findings),
                },
                metadata={
                    "run_id": self.current.run_id,
                    "iteration_id": self.current.iteration_id,
                },
            ) as self.checkpoint_obs:
                self.persist(GraphStateModel.from_state(self.persisted_state))
                if self.checkpoint_obs is not None and hasattr(
                    self.checkpoint_obs, "update"
                ):
                    try:
                        self.checkpoint_obs.update(
                            output={
                                "persisted": True,
                                "status": self.status.value,
                                "experiment_count": len(self.current.experiments),
                            }
                        )
                    except Exception:
                        logger.debug("Suppressed exception in node()", exc_info=True)
                        pass
