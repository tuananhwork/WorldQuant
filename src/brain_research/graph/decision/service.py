"""Research decision, optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.llm_contracts.base import LLMClientProtocol

if TYPE_CHECKING:
    pass
from brain_research.application.planner import (
    ExperimentPlanner,
)
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.alpha_diagnostics import (
    _extract_failed_checks_and_cues as _extract_failed_checks_and_cues,
)
from brain_research.domain.alpha_diagnostics import (
    normalize_failure_check_key as normalize_failure_check_key,
)
from brain_research.domain.models import ExperimentDecision
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
)
from brain_research.graph.decision.polarity import polarity_inversion_decision
from brain_research.graph.decision.support import (
    TERMINAL_STATUSES,
    _resolve_status_for_running,
    compute_adaptive_rollback_ceiling,
    compute_motif_signature,
)
from brain_research.graph.decision.target_resolution import (
    _ResearchDecisionStageTargetResolution,
)
from brain_research.graph.decision.weak_parent import (
    stronger_hypothesis_peak,
    weak_parent_pivot_decision,
)
from brain_research.graph.iteration import next_iteration_id
from brain_research.graph.nodes.common import _with_event
from brain_research.graph.nodes.common_quarantine import (
    extract_quarantine_culprits,
    is_quarantine_trigger_failure,
)
from brain_research.graph.nodes.decision_promotion import (
    _browser_submit,
    _optimize_agent,
    _promotion_agent,
    _robustness_agent,
    _submit_preflight_full,
)
from brain_research.graph.nodes.evaluation_nodes import (
    _analyze,
)

logger = logging.getLogger(__name__)


def compute_refinement_depth(lineage: list[str]) -> int:
    """Count the number of refinement steps in candidate lineage."""
    return sum(
        1
        for step in lineage
        if isinstance(step, str)
        and ("refine" in step.lower() or "llm_refinement" in step.lower())
        and not (
            step.lower().startswith("cand") or step.lower().startswith("candidate")
        )
    )


class _ResearchDecisionStage(_ResearchDecisionStageTargetResolution):
    """Phase state for one _inner_research_decision_impl pass (method-object form of the former function)."""

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        for phase in (
            self._guard_budget,
            self._route_by_policy,
            self._invert_strong_negatives,
            self._hypothesis_budget_breaker,
            self._motif_circuit_breaker,
            self._run_injected_planner,
        ):
            early = phase()
            if early is not None:
                return early
        self.active_agent = self.alpha_agent or AlphaAgent(
            generator=cast(Any, None), catalog=self.current.catalog or default_catalog()
        )

        self.client = getattr(self.active_agent, "client", None)
        if self.client is None and hasattr(self.active_agent, "generator"):
            self.client = getattr(
                getattr(self.active_agent, "generator"), "client", None
            )
        if type(self.client).__name__ == "MagicMock" and not isinstance(
            self.client, LLMClientProtocol
        ):
            self.client = None

        for phase in (
            self._transition_evaluated_candidate,
            self._consume_queue_without_llm,
        ):
            early = phase()
            if early is not None:
                return early
        self._reflect_with_strategist()

        self._default_reflection_decision()

        for phase in (
            self._handle_promote,
            self._handle_remap_fields,
            self._handle_abandon,
            self._handle_new_hypothesis,
        ):
            early = phase()
            if early is not None:
                return early
        self._resolve_target_candidate()

        for phase in (
            self._apply_peak_rollback,
            self._handle_no_target,
            self._check_hypothesis_continuation,
            self._align_target_with_state,
            self._pivot_from_weak_parent,
        ):
            early = phase()
            if early is not None:
                return early
        self._refine_target()

        for phase in (
            self._promote_winning_candidate,
            self._motif_budget_check,
            self._route_viable_for_optimizer,
            self._handle_directional_pivot,
            self._consume_queue_after_refine,
            self._emit_refined_candidates,
        ):
            early = phase()
            if early is not None:
                return early
        return self._emit_no_candidates()

    def _pivot_from_weak_parent(self) -> GraphState | None:
        """Draw a new hypothesis instead of refining a weak peak. [POLICY:WEAK_PARENT_PIVOT]"""
        from brain_research.config import load_settings

        floor = float(
            getattr(load_settings(), "research_min_refine_parent_abs_sharpe", 0.0)
        )
        target = getattr(self, "target_cand", None)
        peak = stronger_hypothesis_peak(self.current, target, floor)
        if peak is not None:
            self.target_cand = peak
            # Re-derive the target's simulation and evaluation for the swapped candidate.
            return self._align_target_with_state()
        return weak_parent_pivot_decision(self.current, target, floor)

    def _invert_strong_negatives(self) -> GraphState | None:
        """Queue inverted strong negative signals of the latest batch. [POLICY:POLARITY_INVERSION]"""
        return polarity_inversion_decision(self.current)

    def _run_injected_planner(self) -> GraphState | None:
        """Handle explicitly injected (non-default) experiment planners. [1. Pure LLM Cognitive Evolution: Inversion and Decay tuning are handled via Strategist and Modeler reasoning 2. Handle Explicit Planner Invocations (e.g. JumpPlanner injected in tests)]"""
        self.is_custom_mock_planner = self.planner is not None and not isinstance(
            self.planner, ExperimentPlanner
        )
        if (
            self.is_custom_mock_planner
            and self.planner is not None
            and self.current.current_hypothesis is not None
        ):
            self._plan_with_injected_planner()
            early = self._compile_injected_plan()
            if early is not None:
                return early
        return None

    def _transition_evaluated_candidate(self) -> GraphState | None:
        """Move an already-evaluated, un-simulated candidate to a new hypothesis."""
        if (
            self.current.candidate
            and self.current.candidate.status == CandidateStatus.EVALUATED
            and self.current.simulation is None
            and self.current.evaluation is None
            and self.current.research_decision is None
            and self.client is None
        ):
            self.output = _with_event(
                self.current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="CANDIDATE_EVALUATED_TRANSITION_NEW_HYPOTHESIS",
            )
            self.output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            self.output["research_decision_reason"] = (
                "CANDIDATE_EVALUATED_TRANSITION_NEW_HYPOTHESIS"
            )
            self.output["candidate_batch"] = []
            self.output["candidate_queue"] = []
            self.output["next_candidate_queued"] = False
            self.output["reflection_directives"] = []
            self.output["diagnostic_culprits"] = []
            self.output["failure_context"] = None
            self.output["status"] = _resolve_status_for_running(self.current)
            return self.output
        return None


def _inner_research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Pure execution harness coordinating dual-agent cognitive alpha evolution loop."""
    return _ResearchDecisionStage(alpha_agent, planner).run(state)


