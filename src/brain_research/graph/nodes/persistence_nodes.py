"""Memory persistence and conditional routing nodes."""

from __future__ import annotations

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
    is_processed_candidate = False
    if has_concrete_candidate and current.candidate:
        processed_statuses = {
            "EVALUATED",
            "SIMULATED",
            "DUPLICATE",
            "BLOCKED",
            "REJECTED_EARLY",
            "CONTRACT_GATE_BLOCKED",
        }
        cand_status = current.candidate.status
        cand_status_str = (
            cand_status.value if hasattr(cand_status, "value") else str(cand_status)
        )
        if cand_status_str in processed_statuses:
            is_processed_candidate = True
        elif any(
            getattr(e.candidate, "candidate_id", None) == current.candidate.candidate_id
            for e in current.experiments
            if getattr(e, "candidate", None)
        ):
            is_processed_candidate = True
        elif (
            getattr(current.evaluation, "candidate_id", None)
            == current.candidate.candidate_id
            if current.evaluation
            else False
        ):
            is_processed_candidate = True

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
    if action == ResearchAction.RUN_ROBUSTNESS.value:
        cand_expr = (
            getattr(current.candidate, "expression", None)
            if current.candidate
            else None
        )
        is_concrete_cand = bool(
            cand_expr
            and str(cand_expr).strip() not in ("", "PENDING_GENERATION")
            and not str(cand_expr).strip().startswith("PENDING_")
            and getattr(current.candidate, "candidate_id", "") != "candidate-fixture"
        )
        if is_concrete_cand:
            return "robustness_agent"
        return "hypothesis_agent"
    if action == ResearchAction.PROMOTE_ALPHA.value:
        cand_expr = (
            getattr(current.candidate, "expression", None)
            if current.candidate
            else None
        )
        is_concrete_cand = bool(
            cand_expr
            and str(cand_expr).strip() not in ("", "PENDING_GENERATION")
            and not str(cand_expr).strip().startswith("PENDING_")
            and getattr(current.candidate, "candidate_id", "") != "candidate-fixture"
        )
        if is_concrete_cand:
            # [GUARD:PROMOTION_CERT] Promotion is the only producer of the readiness
            # certificate; never jump straight to submit_preflight.
            return "robustness_agent"
        return "hypothesis_agent"
    return "hypothesis_agent"


