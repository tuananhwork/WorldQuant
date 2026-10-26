"""Expression Node Module Flow Map:
[Hypothesis Card & Authoritative Cartography Fields]
                         │
                         ▼
           [Queue Has Valid Candidates?] ───YES───► [Consume Queue Candidate]
                         │
                        NO
                         ▼
           AlphaGenerator.generate(GenerationRequest)
                         │
          ┌──────────────┴──────────────┐
          ▼                             ▼
 [Generated >= 1]               [0 Candidates / Error]
          │                             │
          ▼                             ▼
(browser_simulate)        [FAIL-CLOSED: Pop Next Hypothesis]
"""

from __future__ import annotations

import inspect
from collections.abc import Callable
from typing import Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.context_compiler import (
    bound_excluded_expressions,
)
from brain_research.application.generation import (
    AlphaGenerator,
    GenerationRequest,
    GenerationScopeUnsupportedError,
)
from brain_research.application.llm import LLMContractError
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
    semantic_signature,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    resolve_active_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
    AuditEvent,
    CandidateStatus,
    CanonicalHypothesisCard,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    HypothesisStatus,
    IntentMapStatus,
    MappingKind,
    PipelineV2Mode,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.common import (
    DuplicateCheck,
    PersistCallback,
    _allocation_candidate_fields,
    _bind_candidate_to_current_contract,
    _research_memory_from_payload,
    _with_event,
    logger,
    typed_node,
)
from brain_research.graph.nodes.hypothesis_nodes import (
    _handle_hypothesis_queue_fallback,
    _scope_hypothesis_to_run,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    pipeline_mode_for_run,
)

# Denominator stabilization mutations removed for LLM formula sovereignty
from brain_research.graph.workflow import _run_budget_expired
from brain_research.persistence.simulation_cache import compute_settings_hash


def _recover_fallback_candidates(
    current: GraphStateModel,
    effective_mode: Any,
    active_intent_map: Any,
    fallback_telemetry: dict[str, Any] | None = None,
) -> list[AlphaCandidate]:
    """Fail-closed 100% Pure LLM: Do not fabricate rule-based catalog fallback candidates."""
    return []


