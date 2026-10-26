"""Planner Node Module Flow Map:
  [Current Hypothesis & Research Packet]
                      │
                      ▼
            [Hypothesis Present?] ───NO───► [PLANNER_SKIPPED]
                      │
                     YES
                      ▼
     ExperimentPlanner.plan_experiment()
                      │
     ┌────────────────┴────────────────┐
     ▼                                 ▼
[Deterministic Plan Generated]    [Stagnation / Queue Exhaustion]
     │                                 │
     ▼                                 ▼
(expression_agent)               (hypothesis_agent)
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from brain_research.application.experiment_controller import ExperimentController
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
)
from brain_research.application.planner import (
    ExperimentPlanner,
)
from brain_research.domain.alpha import (
    resolve_active_catalog,
)
from brain_research.domain.models import (
    CandidateStatus,
    CanonicalHypothesisCard,
    ExperimentDecision,
    ExperimentPlan,
    HypothesisStatus,
    IntentMapStatus,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.common import _with_event, logger, typed_node
from brain_research.graph.nodes.hypothesis_nodes import (
    _fallback_packet_claim,
    _scope_hypothesis_to_run,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    pipeline_mode_for_run,
)


def _mode_name(effective_mode: Any) -> str:
    return (
        effective_mode.value
        if hasattr(effective_mode, "value")
        else str(effective_mode)
    )


def _resolve_intent_map(current: GraphStateModel, effective_mode: Any) -> Any | None:
    """Field intent map for the active hypothesis (reusing the state map once cartography ran)."""
    catalog = resolve_active_catalog(current.catalog)
    mapper = FieldIntentMapper(catalog, mode=_mode_name(effective_mode))
    if current.hypothesis_card is not None:
        if current.data_cartography_contract is None:
            return mapper.map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        return current.field_intent_map
    if current.current_hypothesis is None:
        return current.field_intent_map
    card = CanonicalHypothesisCard.from_hypothesis(
        current.current_hypothesis,
        packet=current.research_packet,
        goal=current.research_goal,
        target_region="USA",
        target_universe="TOP3000",
        target_delay="1",
    )
    return mapper.map(card, excluded_field_names=current.excluded_field_names)


def _is_unsupported_binding(binding: Any) -> bool:
    kind = getattr(binding, "mapping_kind", None)
    return kind == "UNSUPPORTED" or str(kind).upper() in (
        "UNSUPPORTED",
        "MAPPINGKIND.UNSUPPORTED",
    )


def _intent_map_unsupported(current: GraphStateModel, intent_map: Any | None) -> bool:
    """True when no required intent of the active hypothesis has a supported binding."""
    if intent_map is None:
        return False
    bindings = list(getattr(intent_map, "bindings", []) or [])
    unsupported_intents = {
        str(getattr(b, "intent", "")) for b in bindings if _is_unsupported_binding(b)
    }
    unresolved = (
        set(getattr(intent_map, "missing_intents", []) or [])
        | set(getattr(intent_map, "unresolved_intents", []) or [])
        | unsupported_intents
    )
    supported_count = sum(1 for b in bindings if not _is_unsupported_binding(b))
    card = current.hypothesis_card
    total = (
        len(card.required_intents) if card and card.required_intents else len(bindings)
    )
    return total > 0 and supported_count == 0 and len(unresolved) >= total


def _dump_all(items: list[Any]) -> list[Any]:
    return [h.model_dump(mode="json") if hasattr(h, "model_dump") else h for h in items]


def _advance_to_next_hypothesis(
    current: GraphStateModel, effective_mode: Any
) -> tuple[GraphStateModel, Any | None, dict[str, Any]]:
    """Pop the next FieldIntentMapper-supported hypothesis from the queue, if any.

    Returns (state, intent_map, state_update). When the queue holds no supported
    hypothesis the inputs are returned unchanged and VFR validates downstream.
    """
    popped, card, intent_map, packet, queue, hyps = _pop_next_supported_hypothesis(
        current, effective_mode, blocked_status=HypothesisStatus.UNSUPPORTED_DATA
    )
    if popped is None or card is None or intent_map is None:
        logger.info(
            "planner_agent: FieldIntentMapper UNSUPPORTED for hypothesis %s, queue empty; "
            "passing through to VFR validation.",
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis
            else None,
        )
        return current, None, {}
    effective_packet = packet or current.research_packet
    synced_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract,
        popped,
        effective_packet,
        catalog=current.catalog,
    )
    advanced = current.model_copy(
        update={
            "current_hypothesis": popped,
            "hypothesis_card": card,
            "field_intent_map": intent_map,
            "research_packet": effective_packet,
            "hypothesis_queue": queue,
            "hypotheses": hyps,
            "allocation_contract": synced_contract,
            "selected_prompt_fields": [],
            "data_cartography_contract": None,
        }
    )
    update = {
        "current_hypothesis": popped.model_dump(mode="json"),
        "hypothesis_card": card.model_dump(mode="json"),
        "field_intent_map": intent_map.model_dump(mode="json"),
        "research_packet": (
            effective_packet.model_dump(mode="json")
            if effective_packet is not None
            else None
        ),
        "hypothesis_queue": _dump_all(queue),
        "hypotheses": _dump_all(hyps),
        "allocation_contract": synced_contract,
        "selected_prompt_fields": [],
        "data_cartography_contract": None,
    }
    return advanced, intent_map, update


def _usable_expression(expression: str | None) -> str | None:
    if not expression or expression.startswith("PENDING_"):
        return None
    return expression


def _planner_blocked_output(
    current: GraphStateModel, exc: ValueError
) -> dict[str, Any]:
    output = dict(
        _with_event(
            current,
            "planner_agent",
            "PLANNER_BLOCKED",
            reason="NO_CATALOG_VALID_INTERVENTION",
            detail=str(exc),
        )
    )
    candidate = current.candidate
    output.update(
        {
            "status": RunStatus.BLOCKED.value,
            "candidate": (
                candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                ).model_dump(mode="json")
                if candidate is not None
                else None
            ),
            "candidate_id": candidate.candidate_id if candidate is not None else None,
            "errors": bound_errors(
                [*current.errors, "no catalog-valid planner intervention available"]
            ),
        }
    )
    return output


def _branch_directive(current: GraphStateModel) -> Any | None:
    """Experiment-controller directive derived from the latest finding, if any."""
    if not current.findings:
        return None
    raw_expr = _usable_expression(
        current.current_experiment.expression
        if current.current_experiment and current.current_experiment.expression
        else (current.candidate.expression if current.candidate else None)
    )
    return ExperimentController().decide(
        finding=current.findings[-1],
        history=current.experiments,
        prior_experiment_ids=[e.experiment_id for e in current.experiments],
        current_expression=raw_expr,
    )


def _plan_experiment(
    planner: ExperimentPlanner,
    current: GraphStateModel,
    hypothesis: ResearchHypothesis,
    intent_map: Any | None,
    directive: Any | None,
) -> ExperimentPlan:
    """Plan the next experiment; raises ValueError when no catalog-valid plan exists."""
    has_hyp_experiments = any(
        e.hypothesis_id == hypothesis.hypothesis_id for e in current.experiments
    )
    cand_expr = _usable_expression(
        current.candidate.expression if current.candidate else None
    )
    plan = planner.plan_next_experiment(
        hypothesis=hypothesis,
        prior_experiments=current.experiments,
        findings=current.findings,
        allocation_contract=current.allocation_contract,
        decision=(
            current.research_decision
            if isinstance(current.research_decision, ExperimentDecision)
            else ExperimentDecision.CONTINUE_HYPOTHESIS
        ),
        base_expression=cand_expr if has_hyp_experiments else None,
        matrix_profile=current.simulation_settings,
        canonical_hypothesis_card=current.hypothesis_card,
        field_intent_map=intent_map,
        prior_experiment_ids=[e.experiment_id for e in current.experiments],
        prior_fingerprints=[e.candidate.fingerprint for e in current.experiments],
        prior_findings=current.findings,
        active_failure_context=current.failure_context,
        branch_directives=directive.recommended_next_actions if directive else [],
    )
    if current.allocation_contract:
        # Authoritative allocation contract of the active hypothesis.
        plan = plan.model_copy(
            update={
                "parameters": {
                    **(plan.parameters or {}),
                    "allocation_contract": dict(current.allocation_contract),
                }
            }
        )
    return plan


def _planned_output(
    current: GraphStateModel,
    plan: ExperimentPlan,
    intent_map: Any | None,
    directive: Any | None,
) -> dict[str, Any]:
    output = dict(
        _with_event(
            current,
            "planner_agent",
            "EXPERIMENT_PLANNED",
            plan_id=plan.plan_id,
            experiment_type=plan.experiment_type.value,
            objective=plan.objective,
            card_hash=current.hypothesis_card.card_hash
            if current.hypothesis_card
            else None,
            field_gate_status=intent_map.status.value if intent_map else None,
        )
    )
    output["experiment_plan"] = plan.model_dump(mode="json")
    if intent_map is not None:
        output["field_intent_map"] = intent_map.model_dump(mode="json")
    if directive is not None:
        output["experiment_directive"] = directive.model_dump(mode="json")
    if getattr(plan, "settings", None):
        output["simulation_settings"] = plan.settings
    return output


def _planner_agent(
    planner: ExperimentPlanner | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the planner_agent node function.

    [ROLE]: Xây dựng kế hoạch thí nghiệm định lượng dựa trên giả thuyết và intent mapping.
    [INPUTS]:
      - current.current_hypothesis: ResearchHypothesis (Ý niệm cần lập kế hoạch)
      - current.hypothesis_card: CanonicalHypothesisCard (Thẻ cấu trúc giả thuyết)
      - current.allocation_contract: dict[str, Any] (Hạn ngạch phân bổ)
    [DEEP DELEGATE]:
      - brain_research.application.planner.ExperimentPlanner
    [INVARIANTS]:
      - [GUARD:SYNC_LINEAGE] Thí nghiệm mới phải liên kết chặt chẽ với lineage của hypothesis.
      - [GUARD:NO_STAGNATION] Nếu phát hiện chu kỳ lặp lại, kích hoạt cơ chế đổi đề tài.
    [EVENTS]:
      - PLANNER_SKIPPED, PLAN_FORMULATED
    """

    @typed_node
    def node(current: GraphStateModel) -> dict[str, Any]:
        if current.current_hypothesis is None:
            return dict(
                _with_event(
                    current, "planner_agent", "PLANNER_SKIPPED", reason="NO_HYPOTHESIS"
                )
            )

        active_planner = planner or ExperimentPlanner(
            catalog=resolve_active_catalog(current.catalog)
        )
        effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)

        from brain_research.graph.nodes.hypothesis_contract import (
            check_hypothesis_catalog_feasibility,
        )

        if current.hypothesis_card is not None:
            feasible, reason = check_hypothesis_catalog_feasibility(
                current.hypothesis_card, resolve_active_catalog(current.catalog)
            )
            if not feasible:
                blocked: dict[str, Any] = dict(
                    _with_event(
                        current, "planner_agent", "PLANNER_BLOCKED", reason=reason
                    )
                )
                blocked["status"] = RunStatus.BLOCKED.value
                return blocked

        intent_map = _resolve_intent_map(current, effective_mode)
        # [GUARD:INTENT_MAP_UNSUPPORTED] Advance the queue instead of wasting expression
        # budget; with an empty queue VFR validates downstream (no early pivot).
        popped_update: dict[str, Any] = {}
        if _intent_map_unsupported(current, intent_map):
            current, advanced_map, popped_update = _advance_to_next_hypothesis(
                current, effective_mode
            )
            intent_map = advanced_map or intent_map
        active_hyp = current.current_hypothesis
        if active_hyp is None:
            return dict(
                _with_event(
                    current, "planner_agent", "PLANNER_SKIPPED", reason="NO_HYPOTHESIS"
                )
            )

        directive = _branch_directive(current)
        try:
            plan = _plan_experiment(
                active_planner, current, active_hyp, intent_map, directive
            )
        except ValueError as exc:
            return _planner_blocked_output(current, exc)
        output = _planned_output(current, plan, intent_map, directive)
        output.update(popped_update)
        return output

    return node


