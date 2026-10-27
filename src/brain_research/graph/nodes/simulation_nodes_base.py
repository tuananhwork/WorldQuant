"""Simulation nodes base: _BrowserSimulateStageBase."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from brain_research.domain.manager import ResearchBudget
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_execution import (
    ExternalOperation,
    SimulationRequest,
    SimulationResult,
)
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.nodes.persistence_nodes import (
    _route_after_simulation as _route_after_simulation,  # canonical router; re-exported
)

if TYPE_CHECKING:
    from brain_research.application.orchestration_guards import ActivityPreflightResult
    from brain_research.domain.policy_thresholds import PolicyThresholds


if TYPE_CHECKING:
    from brain_research.domain.models_execution import (
        SimulationResult,
    )
    from brain_research.domain.models_research import (
        FieldIntentMap,
    )


from typing import TYPE_CHECKING as _TC

if _TC:
    from brain_research.application.orchestration_guards import FailureObservation


class _BrowserSimulateStageBase:
    allocation_mismatches: list[str]
    cand: AlphaCandidate
    cand_dump: dict[str, Any] | None
    cand_item: AlphaCandidate
    candidates_to_simulate: list[AlphaCandidate]
    clean_expr: str
    clean_settings: dict[str, str]
    completed_simulations: int
    configured_budget: int
    curr_excluded: list[str]
    current: GraphStateModel
    event_payload: dict[str, Any]
    event_type: str
    fail_fast_observation: FailureObservation | None
    intent_map: FieldIntentMap | None
    inversion_limits: PolicyThresholds
    invertible_sims: list[SimulationResult]
    is_transient_infra_error: list[SimulationResult] | bool
    observation: FailureObservation
    operation: ExternalOperation
    output: GraphState
    positive_sims: list[SimulationResult]
    preflight: ActivityPreflightResult
    primary_cand: AlphaCandidate
    primary_req: SimulationRequest
    primary_sim: SimulationResult
    remaining_budget: int
    remaining_queue: list[dict[str, Any]]
    requests: list[SimulationRequest]
    semantic_errors: list[str]
    sim_match: SimulationResult | None
    sim_results: list[SimulationResult]
    sim_settings: dict[str, str]
    simulated_ids: set[str]
    single_res: SimulationResult
    state: GraphState
    succeeded_sims: list[SimulationResult]
    updated_budget: ResearchBudget | None
    updated_cands: list[AlphaCandidate]

    def __init__(self, browser: Any, failure_controller: Any) -> None:
        self.browser = browser
        self.failure_controller = failure_controller
