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
            pivot_hypothesis_to_catalog_domain,
        )

        pivoted_update: dict[str, Any] = {}
        if current.hypothesis_card is not None:
            feasible, reason = check_hypothesis_catalog_feasibility(
                current.hypothesis_card, resolve_active_catalog(current.catalog)
            )
            if not feasible:
                pivoted = pivot_hypothesis_to_catalog_domain(
                    current.hypothesis_card, resolve_active_catalog(current.catalog)
                )
                if hasattr(pivoted, "model_dump"):
                    pivoted = CanonicalHypothesisCard.model_validate(
                        {**pivoted.model_dump(mode="json"), "card_hash": ""}
                    )
                updated_hyp = (
                    current.current_hypothesis.model_copy(
                        update={
                            "statement": pivoted.statement,
                            "title": pivoted.statement[:60],
                            "card_hash": pivoted.card_hash,
                        }
                    )
                    if current.current_hypothesis
                    else None
                )
                updated_packet = (
                    current.research_packet.model_copy(
                        update={
                            "hypothesis": pivoted.statement,
                            "statement": pivoted.statement,
                            "target_intents": list(pivoted.required_intents),
                            "card_hash": pivoted.card_hash,
                        }
                    )
                    if current.research_packet
                    else None
                )
                synced_pivoted_contract = _sync_allocation_contract_with_hypothesis(
                    current.allocation_contract,
                    updated_hyp,
                    updated_packet or current.research_packet,
                    catalog=current.catalog,
                )
                current = current.model_copy(
                    update={
                        "hypothesis_card": pivoted,
                        "current_hypothesis": updated_hyp,
                        "research_packet": updated_packet,
                        "allocation_contract": synced_pivoted_contract,
                    }
                )
                pivoted_update["hypothesis_card"] = pivoted.model_dump(mode="json")
                if updated_hyp is not None:
                    pivoted_update["current_hypothesis"] = updated_hyp.model_dump(
                        mode="json"
                    )
                if updated_packet is not None:
                    pivoted_update["research_packet"] = updated_packet.model_dump(
                        mode="json"
                    )
                pivoted_update["allocation_contract"] = synced_pivoted_contract

        intent_map = current.field_intent_map
        if current.hypothesis_card is not None:
            mode_str = (
                effective_mode.value
                if hasattr(effective_mode, "value")
                else str(effective_mode)
            )
            intent_map = FieldIntentMapper(
                resolve_active_catalog(current.catalog), mode=mode_str
            ).map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        elif current.current_hypothesis is not None:
            cand_card = CanonicalHypothesisCard.from_hypothesis(
                current.current_hypothesis,
                packet=current.research_packet,
                goal=current.research_goal,
                target_region="USA",
                target_universe="TOP3000",
                target_delay="1",
            )
            mode_str = (
                effective_mode.value
                if hasattr(effective_mode, "value")
                else str(effective_mode)
            )
            intent_map = FieldIntentMapper(
                resolve_active_catalog(current.catalog), mode=mode_str
            ).map(
                cand_card,
                excluded_field_names=current.excluded_field_names,
            )

        # Phase 3 Refactor: FieldIntentMapper gate behavior at planner level.
        #
        # PRESERVED: When a hypothesis has zero supported intents AND a next supported
        # hypothesis is available in the queue, the planner may pop the queue to advance
        # to the next viable hypothesis. This avoids wasting expression budget on a
        # hypothesis that VFR is also likely to reject.
        #
        # REMOVED (EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS):
        # When a hypothesis has zero supported intents AND the queue is EMPTY,
        # the planner NO LONGER returns early with NEW_HYPOTHESIS. Instead, it
        # produces an ExperimentPlan and allows VFR to validate downstream.
        # This fixes the false-positive gate that blocked valid hypotheses using
        # vocabulary outside FieldIntentMapper's static proxy dictionary.
        _intent_map_unsupported = False
        if intent_map is not None:
            missing_intents = list(getattr(intent_map, "missing_intents", []) or [])
            unresolved_intents = list(
                getattr(intent_map, "unresolved_intents", []) or []
            )
            bindings = list(getattr(intent_map, "bindings", []) or [])

            unsupported_bindings_intents = {
                str(getattr(b, "intent", ""))
                for b in bindings
                if str(getattr(b, "mapping_kind", "")).upper()
                in ("UNSUPPORTED", "MAPPINGKIND.UNSUPPORTED")
                or getattr(b, "mapping_kind", None) == "UNSUPPORTED"
            }
            unresolved_intents_set = (
                set(missing_intents)
                | set(unresolved_intents)
                | unsupported_bindings_intents
            )
            supported_bindings_count = sum(
                1
                for b in bindings
                if str(getattr(b, "mapping_kind", "")).upper()
                not in ("UNSUPPORTED", "MAPPINGKIND.UNSUPPORTED")
                and getattr(b, "mapping_kind", None) != "UNSUPPORTED"
            )
            card_intents_total = (
                len(current.hypothesis_card.required_intents)
                if current.hypothesis_card and current.hypothesis_card.required_intents
                else len(bindings)
            )

            if card_intents_total > 0:
                if supported_bindings_count == 0 and len(unresolved_intents_set) >= card_intents_total:
                    _intent_map_unsupported = True

        popped_hypothesis_update = {}
        if _intent_map_unsupported and current.current_hypothesis is not None:
            curr_hyp_id = current.current_hypothesis.hypothesis_id
            (
                popped_hyp,
                new_card,
                new_intent_map,
                new_packet,
                remaining_queue,
                updated_hyps_list,
            ) = _pop_next_supported_hypothesis(
                current,
                effective_mode,
                blocked_status=HypothesisStatus.UNSUPPORTED_DATA,
            )
            if (
                popped_hyp is not None
                and new_card is not None
                and new_intent_map is not None
            ):
                # Pop succeeded: advance to next supported hypothesis from queue
                synced_contract = _sync_allocation_contract_with_hypothesis(
                    current.allocation_contract,
                    popped_hyp,
                    new_packet or current.research_packet,
                    catalog=current.catalog,
                )
                current = current.model_copy(
                    update={
                        "current_hypothesis": popped_hyp,
                        "hypothesis_card": new_card,
                        "field_intent_map": new_intent_map,
                        "research_packet": new_packet or current.research_packet,
                        "hypothesis_queue": remaining_queue,
                        "hypotheses": updated_hyps_list,
                        "allocation_contract": synced_contract,
                    }
                )
                intent_map = new_intent_map
                effective_packet = new_packet or current.research_packet
                popped_hypothesis_update = {
                    "current_hypothesis": popped_hyp.model_dump(mode="json"),
                    "hypothesis_card": new_card.model_dump(mode="json"),
                    "field_intent_map": new_intent_map.model_dump(mode="json"),
                    "research_packet": (
                        effective_packet.model_dump(mode="json")
                        if effective_packet is not None
                        else None
                    ),
                    "hypothesis_queue": [
                        h.model_dump(mode="json") if hasattr(h, "model_dump") else h
                        for h in remaining_queue
                    ],
                    "hypotheses": [
                        h.model_dump(mode="json") if hasattr(h, "model_dump") else h
                        for h in updated_hyps_list
                    ],
                    "allocation_contract": synced_contract,
                }
            else:
                # Phase 3: Queue is empty and hypothesis is unsupported by FieldIntentMapper.
                # REMOVED: EARLY_UNSUPPORTED_DATA_GATE_PIVOT_NEW_HYPOTHESIS early return.
                # Instead: pass-through to ExperimentPlan creation. VFR handles downstream
                # field validation semantically (not with keyword regex).
                logger.info(
                    "planner_agent: FieldIntentMapper UNSUPPORTED for hypothesis %s, "
                    "queue empty. Passing through to VFR validation (Phase 3 refactor). "
                    "Not triggering early NEW_HYPOTHESIS pivot.",
                    curr_hyp_id,
                )

        latest_finding = current.findings[-1] if current.findings else None
        controller = ExperimentController()
        raw_curr_expr = (
            current.current_experiment.expression
            if current.current_experiment and current.current_experiment.expression
            else (
                current.candidate.expression
                if current.candidate and current.candidate.expression
                else None
            )
        )
        if raw_curr_expr in ("PENDING_GENERATION", "", None) or (
            isinstance(raw_curr_expr, str) and raw_curr_expr.startswith("PENDING_")
        ):
            raw_curr_expr = None

        directive = (
            controller.decide(
                finding=latest_finding,
                history=current.experiments,
                prior_experiment_ids=[
                    experiment.experiment_id for experiment in current.experiments
                ],
                current_expression=raw_curr_expr,
            )
            if latest_finding is not None
            else None
        )
        if current.current_hypothesis is None:
            return dict(
                _with_event(
                    current, "planner_agent", "PLANNER_SKIPPED", reason="NO_HYPOTHESIS"
                )
            )
        active_hyp = current.current_hypothesis
        hyp_exps = [
            e
            for e in current.experiments
            if e.hypothesis_id == active_hyp.hypothesis_id
        ]
        cand_expr = current.candidate.expression if current.candidate else None
        if cand_expr in ("PENDING_GENERATION", "", None) or (
            isinstance(cand_expr, str) and cand_expr.startswith("PENDING_")
        ):
            cand_expr = None
        base_expr = cand_expr if hyp_exps else None
        try:
            plan = active_planner.plan_next_experiment(
                hypothesis=active_hyp,
                prior_experiments=current.experiments,
                findings=current.findings,
                allocation_contract=current.allocation_contract,
                decision=(
                    current.research_decision
                    if isinstance(current.research_decision, ExperimentDecision)
                    else ExperimentDecision.CONTINUE_HYPOTHESIS
                ),
                base_expression=base_expr,
                matrix_profile=current.simulation_settings,
                canonical_hypothesis_card=current.hypothesis_card,
                field_intent_map=intent_map,
                prior_experiment_ids=[
                    experiment.experiment_id for experiment in current.experiments
                ],
                prior_fingerprints=[
                    experiment.candidate.fingerprint
                    for experiment in current.experiments
                ],
                prior_findings=current.findings,
                active_failure_context=current.failure_context,
                branch_directives=(
                    directive.recommended_next_actions if directive else []
                ),
            )
            if current.allocation_contract:
                params = dict(plan.parameters or {})
                # Use current.allocation_contract as authoritative source of truth for the active hypothesis
                params["allocation_contract"] = dict(current.allocation_contract)
                plan = plan.model_copy(update={"parameters": params})
        except ValueError as exc:
            output = _with_event(
                current,
                "planner_agent",
                "PLANNER_BLOCKED",
                reason="NO_CATALOG_VALID_INTERVENTION",
                detail=str(exc),
            )
            output_dict = dict(output)
            output_dict.update(
                {
                    "status": RunStatus.BLOCKED.value,
                    "candidate": (
                        current.candidate.model_copy(
                            update={"status": CandidateStatus.BLOCKED}
                        ).model_dump(mode="json")
                        if current.candidate is not None
                        else None
                    ),
                    "candidate_id": current.candidate.candidate_id if current.candidate is not None else None,
                    "errors": bound_errors(
                        [
                            *current.errors,
                            "no catalog-valid planner intervention available",
                        ]
                    ),
                }
            )
            return output_dict
        if current.allocation_contract:
            plan = plan.model_copy(
                update={
                    "parameters": {
                        **plan.parameters,
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        output = _with_event(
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
        if current.allocation_contract:
            plan = plan.model_copy(
                update={
                    "parameters": {
                        **(plan.parameters or {}),
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        out_dict = dict(output)
        out_dict["experiment_plan"] = plan.model_dump(mode="json")
        if intent_map is not None:
            out_dict["field_intent_map"] = intent_map.model_dump(mode="json")
        if directive is not None:
            out_dict["experiment_directive"] = directive.model_dump(mode="json")
        if getattr(plan, "settings", None):
            out_dict["simulation_settings"] = plan.settings
        out_dict.update(pivoted_update)
        out_dict.update(popped_hypothesis_update)
        return out_dict

    return node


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
        q_item = remaining_queue.pop(0)
        try:
            if isinstance(q_item, dict):
                candidate_hyp = ResearchHypothesis.model_validate(q_item)
            elif isinstance(q_item, ResearchHypothesis):
                candidate_hyp = q_item
            else:
                candidate_hyp = ResearchHypothesis.model_validate(dict(q_item))
        except Exception as exc:
            logger.warning(
                "Failed to validate hypothesis from hypothesis_queue during recovery: %s",
                exc,
            )
            continue

        if candidate_hyp is not None and current.research_packet:
            packet_claim_ids = (
                [c.claim_id for c in current.research_packet.claims]
                if current.research_packet.claims
                else list(current.research_packet.supporting_claim_ids)
            )
            if not packet_claim_ids and current.research_packet.claims:
                fallback_c = _fallback_packet_claim(current.research_packet)
                if fallback_c:
                    packet_claim_ids = [fallback_c.claim_id]
            valid_claim_ids = set(packet_claim_ids)
            if packet_claim_ids and (
                not candidate_hyp.supporting_claim_ids
                or not any(
                    cid in valid_claim_ids for cid in candidate_hyp.supporting_claim_ids
                )
            ):
                candidate_hyp = candidate_hyp.model_copy(
                    update={"supporting_claim_ids": packet_claim_ids[:8]}
                )

        scoped_hyp = _scope_hypothesis_to_run(
            candidate_hyp,
            run_id=current.run_id,
            iteration_id=current.iteration_id,
        )
        target_cats = list(
            getattr(scoped_hyp, "target_categories", [])
            or getattr(current.research_packet, "target_categories", [])
            or []
        )
        target_kws = list(
            getattr(scoped_hyp, "target_field_keywords", [])
            or getattr(current.research_packet, "target_field_keywords", [])
            or []
        )
        cand_packet = (
            current.research_packet.model_copy(
                update={
                    "hypothesis": scoped_hyp.statement[:8192],
                    "mechanism": scoped_hyp.mechanism,
                    "expected_direction": scoped_hyp.expected_direction,
                    "horizon": scoped_hyp.horizon,
                    "conditioning": list(scoped_hyp.conditioning)[:64],
                    "falsification_criteria": list(scoped_hyp.falsification_criteria),
                    "hypothesis_id": scoped_hyp.hypothesis_id,
                    "lineage_id": scoped_hyp.lineage_id or scoped_hyp.hypothesis_id,
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                    "supporting_claim_ids": list(scoped_hyp.supporting_claim_ids),
                    "target_intents": list(scoped_hyp.target_intents)[:8],
                    "card_hash": None,
                }
            )
            if current.research_packet
            else None
        )
        target_univ = (
            (
                current.simulation_settings.get("universe")
                if current.simulation_settings
                else None
            )
            or (
                current.research_goal.target_universe
                if current.research_goal
                else "TOP3000"
            )
            or "TOP3000"
        )
        target_reg = (
            (
                current.simulation_settings.get("region")
                if current.simulation_settings
                else None
            )
            or (current.research_goal.target_region if current.research_goal else "USA")
            or "USA"
        )
        cand_goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=f"Autonomous research for '{current.research_topic}'",
            target_universe=target_univ,
            target_region=target_reg,
        )
        from brain_research.application.pipeline_contracts import (
            ResearchSourceGate,
            card_from_inputs,
            set_card_transferability,
        )

        cand_card = card_from_inputs(
            scoped_hyp,
            packet=cand_packet,
            goal=cand_goal,
            target_region=target_reg,
            target_universe=target_univ,
            target_delay=current.simulation_settings.get("delay", "1"),
        )
        if cand_packet:
            source_gate_res = ResearchSourceGate().evaluate(
                cand_card, cand_packet, target_universe=target_univ
            )
            cand_card = set_card_transferability(cand_card, source_gate_res)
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
        else:
            unsupp_hyp = scoped_hyp.model_copy(
                update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE}
            )
            updated_hyps_list.append(unsupp_hyp)

    return (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    )