def _parse_queued_hypothesis(q_item: Any) -> ResearchHypothesis | None:
    """Validate one hypothesis_queue entry, logging and skipping malformed items."""
    try:
        if isinstance(q_item, dict):
            return ResearchHypothesis.model_validate(q_item)
        if isinstance(q_item, ResearchHypothesis):
            return q_item
        return ResearchHypothesis.model_validate(dict(q_item))
    except Exception as exc:
        logger.warning(
            "Failed to validate hypothesis from hypothesis_queue during recovery: %s",
            exc,
        )
        return None


def _align_supporting_claims(
    hypothesis: ResearchHypothesis, packet: ResearchPacket
) -> ResearchHypothesis:
    """Re-point a hypothesis at the packet's claims when none of its own resolve."""
    packet_claim_ids = (
        [c.claim_id for c in packet.claims]
        if packet.claims
        else list(packet.supporting_claim_ids)
    )
    if not packet_claim_ids and packet.claims:
        fallback_c = _fallback_packet_claim(packet)
        if fallback_c:
            packet_claim_ids = [fallback_c.claim_id]
    valid_claim_ids = set(packet_claim_ids)
    if packet_claim_ids and (
        not hypothesis.supporting_claim_ids
        or not any(cid in valid_claim_ids for cid in hypothesis.supporting_claim_ids)
    ):
        return hypothesis.model_copy(
            update={"supporting_claim_ids": packet_claim_ids[:8]}
        )
    return hypothesis


