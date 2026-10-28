"""Persistence routes: _has_actionable_candidate, _route_after_manager, _has_stale_cartography_context, _route_after_research_decision and related definitions."""

from __future__ import annotations

import logging
from typing import Any, Literal

from langgraph.graph import END

from brain_research.application.routing_policy import (
    candidate_already_optimized,
    evaluation_belongs_to_candidate,
    optimizer_route,
)
from brain_research.domain.manager import (
    ResearchAction,
)
from brain_research.domain.models import ExperimentDecision
from brain_research.domain.models_core import (
    AuditEvent,
    CandidateStatus,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.nodes.common import (
    _is_processed_candidate,
)
from brain_research.graph.nodes.persistence_memory_stage import (
    _RESTORED_BACKLOG_REASON,
    _passed_backlog_experiment,
)
from brain_research.graph.operation_keys import _cap_to_cycle, _run_budget_expired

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


_BREAKER_PIVOT_REASONS = frozenset(
    {
        "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
        "SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
        "JUMP_CIRCUIT_BREAKER_TRIGGERED",
    }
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


def _continue_hypothesis_target(
    current: GraphStateModel,
) -> Literal["data_cartographer_agent", "expression_agent"]:
    """Re-map fields first when the cartography contract is stale for this context."""
    if _has_stale_cartography_context(current):
        return "data_cartographer_agent"
    return "expression_agent"


def _route_after_manager(
    state: GraphState,
) -> Literal[
    "hypothesis_agent",
    "robustness_agent",
    "static_validate",
    "persist_memory",
    "expression_agent",
    "data_cartographer_agent",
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
        return _continue_hypothesis_target(current)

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
        return _continue_hypothesis_target(current)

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
        return _cap_to_cycle(current, current.research_budget.max_total_experiments)
    if current.policy.limits.max_iterations > 1:
        return _cap_to_cycle(current, current.policy.limits.max_iterations)
    return _cap_to_cycle(current, max(current.policy.limits.max_iterations * 4, 4))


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