def _route_after_expression(
    state: GraphState,
) -> Literal["static_validate", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = {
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
    terminal_statuses = {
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
    terminal_statuses = {
        RunStatus.PAUSED.value,
        RunStatus.BLOCKED.value,
        RunStatus.NEEDS_REVIEW.value,
        RunStatus.FAILED.value,
        RunStatus.RATE_LIMITED.value,
        RunStatus.AUTH_REQUIRED.value,
        RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
        RunStatus.COMPLETED.value,
    }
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
    terminal_statuses = {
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
    terminal_statuses = {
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
    return (
        "persist_memory"
        if current.status.value in terminal_statuses
        else "research_decision"
    )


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
    terminal_statuses = {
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
    breaker_pivot = decision_reason in {
        "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
        "SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
        "JUMP_CIRCUIT_BREAKER_TRIGGERED",
    }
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

    def _has_stale_cartography_context() -> bool:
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

    if decision_value in ("ORTHOGONAL_PIVOT", "orthogonal_pivot"):
        if _has_stale_cartography_context():
            return "data_cartographer_agent"
        return "expression_agent"

    if decision_value == ExperimentDecision.NEW_HYPOTHESIS.value:
        if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

    if current.next_candidate_queued:
        return "persist_memory"

    if decision_value == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        if _has_stale_cartography_context():
            return "data_cartographer_agent"
        return "expression_agent"

    return "persist_memory"


def _route_after_optimize(
    state: GraphState,
) -> Literal["robustness_agent", "persist_memory"]:
    current = GraphStateModel.from_state(state)
    terminal_statuses = {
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


def _route_after_persist(
    state: GraphState,
) -> str:
    current = GraphStateModel.from_state(state)
    terminal_statuses = {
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
    if current.status in terminal_statuses:
        return END

    if current.research_decision_reason == _RESTORED_BACKLOG_REASON:
        return "research_decision"

    exps_count = len(current.experiments)
    if current.research_budget and current.research_budget.max_total_experiments > 0:
        max_exps = current.research_budget.max_total_experiments
    elif current.policy.limits.max_iterations > 1:
        max_exps = current.policy.limits.max_iterations
    else:
        max_exps = max(current.policy.limits.max_iterations * 4, 4)

    if exps_count >= max_exps:
        return END

    if _run_budget_expired(current):
        return END

    reconciled_simulations = sum(
        int(
            (
                event.payload
                if isinstance(event, AuditEvent)
                else event.get("payload", {})
            ).get("batch_count", 1)
        )
        for event in current.audit_events
        if (
            event.event_type
            if isinstance(event, AuditEvent)
            else event.get("event_type")
            if isinstance(event, dict)
            else None
        )
        == "EXTERNAL_RESULT_RECONCILED"
    )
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
        if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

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
        if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

    if decision_val == ExperimentDecision.MODIFY_HYPOTHESIS.value:
        if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

    if decision_val == ExperimentDecision.CONTINUE_HYPOTHESIS.value:
        return "expression_agent"

    if current.candidate is None and current.current_hypothesis is not None:
        return "expression_agent"

    if not current.candidate_queue and not current.next_candidate_queued:
        if current.hypothesis_queue and not _should_refresh_packet_for_queue(current):
            return "hypothesis_agent"
        return "research_agent"

    if current.status in {
        RunStatus.COMPLETED_WITHOUT_SUBMISSION,
        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
    }:
        return END

    return END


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


def _persist_memory(
    persist: PersistCallback | None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        status = (
            RunStatus.COMPLETED
            if current.submission is not None
            and current.submission.status == SubmissionStatus.SUCCEEDED
            else current.status
        )
        if (
            current.submission is not None
            and current.submission.status == SubmissionStatus.SUCCEEDED
        ):
            if (
                current.candidate
                and current.candidate.status != CandidateStatus.SUBMITTED
            ):
                current = current.model_copy(
                    update={
                        "candidate": current.candidate.model_copy(
                            update={
                                "status": CandidateStatus.SUBMITTED,
                                "alpha_id": current.submission.external_id
                                or current.candidate.alpha_id,
                            }
                        )
                    }
                )
        restored_exp = (
            _passed_backlog_experiment(current)
            if _should_restore_passed_backlog(current, status)
            else None
        )
        restored_updates: dict[str, Any] = {}
        if restored_exp is not None:
            restored_cand = restored_exp.candidate.model_copy(
                update={"status": CandidateStatus.EVALUATED}
            )
            restored_updates = {
                "status": RunStatus.RUNNING,
                "candidate": restored_cand,
                "candidate_batch": [],
                "candidate_queue": [
                    q
                    for q in current.candidate_queue
                    if q.candidate_id != restored_cand.candidate_id
                ],
                "next_candidate_queued": False,
                "simulation": restored_exp.simulation,
                "evaluation": restored_exp.evaluation,
                "current_experiment": restored_exp,
                "optimization_report": None,
                "robustness_report": None,
                "promotion_decision": None,
                "candidate_readiness": None,
                "submission_request": None,
                "submission": None,
                "research_decision": None,
                "research_decision_reason": _RESTORED_BACKLOG_REASON,
            }
            restore_events = _with_event(
                current,
                "persist_memory",
                "PASSED_BACKLOG_RESTORED",
                candidate_id=restored_cand.candidate_id,
                remaining_queue=len(restored_updates["candidate_queue"]),
            )
            restored_updates["audit_events"] = [
                AuditEvent.model_validate(evt) for evt in restore_events["audit_events"]
            ]
            current = current.model_copy(update=restored_updates)
            status = RunStatus.RUNNING
        restored = restored_exp is not None
        exps_count = len(current.experiments)
        max_exps = (
            current.research_budget.max_total_experiments
            if current.research_budget
            and current.research_budget.max_total_experiments > 0
            else max(current.policy.limits.max_iterations * 4, 4)
        )
        if (
            (status == RunStatus.RUNNING)
            and not restored
            and (
                exps_count >= max_exps
                or _run_budget_expired(current)
                or current.consecutive_duplicates >= 5
                or str(
                    getattr(
                        current.research_decision, "value", current.research_decision
                    )
                ).upper()
                in ("ABANDON", "EXHAUSTED", "COMPLETED_WITHOUT_SUBMISSION")
            )
        ):
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
        _recoverable_block_events = {
            "GENERATION_BLOCKED",
            "GENERATION_FAILED",
            "DATA_CARTOGRAPHY_FAILED",
            "PLANNER_BLOCKED",
            "EXPRESSION_GATE_BLOCKED",
            "CARD_PARITY_BLOCKED",
            "TARGET_HYPOTHESIS_MISMATCH",
        }
        _recovered_queued_hypothesis = False
        if (
            status
            in {
                RunStatus.BLOCKED,
                RunStatus.BLOCKED.value,
                RunStatus.FAILED,
                RunStatus.FAILED.value,
            }
            or str(status) in ("BLOCKED", "FAILED")
        ) and any(
            (
                isinstance(evt, dict)
                and evt.get("event_type") in _recoverable_block_events
            )
            or getattr(evt, "event_type", None) in _recoverable_block_events
            for evt in (current.audit_events or [])
        ):
            if current.hypothesis_queue and not (
                exps_count >= max_exps
                or _run_budget_expired(current)
                or current.consecutive_duplicates >= 5
            ):
                status = RunStatus.RUNNING
                _recovered_queued_hypothesis = True
                current = current.model_copy(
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
                status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
        memory = (
            _research_memory_from_payload(current.research_memory)
            if current.research_memory
            else ResearchMemory()
        )
        for exp in current.experiments:
            if not any(
                e.experiment_id == exp.experiment_id for e in memory.experiments
            ):
                memory.add_experiment(exp)
        for hyp in current.hypotheses:
            memory.add_hypothesis(hyp)
        if current.current_hypothesis is not None:
            memory.add_hypothesis(current.current_hypothesis)
        for finding in current.findings:
            memory.add_finding(finding)

        if (
            current.promotion_decision is not None
            and current.promotion_decision.promoted
        ):
            expr = current.candidate.expression if current.candidate else None
            cat_val = (
                memory.cartography.infer_category(expr or "") if expr else "general"
            )
            memory.cartography.record_promoted_alpha(str(cat_val), expression=expr)

        if (
            current.submission is not None
            and current.submission.status == SubmissionStatus.FAILED
        ):
            evidence_refs = current.submission.evidence_refs or []
            refs_str = " ".join(evidence_refs)
            is_self_corr = (
                "selfCorrelation" in refs_str
                or "SELF_CORRELATION" in refs_str
                or "self_correlation" in refs_str
                or any(
                    chk.get("name") in ("SELF_CORRELATION", "selfCorrelation")
                    and str(chk.get("result", "")).upper()
                    in ("FAIL", "FAILED", "ERROR", "WARNING")
                    for chk in (current.submission.checks or [])
                    if isinstance(chk, dict)
                )
                or (
                    current.submission.self_correlation is not None
                    and current.submission.self_correlation >= 0.70
                )
            )
            if is_self_corr:
                c_expr = (
                    current.candidate.expression
                    if current.candidate
                    else current.submission.expression
                )
                c_fp = (
                    current.candidate.fingerprint
                    if current.candidate
                    else current.submission.candidate_fingerprint
                )
                if c_expr:
                    corr_val = (
                        current.submission.self_correlation
                        if current.submission.self_correlation is not None
                        else 0.9855
                    )
                    corr_id = (
                        current.submission.alpha_id or current.submission.external_id
                    )
                    toxic_denoms: list[str] = []
                    toxic_ops: list[str] = []
                    raw_payload = current.submission.raw_payload or {}
                    try:
                        from brain_research.application.evaluator import (
                            CorrelationFeedbackParser,
                        )

                        fb = CorrelationFeedbackParser.parse_submit_response(
                            alpha_id=corr_id or "unknown",
                            status_code=403,
                            response_json=raw_payload,
                            expression=c_expr,
                        )
                        if fb is not None:
                            if fb.max_correlation > 0:
                                corr_val = max(corr_val, fb.max_correlation)
                            toxic_denoms = fb.detected_toxic_denominators
                            toxic_ops = fb.detected_toxic_operators
                            if fb.correlated_records and not corr_id:
                                corr_id = fb.correlated_records[0].target_alpha_id
                    except Exception:
                        pass

                    memory.record_actual_correlation(
                        expression=c_expr,
                        max_correlation=corr_val,
                        correlated_alpha_id=corr_id,
                        fingerprint=c_fp,
                        toxic_denominators=toxic_denoms,
                        toxic_operators=toxic_ops,
                    )

        cand_status = current.candidate.status if current.candidate else None
        sim_status = current.simulation.status if current.simulation else None
        is_cand_done = cand_status in {
            CandidateStatus.BLOCKED,
            CandidateStatus.DUPLICATE,
            CandidateStatus.EVALUATED,
            CandidateStatus.REJECTED_EARLY,
            CandidateStatus.REJECTED_PREFLIGHT,
        } or sim_status in {
            ExternalOperationStatus.FAILED,
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            "FAILED",
            "UNKNOWN_EXTERNAL_RESULT",
        }
        decision_value = (
            current.research_decision.value
            if isinstance(current.research_decision, ExperimentDecision)
            else current.research_decision
        )
        can_finish_without_submission = (
            not restored
            and (is_cand_done or current.candidate is None)
            and not current.candidate_queue
            and not current.next_candidate_queued
            and (
                (
                    not current.hypothesis_queue
                    and (exps_count >= max_exps or _run_budget_expired(current))
                )
                or decision_value
                in {
                    ExperimentDecision.PROMOTE.value,
                    ExperimentDecision.PORTFOLIO_TEST.value,
                    ExperimentDecision.ABANDON.value,
                }
            )
            and (
                current.submission is None
                or current.submission.status != SubmissionStatus.SUCCEEDED
            )
            # Fixture workflows are used to exercise queue/routing behavior;
            # keep their final graph state exploratory so callers can inspect
            # the evaluated candidate instead of treating the adapter stub as
            # a completed production run.
            and current.adapter_mode != "fixture"
        )
        if can_finish_without_submission:
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION

        output = _with_event(
            current, "persist_memory", "MEMORY_PERSISTED", status=status.value
        )
        output["status"] = status.value
        output["research_memory"] = memory.model_dump(mode="json")
        if restored and current.candidate is not None:
            output.update(
                {
                    "status": RunStatus.RUNNING.value,
                    "graph_status": RunStatus.RUNNING.value,
                    "candidate": current.candidate.model_dump(mode="json"),
                    "candidate_id": current.candidate.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in current.candidate_queue
                    ],
                    "next_candidate_queued": False,
                    "simulation": current.simulation.model_dump(mode="json")
                    if current.simulation is not None
                    else cast(Any, None),
                    "evaluation": current.evaluation.model_dump(mode="json")
                    if current.evaluation is not None
                    else cast(Any, None),
                    "current_experiment": current.current_experiment.model_dump(
                        mode="json"
                    )
                    if current.current_experiment is not None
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
        if _recovered_queued_hypothesis:
            output.update(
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
        if current.research_decision is not None:
            output["research_decision"] = (
                current.research_decision.value
                if isinstance(current.research_decision, ExperimentDecision)
                else str(current.research_decision)
            )
        else:
            output["research_decision"] = None

        hard_system_stops = {
            RunStatus.PAUSED.value,
            RunStatus.BLOCKED.value,
            RunStatus.RATE_LIMITED.value,
            RunStatus.AUTH_REQUIRED.value,
        }
        # Remediation BUG-01: Tuyệt đối không chèn dummy experiment cho candidate mới tại đây.
        # Danh sách experiments chỉ được cập nhật bởi node evaluate_candidate khi mô phỏng hoàn tất.

        # Remediation BUG-02: Check budget exhausted status
        final_exps = current.experiments
        final_exps_count = len(final_exps)
        final_budget_exhausted = (
            (final_exps_count >= max_exps)
            or _run_budget_expired(current)
            or (current.consecutive_duplicates >= 5)
        )

        if (
            is_cand_done
            and not restored
            and not current.next_candidate_queued
            and current.candidate_queue
            and status.value not in hard_system_stops
            and status != RunStatus.COMPLETED_WITHOUT_SUBMISSION
            and status.value != RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            and not final_budget_exhausted
        ):
            next_cand = current.candidate_queue[0]
            remaining_queue = current.candidate_queue[1:]
            status = RunStatus.RUNNING
            output.update(
                {
                    "status": RunStatus.RUNNING.value,
                    "graph_status": RunStatus.RUNNING.value,
                    "candidate": next_cand.model_dump(mode="json"),
                    "candidate_id": next_cand.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in remaining_queue
                    ],
                    "next_candidate_queued": True,
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "failure_context": (
                        current.failure_context.model_dump(mode="json")
                        if current.failure_context is not None
                        else None
                    ),
                    "reflection_directives": list(current.reflection_directives or []),
                    "diagnostic_culprits": list(current.diagnostic_culprits or []),
                }
            )

        # Remediation BUG-02: Terminal State Guard at end of persist_memory
        if not restored and (
            final_budget_exhausted or status == RunStatus.COMPLETED_WITHOUT_SUBMISSION
        ):
            status = RunStatus.COMPLETED_WITHOUT_SUBMISSION
            output["status"] = status.value
            output["graph_status"] = status.value
            output["next_candidate_queued"] = False
            terminal_reason = (
                "DUPLICATE_CIRCUIT_BREAKER"
                if current.consecutive_duplicates >= 5
                else "COMPLETED_WITHOUT_SUBMISSION"
            )
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="persist_memory",
                terminal_reason=terminal_reason,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
            ).model_dump(mode="json")

        if persist is not None:
            persisted_state = current.to_state()
            persisted_state.update(output)
            with LangfuseTracer.trace_span(
                "db:checkpoint_save",
                input_data={
                    "run_id": current.run_id,
                    "iteration_id": current.iteration_id,
                    "status": status.value,
                    "experiment_count": len(current.experiments),
                    "finding_count": len(current.findings),
                },
                metadata={
                    "run_id": current.run_id,
                    "iteration_id": current.iteration_id,
                },
            ) as checkpoint_obs:
                persist(GraphStateModel.from_state(persisted_state))
                if checkpoint_obs is not None and hasattr(checkpoint_obs, "update"):
                    try:
                        checkpoint_obs.update(
                            output={
                                "persisted": True,
                                "status": status.value,
                                "experiment_count": len(current.experiments),
                            }
                        )
                    except Exception:
                        pass
        return output

    return node