def _packet_for_hypothesis(
    packet: ResearchPacket | None, hypothesis: ResearchHypothesis
) -> ResearchPacket | None:
    """Project a queued hypothesis onto the research packet."""
    if not packet:
        return None
    target_cats = list(
        getattr(hypothesis, "target_categories", [])
        or getattr(packet, "target_categories", [])
        or []
    )
    target_kws = list(
        getattr(hypothesis, "target_field_keywords", [])
        or getattr(packet, "target_field_keywords", [])
        or []
    )
    return packet.model_copy(
        update={
            "hypothesis": hypothesis.statement[:8192],
            "mechanism": hypothesis.mechanism,
            "expected_direction": hypothesis.expected_direction,
            "horizon": hypothesis.horizon,
            "conditioning": list(hypothesis.conditioning)[:64],
            "falsification_criteria": list(hypothesis.falsification_criteria),
            "hypothesis_id": hypothesis.hypothesis_id,
            "lineage_id": hypothesis.lineage_id or hypothesis.hypothesis_id,
            "target_categories": target_cats[:16],
            "target_field_keywords": target_kws[:32],
            "supporting_claim_ids": list(hypothesis.supporting_claim_ids),
            "target_intents": list(hypothesis.target_intents)[:8],
            "card_hash": None,
        }
    )


