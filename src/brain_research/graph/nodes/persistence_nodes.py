"""Memory persistence and conditional routing nodes."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Literal

from brain_research.application.routing_policy import (
    evaluation_belongs_to_candidate,
)
from brain_research.domain.models_core import (
    CandidateStatus,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.graph.nodes.common import (
    PersistCallback,
)
from brain_research.graph.nodes.persistence_memory_stage import (
    _PersistMemoryStage,
)
from brain_research.graph.nodes.persistence_routes import (
    _TERMINAL_RUN_STATUSES,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
)

logger = logging.getLogger(__name__)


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


def _persist_memory(
    persist: PersistCallback | None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        return _PersistMemoryStage(persist).run(state)

    return node
