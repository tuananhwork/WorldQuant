"""Memory persistence and conditional routing nodes."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any, Literal, cast

from langgraph.graph import END

from brain_research.application.routing_policy import (
    candidate_already_optimized,
    evaluation_belongs_to_candidate,
    optimizer_route,
)
from brain_research.application.tracing import (
    LangfuseTracer,
)
from brain_research.domain.manager import (
    ResearchAction,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AuditEvent,
    CandidateExperiment,
    CandidateStatus,
    ExperimentDecision,
    ExternalOperationStatus,
    RunStatus,
    SubmissionStatus,
)
from brain_research.graph.nodes.common import (
    PersistCallback,
    _research_memory_from_payload,
    _with_event,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    make_terminal_summary,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
)

logger = logging.getLogger(__name__)


# [GUARD:TERMINAL_STATUS] Single source of truth for statuses that must stop routing.
_TERMINAL_RUN_STATUSES: frozenset[str] = frozenset(
    {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }
)


def _route_after_policy(
    state: GraphState,
) -> Literal["load_catalog", "browser_simulate"]:
    return (
        "load_catalog"
        if state.get("workflow_mode")
        in {
            "autonomous",
            "robustness_test",
            "portfolio_test",
            "multi_fidelity",
            "screening",
        }
        else "browser_simulate"
    )


def _route_after_research(
    state: GraphState,
) -> Literal["research_manager", "persist_memory"]:
    return (
        "research_manager"
        if state.get("status") != RunStatus.BLOCKED.value
        else "persist_memory"
    )


_BREAKER_PIVOT_REASONS = frozenset(
    {
        "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
        "SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
        "JUMP_CIRCUIT_BREAKER_TRIGGERED",
    }
)


def _is_processed_candidate(current: GraphStateModel) -> bool:
    """Whether the current candidate already has a simulation or evaluation record."""
    candidate = current.candidate
    if candidate is None:
        return False
    processed_statuses = {
        "EVALUATED",
        "SIMULATED",
        "DUPLICATE",
        "BLOCKED",
        "REJECTED_EARLY",
        "CONTRACT_GATE_BLOCKED",
    }
    cand_status = candidate.status
    cand_status_str = (
        cand_status.value if hasattr(cand_status, "value") else str(cand_status)
    )
    if cand_status_str in processed_statuses:
        return True
    if any(
        getattr(e.candidate, "candidate_id", None) == candidate.candidate_id
        for e in current.experiments
        if getattr(e, "candidate", None)
    ):
        return True
    return bool(
        current.evaluation
        and getattr(current.evaluation, "candidate_id", None) == candidate.candidate_id
    )


def _has_actionable_candidate(current: GraphStateModel) -> bool:
    """Whether the current candidate carries a concrete (non-placeholder) expression."""
    cand_expr = (
        getattr(current.candidate, "expression", None) if current.candidate else None
    )
    return bool(
        cand_expr
        and str(cand_expr).strip() not in ("", "PENDING_GENERATION")
        and not str(cand_expr).strip().startswith("PENDING_")
        and getattr(current.candidate, "candidate_id", "") != "candidate-fixture"
    )


def _route_after_manager(
    state: GraphState,
) -> Literal[
    "hypothesis_agent",
    "robustness_agent",
    "static_validate",
    "persist_memory",
    "expression_agent",
]:
    current = GraphStateModel.from_state(state)
    has_concrete_candidate = (
        current.candidate is not None
        and current.candidate.expression.strip() not in {"", "PENDING_GENERATION"}
        and current.candidate.candidate_id != "candidate-fixture"
    )
    is_processed_candidate = has_concrete_candidate and _is_processed_candidate(current)

    alloc_dict = state.get("research_allocation")
    # [GUARD:TERMINATE] A blocked terminal allocation wins over candidate/decision
    # restoration paths below.
    if (
        alloc_dict
        and alloc_dict.get("action")
        in {ResearchAction.TERMINATE.value, ResearchAction.ABANDON_BRANCH.value}
        and state.get("status") == RunStatus.BLOCKED.value
    ):
        return "persist_memory"

    decision_val = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )
    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    is_unprocessed_restored_candidate = (
        has_concrete_candidate
        and not is_processed_candidate
        and current.research_decision is None
    )
    if is_unprocessed_restored_candidate:
        return "static_validate"

    if not alloc_dict:
        return "hypothesis_agent"
    action = alloc_dict.get("action")
    if action in (
        ResearchAction.RUN_ROBUSTNESS.value,
        ResearchAction.PROMOTE_ALPHA.value,
    ) and _has_actionable_candidate(current):
        # [GUARD:PROMOTION_CERT] Promotion is the only producer of the readiness
        # certificate; never jump straight to submit_preflight.
        return "robustness_agent"
    return "hypothesis_agent"
    return "hypothesis_agent"


def _route_after_expression(
    state: GraphState,
) -> Literal["static_validate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = _TERMINAL_RUN_STATUSES
    raw_status = (
        current.status.value
        if hasattr(current.status, "value")
        else str(current.status)
    )
    if (
        raw_status in terminal_statuses
        or state.get("status") in terminal_statuses
        or current.candidate is None
        or (
            current.candidate
            and (
                current.candidate.expression in ("", "PENDING_GENERATION")
                or current.candidate.status
                in {
                    CandidateStatus.BLOCKED,
                    CandidateStatus.BLOCKED.value,
                    CandidateStatus.REJECTED_EARLY,
                    CandidateStatus.REJECTED_EARLY.value,
                    CandidateStatus.REJECTED_PREFLIGHT,
                    CandidateStatus.REJECTED_PREFLIGHT.value,
                    CandidateStatus.DUPLICATE,
                    CandidateStatus.DUPLICATE.value,
                }
            )
        )
    ):
        return "persist_memory"
    return "static_validate"


def _route_after_static_validate(
    state: GraphState,
) -> Literal["dedupe", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.candidate and current.candidate.status in {
        CandidateStatus.BLOCKED,
        CandidateStatus.BLOCKED.value,
    }:
        return "persist_memory"
    terminal_statuses = _TERMINAL_RUN_STATUSES
    if current.status in terminal_statuses:
        return "persist_memory"
    return "dedupe"


def _route_after_dedupe(
    state: GraphState,
    force_screening: bool | None = None,
) -> Literal["screening_simulate", "browser_simulate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if current.candidate is None:
        return "persist_memory"
    if current.candidate.status in {
        CandidateStatus.DUPLICATE,
        CandidateStatus.REJECTED_EARLY,
    }:
        return "persist_memory"
    terminal_statuses = _TERMINAL_RUN_STATUSES
    if current.status in terminal_statuses:
        return "persist_memory"

    is_screening = (
        force_screening
        if force_screening is not None
        else (
            bool(state.get("enable_screening", False))
            or getattr(current.policy, "enable_screening", False)
            or current.workflow_mode in ("multi_fidelity", "screening")
        )
    )
    if is_screening:
        return "screening_simulate"
    return "browser_simulate"


def _route_after_screening_evaluate(
    state: GraphState,
) -> Literal["browser_simulate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    if (
        current.candidate is None
        or current.candidate.status == CandidateStatus.REJECTED_EARLY
    ):
        return "persist_memory"

    screening_eval = state.get("screening_evaluation")
    if screening_eval and not screening_eval.get("passed"):
        return "persist_memory"

    return "browser_simulate"


def _route_after_simulation(
    state: GraphState,
) -> Literal["evaluate", "reconcile", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = _TERMINAL_RUN_STATUSES
    status_val = (
        current.status.value
        if hasattr(current.status, "value")
        else str(current.status)
    )
    if status_val in terminal_statuses or current.status in terminal_statuses:
        return "persist_memory"
    cand_st = current.candidate.status if current.candidate else None
    if cand_st in {
        CandidateStatus.REJECTED_PREFLIGHT,
        CandidateStatus.BLOCKED,
        CandidateStatus.BLOCKED.value,
    }:
        return "persist_memory"
    sim_st = current.simulation.status if current.simulation else None
    if (
        sim_st
        in {
            ExternalOperationStatus.FAILED,
            ExternalOperationStatus.FAILED.value,
            "FAILED",
        }
        or state.get("simulation_status") == "FAILED"
        or state.get("graph_status") == "FAILED"
    ):
        return "persist_memory"
    if current.simulation is None and not current.simulation_batch:
        return "persist_memory"
    if current.simulation is not None or bool(current.simulation_batch):
        return "evaluate"
    return "persist_memory"


def _route_after_evaluation(
    state: GraphState,
) -> Literal["analyze", "persist_memory"]:
    return "analyze" if state.get("evaluation") is not None else "persist_memory"


def _route_after_analyze(
    state: GraphState,
) -> Literal["research_decision", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = _TERMINAL_RUN_STATUSES
    return (
        "persist_memory"
        if current.status.value in terminal_statuses
        else "research_decision"
    )


def _has_stale_cartography_context(current: GraphStateModel) -> bool:
    """Whether the cartography contract was built against a different context."""
    if (
        current.data_cartography_contract is None
        or current.current_hypothesis is None
        or not current.cartography_context_hash
    ):
        return False
    from brain_research.application.cartography_context import (
        cartography_context_identity,
    )
    from brain_research.domain.alpha import resolve_active_catalog

    expected = cartography_context_identity(
        current.current_hypothesis,
        current.hypothesis_card,
        resolve_active_catalog(current.catalog),
        current.simulation_settings,
        [*current.excluded_field_names, *current.quarantined_fields],
    )
    return expected != current.cartography_context_hash


def _route_after_research_decision(
    state: GraphState,
) -> Literal[
    "expression_agent",
    "optimize_agent",
    "robustness_agent",
    "promotion_agent",
    "static_validate",
    "hypothesis_agent",
    "research_agent",
    "data_cartographer_agent",
    "persist_memory",
]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = _TERMINAL_RUN_STATUSES
    if current.status.value in terminal_statuses or _run_budget_expired(current):
        return "persist_memory"
    decision_value = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )
    from brain_research.config import load_settings

    settings = load_settings()

    # [POLICY:ROUTING] Passed candidates go through the optimizer (once) and then
    # robustness -> promotion; near-pass candidates get one optimizer pass.
    if (
        current.evaluation is not None
        and current.evaluation.passed
        and evaluation_belongs_to_candidate(current)
    ):
        if getattr(
            settings, "enable_post_is_optimization", True
        ) and not candidate_already_optimized(current):
            return "optimize_agent"
        return "robustness_agent"

    decision_reason = (
        current.research_decision_reason
        or (state.get("research_decision_reason") if isinstance(state, dict) else None)
        or (state.get("reason") if isinstance(state, dict) else None)
    )
    # [GUARD:CIRCUIT_BREAKERS] Breaker pivots take precedence over the near-pass route.
    breaker_pivot = decision_reason in _BREAKER_PIVOT_REASONS
    if not breaker_pivot and optimizer_route(current, settings) == "NEAR_PASS":
        return "optimize_agent"

    if (
        decision_reason == "NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER"
        and not candidate_already_optimized(current)
    ):
        return "optimize_agent"

    # [GUARD:PROMOTE_UNPASSED] A PROMOTE whose evaluation does not pass for the current
    # candidate must never fall through to persist -> END; keep refining instead.
    if decision_value in (
        ExperimentDecision.PROMOTE.value,
        ExperimentDecision.PORTFOLIO_TEST.value,
    ):
        decision_value = ExperimentDecision.CONTINUE_HYPOTHESIS.value

    if decision_value in ("REMAP_FIELDS", "remap_fields"):
        return "data_cartographer_agent"

    if decision_value in ("ORTHOGONAL_PIVOT", "orthogonal_pivot"):
        if _has_stale_cartography_context(current):
            return "data_cartographer_agent"
        return "expression_agent"

    if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value:
        if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

    if current.next_candidate_queued:
        return "persist_memory"

    if decision_value == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        if _has_stale_cartography_context(current):
            return "data_cartographer_agent"
        return "expression_agent"

    return "persist_memory"


def _route_after_optimize(
    state: GraphState,
) -> Literal["robustness_agent", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = _TERMINAL_RUN_STATUSES
    if current.status in terminal_statuses:
        return "persist_memory"
    # [GUARD:OPTIMIZER_PASS] `improved=True` alone is not enough: the best candidate
    # held in state must itself have a passed evaluation.
    if (
        current.evaluation is not None
        and current.evaluation.passed
        and evaluation_belongs_to_candidate(current)
    ):
        return "robustness_agent"
    return "persist_memory"


def _should_refresh_packet_for_queue(current: GraphStateModel) -> bool:
    if not current.hypothesis_queue:
        return True
    if current.research_packet is None:
        return True
    next_item = current.hypothesis_queue[0]
    next_cats: set[str] = set()
    if isinstance(next_item, dict):
        next_cats = {
            str(c).strip().lower() for c in (next_item.get("target_categories") or [])
        }
    else:
        next_cats = {
            str(c).strip().lower()
            for c in (getattr(next_item, "target_categories", []) or [])
        }

    packet_cats = {
        str(c).strip().lower()
        for c in (getattr(current.research_packet, "target_categories", []) or [])
    }

    if next_cats and packet_cats and not next_cats.intersection(packet_cats):
        return True
    return False


def _next_hypothesis_stage(current: GraphStateModel) -> str:
    """Pick the next hypothesis source: the queue when fresh, otherwise research."""
    if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
        return "hypothesis_agent"
    return "research_agent"


def _max_experiments(current: GraphStateModel) -> int:
    """Experiment ceiling from the research budget, falling back to the policy limits."""
    if current.research_budget and current.research_budget.max_total_experiments > 0:
        return current.research_budget.max_total_experiments
    if current.policy.limits.max_iterations > 1:
        return current.policy.limits.max_iterations
    return max(current.policy.limits.max_iterations * 4, 4)


def _reconciled_simulation_count(current: GraphStateModel) -> int:
    """Simulations accounted for by EXTERNAL_RESULT_RECONCILED audit events."""
    total = 0
    for event in current.audit_events:
        if isinstance(event, AuditEvent):
            event_type, payload = event.event_type, event.payload
        elif isinstance(event, dict):
            event_type, payload = event.get("event_type"), event.get("payload", {})
        else:
            continue
        if event_type == "EXTERNAL_RESULT_RECONCILED":
            total += int(payload.get("batch_count", 1))
    return total


def _route_by_candidate_outcome(current: GraphStateModel, decision_val: Any) -> str:
    """Route from the last candidate/simulation outcome once decision routing found nothing."""
    cand_status = current.candidate.status if current.candidate else None
    sim_status = current.simulation.status if current.simulation else None

    # Candidate đã hoàn thành vòng đời (được evaluate)
    is_cand_evaluated = cand_status in {CandidateStatus.EVALUATED}

    # Nếu candidate được đánh giá xong, queue trống và chưa có quyết định mới:
    # Đi tới research_decision để lên kế hoạch tiếp theo
    if (
        is_cand_evaluated
        and not current.candidate_queue
        and not current.next_candidate_queued
        and decision_val is None
    ):
        return "research_decision"

    # Nếu candidate bị DUPLICATE, REJECTED_EARLY hoặc BLOCKED:
    # Không được quay lại research_decision cũ nếu không còn candidate trong queue
    if cand_status in {
        CandidateStatus.DUPLICATE,
        CandidateStatus.REJECTED_EARLY,
        CandidateStatus.REJECTED_PREFLIGHT,
        CandidateStatus.BLOCKED,
        CandidateStatus.BLOCKED.value,
    } or sim_status in {
        ExternalOperationStatus.FAILED,
        ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
        "FAILED",
        "UNKNOWN_EXTERNAL_RESULT",
    }:
        if current.candidate_queue or current.next_candidate_queued:
            return "static_validate"
        # Hàng đợi trống sau khi duplicate / rejected early / blocked / failed sim -> chuyển sang sinh giả thuyết mới
        return _next_hypothesis_stage(current)

    if decision_val == ExperimentDecision.MODIFY_HYPOTHESIS.value:
        return _next_hypothesis_stage(current)

    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    if current.candidate is None and current.current_hypothesis is not None:
        return "expression_agent"

    if not current.candidate_queue and not current.next_candidate_queued:
        return _next_hypothesis_stage(current)

    if current.status in {
        RunStatus.COMPLETED_WITHOUT_SUBMISSION,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }:
        return END

    return END


def _route_after_persist(
    state: GraphState,
) -> str:
    current = GraphStateModel.from_state(state)
    terminal_statuses = _TERMINAL_RUN_STATUSES
    if current.status in terminal_statuses:
        return END

    if current.research_decision_reason == _RESTORED_BACKLOG_REASON:
        return "research_decision"

    exps_count = len(current.experiments)
    max_exps = _max_experiments(current)

    if exps_count >= max_exps:
        return END

    if _run_budget_expired(current):
        return END

    reconciled_simulations = _reconciled_simulation_count(current)
    if reconciled_simulations >= max_exps:
        return END

    # Circuit Breaker: Nếu trùng lặp liên tiếp >= 5 lần -> Dừng an toàn để tránh vòng lặp vô hạn
    if current.consecutive_duplicates >= 5:
        return END

    max_hyps = current.research_goal.max_hypotheses if current.research_goal else 3
    hyps_exhausted = len(current.hypotheses) >= max_hyps

    # Circuit Breaker: Nếu trùng lặp liên tiếp >= 3 lần -> Cưỡng chế đổi giả thuyết mới
    if current.consecutive_duplicates >= 3:
        if (
            current.hypothesis_queue or not hyps_exhausted
        ) and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

    decision_val = (
        current.research_decision.value
        if isinstance(current.research_decision, ExperimentDecision)
        else current.research_decision
    )

    # Đổi hoặc từ bỏ giả thuyết: Ưu tiên trước candidate_queue để tránh kẹt trong queue cũ
    if decision_val in {
        ExperimentDecision.NEW_HYPOTHESIS.value,
        ExperimentDecision.MODIFY_HYPOTHESIS.value,
        ExperimentDecision.ABANDON.value,
    }:
        return _next_hypothesis_stage(current)

    if (
        decision_val
        in {
            ExperimentDecision.PROMOTE.value,
            ExperimentDecision.PORTFOLIO_TEST.value,
        }
        and _passed_backlog_experiment(current) is None
        # [GUARD:PROMOTE_UNPASSED] Mirrors the decision router, which downgrades an
        # unpassed PROMOTE to CONTINUE; queued candidates must still be processed.
        and not (current.next_candidate_queued or current.candidate_queue)
    ):
        return END

    if current.next_candidate_queued or bool(current.candidate_queue):
        return "static_validate"

    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    return _route_by_candidate_outcome(current, decision_val)


def _route_after_robustness(
    state: GraphState,
) -> Literal["promotion_agent", "persist_memory"]:
    rob_dict = state.get("robustness_report")
    if rob_dict and rob_dict.get("passed"):
        return "promotion_agent"
    return "persist_memory"


def _route_after_promotion(
    state: GraphState,
) -> Literal["submit_preflight", "persist_memory"]:
    promo_dict = state.get("promotion_decision")
    if promo_dict and promo_dict.get("promoted"):
        return "submit_preflight"
    return "persist_memory"


def _route_after_preflight(
    state: GraphState,
) -> Literal["browser_submit", "persist_memory"]:
    return (
        "browser_submit"
        if state.get("submission_request") is not None
        else "persist_memory"
    )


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
        self.max_exps = (
            self.current.research_budget.max_total_experiments
            if self.current.research_budget
            and self.current.research_budget.max_total_experiments > 0
            else max(self.current.policy.limits.max_iterations * 4, 4)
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
            _research_memory_from_payload(self.current.research_memory)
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
                    and self.current.submission.self_correlation >= 0.70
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
                        logger.debug("Suppressed exception in node()", exc_info=True)
                        pass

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
                "db:checkpoint_save",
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


def _persist_memory(
    persist: PersistCallback | None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        return _PersistMemoryStage(persist).run(state)

    return node