def _target_scope(current: GraphStateModel) -> tuple[str, str]:
    """Target universe and region from simulation settings, then the research goal."""
    settings = current.simulation_settings or {}
    goal = current.research_goal
    universe = (
        settings.get("universe")
        or (goal.target_universe if goal else "TOP3000")
        or "TOP3000"
    )
    region = settings.get("region") or (goal.target_region if goal else "USA") or "USA"
    return universe, region


def _card_for_queued_hypothesis(
    current: GraphStateModel,
    hypothesis: ResearchHypothesis,
    packet: ResearchPacket | None,
) -> CanonicalHypothesisCard:
    """Build the canonical card (with transferability) for a queued hypothesis."""
    from brain_research.application.pipeline_contracts import (
        ResearchSourceGate,
        card_from_inputs,
        set_card_transferability,
    )

    target_univ, target_reg = _target_scope(current)
    goal = current.research_goal or ResearchGoal(
        goal_id=f"goal-{current.run_id}",
        description=f"Autonomous research for '{current.research_topic}'",
        target_universe=target_univ,
        target_region=target_reg,
    )
    card = card_from_inputs(
        hypothesis,
        packet=packet,
        goal=goal,
        target_region=target_reg,
        target_universe=target_univ,
        target_delay=current.simulation_settings.get("delay", "1"),
    )
    if packet:
        card = set_card_transferability(
            card,
            ResearchSourceGate().evaluate(card, packet, target_universe=target_univ),
        )
    return card


def _pop_next_supported_hypothesis(
    current: GraphStateModel,
    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
) -> tuple[
    ResearchHypothesis | None,
    CanonicalHypothesisCard | None,
    Any | None,
    ResearchPacket | None,
    list[Any],
    list[ResearchHypothesis],
]:
    curr_hyp_id = (
        current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    )
    updated_hyps_list: list[ResearchHypothesis] = []
    for h in current.hypotheses:
        if curr_hyp_id and h.hypothesis_id == curr_hyp_id:
            updated_hyps_list.append(h.model_copy(update={"status": blocked_status}))
        else:
            updated_hyps_list.append(h)

    popped_hyp: ResearchHypothesis | None = None
    new_card: CanonicalHypothesisCard | None = None
    new_intent_map: Any | None = None
    new_packet: ResearchPacket | None = None
    remaining_queue: list[Any] = list(current.hypothesis_queue or [])

    while remaining_queue:
        candidate_hyp = _parse_queued_hypothesis(remaining_queue.pop(0))
        if candidate_hyp is None:
            continue
        if current.research_packet:
            candidate_hyp = _align_supporting_claims(
                candidate_hyp, current.research_packet
            )
        scoped_hyp = _scope_hypothesis_to_run(
            candidate_hyp,
            run_id=current.run_id,
            iteration_id=current.iteration_id,
        )
        cand_packet = _packet_for_hypothesis(current.research_packet, scoped_hyp)
        cand_card = _card_for_queued_hypothesis(current, scoped_hyp, cand_packet)
        cand_intent_map = FieldIntentMapper(
            resolve_active_catalog(current.catalog), mode=effective_mode.value
        ).map(
            cand_card,
            excluded_field_names=[],
        )
        if cand_intent_map.status is IntentMapStatus.SUPPORTED:
            popped_hyp = scoped_hyp.model_copy(
                update={
                    "card_hash": cand_card.card_hash,
                    "status": HypothesisStatus.ACTIVE,
                }
            )
            cand_card = cand_card.model_copy(update={"card_hash": popped_hyp.card_hash})
            if cand_packet:
                cand_packet = cand_packet.model_copy(
                    update={"card_hash": popped_hyp.card_hash}
                )
            new_card = cand_card
            new_intent_map = cand_intent_map
            new_packet = cand_packet
            updated_hyps_list.append(popped_hyp)
            break
        updated_hyps_list.append(
            scoped_hyp.model_copy(
                update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE}
            )
        )

    return (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    )