def _expression_agent(
    generator: AlphaGenerator | None,
    alpha_agent: AlphaAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the expression_agent LangGraph node (ADR-211, ADR-212).

    [ROLE]: Điều phối sinh biểu thức FASTEXPR thuần LLM từ giả thuyết và trường dữ liệu Cartographer.
    [INPUTS]:
      - current.research_packet: ResearchPacket (Ngữ cảnh nghiên cứu)
      - current.current_hypothesis: ResearchHypothesis (Giả thuyết hiện hành)
      - current.selected_prompt_fields: list[str] (Trường dữ liệu từ DataCartographerAgent)
      - current.candidate_queue: list[AlphaCandidate] (Hàng đợi ứng viên hiện có)
    [DEEP DELEGATE]:
      - brain_research.application.generation.generator.AlphaGenerator
    [INVARIANTS]:
      - [GUARD:PURE_LLM] Không bao giờ tự chế biểu thức fallback cơ học khi LLM trả về rỗng.
      - [GUARD:CARTOGRAPHY_PRIMACY] Bảo toàn trạng thái SUPPORTED khi Cartographer đã chọn trường hợp lệ.
    [EVENTS]:
      - QUEUE_CANDIDATE_CONSUMED, EXPRESSION_GENERATED, GENERATION_BLOCKED, GENERATION_FAILED
    """

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "expression_agent",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [
                    *current.errors,
                    "run duration budget exceeded before expression generation",
                ]
            )
            return output
        if (
            current.data_cartography_contract is not None
            and current.current_hypothesis is not None
        ):
            from brain_research.application.cartography_context import (
                cartography_context_identity,
            )

            expected_context = cartography_context_identity(
                current.current_hypothesis,
                current.hypothesis_card,
                resolve_active_catalog(current.catalog),
                current.simulation_settings,
                [*current.excluded_field_names, *current.quarantined_fields],
            )
            if current.cartography_context_hash != expected_context:
                output = _with_event(
                    current,
                    "expression_agent",
                    "GENERATION_BLOCKED",
                    reason="STALE_CARTOGRAPHY_CONTEXT",
                )
                output["status"] = RunStatus.BLOCKED.value
                output["candidate"] = None
                output["candidate_batch"] = []
                return output
        effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
        active_intent_map = current.field_intent_map
        selected_prompt_fields: list[str] = list(current.selected_prompt_fields or [])
        allocation_candidate_fields = _allocation_candidate_fields(
            current.allocation_contract
        )
        required_intent_fields: list[str] = []
        unresolved_allocation_fields: list[str] = []
        allocation_diagnostics: list[dict[str, Any]] = []
        authoritative_scope_fields: list[str] = []
        regular_inputs_only = True
        incompatible_required_intent_fields: list[str] = []
        excluded_field_names = list(current.excluded_field_names or [])
        rejection_reasons: dict[str, int] = {}
        rejection_diagnostics: list[dict[str, Any]] = []
        historical_exclusion_count = 0
        fallback_telemetry: dict[str, Any] = {}
        hyp_card = current.hypothesis_card
        if hyp_card is not None:
            if (
                current.excluded_field_names
                and current.data_cartography_contract is None
            ):
                card_intents = list(dict.fromkeys(hyp_card.required_intents))
                temp_mapper = FieldIntentMapper(
                    resolve_active_catalog(current.catalog), mode=effective_mode.value
                )
                req_fields_set = set()
                for intent in card_intents:
                    raw_cands = temp_mapper._candidates(intent)
                    auth_cands = temp_mapper._authoritative_regular_candidates(
                        hyp_card, raw_cands
                    )
                    for f in auth_cands:
                        field_obj = f[0] if isinstance(f, tuple) and len(f) > 0 else f
                        fname = (
                            getattr(field_obj, "name", None)
                            or getattr(field_obj, "field_name", None)
                            or str(field_obj)
                        )
                        req_fields_set.add(str(fname).lower())
                if req_fields_set:
                    cleaned_excluded = [
                        f
                        for f in current.excluded_field_names
                        if str(f).lower() not in req_fields_set
                    ]
                    current = current.model_copy(
                        update={"excluded_field_names": cleaned_excluded}
                    )
                    excluded_field_names = cleaned_excluded
            if current.data_cartography_contract is None:
                active_intent_map = FieldIntentMapper(
                    resolve_active_catalog(current.catalog), mode=effective_mode.value
                ).map(hyp_card, excluded_field_names=current.excluded_field_names)
        if (
            alpha_agent is not None or generator is not None
        ) and current.research_packet is not None:
            packet_to_use = current.research_packet
            if current.current_hypothesis is not None:
                hyp_cats = list(
                    getattr(current.current_hypothesis, "target_categories", [])
                    or getattr(current.research_packet, "target_categories", [])
                )[:16]
                hyp_kws = list(
                    getattr(current.current_hypothesis, "target_field_keywords", [])
                    or getattr(current.research_packet, "target_field_keywords", [])
                )[:32]
                hyp_descs = list(
                    getattr(current.current_hypothesis, "target_data_descriptions", [])
                    or getattr(current.research_packet, "target_data_descriptions", [])
                )[:16]
                packet_to_use = packet_to_use.model_copy(
                    update={
                        "hypothesis": current.current_hypothesis.statement[:8192],
                        "mechanism": current.current_hypothesis.mechanism
                        or getattr(current.research_packet, "mechanism", None),
                        "claims": current.research_packet.claims,
                        "source_manifest": current.research_packet.source_manifest,
                        "provenance_refs": getattr(
                            current.research_packet, "provenance_refs", []
                        ),
                        "conditioning": list(current.current_hypothesis.conditioning)[
                            :64
                        ],
                        "formula_patterns": list(
                            getattr(current.research_packet, "formula_patterns", [])
                        ),
                        "target_categories": hyp_cats,
                        "target_field_keywords": hyp_kws,
                        "target_data_descriptions": hyp_descs,
                    }
                )
            target_reg = (
                (
                    current.experiment_plan.target_region
                    if current.experiment_plan
                    else None
                )
                or (
                    current.simulation_settings.get("region")
                    if current.simulation_settings
                    else None
                )
                or (
                    current.research_goal.target_region
                    if current.research_goal
                    else "USA"
                )
            )
            target_univ = (
                (
                    current.experiment_plan.target_universe
                    if current.experiment_plan
                    else None
                )
                or (
                    current.simulation_settings.get("universe")
                    if current.simulation_settings
                    else None
                )
                or (
                    current.research_goal.target_universe
                    if current.research_goal
                    else "TOP3000"
                )
            )
            raw_del = (
                current.simulation_settings.get("delay")
                if current.simulation_settings
                else None
            ) or (current.research_goal.target_delay if current.research_goal else "1")
            target_del = int(raw_del) if str(raw_del).isdigit() else 1
            target_kws = list(packet_to_use.target_field_keywords)
            target_cats = list(packet_to_use.target_categories)
            try:
                memory_obj = (
                    _research_memory_from_payload(current.research_memory)
                    if current.research_memory
                    else None
                )
                cartography_obj = current.data_cartography_contract or (
                    memory_obj.cartography if memory_obj else None
                )
                force_subspace = current.dedup_consecutive_failures >= 2
                dynamic_temp = (
                    current.dynamic_temperature
                    if current.dynamic_temperature > 0
                    else 0.6
                )
                if (
                    (
                        current.experiment_plan
                        and current.experiment_plan.experiment_type
                        in (
                            ExperimentType.ROBUSTNESS_TEST,
                            ExperimentType.MUTATION,
                            ExperimentType.MUTATION_SEARCH,
                            ExperimentType.CROSSOVER,
                            ExperimentType.PARAMETER_OPTIMIZATION,
                        )
                    )
                    or current.workflow_mode == "exploitation"
                ) and (
                    current.current_experiment is not None
                    or current.parent_candidate is not None
                ):
                    mode = "exploitation"
                else:
                    mode = "exploration"

                # Queue-First Consumption: consume remaining valid candidates from batch before calling LLM
                if (
                    mode == "exploration"
                    and current.candidate_queue
                    and not force_subspace
                    and (
                        current.experiment_plan is None
                        or current.experiment_plan.experiment_type
                        == ExperimentType.INITIAL_ALPHA
                    )
                ):
                    compiler = ExpressionCompiler(
                        resolve_active_catalog(current.catalog)
                    )
                    valid_queue: list[AlphaCandidate] = []
                    for qc in current.candidate_queue:
                        cand_obj = (
                            AlphaCandidate.model_validate(qc)
                            if isinstance(qc, dict)
                            else qc
                        )
                        if (
                            current.current_hypothesis
                            and cand_obj.hypothesis_id
                            and cand_obj.hypothesis_id
                            != current.current_hypothesis.hypothesis_id
                        ):
                            continue
                        v = compiler.validate(cand_obj.expression)
                        if not v.valid:
                            continue
                        bound_candidate: AlphaCandidate | None = (
                            _bind_candidate_to_current_contract(
                                current, cand_obj, active_intent_map=active_intent_map
                            )
                            or cand_obj
                        )
                        if bound_candidate is not None:
                            valid_queue.append(bound_candidate)
                    if valid_queue:
                        cand_obj = valid_queue[0]
                        remaining_queue = valid_queue[1:]
                        output = _with_event(
                            current,
                            "expression_agent",
                            "QUEUE_CANDIDATE_CONSUMED",
                            candidate_id=cand_obj.candidate_id,
                            remaining_in_queue=len(remaining_queue),
                        )
                        output.update(
                            {
                                "candidate": cand_obj.model_dump(mode="json"),
                                "candidate_id": cand_obj.candidate_id,
                                "candidate_queue": [
                                    c.model_dump(mode="json") for c in remaining_queue
                                ],
                                "candidate_batch": [],
                                "next_candidate_queued": False,
                            }
                        )
                        return output

                supported_intents_count = (
                    sum(
                        1
                        for b in (active_intent_map.bindings or [])
                        if getattr(b, "mapping_kind", None)
                        in (MappingKind.DIRECT, MappingKind.APPROVED_PROXY)
                    )
                    if active_intent_map is not None
                    else 0
                )
                total_intents_count = (
                    len(active_intent_map.bindings or [])
                    if active_intent_map is not None
                    else 0
                )
                has_cartographer_fields = bool(
                    current.selected_prompt_fields
                    and len(current.selected_prompt_fields) >= 2
                )
                is_unsupported_intent_gate = bool(
                    not has_cartographer_fields
                    and active_intent_map is not None
                    and (
                        (total_intents_count > 0 and supported_intents_count == 0)
                        or (
                            active_intent_map.status == IntentMapStatus.UNSUPPORTED
                            and supported_intents_count == 0
                        )
                    )
                )

                if (
                    current.workflow_mode == "autonomous"
                    and current.adapter_mode == "direct_api"
                    and is_unsupported_intent_gate
                ):
                    current_hyp_obj = current.current_hypothesis
                    curr_hyp_id = (
                        current_hyp_obj.hypothesis_id if current_hyp_obj else None
                    )
                    updated_hyps_list: list[ResearchHypothesis] = []
                    for h in current.hypotheses:
                        if curr_hyp_id and h.hypothesis_id == curr_hyp_id:
                            updated_hyps_list.append(
                                h.model_copy(
                                    update={
                                        "status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE
                                    }
                                )
                            )
                        else:
                            updated_hyps_list.append(h)

                    popped_hyp: ResearchHypothesis | None = None
                    new_card: CanonicalHypothesisCard | None = None
                    new_intent_map: Any | None = None
                    new_packet: ResearchPacket | None = None
                    unsupp_remaining_queue: list[Any] = list(
                        current.hypothesis_queue or []
                    )

                    while unsupp_remaining_queue:
                        q_item = unsupp_remaining_queue.pop(0)
                        try:
                            if isinstance(q_item, dict):
                                candidate_hyp = ResearchHypothesis.model_validate(
                                    q_item
                                )
                            elif isinstance(q_item, ResearchHypothesis):
                                candidate_hyp = q_item
                            else:
                                candidate_hyp = ResearchHypothesis.model_validate(
                                    dict(q_item)
                                )
                        except Exception as exc:
                            logger.warning(
                                "Failed to validate hypothesis from hypothesis_queue during unsupported recovery: %s",
                                exc,
                            )
                            continue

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
                            or getattr(
                                current.research_packet, "target_field_keywords", []
                            )
                            or []
                        )
                        target_descs = list(
                            getattr(scoped_hyp, "target_data_descriptions", [])
                            or getattr(
                                current.research_packet, "target_data_descriptions", []
                            )
                            or []
                        )
                        cand_packet = current.research_packet.model_copy(
                            update={
                                "hypothesis": scoped_hyp.statement[:8192],
                                "mechanism": scoped_hyp.mechanism,
                                "expected_direction": scoped_hyp.expected_direction,
                                "horizon": scoped_hyp.horizon,
                                "conditioning": list(scoped_hyp.conditioning)[:64],
                                "falsification_criteria": list(
                                    scoped_hyp.falsification_criteria
                                ),
                                "hypothesis_id": scoped_hyp.hypothesis_id,
                                "lineage_id": scoped_hyp.lineage_id
                                or scoped_hyp.hypothesis_id,
                                "target_categories": target_cats[:16],
                                "target_field_keywords": target_kws[:32],
                                "target_data_descriptions": target_descs[:16],
                                "supporting_claim_ids": list(
                                    scoped_hyp.supporting_claim_ids
                                ),
                                "target_intents": list(scoped_hyp.target_intents)[:8],
                                "card_hash": None,
                            }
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
                            or (
                                current.research_goal.target_region
                                if current.research_goal
                                else "USA"
                            )
                            or "USA"
                        )
                        cand_goal = current.research_goal or ResearchGoal(
                            goal_id=f"goal-{current.run_id}",
                            description=f"Autonomous research for '{current.research_topic}'",
                            target_universe=target_univ,
                            target_region=target_reg,
                        )
                        cand_card = CanonicalHypothesisCard.from_hypothesis(
                            scoped_hyp,
                            packet=cand_packet,
                            goal=cand_goal,
                            target_region=target_reg,
                            target_universe=target_univ,
                            target_delay=current.simulation_settings.get("delay", "1"),
                        )
                        cand_intent_map = FieldIntentMapper(
                            resolve_active_catalog(current.catalog),
                            mode=effective_mode.value,
                        ).map(
                            cand_card,
                            excluded_field_names=current.excluded_field_names,
                        )
                        if cand_intent_map.status is IntentMapStatus.SUPPORTED:
                            popped_hyp = scoped_hyp.model_copy(
                                update={
                                    "card_hash": cand_card.card_hash,
                                    "status": HypothesisStatus.ACTIVE,
                                }
                            )
                            cand_card = cand_card.model_copy(
                                update={"card_hash": popped_hyp.card_hash}
                            )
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
                                update={
                                    "status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE
                                }
                            )
                            updated_hyps_list.append(unsupp_hyp)

                    if (
                        popped_hyp is not None
                        and new_card is not None
                        and new_intent_map is not None
                        and new_packet is not None
                    ):
                        output = _with_event(
                            current,
                            "expression_agent",
                            "EXPRESSION_GATE_UNSUPPORTED_HYPOTHESIS_POPPED_NEXT",
                            unsupported_hypothesis_id=curr_hyp_id,
                            next_hypothesis_id=popped_hyp.hypothesis_id,
                            remaining_in_queue=len(unsupp_remaining_queue),
                        )
                        current.current_hypothesis = popped_hyp
                        current.hypothesis_card = new_card
                        current.field_intent_map = new_intent_map
                        current.research_packet = new_packet
                        current.hypotheses = updated_hyps_list
                        updated_contract = _sync_allocation_contract_with_hypothesis(
                            current.allocation_contract,
                            popped_hyp,
                            new_packet,
                            catalog=current.catalog,
                        )
                        popped_prompt_fields = list(
                            dict.fromkeys(
                                f
                                for b in (new_intent_map.bindings or [])
                                for f in (getattr(b, "selected_fields", []) or [])
                                if f
                            )
                        )
                        current.allocation_contract = updated_contract
                        current.hypothesis_queue = unsupp_remaining_queue
                        current.selected_prompt_fields = popped_prompt_fields
                        current.data_cartography_contract = None
                        current.cartography_context_hash = None
                        active_intent_map = new_intent_map
                        selected_prompt_fields = list(popped_prompt_fields)
                        packet_to_use = new_packet
                        if current.experiment_plan is not None:
                            current.experiment_plan = (
                                current.experiment_plan.model_copy(
                                    update={
                                        "plan_id": f"plan-{popped_hyp.hypothesis_id}",
                                        "hypothesis_id": popped_hyp.hypothesis_id,
                                    }
                                )
                            )
                        output.update(
                            {
                                "current_hypothesis": popped_hyp.model_dump(
                                    mode="json"
                                ),
                                "hypothesis_card": new_card.model_dump(mode="json"),
                                "field_intent_map": new_intent_map.model_dump(
                                    mode="json"
                                ),
                                "allocation_contract": updated_contract,
                                "selected_prompt_fields": popped_prompt_fields,
                                "data_cartography_contract": None,
                                "cartography_context_hash": None,
                                "research_packet": new_packet.model_dump(mode="json"),
                                "hypotheses": [
                                    h.model_dump(mode="json") for h in updated_hyps_list
                                ],
                                "hypothesis_queue": unsupp_remaining_queue,
                                "experiment_plan": current.experiment_plan.model_dump(
                                    mode="json"
                                )
                                if current.experiment_plan
                                else None,
                            }
                        )
                    else:
                        map_status = (
                            active_intent_map.status.value
                            if active_intent_map
                            else "UNSUPPORTED"
                        )
                        map_reasons = (
                            list(active_intent_map.reasons)
                            if active_intent_map
                            else ["ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED"]
                        ) or ["ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED"]
                        unsupp_output = _with_event(
                            current,
                            "expression_agent",
                            "EXPRESSION_GATE_UNSUPPORTED_QUEUE_EXHAUSTED",
                            gate="REQUIRED_INTENT_COVERAGE",
                            field_gate_status=map_status,
                            reasons=map_reasons,
                        )
                        unsupp_output.update(
                            {
                                "current_hypothesis": (
                                    current.current_hypothesis.model_copy(
                                        update={
                                            "status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE
                                        }
                                    ).model_dump(mode="json")
                                    if current.current_hypothesis
                                    else None
                                ),
                                "hypotheses": [
                                    h.model_dump(mode="json") for h in updated_hyps_list
                                ],
                                "candidate": (
                                    current.candidate.model_copy(
                                        update={"status": CandidateStatus.BLOCKED}
                                    ).model_dump(mode="json")
                                    if current.candidate
                                    else None
                                ),
                                "candidate_batch": [],
                                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                                "field_intent_map": (
                                    active_intent_map.model_dump(mode="json")
                                    if active_intent_map
                                    else None
                                ),
                                "hypothesis_queue": [],
                                "excluded_field_names": [],
                                "quarantined_fields": [],
                                "reflection_directives": [],
                                "diagnostic_culprits": [],
                                "failure_context": None,
                            }
                        )
                        return unsupp_output

                parent_candidate = current.parent_candidate or (
                    current.current_experiment if mode == "exploitation" else None
                )

                refl_directives = list(current.reflection_directives)
                diag_culprits = list(current.diagnostic_culprits)
                generation_constraints = list(current.reflection_directives or [])
                if current.reflection_feedback:
                    generation_constraints.append(current.reflection_feedback)

                eval_metrics_map = (
                    current.simulation.metrics if current.simulation else {}
                )
                cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
                cand_sharpe_val = (
                    float(eval_metrics_map.get("sharpe", 0.0) or 0.0)
                    if current.simulation
                    else 0.0
                )
                # Generation feedback must use the metric policy, not the run
                # execution policy.  The latter contains limits and browser
                # permissions but no Sharpe/fitness/turnover thresholds.
                active_evaluation_policy = current.evaluation_policy
                if not refl_directives and current.findings:
                    latest_finding = current.findings[-1]
                    if latest_finding.recommended_next_actions:
                        refl_directives = list(latest_finding.recommended_next_actions)
                if not diag_culprits:
                    if (
                        current.diagnostic_report
                        and current.diagnostic_report.fault_culprit
                    ):
                        diag_culprits = [current.diagnostic_report.fault_culprit]
                    elif current.findings:
                        for finding in reversed(current.findings):
                            if finding.failure_patterns:
                                diag_culprits = list(finding.failure_patterns)
                                break

                compiler = ExpressionCompiler(resolve_active_catalog(current.catalog))
                valid_queue = []
                for qc in current.candidate_queue:
                    cand_obj = (
                        AlphaCandidate.model_validate(qc)
                        if isinstance(qc, dict)
                        else qc
                    )
                    if (
                        current.current_hypothesis
                        and cand_obj.hypothesis_id
                        and cand_obj.hypothesis_id
                        != current.current_hypothesis.hypothesis_id
                    ):
                        continue
                    v = compiler.validate(cand_obj.expression)
                    if not v.valid:
                        continue
                    bound_candidate = _bind_candidate_to_current_contract(
                        current, cand_obj, active_intent_map=active_intent_map
                    )
                    if bound_candidate is not None:
                        valid_queue.append(bound_candidate)
                if valid_queue:
                    cand_obj = valid_queue[0]
                    remaining_queue = valid_queue[1:]
                    output = _with_event(
                        current,
                        "expression_agent",
                        "QUEUE_CANDIDATE_CONSUMED",
                        candidate_id=cand_obj.candidate_id,
                        remaining_in_queue=len(remaining_queue),
                    )
                    output.update(
                        {
                            "candidate": cand_obj.model_dump(mode="json"),
                            "candidate_id": cand_obj.candidate_id,
                            "candidate_queue": [
                                c.model_dump(mode="json") for c in remaining_queue
                            ],
                            "candidate_batch": [],
                            "next_candidate_queued": False,
                        }
                    )
                    return output

                try:
                    bounded_excluded = bound_excluded_expressions(
                        current.excluded_expressions,
                        limit=50,
                        hypothesis_id=current.current_hypothesis.hypothesis_id
                        if current.current_hypothesis
                        else None,
                        experiments=current.experiments,
                    )

                    # Determine normalized trade polarity
                    raw_direction: Any = None
                    if current.current_hypothesis and getattr(
                        current.current_hypothesis, "expected_direction", None
                    ):
                        raw_direction = current.current_hypothesis.expected_direction
                    elif current.hypothesis_card and getattr(
                        current.hypothesis_card, "expected_direction", None
                    ):
                        raw_direction = current.hypothesis_card.expected_direction
                    elif getattr(packet_to_use, "expected_direction", None):
                        raw_direction = packet_to_use.expected_direction

                    norm_direction = "POSITIVE"
                    if raw_direction is not None:
                        dir_str = (
                            getattr(raw_direction, "value", str(raw_direction))
                            .strip()
                            .lower()
                        )
                        if dir_str == "negative":
                            norm_direction = "NEGATIVE"
                        elif dir_str in ("neutral", "null"):
                            norm_direction = "NEUTRAL"
                        else:
                            norm_direction = "POSITIVE"

                    # Extract concept mappings from DataCartographyContract
                    extracted_concept_mappings: dict[str, list[str]] = {}
                    if cartography_obj is not None:
                        mapped = getattr(cartography_obj, "mapped_concepts", None)
                        if isinstance(mapped, list):
                            for item in mapped:
                                c_name = getattr(item, "concept_name", None)
                                c_fields = getattr(item, "selected_fields", None)
                                if c_name and isinstance(c_fields, list):
                                    extracted_concept_mappings[str(c_name)] = [
                                        str(f) for f in c_fields
                                    ]

                    if alpha_agent is not None:
                        generated = alpha_agent.generate(
                            packet_to_use,
                            mode=mode,
                            parent_candidate=parent_candidate,
                            prior_experiments=current.experiments,
                            cartography=cartography_obj,
                            memory=memory_obj,
                            excluded_expressions=bounded_excluded,
                            temperature=dynamic_temp,
                            force_subspace=force_subspace,
                            region=target_reg,
                            delay=target_del,
                            universe=target_univ,
                            target_keywords=target_kws,
                            target_categories=target_cats,
                            allocation_contract=current.allocation_contract,
                            reflection_directives=refl_directives,
                            diagnostic_culprits=diag_culprits,
                            policy=active_evaluation_policy,
                            simulation_settings=current.simulation_settings,
                            canonical_hypothesis_card=current.hypothesis_card,
                            field_intent_map=active_intent_map,
                            pipeline_v2_mode=effective_mode.value,
                            excluded_field_names=list(
                                current.excluded_field_names or []
                            ),
                            quarantined_fields=list(current.quarantined_fields or []),
                            negative_constraints=generation_constraints,
                            failure_context=current.failure_context
                            or state.get("failure_context"),
                            selected_prompt_fields=selected_prompt_fields,
                            expected_direction=norm_direction,
                            concept_mappings=extracted_concept_mappings,
                        )
                    else:
                        assert generator is not None
                        if isinstance(generator, AlphaGenerator):
                            gen_req = GenerationRequest(
                                packet=packet_to_use,
                                mode=mode,
                                parent_candidate=parent_candidate,
                                prior_experiments=current.experiments,
                                cartography=cartography_obj,
                                memory=memory_obj,
                                excluded_expressions=bounded_excluded,
                                temperature=dynamic_temp,
                                region=target_reg,
                                delay=target_del,
                                universe=target_univ,
                                target_keywords=target_kws,
                                target_categories=target_cats,
                                allocation_contract=current.allocation_contract,
                                reflection_directives=refl_directives,
                                diagnostic_culprits=diag_culprits,
                                policy=active_evaluation_policy,
                                simulation_settings=current.simulation_settings,
                                canonical_hypothesis_card=current.hypothesis_card,
                                field_intent_map=active_intent_map,
                                pipeline_v2_mode=effective_mode.value,
                                excluded_field_names=list(
                                    current.excluded_field_names or []
                                ),
                                quarantined_fields=list(
                                    current.quarantined_fields or []
                                ),
                                negative_constraints=generation_constraints,
                                failure_context=current.failure_context
                                or state.get("failure_context"),
                                selected_prompt_fields=selected_prompt_fields,
                                expected_direction=norm_direction,
                                concept_mappings=extracted_concept_mappings,
                            )
                            generated = generator.generate(gen_req)
                        else:
                            generated = generator.generate(
                                packet_to_use,
                                mode=mode,
                                parent_candidate=parent_candidate,
                                prior_experiments=current.experiments,
                                cartography=cartography_obj,
                                memory=memory_obj,
                                excluded_expressions=bounded_excluded,
                                temperature=dynamic_temp,
                                region=target_reg,
                                delay=target_del,
                                universe=target_univ,
                                target_keywords=target_kws,
                                target_categories=target_cats,
                                allocation_contract=current.allocation_contract,
                                reflection_directives=refl_directives,
                                diagnostic_culprits=diag_culprits,
                                policy=active_evaluation_policy,
                                simulation_settings=current.simulation_settings,
                                canonical_hypothesis_card=current.hypothesis_card,
                                field_intent_map=active_intent_map,
                                pipeline_v2_mode=effective_mode.value,
                                excluded_field_names=list(
                                    current.excluded_field_names or []
                                ),
                                quarantined_fields=list(
                                    current.quarantined_fields or []
                                ),
                                negative_constraints=generation_constraints,
                                failure_context=current.failure_context
                                or state.get("failure_context"),
                                selected_prompt_fields=selected_prompt_fields,
                                expected_direction=norm_direction,
                                concept_mappings=extracted_concept_mappings,
                            )
                except TypeError:
                    try:
                        if alpha_agent is not None:
                            generated = alpha_agent.generate(
                                packet_to_use,
                                mode=mode,
                                parent_candidate=parent_candidate,
                                prior_experiments=current.experiments,
                                cartography=cartography_obj,
                                memory=memory_obj,
                                reflection_directives=refl_directives,
                                diagnostic_culprits=diag_culprits,
                                policy=active_evaluation_policy,
                                excluded_field_names=list(
                                    current.excluded_field_names or []
                                ),
                                negative_constraints=generation_constraints,
                            )
                        else:
                            assert generator is not None
                            generated = generator.generate(
                                packet_to_use,
                                mode=mode,
                                parent_candidate=parent_candidate,
                                prior_experiments=current.experiments,
                                cartography=cartography_obj,
                                memory=memory_obj,
                                reflection_directives=refl_directives,
                                diagnostic_culprits=diag_culprits,
                                policy=active_evaluation_policy,
                                excluded_field_names=list(
                                    current.excluded_field_names or []
                                ),
                                negative_constraints=generation_constraints,
                            )
                    except TypeError:
                        try:
                            if alpha_agent is not None:
                                generated = alpha_agent.generate(
                                    packet_to_use,
                                    prior_experiments=current.experiments,
                                    cartography=cartography_obj,
                                    memory=memory_obj,
                                )
                            else:
                                assert generator is not None
                                generated = generator.generate(
                                    packet_to_use,
                                    prior_experiments=current.experiments,
                                    cartography=cartography_obj,
                                    memory=memory_obj,
                                )
                        except TypeError:
                            if alpha_agent is not None:
                                generated = alpha_agent.generate(packet_to_use)
                            else:
                                assert generator is not None
                                generated = generator.generate(packet_to_use)
            except (LLMContractError, ValueError, RuntimeError, Exception) as exc:
                error_message = str(exc)
                error_code = error_message.split(":", 1)[0].strip()[:128]

                # Check for Infrastructure / Network / Auth / Rate Limit errors
                is_infra_error = (
                    any(
                        code in error_message
                        for code in (
                            "302",
                            "429",
                            "502",
                            "503",
                            "504",
                            "RATE_LIMITED",
                            "PROVIDER_UNAVAILABLE",
                            "SERVICE_UNAVAILABLE",
                        )
                    )
                    or "rate limit" in error_message.lower()
                    or "service unavailable" in error_message.lower()
                    or "provider unavailable" in error_message.lower()
                    or "connection" in error_message.lower()
                    or "timeout" in error_message.lower()
                    or "auth_required" in error_message.lower()
                    or "authentication required" in error_message.lower()
                )
                if is_infra_error or isinstance(exc, LLMContractError):
                    if "429" in error_message or "rate" in error_message.lower():
                        event_type = "GENERATION_RATE_LIMITED"
                        status_val = RunStatus.RATE_LIMITED.value
                    elif (
                        "auth_required" in error_message.lower()
                        or "authentication required" in error_message.lower()
                    ):
                        event_type = "GENERATION_PAUSED"
                        status_val = RunStatus.PAUSED.value
                    else:
                        # Timeout, ReadTimeout, network disconnect, or LLM contract error:
                        if current.hypothesis_queue:
                            pop_res = _handle_hypothesis_queue_fallback(
                                current,
                                effective_mode,
                                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                                event_type="GENERATION_FAILED_HYPOTHESIS_POPPED_NEXT",
                                reason="INFRASTRUCTURE_OR_NETWORK_ERROR"
                                if is_infra_error
                                else "LLM_CONTRACT_ERROR",
                                error_code=error_code or type(exc).__name__,
                                error_type=type(exc).__name__,
                                error_message=error_message[:2048],
                            )
                            if pop_res is not None:
                                return cast(GraphState, pop_res)

                        event_type = "GENERATION_FAILED"
                        status_val = RunStatus.FAILED.value

                    output = _with_event(
                        current,
                        "expression_agent",
                        event_type,
                        reason="INFRASTRUCTURE_OR_NETWORK_ERROR"
                        if is_infra_error
                        else "LLM_CONTRACT_ERROR",
                        error_code=error_code or type(exc).__name__,
                        error_type=type(exc).__name__,
                        error_message=error_message[:2048],
                    )
                    output["status"] = status_val
                    output["candidate"] = None
                    output["candidate_batch"] = []
                    output["candidate_queue"] = []
                    if current.hypothesis_queue:
                        output["hypothesis_queue"] = [
                            h if isinstance(h, dict) else h.model_dump(mode="json")
                            for h in current.hypothesis_queue
                        ]
                    output["errors"] = bound_errors(
                        [*current.errors, error_message[:200]]
                    )
                    return output

                if isinstance(exc, GenerationScopeUnsupportedError):
                    incompatible_required_intent_fields = list(
                        exc.incompatible_required_intent_fields
                    )
                    unresolved_allocation_fields = list(
                        exc.unresolved_allocation_fields
                    )
                    allocation_diagnostics = list(exc.allocation_diagnostics)
                    blocked_reason = "REGULAR_INPUT_SCOPE_UNSUPPORTED"
                else:
                    blocked_reason = "LLM_CONTRACT_OR_RUNTIME_ERROR"

                pop_res = _handle_hypothesis_queue_fallback(
                    current,
                    effective_mode,
                    blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                    event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                    reason=blocked_reason,
                    error_code=error_code or type(exc).__name__,
                    error_type=type(exc).__name__,
                    error_message=error_message[:2048],
                )
                if pop_res is not None:
                    return cast(GraphState, pop_res)

                output = _with_event(
                    current,
                    "expression_agent",
                    "GENERATION_BLOCKED",
                    reason=blocked_reason,
                    error_code=error_code or type(exc).__name__,
                    error_type=type(exc).__name__,
                    error_message=error_message[:2048],
                    regular_inputs_only=regular_inputs_only,
                    excluded_field_names=excluded_field_names,
                    incompatible_required_intent_fields=incompatible_required_intent_fields,
                    unresolved_allocation_fields=unresolved_allocation_fields,
                    allocation_diagnostics=allocation_diagnostics,
                    fallback_telemetry=fallback_telemetry,
                )
                output["status"] = (
                    RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                    if not current.hypothesis_queue
                    else RunStatus.BLOCKED.value
                )
                if current.candidate:
                    output["candidate"] = current.candidate.model_copy(
                        update={"status": CandidateStatus.BLOCKED}
                    ).model_dump(mode="json")
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        f"structured generation did not complete: {exc}",
                    ]
                )
                return output

            candidates = list(generated.candidates)
            prompt_model = f"{generated.prompt_version}:{generated.model_name}"
            prompt_hash = generated.prompt_hash
            rejected = generated.rejected_expressions
            raw_rejection_reasons = getattr(generated, "rejection_reasons", {}) or {}
            rejection_reasons = (
                {str(key): int(value) for key, value in raw_rejection_reasons.items()}
                if isinstance(raw_rejection_reasons, dict)
                else {}
            )
            rejection_diagnostics = [
                item
                for item in (getattr(generated, "rejection_diagnostics", []) or [])[:8]
                if isinstance(item, dict)
            ]
            historical_exclusion_count = int(
                getattr(generated, "historical_exclusion_count", 0) or 0
            )
            raw_fallback_telemetry = getattr(generated, "fallback_telemetry", {}) or {}
            fallback_telemetry = (
                dict(raw_fallback_telemetry)
                if isinstance(raw_fallback_telemetry, dict)
                else {}
            )
            selected_prompt_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "selected_prompt_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            allocation_candidate_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "allocation_candidate_fields", [])
                        or _allocation_candidate_fields(current.allocation_contract)
                    )
                    if str(value).strip()
                )
            )
            required_intent_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "required_intent_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            unresolved_allocation_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "unresolved_allocation_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            allocation_diagnostics = [
                item
                for item in (getattr(generated, "allocation_diagnostics", []) or [])[:8]
                if isinstance(item, dict)
            ]
            regular_inputs_only = bool(getattr(generated, "regular_inputs_only", True))
            excluded_field_names = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "excluded_field_names", [])
                        or current.excluded_field_names
                        or []
                    )
                    if str(value).strip()
                )
            )
            incompatible_required_intent_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "incompatible_required_intent_fields", [])
                        or []
                    )
                    if str(value).strip()
                )
            )
            authoritative_scope_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(generated, "authoritative_scope_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            budget_usage = dict(current.budget_usage)
            for name, value in generated.usage.items():
                budget_usage[f"llm_{name}"] = budget_usage.get(
                    f"llm_{name}", 0.0
                ) + float(value)
            token_budget = current.policy.limits.max_llm_tokens
            total_tokens = budget_usage.get("llm_total_tokens", 0.0)
            if token_budget > 0 and total_tokens > token_budget:
                output = _with_event(
                    current,
                    "expression_agent",
                    "BUDGET_EXCEEDED",
                    budget="llm_tokens",
                    used=total_tokens,
                    limit=token_budget,
                    fallback_telemetry=fallback_telemetry,
                )
                output["status"] = RunStatus.BLOCKED.value
                output["budget_usage"] = budget_usage
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        "llm token budget exceeded",
                    ]
                )
                return output
            cost_budget = current.policy.limits.max_llm_cost
            total_cost = budget_usage.get(
                "llm_total_cost",
                budget_usage.get("llm_cost", budget_usage.get("llm_cost_usd", 0.0)),
            )
            if cost_budget > 0 and total_cost > cost_budget:
                output = _with_event(
                    current,
                    "expression_agent",
                    "BUDGET_EXCEEDED",
                    budget="llm_cost",
                    used=total_cost,
                    limit=cost_budget,
                    fallback_telemetry=fallback_telemetry,
                )
                output["status"] = RunStatus.BLOCKED.value
                output["budget_usage"] = budget_usage
                output["errors"] = bound_errors(
                    [
                        *current.errors,
                        "llm cost budget exceeded",
                    ]
                )
                return output
        else:
            candidate = current.candidate
            if candidate is not None and current.current_hypothesis is not None:
                if candidate.hypothesis_id is None:
                    candidate = candidate.model_copy(
                        update={
                            "hypothesis_id": current.current_hypothesis.hypothesis_id
                        }
                    )
                elif (
                    candidate.hypothesis_id != current.current_hypothesis.hypothesis_id
                ):
                    compiler = ExpressionCompiler(
                        resolve_active_catalog(current.catalog)
                    )
                    if (
                        current.experiment_plan is not None
                        and current.experiment_plan.proposed_expression
                    ):
                        val = compiler.validate(
                            current.experiment_plan.proposed_expression
                        )
                        if not val.valid:
                            output = _with_event(
                                current,
                                "expression_agent",
                                "GENERATION_BLOCKED",
                                reason="planned expression is invalid for active catalog",
                            )
                            output["status"] = (
                                RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                                if not current.hypothesis_queue
                                else RunStatus.BLOCKED.value
                            )
                            return output
                        expr = val.normalized_expression
                    else:
                        output = _with_event(
                            current,
                            "expression_agent",
                            "GENERATION_BLOCKED",
                            reason="hypothesis switch requires a new catalog-valid expression",
                        )
                        output["status"] = (
                            RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                            if not current.hypothesis_queue
                            else RunStatus.BLOCKED.value
                        )
                        return output
                    candidate = compiler.compile(
                        candidate_id=f"cand-{current.current_hypothesis.hypothesis_id[:8]}",
                        expression=expr,
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                    )
            candidates = [candidate] if candidate is not None else []
            prompt_model = current.prompt_model_version
            prompt_hash = current.prompt_hash
            rejected = []

        if not candidates:
            candidates = _recover_fallback_candidates(
                current, effective_mode, active_intent_map, fallback_telemetry
            )

        if not candidates:
            pop_res = _handle_hypothesis_queue_fallback(
                current,
                effective_mode,
                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                reason="NO_VALID_GENERATION_CANDIDATE",
                rejected_count=len(rejected),
                rejection_reasons=rejection_reasons,
                rejection_diagnostics=rejection_diagnostics,
            )
            if pop_res is not None:
                return cast(GraphState, pop_res)

            # When candidate generation produces no valid candidates and queue is exhausted, cleanly mark candidate as BLOCKED
            output = _with_event(
                current,
                "expression_agent",
                "GENERATION_BLOCKED",
                reason="NO_VALID_GENERATION_CANDIDATE",
                rejected_count=len(rejected),
                rejection_reasons=rejection_reasons,
                rejection_diagnostics=rejection_diagnostics,
                rejected_expression_sample=[
                    str(expression)[:600] for expression in rejected[:8]
                ],
                historical_exclusion_count=historical_exclusion_count,
                selected_prompt_fields=selected_prompt_fields,
                required_intent_fields=required_intent_fields,
                allocation_candidate_fields=allocation_candidate_fields,
                unresolved_allocation_fields=unresolved_allocation_fields,
                authoritative_scope_fields=authoritative_scope_fields,
                regular_inputs_only=regular_inputs_only,
                excluded_field_names=excluded_field_names,
                incompatible_required_intent_fields=incompatible_required_intent_fields,
                allocation_diagnostics=allocation_diagnostics,
                fallback_telemetry=fallback_telemetry,
            )
            output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            if current.candidate:
                blocked_cand = current.candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                )
                output["candidate"] = blocked_cand.model_dump(mode="json")
                output["candidate_id"] = blocked_cand.candidate_id
            output["errors"] = bound_errors(
                [*current.errors, "no valid candidate generated"]
            )
            return output

        output = _with_event(
            current,
            "expression_agent",
            "CANDIDATES_GENERATED",
            candidate_count=len(candidates),
            rejected_count=len(rejected),
            candidate_ids=[candidate.candidate_id for candidate in candidates[:8]],
            candidate_expressions=[
                candidate.expression[:600] for candidate in candidates[:8]
            ],
            rejected_expressions=[str(expression)[:600] for expression in rejected[:8]],
            rejection_reasons=rejection_reasons,
            rejection_diagnostics=rejection_diagnostics,
            historical_exclusion_count=historical_exclusion_count,
            packet_id=current.research_packet.packet_id
            if current.research_packet
            else None,
            plan_id=current.experiment_plan.plan_id
            if current.experiment_plan
            else None,
            required_intents=(
                list(current.hypothesis_card.required_intents)
                if current.hypothesis_card
                else []
            ),
            prompt_hash=prompt_hash,
            prompt_model_version=prompt_model,
            card_hash=current.hypothesis_card.card_hash
            if current.hypothesis_card
            else None,
            field_gate_status=active_intent_map.status.value
            if active_intent_map
            else None,
            selected_prompt_fields=selected_prompt_fields,
            allocation_candidate_fields=allocation_candidate_fields,
            required_intent_fields=required_intent_fields,
            unresolved_allocation_fields=unresolved_allocation_fields,
            authoritative_scope_fields=authoritative_scope_fields,
            regular_inputs_only=regular_inputs_only,
            excluded_field_names=excluded_field_names,
            incompatible_required_intent_fields=incompatible_required_intent_fields,
            allocation_diagnostics=allocation_diagnostics,
            fallback_telemetry=fallback_telemetry,
        )
        if current.hypothesis_card is not None and candidates:
            gate = ExpressionFeasibilityGate(
                resolve_active_catalog(current.catalog), mode=effective_mode.value
            )
            passed_idx: int | None = None
            passed_coverage_result = None
            last_coverage_result = None

            for idx, candidate_item in enumerate(candidates):
                cov_result = gate.check(
                    current.hypothesis_card,
                    candidate_item.expression,
                    field_intent_map=active_intent_map,
                    structured_hypothesis=current.current_hypothesis,
                    packet=current.research_packet,
                    prior_experiments=current.experiments,
                    prior_fingerprints=[
                        experiment.candidate.fingerprint
                        for experiment in current.experiments
                    ],
                )
                last_coverage_result = cov_result
                # ADR-162 / ADR-182: Parity with generator.py semantic gate.
                # Allow simulation if simulation_allowed is True OR if the only blocking reason
                # is partial intent coverage (at least one required intent is covered).
                # Do NOT block mathematically valid, high-quality expressions just because the LLM
                # chose to focus on a subset of the hypothesis intents to keep formula depth clean.
                can_simulate = cov_result.simulation_allowed or (
                    cov_result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
                    and bool(getattr(cov_result, "coverage", None))
                    and bool(getattr(cov_result.coverage, "covered_intents", []))
                )
                if can_simulate:
                    passed_idx = idx
                    passed_coverage_result = cov_result
                    break

            if passed_idx is not None and passed_coverage_result is not None:
                if passed_idx > 0:
                    valid_cand = candidates.pop(passed_idx)
                    candidates.insert(0, valid_cand)

                candidates[0] = candidates[0].model_copy(
                    update={
                        "card_hash": current.hypothesis_card.card_hash,
                        "semantic_signature": passed_coverage_result.semantic_signature,
                        "field_intents": passed_coverage_result.coverage.covered_intents,
                    }
                )
                output["expression_coverage"] = (
                    passed_coverage_result.coverage.model_dump(mode="json")
                )
            else:
                recovered = _recover_fallback_candidates(
                    current, effective_mode, active_intent_map
                )
                if recovered:
                    candidates = recovered
                    passed_cov = gate.check(
                        current.hypothesis_card,
                        candidates[0].expression,
                        field_intent_map=active_intent_map,
                        structured_hypothesis=current.current_hypothesis,
                        packet=current.research_packet,
                        prior_experiments=current.experiments,
                    )
                    candidates[0] = candidates[0].model_copy(
                        update={
                            "card_hash": current.hypothesis_card.card_hash,
                            "semantic_signature": passed_cov.semantic_signature,
                            "field_intents": passed_cov.coverage.covered_intents,
                        }
                    )
                    output["expression_coverage"] = passed_cov.coverage.model_dump(
                        mode="json"
                    )
                else:
                    pop_res = _handle_hypothesis_queue_fallback(
                        current,
                        effective_mode,
                        blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                        event_type="EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                        gate=last_coverage_result.blocking_gate
                        if last_coverage_result
                        else "FEASIBILITY",
                        reasons=last_coverage_result.reasons
                        if last_coverage_result
                        else [],
                    )
                    if pop_res is not None:
                        return cast(GraphState, pop_res)

                blocked = _with_event(
                    current,
                    "expression_agent",
                    "EXPRESSION_GATE_BLOCKED",
                    gate=last_coverage_result.blocking_gate
                    if last_coverage_result
                    else "FEASIBILITY",
                    reasons=last_coverage_result.reasons
                    if last_coverage_result
                    else [],
                    card_hash=current.hypothesis_card.card_hash,
                    fallback_telemetry=fallback_telemetry,
                )
                blocked.update(
                    {
                        "expression_coverage": last_coverage_result.coverage.model_dump(
                            mode="json"
                        )
                        if last_coverage_result
                        else {},
                        "status": RunStatus.RUNNING.value,
                        "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                        "research_decision_reason": "EXPRESSION_GATE_NO_VALID_CANDIDATE",
                        "candidate": candidates[0]
                        .model_copy(update={"status": CandidateStatus.BLOCKED})
                        .model_dump(mode="json")
                        if candidates
                        else None,
                        "candidate_batch": [],
                        "fallback_telemetry": fallback_telemetry,
                        "errors": bound_errors(
                            [
                                *current.errors,
                                *(
                                    last_coverage_result.reasons
                                    if last_coverage_result
                                    else ["EXPRESSION_GATE_BLOCKED"]
                                ),
                            ]
                        ),
                    }
                )
                if active_intent_map is not None:
                    blocked["field_intent_map"] = active_intent_map.model_dump(
                        mode="json"
                    )
                return blocked
        # Rebind every generated candidate, not only the primary candidate.
        # Otherwise a later queue-consumption step can dispatch an otherwise
        # valid expression without the active card hash or semantic signature.
        rebound_candidates: list[AlphaCandidate] = []
        compiler = ExpressionCompiler(resolve_active_catalog(current.catalog))
        for generated_candidate in candidates:
            validation = compiler.validate(generated_candidate.expression)
            if not validation.valid:
                continue
            bound_candidate = _bind_candidate_to_current_contract(
                current, generated_candidate, active_intent_map=active_intent_map
            )
            if bound_candidate is not None:
                rebound_candidates.append(bound_candidate)
        candidates = rebound_candidates
        if not candidates:
            candidates = _recover_fallback_candidates(
                current, effective_mode, active_intent_map
            )

        if not candidates:
            pop_res = _handle_hypothesis_queue_fallback(
                current,
                effective_mode,
                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                reason="all generated candidates failed active contract rebinding",
            )
            if pop_res is not None:
                return cast(GraphState, pop_res)

            blocked = _with_event(
                current,
                "expression_agent",
                "GENERATION_BLOCKED",
                reason="all generated candidates failed active contract rebinding",
                fallback_telemetry=fallback_telemetry,
            )
            blocked.update(
                {
                    "status": (
                        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                        if not current.hypothesis_queue
                        else RunStatus.BLOCKED.value
                    ),
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "fallback_telemetry": fallback_telemetry,
                    "errors": bound_errors(
                        [
                            *current.errors,
                            "all generated candidates failed active contract rebinding",
                        ]
                    ),
                }
            )
            return blocked

        # ADR-112: 100% LLM Formula Sovereignty: Do not inject mechanical rank_variant wrappers.

        # Never populate candidate_queue with static fallback expressions to prevent duplicate queue loops
        is_fallback_batch = any(
            "-fb-" in getattr(c, "candidate_id", "") for c in candidates
        )
        queue_payload = (
            []
            if is_fallback_batch
            else (
                [c.model_dump(mode="json") for c in candidates[1:]]
                if len(candidates) > 1
                else [c.model_dump(mode="json") for c in current.candidate_queue]
            )
        )
        output.update(
            {
                "candidate": candidates[0].model_dump(mode="json"),
                "candidate_id": candidates[0].candidate_id,
                "candidate_queue": queue_payload,
                "candidate_batch": [c.model_dump(mode="json") for c in candidates],
                "next_candidate_queued": False,
                "prompt_model_version": prompt_model,
                "prompt_hash": prompt_hash,
                "excluded_field_names": list(current.excluded_field_names or []),
                "selected_prompt_fields": selected_prompt_fields,
                "allocation_contract": {
                    **current.allocation_contract,
                    "allocation_candidate_fields": allocation_candidate_fields,
                    "required_intent_fields": required_intent_fields,
                    "unresolved_allocation_fields": unresolved_allocation_fields,
                    "authoritative_scope_fields": authoritative_scope_fields,
                },
            }
        )
        if active_intent_map is not None:
            output["field_intent_map"] = active_intent_map.model_dump(mode="json")
        if (
            alpha_agent is not None or generator is not None
        ) and current.research_packet is not None:
            output["budget_usage"] = budget_usage
            if "generated" in locals() and getattr(generated, "hypothesis", None):
                gen_hyp = str(getattr(generated, "hypothesis", "")).strip()
                if (
                    gen_hyp
                    and current.hypothesis_card is not None
                    and gen_hyp != current.hypothesis_card.statement.strip()
                ):
                    blocked = _with_event(
                        current,
                        "expression_agent",
                        "CARD_PARITY_BLOCKED",
                        reason="generated structured hypothesis differs from canonical card",
                        card_hash=current.hypothesis_card.card_hash,
                    )
                    blocked.update(
                        {
                            "status": RunStatus.BLOCKED.value,
                            "candidate": candidates[0]
                            .model_copy(update={"status": CandidateStatus.BLOCKED})
                            .model_dump(mode="json"),
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "errors": bound_errors(
                                [
                                    *current.errors,
                                    "LINEAGE_MISMATCH: generated hypothesis differs from canonical card",
                                ]
                            ),
                        }
                    )
                    return blocked
                if gen_hyp and current.current_hypothesis is not None:
                    updated_hyp = current.current_hypothesis.model_copy(
                        update={"statement": gen_hyp}
                    )
                    output["current_hypothesis"] = updated_hyp.model_dump(mode="json")
                if gen_hyp and current.research_packet is not None:
                    updated_pkt = current.research_packet.model_copy(
                        update={"hypothesis": gen_hyp}
                    )
                    output["research_packet"] = updated_pkt.model_dump(mode="json")
        output["excluded_field_names"] = list(current.excluded_field_names or [])
        return output

    def wrapped_node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        res = node(state)
        res["excluded_field_names"] = list(current.excluded_field_names or [])
        res_current = GraphStateModel.from_state(cast(GraphState, {**state, **res}))
        if res_current.simulation_settings and isinstance(res, dict):
            res["simulation_settings"] = res_current.simulation_settings
        return res

    return wrapped_node


@typed_node
def _static_validate(current: GraphStateModel) -> dict[str, Any]:
    catalog = resolve_active_catalog(current.catalog)
    compiler = ExpressionCompiler(catalog)
    preflight_validator = StrictAstPreflightValidator(catalog)

    def validate_candidate(candidate: AlphaCandidate) -> Any:
        is_strict_valid, strict_errors = preflight_validator.validate_expression(
            candidate.expression
        )
        validation = compiler.validate(candidate.expression)
        if not is_strict_valid:
            validation.valid = False
            for err in strict_errors:
                if err not in validation.errors:
                    validation.errors.append(err)
        return validation

    cand_st = current.candidate.status if current.candidate else None
    sim_st = current.simulation.status if current.simulation else None
    if (
        cand_st
        in {
            CandidateStatus.REJECTED_PREFLIGHT,
            CandidateStatus.REJECTED_EARLY,
            CandidateStatus.DUPLICATE,
            CandidateStatus.BLOCKED,
            CandidateStatus.BLOCKED.value,
        }
        or sim_st
        in {
            ExternalOperationStatus.FAILED,
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
            "FAILED",
            "UNKNOWN_EXTERNAL_RESULT",
        }
    ) and current.candidate_queue:
        q_items = list(current.candidate_queue)
        discarded_errors: list[str] = []
        # [GUARD:PASSED_BACKLOG] Already simulated and passed candidates stay queued
        # for persist_memory to restore; they must never be re-simulated here.
        backlog_ids = {
            e.candidate.candidate_id
            for e in current.experiments
            if e.candidate is not None
            and e.evaluation is not None
            and e.evaluation.passed is True
        }
        kept_backlog: list[AlphaCandidate] = []
        while q_items:
            next_cand_raw = q_items.pop(0)
            next_cand_obj = (
                AlphaCandidate.model_validate(next_cand_raw)
                if isinstance(next_cand_raw, dict)
                else next_cand_raw
            )
            if next_cand_obj.candidate_id in backlog_ids:
                kept_backlog.append(next_cand_obj)
                continue
            val = validate_candidate(next_cand_obj)
            if val.valid:
                valid_dump = next_cand_obj.model_copy(
                    update={
                        "expression": val.normalized_expression,
                        "status": CandidateStatus.STATIC_VALID,
                    }
                ).model_dump(mode="json")
                output = _with_event(
                    current,
                    "static_validate",
                    "CANDIDATE_POPPED_FROM_QUEUE",
                    previous_candidate_id=current.candidate.candidate_id
                    if current.candidate
                    else None,
                )
                output["status"] = RunStatus.RUNNING.value
                output["errors"] = []
                output["candidate"] = valid_dump
                output["candidate_id"] = next_cand_obj.candidate_id
                output["candidate_queue"] = [
                    *[c.model_dump(mode="json") for c in kept_backlog],
                    *[
                        c if isinstance(c, dict) else c.model_dump(mode="json")
                        for c in q_items
                    ],
                ]
                output["next_candidate_queued"] = bool(q_items)
                output["simulation"] = cast(Any, None)
                output["simulation_batch"] = []
                output["evaluation"] = cast(Any, None)
                return dict(output)
            discarded_errors.extend(val.errors)

        # Queue exhausted without valid candidates
        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_FAILED",
            errors=discarded_errors or ["QUEUE_EXHAUSTED_OF_VALID_CANDIDATES"],
        )
        output["candidate"] = (
            current.candidate.model_copy(
                update={"status": CandidateStatus.BLOCKED}
            ).model_dump(mode="json")
            if current.candidate
            else None
        )
        output["candidate_batch"] = []
        output["candidate_queue"] = [c.model_dump(mode="json") for c in kept_backlog]
        output["simulation"] = cast(Any, None)
        output["simulation_batch"] = []
        output["evaluation"] = cast(Any, None)
        output["next_candidate_queued"] = False
        output["static_validation_failed"] = True
        return dict(output)

    has_active_batch = bool(current.candidate_batch) and (
        current.candidate is not None
        and any(
            c.candidate_id == current.candidate.candidate_id
            for c in current.candidate_batch
        )
    )
    if has_active_batch:
        valid_batch: list[AlphaCandidate] = []
        all_errors: list[str] = []
        for cand in current.candidate_batch:
            val = validate_candidate(cand)
            if val.valid:
                valid_cand = cand.model_copy(
                    update={
                        "expression": val.normalized_expression,
                        "status": CandidateStatus.STATIC_VALID,
                    }
                )
                valid_batch.append(valid_cand)
            else:
                all_errors.extend(val.errors)

        if not valid_batch:
            output = _with_event(
                current,
                "static_validate",
                "STATIC_VALIDATION_FAILED",
                errors=all_errors,
            )
            output["candidate"] = (
                current.candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                ).model_dump(mode="json")
                if current.candidate
                else None
            )
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["errors"] = bound_errors([*current.errors, *all_errors])
            output["next_candidate_queued"] = False
            output["static_validation_failed"] = True
            err_msg = (
                "; ".join(all_errors)
                if all_errors
                else "AST validation failed for candidate batch"
            )
            ref_dir = f"AST Validation Failed: {err_msg}. Generate valid FASTEXPR expressions matching catalog operator signatures."
            refl_dirs = list(current.reflection_directives or [])
            if ref_dir not in refl_dirs:
                refl_dirs.append(ref_dir)
            output["reflection_directives"] = refl_dirs
            return dict(output)

        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_PASSED",
            valid_count=len(valid_batch),
            total_count=len(current.candidate_batch),
        )
        output["status"] = RunStatus.RUNNING.value
        output["errors"] = []
        output["candidate"] = valid_batch[0].model_dump(mode="json")
        output["candidate_id"] = valid_batch[0].candidate_id
        output["candidate_batch"] = [c.model_dump(mode="json") for c in valid_batch]
        output["candidate_queue"] = [c.model_dump(mode="json") for c in valid_batch[1:]]
        output["next_candidate_queued"] = bool(valid_batch[1:])
        return dict(output)

    if current.candidate is None:
        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_FAILED",
            reason="MISSING_CANDIDATE",
        )
        output["candidate"] = None
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["static_validation_failed"] = True
        return dict(output)

    active_cand = current.candidate
    if active_cand.expression in ("", "PENDING_GENERATION"):
        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_SKIPPED_PENDING",
            candidate_id=active_cand.candidate_id,
        )
        output["candidate"] = active_cand.model_copy(
            update={"status": CandidateStatus.BLOCKED}
        ).model_dump(mode="json")
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["static_validation_failed"] = True
        return dict(output)

    validation = validate_candidate(active_cand)
    if not validation.valid:
        queue_errors: list[str] = []
        remaining: list[AlphaCandidate] = []
        if current.candidate_queue:
            # [GUARD:QUEUE_VALIDATION] Validate queued candidates in order; skip
            # pre-evaluated passed backlog (kept in queue), discard invalid ones.
            passed_backlog_ids = {
                e.candidate.candidate_id
                for e in current.experiments
                if e.evaluation is not None and e.evaluation.passed is True
            }
            chosen: AlphaCandidate | None = None
            for queued in current.candidate_queue:
                if chosen is not None or queued.candidate_id in passed_backlog_ids:
                    remaining.append(queued)
                    continue
                queued_val = validate_candidate(queued)
                if queued_val.valid:
                    chosen = queued.model_copy(
                        update={
                            "expression": queued_val.normalized_expression,
                            "status": CandidateStatus.STATIC_VALID,
                        }
                    )
                else:
                    queue_errors.extend(queued_val.errors)
            if chosen is not None:
                output = _with_event(
                    current,
                    "static_validate",
                    "STATIC_VALIDATION_FAILED_POPPED_NEXT",
                    invalid_candidate_id=active_cand.candidate_id,
                    errors=validation.errors,
                )
                output["candidate"] = chosen.model_dump(mode="json")
                output["candidate_id"] = chosen.candidate_id
                output["candidate_queue"] = [
                    c.model_dump(mode="json") for c in remaining
                ]
                output["next_candidate_queued"] = bool(remaining)
                return dict(output)

        output = _with_event(
            current,
            "static_validate",
            "STATIC_VALIDATION_FAILED",
            errors=[*validation.errors, *queue_errors],
        )
        if current.candidate_queue:
            output["candidate_queue"] = [c.model_dump(mode="json") for c in remaining]
        output["candidate"] = active_cand.model_copy(
            update={"status": CandidateStatus.BLOCKED}
        ).model_dump(mode="json")
        output["errors"] = bound_errors([*current.errors, *validation.errors])
        output["next_candidate_queued"] = False
        output["static_validation_failed"] = True
        err_msg = (
            "; ".join(validation.errors)
            if validation.errors
            else "AST validation failed"
        )
        ref_dir = f"AST Validation Failed: {err_msg}. Generate valid FASTEXPR expressions matching catalog operator signatures."
        refl_dirs = list(current.reflection_directives or [])
        if ref_dir not in refl_dirs:
            refl_dirs.append(ref_dir)
        output["reflection_directives"] = refl_dirs
        return dict(output)
    candidate = active_cand.model_copy(
        update={
            "expression": validation.normalized_expression,
            "status": CandidateStatus.STATIC_VALID,
        }
    )
    output = _with_event(current, "static_validate", "STATIC_VALIDATION_PASSED")
    output["status"] = RunStatus.RUNNING.value
    output["errors"] = []
    output["candidate"] = candidate.model_dump(mode="json")
    output["candidate_batch"] = []
    output["next_candidate_queued"] = False
    return dict(output)


def _dedupe(
    duplicate_check: DuplicateCheck | None,
    persist: PersistCallback | None = None,
) -> Callable[[GraphState], GraphState]:
    """Deduplicate candidate expressions.

    Deduplication scopes:
    1. Within-run dedupe:
       - Process-local `seen` set for fast intra-process lookup.
       - Completed `experiments` in current run state.
       - Typed `AuditEvent` records (`CANDIDATE_UNIQUE` or `CANDIDATE_DUPLICATE`)
         in `current.audit_events` (persisted across graph restarts/rebuilds).
    2. Cross-run research dedupe:
       - External `duplicate_check` callback inspecting persistent DB repository / memory.
    3. Submission idempotency:
       - Managed downstream at preflight/submission stage via `submission_request`
         and DB submission idempotency keys.
    """
    seen: set[tuple[str, str]] = set()

    @typed_node
    def node(current: GraphStateModel) -> dict[str, Any]:

        def _is_in_audit(fp: str) -> bool:
            for e in current.audit_events:
                ev_type = (
                    e.event_type
                    if isinstance(e, AuditEvent)
                    else (e.get("event_type") if isinstance(e, dict) else None)
                )
                if ev_type in ("CANDIDATE_UNIQUE", "CANDIDATE_DUPLICATE"):
                    payload = (
                        e.payload
                        if isinstance(e, AuditEvent)
                        else (e.get("payload") if isinstance(e, dict) else None)
                    )
                    if isinstance(payload, dict) and payload.get("fingerprint") == fp:
                        return True
            return False

        def _check_external_duplicate(cand: AlphaCandidate) -> bool:
            if duplicate_check is None:
                return False
            try:
                sig = inspect.signature(duplicate_check)
                params = list(sig.parameters.values())
                has_varargs = any(
                    p.kind == inspect.Parameter.VAR_POSITIONAL for p in params
                )
                pos_params = [
                    p
                    for p in params
                    if p.kind
                    in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    )
                ]
                kw: dict[str, Any] = {}
                if "exclude_candidate_id" in sig.parameters or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in params
                ):
                    kw["exclude_candidate_id"] = cand.candidate_id
                if has_varargs or len(pos_params) >= 3:
                    return duplicate_check(
                        current.run_id, cand.fingerprint, cand.expression, **kw
                    )
                return duplicate_check(current.run_id, cand.fingerprint, **kw)
            except ValueError, TypeError:
                try:
                    return duplicate_check(
                        current.run_id,
                        cand.fingerprint,
                        cand.expression,
                        exclude_candidate_id=cand.candidate_id,
                    )
                except TypeError:
                    try:
                        return duplicate_check(
                            current.run_id, cand.fingerprint, cand.expression
                        )
                    except TypeError:
                        return duplicate_check(current.run_id, cand.fingerprint)

        def _semantic_duplicate(cand: AlphaCandidate) -> bool:
            """Detect AST/field/operator duplicates before external simulation."""
            if current.hypothesis_card is None:
                return False
            mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
            if mode is PipelineV2Mode.SHADOW:
                return False
            signature = cand.semantic_signature or semantic_signature(
                cand.expression,
                card=current.hypothesis_card,
                catalog=resolve_active_catalog(current.catalog),
                settings=current.simulation_settings,
            )
            for experiment in current.experiments:
                prior_signature = experiment.semantic_signature
                if not prior_signature:
                    prior_signature = semantic_signature(
                        experiment.expression,
                        card=current.hypothesis_card,
                        catalog=resolve_active_catalog(current.catalog),
                        settings=current.simulation_settings,
                    )
                if signature == prior_signature:
                    return True
            return False

        def _is_settings_mutation(cand: AlphaCandidate) -> bool:
            if getattr(cand, "is_settings_mutation", False):
                return True
            cand_id = getattr(cand, "candidate_id", "") or ""
            if "smut" in cand_id or "settings_mutation" in cand_id:
                return True
            lineage = getattr(cand, "lineage", []) or []
            if any(
                isinstance(x, str) and ("smut" in x or "settings_mutation" in x)
                for x in lineage
            ):
                return True
            set_hash = compute_settings_hash(current.simulation_settings)
            parent_fp = (
                getattr(current.parent_candidate, "fingerprint", None)
                if current.parent_candidate is not None
                else None
            )
            if parent_fp is None and isinstance(current.parent_candidate, dict):
                parent_fp = current.parent_candidate.get("fingerprint")
            if parent_fp is not None and cand.fingerprint == parent_fp:
                parent_settings = (
                    getattr(current.parent_candidate, "simulation_settings", None)
                    if current.parent_candidate is not None
                    else None
                )
                if parent_settings is None and isinstance(
                    current.parent_candidate, dict
                ):
                    parent_settings = current.parent_candidate.get(
                        "simulation_settings"
                    )
                if (
                    parent_settings
                    and compute_settings_hash(parent_settings) != set_hash
                ):
                    return True
            for exp in current.experiments:
                if exp.candidate.fingerprint == cand.fingerprint:
                    exp_settings = getattr(exp, "simulation_settings", None) or (
                        exp.simulation.settings
                        if hasattr(exp, "simulation") and exp.simulation
                        else None
                    )
                    if exp_settings and compute_settings_hash(exp_settings) != set_hash:
                        return True
            return False

        def _get_effective_fingerprint(cand: AlphaCandidate) -> str:
            if _is_settings_mutation(cand):
                set_hash = compute_settings_hash(current.simulation_settings)
                return f"{cand.fingerprint}:{set_hash}"
            return cand.fingerprint

        def _get_submitted_alphas_pool() -> list[Any]:
            mem = current.research_memory
            if hasattr(mem, "submitted_alphas") and mem.submitted_alphas:
                return list(mem.submitted_alphas)
            if isinstance(mem, dict) and mem.get("submitted_alphas"):
                return list(mem["submitted_alphas"])
            if hasattr(mem, "submitted_alpha_exprs") and mem.submitted_alpha_exprs:
                return list(mem.submitted_alpha_exprs)
            if isinstance(mem, dict) and mem.get("submitted_alpha_exprs"):
                return list(mem["submitted_alpha_exprs"])
            return []

        def _check_submitted_decorrelation(
            cand: AlphaCandidate,
        ) -> tuple[bool, str | None, float]:
            """Check in-memory field decorrelation against submitted OS alphas (ADR-215)."""
            submitted_pool = _get_submitted_alphas_pool()
            if not submitted_pool or not cand.expression:
                return True, None, 0.0

            try:
                from brain_research.domain.ast_evaluator import (
                    extract_field_nodes,
                    parse_ast,
                )

                tree = parse_ast(cand.expression)
                cand_fields = [
                    f.name
                    for f in extract_field_nodes(tree)
                    if f.name
                    and f.name.lower()
                    not in {
                        "subindustry",
                        "industry",
                        "sector",
                        "country",
                        "market",
                        "exchange",
                    }
                ]
            except Exception:
                return True, None, 0.0

            if not cand_fields:
                return True, None, 0.0

            from brain_research.domain.decorrelation import (
                check_in_memory_decorrelation,
            )

            max_jaccard = 0.60
            if current.evaluation_policy:
                pol_jaccard = getattr(
                    current.evaluation_policy, "max_self_correlation", None
                )
                if isinstance(pol_jaccard, (int, float)):
                    max_jaccard = float(pol_jaccard)

            decorr = check_in_memory_decorrelation(
                cand_fields, submitted_pool, max_allowed_jaccard=max_jaccard
            )
            if not decorr.passed:
                return False, decorr.correlated_alpha_id, decorr.max_jaccard_similarity
            return True, None, decorr.max_jaccard_similarity

        def _is_duplicate(cand: AlphaCandidate) -> bool:
            if current.research_decision in {
                ExperimentDecision.ROBUSTNESS_TEST,
                ExperimentDecision.ROBUSTNESS_TEST.value,
            } or (
                current.experiment_plan
                and current.experiment_plan.experiment_type
                in {
                    ExperimentType.ROBUSTNESS_TEST,
                    ExperimentType.PARAMETER_TUNING,
                    ExperimentType.PARAMETER_OPTIMIZATION,
                    ExperimentType.DECAY_TEST,
                    ExperimentType.SMOOTHING,
                }
            ):
                return False

            is_smut = _is_settings_mutation(cand)
            eff_fp = _get_effective_fingerprint(cand)
            key = (current.run_id, eff_fp)
            if key in seen:
                return True

            set_hash = compute_settings_hash(current.simulation_settings)
            for exp in current.experiments:
                if exp.candidate.fingerprint == cand.fingerprint:
                    if is_smut:
                        exp_settings = getattr(exp, "simulation_settings", None) or (
                            exp.simulation.settings
                            if hasattr(exp, "simulation") and exp.simulation
                            else None
                        )
                        exp_set_hash = compute_settings_hash(exp_settings)
                        if exp_set_hash == set_hash:
                            return True
                    else:
                        return True

            if is_smut:
                return _is_in_audit(eff_fp)

            if (
                _is_in_audit(eff_fp)
                or _semantic_duplicate(cand)
                or _check_external_duplicate(cand)
            ):
                return True

            # [GUARD:PRE_SIM_DECORRELATION_GATE] Reject candidate if field usage duplicates submitted OS alpha
            is_decorr, corr_id, sim_val = _check_submitted_decorrelation(cand)
            if not is_decorr:
                logger.info(
                    "Pre-simulation decorrelation rejected candidate %s: Jaccard=%.2f > 0.60 with submitted alpha %s",
                    cand.candidate_id,
                    sim_val,
                    corr_id,
                )
                return True

            return False

        def _traced_duplicate_check(
            cand: AlphaCandidate,
            *,
            duplicate_in_batch: bool = False,
        ) -> bool:
            return duplicate_in_batch or _is_duplicate(cand)

        has_active_batch = bool(current.candidate_batch) and (
            current.candidate is not None
            and any(
                c.candidate_id == current.candidate.candidate_id
                for c in current.candidate_batch
            )
        )
        if has_active_batch:
            unique_batch: list[AlphaCandidate] = []
            duplicate_fps: list[str] = []
            batch_fps: set[str] = set()
            for cand in current.candidate_batch:
                if _traced_duplicate_check(
                    cand,
                    duplicate_in_batch=cand.fingerprint in batch_fps,
                ):
                    duplicate_fps.append(cand.fingerprint)
                else:
                    batch_fps.add(cand.fingerprint)
                    unique_batch.append(cand)

            temp_scale = [0.60, 0.75, 0.85, 0.95]
            if not unique_batch:
                new_excluded = list(current.excluded_expressions)
                for cand in current.candidate_batch:
                    if cand.expression and cand.expression not in new_excluded:
                        new_excluded.append(cand.expression)
                if (
                    current.candidate
                    and current.candidate.expression
                    and current.candidate.expression not in new_excluded
                ):
                    new_excluded.append(current.candidate.expression)
                new_excluded = bound_excluded_expressions(
                    new_excluded,
                    limit=50,
                    hypothesis_id=current.current_hypothesis.hypothesis_id
                    if current.current_hypothesis
                    else None,
                    experiments=current.experiments,
                )
                new_failures = current.dedup_consecutive_failures + 1
                dyn_temp = temp_scale[min(new_failures, len(temp_scale) - 1)]

                output = _with_event(
                    current,
                    "dedupe",
                    "CANDIDATE_DUPLICATE",
                    fingerprints=duplicate_fps,
                )
                output["candidate"] = (
                    current.candidate.model_copy(
                        update={"status": CandidateStatus.DUPLICATE}
                    ).model_dump(mode="json")
                    if current.candidate
                    else None
                )
                output["candidate_batch"] = []
                output["candidate_queue"] = []
                output["next_candidate_queued"] = False
                output["consecutive_duplicates"] = current.consecutive_duplicates + 1
                output["excluded_expressions"] = new_excluded
                output["dedup_consecutive_failures"] = new_failures
                output["dynamic_temperature"] = dyn_temp
                return dict(output)

            seen.add((current.run_id, _get_effective_fingerprint(unique_batch[0])))
            if persist is not None:
                for cand in unique_batch:
                    cand_valid = cand.model_copy(
                        update={"status": CandidateStatus.STATIC_VALID}
                    )
                    p_state = current.to_state()
                    p_state["candidate"] = cand_valid.model_dump(mode="json")
                    p_state["evaluation"] = None
                    p_state["simulation"] = None
                    try:
                        persist(GraphStateModel.from_state(p_state))
                    except Exception:
                        pass
            output = _with_event(
                current,
                "dedupe",
                "CANDIDATE_UNIQUE",
                fingerprint=unique_batch[0].fingerprint,
                unique_count=len(unique_batch),
                duplicate_count=len(duplicate_fps),
            )
            output["candidate"] = unique_batch[0].model_dump(mode="json")
            output["candidate_id"] = unique_batch[0].candidate_id
            output["candidate_batch"] = [
                c.model_dump(mode="json") for c in unique_batch
            ]
            output["candidate_queue"] = [
                c.model_dump(mode="json") for c in unique_batch[1:]
            ]
            output["next_candidate_queued"] = False
            output["consecutive_duplicates"] = 0
            output["dedup_consecutive_failures"] = 0
            output["dynamic_temperature"] = 0.60
            return dict(output)

        if current.candidate is None:
            output = _with_event(
                current,
                "dedupe",
                "DEDUPE_SKIPPED_NO_CANDIDATE",
            )
            output["candidate"] = None
            output["candidate_batch"] = []
            output["next_candidate_queued"] = False
            return dict(output)

        active_candidate = current.candidate
        temp_scale = [0.60, 0.75, 0.85, 0.95]
        key = (current.run_id, _get_effective_fingerprint(active_candidate))
        duplicate = _traced_duplicate_check(active_candidate)
        if duplicate:
            new_excluded = list(current.excluded_expressions)
            if (
                active_candidate.expression
                and active_candidate.expression not in new_excluded
            ):
                new_excluded.append(active_candidate.expression)
            new_excluded = bound_excluded_expressions(
                new_excluded,
                limit=50,
                hypothesis_id=current.current_hypothesis.hypothesis_id
                if current.current_hypothesis
                else None,
                experiments=current.experiments,
            )
            new_failures = current.dedup_consecutive_failures + 1
            dyn_temp = temp_scale[min(new_failures, len(temp_scale) - 1)]

            output = _with_event(
                current,
                "dedupe",
                "CANDIDATE_DUPLICATE",
                fingerprint=active_candidate.fingerprint,
            )
            output["candidate"] = active_candidate.model_copy(
                update={"status": CandidateStatus.DUPLICATE}
            ).model_dump(mode="json")
            output["candidate_batch"] = []
            output["next_candidate_queued"] = False
            output["consecutive_duplicates"] = current.consecutive_duplicates + 1
            output["excluded_expressions"] = new_excluded
            output["dedup_consecutive_failures"] = new_failures
            output["dynamic_temperature"] = dyn_temp
            return dict(output)
        seen.add(key)
        cand_valid = active_candidate.model_copy(
            update={"status": CandidateStatus.STATIC_VALID}
        )
        if persist is not None:
            p_state = current.to_state()
            p_state["candidate"] = cand_valid.model_dump(mode="json")
            try:
                persist(GraphStateModel.from_state(p_state))
            except Exception:
                pass
        output = _with_event(
            current,
            "dedupe",
            "CANDIDATE_UNIQUE",
            fingerprint=active_candidate.fingerprint,
        )
        output["candidate"] = cand_valid.model_dump(mode="json")
        output["candidate_batch"] = []
        output["next_candidate_queued"] = False
        output["consecutive_duplicates"] = 0
        output["dedup_consecutive_failures"] = 0
        output["dynamic_temperature"] = 0.60
        return dict(output)

    return node