def _research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Public decision entrypoint wrapping inner decision logic with quarantine defense."""
    current = GraphStateModel.from_state(state)
    eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
    failed_checks_list = [
        str(chk.get("name", "")).upper()
        for chk in (
            current.simulation.checks
            if current.simulation and current.simulation.checks
            else []
        )
        if chk.get("result") == "FAIL"
    ]
    eval_metrics_map = current.simulation.metrics if current.simulation else {}
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_sharpe_val = (
        float(eval_metrics_map.get("sharpe", 0.0) or 0.0) if current.simulation else 0.0
    )

    new_quarantined_fields: list[str] = []
    if (
        is_quarantine_trigger_failure(
            eval_reasons, failed_checks_list, pnl=cand_pnl_val, sharpe=cand_sharpe_val
        )
        and current.candidate
    ):
        culprits = extract_quarantine_culprits(
            expression=current.candidate.expression,
            fault_culprit=(
                current.diagnostic_report.fault_culprit
                if current.diagnostic_report
                else None
            ),
            reasons=eval_reasons,
            failed_checks=failed_checks_list,
            catalog=current.catalog or default_catalog(),
        )
        if culprits:
            existing = list(current.quarantined_fields or [])
            new_quarantined_fields = [c for c in culprits if c not in existing]
            if new_quarantined_fields:
                current = current.model_copy(
                    update={"quarantined_fields": existing + new_quarantined_fields}
                )
                state = current.to_state()

    output = _inner_research_decision_impl(
        state, alpha_agent=alpha_agent, planner=planner
    )

    current_quarantine = list(current.quarantined_fields or [])
    if "quarantined_fields" in output and isinstance(
        output["quarantined_fields"], list
    ):
        output["quarantined_fields"] = list(
            dict.fromkeys(current_quarantine + output["quarantined_fields"])
        )
    else:
        output["quarantined_fields"] = current_quarantine

    if new_quarantined_fields:
        existing_events = list(output.get("audit_events", []) or [])
        for q_field in new_quarantined_fields:
            q_state = _with_event(
                current,
                "research_decision",
                "FIELD_QUARANTINED",
                quarantined_field=q_field,
                reason="CONCENTRATED_WEIGHT_OR_SPARSITY",
            )
            for ev in q_state.get("audit_events", []):
                ev_type = (
                    ev.get("event_type")
                    if isinstance(ev, dict)
                    else getattr(ev, "event_type", None)
                )
                if ev_type == "FIELD_QUARANTINED" and ev not in existing_events:
                    existing_events.append(ev)
        output["audit_events"] = existing_events

    if output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value:
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        # ADR-156 / ADR-166: Purge stale hypothesis contracts, queues, and robustness reports
        output["allocation_contract"] = {}
        output["field_intent_map"] = None
        output["selected_prompt_fields"] = []
        output["hypothesis_card"] = None
        output["candidate_queue"] = []
        output["candidate"] = None
        output["candidate_id"] = None
        output["robustness_report"] = None

    return output


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    output = _research_decision_impl(state, alpha_agent=alpha_agent, planner=planner)
    current_input = GraphStateModel.from_state(state)
    parent_cand = state.get("parent_candidate") or (
        current_input.candidate.model_dump(mode="json")
        if current_input.candidate
        else None
    )
    eval_metrics_map = (
        current_input.simulation.metrics if current_input.simulation else {}
    )
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_turnover_val = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
    eval_reasons = (
        current_input.evaluation.rejection_reasons if current_input.evaluation else []
    )
    failed_checks_list = [
        str(chk.get("name", "")).upper()
        for chk in (
            current_input.simulation.checks
            if current_input.simulation and current_input.simulation.checks
            else []
        )
        if chk.get("result") == "FAIL"
    ]
    has_conc = any(
        term in str(r).upper()
        for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_pnl_or_low_turnover = (
        cand_pnl_val > 200000.0
        or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0)
        or has_conc
    )
    if (
        is_high_pnl_or_low_turnover
        and parent_cand
        and isinstance(output, dict)
        and "parent_candidate" not in output
    ):
        output["parent_candidate"] = parent_cand

    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    if (
        merged.parent_candidate
        and isinstance(output, dict)
        and "parent_candidate" not in output
    ):
        output["parent_candidate"] = (
            merged.parent_candidate.model_dump(mode="json")
            if hasattr(merged.parent_candidate, "model_dump")
            else merged.parent_candidate
        )
    input_status_val = (
        current_input.status.value
        if hasattr(current_input.status, "value")
        else str(current_input.status)
    )
    if input_status_val in TERMINAL_STATUSES and isinstance(output, dict):
        output["status"] = input_status_val
    if (
        isinstance(output, dict)
        and output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    ):
        from brain_research.graph.nodes.persistence_routes import (
            _should_refresh_packet_for_queue,
        )

        # Every fresh-direction branch shares the same attempt boundary. Keep
        # durable experiments/findings, but never reuse their operational state.
        if not current_input.hypothesis_queue or _should_refresh_packet_for_queue(
            current_input
        ):
            output["research_packet"] = None
        output["current_hypothesis"] = None
        output["data_cartography_contract"] = None
        output["simulation"] = None
        output["simulation_status"] = None
        output["evaluation"] = None
        output["evaluation_status"] = None
        output["submission"] = None
        output["submission_request"] = None
        output["screening_simulation"] = None
        output["screening_evaluation"] = None
        output["candidate_batch"] = []
        output["parent_candidate"] = None
        output["terminal_summary"] = None
        output["iteration_id"] = next_iteration_id(current_input.iteration_id)
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
    return output


def _improve_or_queue(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Backward-compatible wrapper executing analysis and research decision."""
    state_after_analysis = _analyze(state)
    merged = cast(GraphState, {**state, **state_after_analysis})
    return _research_decision(merged, alpha_agent=alpha_agent, planner=planner)


class StrategicDecisionService:
    """Deep application service encapsulating strategist reflection, disposition,
    crossover fallback, exploration jump, and candidate queue management (ADR-211, codebase-design)."""

    def __init__(
        self,
        alpha_agent: AlphaAgent | None = None,
        planner: ExperimentPlanner | None = None,
    ) -> None:
        self.alpha_agent = alpha_agent
        self.planner = planner

    def decide(self, state: GraphState | GraphStateModel) -> dict[str, Any]:
        """Execute decision pipeline on state or model, returning update mapping."""
        raw_state = state.to_state() if isinstance(state, GraphStateModel) else state
        return dict(
            _research_decision(
                raw_state, alpha_agent=self.alpha_agent, planner=self.planner
            )
        )


research_decision_node = _research_decision

__all__ = [
    "StrategicDecisionService",
    "_browser_submit",
    "_improve_or_queue",
    "_inner_research_decision_impl",
    "_optimize_agent",
    "_promotion_agent",
    "_research_decision",
    "_research_decision_impl",
    "_robustness_agent",
    "_submit_preflight_full",
    "compute_adaptive_rollback_ceiling",
    "compute_motif_signature",
    "compute_refinement_depth",
    "research_decision_node",
]
