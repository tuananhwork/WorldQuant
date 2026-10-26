"""Expression generation stage of the expression_agent graph node (ADR-211, ADR-212)."""

from __future__ import annotations

from typing import Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.context_compiler import bound_excluded_expressions
from brain_research.application.generation import (
    AlphaGenerator,
    GenerationRequest,
    GenerationScopeUnsupportedError,
)
from brain_research.application.llm import LLMContractError
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
)
from brain_research.domain.alpha import ExpressionCompiler, resolve_active_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    CanonicalHypothesisCard,
    ExperimentDecision,
    ExperimentType,
    HypothesisStatus,
    IntentMapStatus,
    MappingKind,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.common import (
    _allocation_candidate_fields,
    _bind_candidate_to_current_contract,
    _research_memory_from_payload,
    _with_event,
    logger,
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
from brain_research.graph.workflow import _run_budget_expired


class ExpressionGenerationStage:
    """Runs one expression-generation pass; phase state lives on the instance."""

    def __init__(
        self, generator: AlphaGenerator | None, alpha_agent: AlphaAgent | None
    ) -> None:
        self.generator = generator
        self.alpha_agent = alpha_agent
        self.generated: Any = None

    def run(self, state: GraphState) -> GraphState:
        self.current = GraphStateModel.from_state(state)
        if _run_budget_expired(self.current):
            self.output = _with_event(
                self.current,
                "expression_agent",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_errors(
                [
                    *self.current.errors,
                    "run duration budget exceeded before expression generation",
                ]
            )
            return self.output
        if (
            self.current.data_cartography_contract is not None
            and self.current.current_hypothesis is not None
        ):
            from brain_research.application.cartography_context import (
                cartography_context_identity,
            )

            self.expected_context = cartography_context_identity(
                self.current.current_hypothesis,
                self.current.hypothesis_card,
                resolve_active_catalog(self.current.catalog),
                self.current.simulation_settings,
                [*self.current.excluded_field_names, *self.current.quarantined_fields],
            )
            if self.current.cartography_context_hash != self.expected_context:
                self.output = _with_event(
                    self.current,
                    "expression_agent",
                    "GENERATION_BLOCKED",
                    reason="STALE_CARTOGRAPHY_CONTEXT",
                )
                self.output["status"] = RunStatus.BLOCKED.value
                self.output["candidate"] = None
                self.output["candidate_batch"] = []
                return self.output
        self.effective_mode = pipeline_mode_for_run(
            self.current.run_id, self.current.pipeline_v2_mode
        )
        self.active_intent_map = self.current.field_intent_map
        self.selected_prompt_fields: list[str] = list(
            self.current.selected_prompt_fields or []
        )
        self.allocation_candidate_fields = _allocation_candidate_fields(
            self.current.allocation_contract
        )
        self.required_intent_fields: list[str] = []
        self.unresolved_allocation_fields: list[str] = []
        self.allocation_diagnostics: list[dict[str, Any]] = []
        self.authoritative_scope_fields: list[str] = []
        self.regular_inputs_only = True
        self.incompatible_required_intent_fields: list[str] = []
        self.excluded_field_names = list(self.current.excluded_field_names or [])
        self.rejection_reasons: dict[str, int] = {}
        self.rejection_diagnostics: list[dict[str, Any]] = []
        self.historical_exclusion_count = 0
        self.hyp_card = self.current.hypothesis_card
        if self.hyp_card is not None:
            if (
                self.current.excluded_field_names
                and self.current.data_cartography_contract is None
            ):
                self.card_intents = list(dict.fromkeys(self.hyp_card.required_intents))
                self.temp_mapper = FieldIntentMapper(
                    resolve_active_catalog(self.current.catalog),
                    mode=self.effective_mode.value,
                )
                self.req_fields_set = set()
                for self.intent in self.card_intents:
                    self.raw_cands = self.temp_mapper._candidates(self.intent)
                    self.auth_cands = (
                        self.temp_mapper._authoritative_regular_candidates(
                            self.hyp_card, self.raw_cands
                        )
                    )
                    for f in self.auth_cands:
                        self.field_obj = (
                            f[0] if isinstance(f, tuple) and len(f) > 0 else f
                        )
                        self.fname = (
                            getattr(self.field_obj, "name", None)
                            or getattr(self.field_obj, "field_name", None)
                            or str(self.field_obj)
                        )
                        self.req_fields_set.add(str(self.fname).lower())
                if self.req_fields_set:
                    self.cleaned_excluded = [
                        f
                        for f in self.current.excluded_field_names
                        if str(f).lower() not in self.req_fields_set
                    ]
                    self.current = self.current.model_copy(
                        update={"excluded_field_names": self.cleaned_excluded}
                    )
                    self.excluded_field_names = self.cleaned_excluded
            if self.current.data_cartography_contract is None:
                self.active_intent_map = FieldIntentMapper(
                    resolve_active_catalog(self.current.catalog),
                    mode=self.effective_mode.value,
                ).map(
                    self.hyp_card,
                    excluded_field_names=self.current.excluded_field_names,
                )
        if (
            self.alpha_agent is not None or self.generator is not None
        ) and self.current.research_packet is not None:
            self.packet_to_use = self.current.research_packet
            if self.current.current_hypothesis is not None:
                self.hyp_cats = list(
                    getattr(self.current.current_hypothesis, "target_categories", [])
                    or getattr(self.current.research_packet, "target_categories", [])
                )[:16]
                self.hyp_kws = list(
                    getattr(
                        self.current.current_hypothesis, "target_field_keywords", []
                    )
                    or getattr(
                        self.current.research_packet, "target_field_keywords", []
                    )
                )[:32]
                self.hyp_descs = list(
                    getattr(
                        self.current.current_hypothesis, "target_data_descriptions", []
                    )
                    or getattr(
                        self.current.research_packet, "target_data_descriptions", []
                    )
                )[:16]
                self.packet_to_use = self.packet_to_use.model_copy(
                    update={
                        "hypothesis": self.current.current_hypothesis.statement[:8192],
                        "mechanism": self.current.current_hypothesis.mechanism
                        or getattr(self.current.research_packet, "mechanism", None),
                        "claims": self.current.research_packet.claims,
                        "source_manifest": self.current.research_packet.source_manifest,
                        "provenance_refs": getattr(
                            self.current.research_packet, "provenance_refs", []
                        ),
                        "conditioning": list(
                            self.current.current_hypothesis.conditioning
                        )[:64],
                        "formula_patterns": list(
                            getattr(
                                self.current.research_packet, "formula_patterns", []
                            )
                        ),
                        "target_categories": self.hyp_cats,
                        "target_field_keywords": self.hyp_kws,
                        "target_data_descriptions": self.hyp_descs,
                    }
                )
            self.target_reg = (
                (
                    self.current.experiment_plan.target_region
                    if self.current.experiment_plan
                    else None
                )
                or (
                    self.current.simulation_settings.get("region")
                    if self.current.simulation_settings
                    else None
                )
                or (
                    self.current.research_goal.target_region
                    if self.current.research_goal
                    else "USA"
                )
            )
            self.target_univ = (
                (
                    self.current.experiment_plan.target_universe
                    if self.current.experiment_plan
                    else None
                )
                or (
                    self.current.simulation_settings.get("universe")
                    if self.current.simulation_settings
                    else None
                )
                or (
                    self.current.research_goal.target_universe
                    if self.current.research_goal
                    else "TOP3000"
                )
            )
            self.raw_del = (
                self.current.simulation_settings.get("delay")
                if self.current.simulation_settings
                else None
            ) or (
                self.current.research_goal.target_delay
                if self.current.research_goal
                else "1"
            )
            self.target_del = int(self.raw_del) if str(self.raw_del).isdigit() else 1
            self.target_kws = list(self.packet_to_use.target_field_keywords)
            self.target_cats = list(self.packet_to_use.target_categories)
            try:
                self.memory_obj = (
                    _research_memory_from_payload(self.current.research_memory)
                    if self.current.research_memory
                    else None
                )
                self.cartography_obj = self.current.data_cartography_contract or (
                    self.memory_obj.cartography if self.memory_obj else None
                )
                self.force_subspace = self.current.dedup_consecutive_failures >= 2
                self.dynamic_temp = (
                    self.current.dynamic_temperature
                    if self.current.dynamic_temperature > 0
                    else 0.6
                )
                if (
                    (
                        self.current.experiment_plan
                        and self.current.experiment_plan.experiment_type
                        in (
                            ExperimentType.ROBUSTNESS_TEST,
                            ExperimentType.MUTATION,
                            ExperimentType.MUTATION_SEARCH,
                            ExperimentType.CROSSOVER,
                            ExperimentType.PARAMETER_OPTIMIZATION,
                        )
                    )
                    or self.current.workflow_mode == "exploitation"
                ) and (
                    self.current.current_experiment is not None
                    or self.current.parent_candidate is not None
                ):
                    self.mode = "exploitation"
                else:
                    self.mode = "exploration"

                # Queue-First Consumption: consume remaining valid candidates from batch before calling LLM
                if (
                    self.mode == "exploration"
                    and self.current.candidate_queue
                    and not self.force_subspace
                    and (
                        self.current.experiment_plan is None
                        or self.current.experiment_plan.experiment_type
                        == ExperimentType.INITIAL_ALPHA
                    )
                ):
                    self.compiler = ExpressionCompiler(
                        resolve_active_catalog(self.current.catalog)
                    )
                    self.valid_queue: list[AlphaCandidate] = []
                    for self.qc in self.current.candidate_queue:
                        self.cand_obj = (
                            AlphaCandidate.model_validate(self.qc)
                            if isinstance(self.qc, dict)
                            else self.qc
                        )
                        if (
                            self.current.current_hypothesis
                            and self.cand_obj.hypothesis_id
                            and self.cand_obj.hypothesis_id
                            != self.current.current_hypothesis.hypothesis_id
                        ):
                            continue
                        self.v = self.compiler.validate(self.cand_obj.expression)
                        if not self.v.valid:
                            continue
                        self.bound_candidate: AlphaCandidate | None = (
                            _bind_candidate_to_current_contract(
                                self.current,
                                self.cand_obj,
                                active_intent_map=self.active_intent_map,
                            )
                            or self.cand_obj
                        )
                        if self.bound_candidate is not None:
                            self.valid_queue.append(self.bound_candidate)
                    if self.valid_queue:
                        self.cand_obj = self.valid_queue[0]
                        self.remaining_queue = self.valid_queue[1:]
                        self.output = _with_event(
                            self.current,
                            "expression_agent",
                            "QUEUE_CANDIDATE_CONSUMED",
                            candidate_id=self.cand_obj.candidate_id,
                            remaining_in_queue=len(self.remaining_queue),
                        )
                        self.output.update(
                            {
                                "candidate": self.cand_obj.model_dump(mode="json"),
                                "candidate_id": self.cand_obj.candidate_id,
                                "candidate_queue": [
                                    c.model_dump(mode="json")
                                    for c in self.remaining_queue
                                ],
                                "candidate_batch": [],
                                "next_candidate_queued": False,
                            }
                        )
                        return self.output

                self.supported_intents_count = (
                    sum(
                        1
                        for b in (self.active_intent_map.bindings or [])
                        if getattr(b, "mapping_kind", None)
                        in (MappingKind.DIRECT, MappingKind.APPROVED_PROXY)
                    )
                    if self.active_intent_map is not None
                    else 0
                )
                self.total_intents_count = (
                    len(self.active_intent_map.bindings or [])
                    if self.active_intent_map is not None
                    else 0
                )
                self.has_cartographer_fields = bool(
                    self.current.selected_prompt_fields
                    and len(self.current.selected_prompt_fields) >= 2
                )
                self.is_unsupported_intent_gate = bool(
                    not self.has_cartographer_fields
                    and self.active_intent_map is not None
                    and (
                        (
                            self.total_intents_count > 0
                            and self.supported_intents_count == 0
                        )
                        or (
                            self.active_intent_map.status == IntentMapStatus.UNSUPPORTED
                            and self.supported_intents_count == 0
                        )
                    )
                )

                if (
                    self.current.workflow_mode == "autonomous"
                    and self.current.adapter_mode == "direct_api"
                    and self.is_unsupported_intent_gate
                ):
                    self.current_hyp_obj = self.current.current_hypothesis
                    self.curr_hyp_id = (
                        self.current_hyp_obj.hypothesis_id
                        if self.current_hyp_obj
                        else None
                    )
                    self.updated_hyps_list: list[ResearchHypothesis] = []
                    for h in self.current.hypotheses:
                        if self.curr_hyp_id and h.hypothesis_id == self.curr_hyp_id:
                            self.updated_hyps_list.append(
                                h.model_copy(
                                    update={
                                        "status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE
                                    }
                                )
                            )
                        else:
                            self.updated_hyps_list.append(h)

                    self.popped_hyp: ResearchHypothesis | None = None
                    self.new_card: CanonicalHypothesisCard | None = None
                    self.new_intent_map: Any | None = None
                    self.new_packet: ResearchPacket | None = None
                    self.unsupp_remaining_queue: list[Any] = list(
                        self.current.hypothesis_queue or []
                    )

                    while self.unsupp_remaining_queue:
                        self.q_item = self.unsupp_remaining_queue.pop(0)
                        try:
                            if isinstance(self.q_item, dict):
                                self.candidate_hyp = ResearchHypothesis.model_validate(
                                    self.q_item
                                )
                            elif isinstance(self.q_item, ResearchHypothesis):
                                self.candidate_hyp = self.q_item
                            else:
                                self.candidate_hyp = ResearchHypothesis.model_validate(
                                    dict(self.q_item)
                                )
                        except Exception as exc:
                            logger.warning(
                                "Failed to validate hypothesis from hypothesis_queue during unsupported recovery: %s",
                                exc,
                            )
                            continue

                        self.scoped_hyp = _scope_hypothesis_to_run(
                            self.candidate_hyp,
                            run_id=self.current.run_id,
                            iteration_id=self.current.iteration_id,
                        )
                        self.target_cats = list(
                            getattr(self.scoped_hyp, "target_categories", [])
                            or getattr(
                                self.current.research_packet, "target_categories", []
                            )
                            or []
                        )
                        self.target_kws = list(
                            getattr(self.scoped_hyp, "target_field_keywords", [])
                            or getattr(
                                self.current.research_packet,
                                "target_field_keywords",
                                [],
                            )
                            or []
                        )
                        self.target_descs = list(
                            getattr(self.scoped_hyp, "target_data_descriptions", [])
                            or getattr(
                                self.current.research_packet,
                                "target_data_descriptions",
                                [],
                            )
                            or []
                        )
                        self.cand_packet = self.current.research_packet.model_copy(
                            update={
                                "hypothesis": self.scoped_hyp.statement[:8192],
                                "mechanism": self.scoped_hyp.mechanism,
                                "expected_direction": self.scoped_hyp.expected_direction,
                                "horizon": self.scoped_hyp.horizon,
                                "conditioning": list(self.scoped_hyp.conditioning)[:64],
                                "falsification_criteria": list(
                                    self.scoped_hyp.falsification_criteria
                                ),
                                "hypothesis_id": self.scoped_hyp.hypothesis_id,
                                "lineage_id": self.scoped_hyp.lineage_id
                                or self.scoped_hyp.hypothesis_id,
                                "target_categories": self.target_cats[:16],
                                "target_field_keywords": self.target_kws[:32],
                                "target_data_descriptions": self.target_descs[:16],
                                "supporting_claim_ids": list(
                                    self.scoped_hyp.supporting_claim_ids
                                ),
                                "target_intents": list(self.scoped_hyp.target_intents)[
                                    :8
                                ],
                                "card_hash": None,
                            }
                        )
                        self.target_univ = (
                            (
                                self.current.simulation_settings.get("universe")
                                if self.current.simulation_settings
                                else None
                            )
                            or (
                                self.current.research_goal.target_universe
                                if self.current.research_goal
                                else "TOP3000"
                            )
                            or "TOP3000"
                        )
                        self.target_reg = (
                            (
                                self.current.simulation_settings.get("region")
                                if self.current.simulation_settings
                                else None
                            )
                            or (
                                self.current.research_goal.target_region
                                if self.current.research_goal
                                else "USA"
                            )
                            or "USA"
                        )
                        self.cand_goal = self.current.research_goal or ResearchGoal(
                            goal_id=f"goal-{self.current.run_id}",
                            description=f"Autonomous research for '{self.current.research_topic}'",
                            target_universe=self.target_univ,
                            target_region=self.target_reg,
                        )
                        self.cand_card = CanonicalHypothesisCard.from_hypothesis(
                            self.scoped_hyp,
                            packet=self.cand_packet,
                            goal=self.cand_goal,
                            target_region=self.target_reg,
                            target_universe=self.target_univ,
                            target_delay=self.current.simulation_settings.get(
                                "delay", "1"
                            ),
                        )
                        self.cand_intent_map = FieldIntentMapper(
                            resolve_active_catalog(self.current.catalog),
                            mode=self.effective_mode.value,
                        ).map(
                            self.cand_card,
                            excluded_field_names=self.current.excluded_field_names,
                        )
                        if self.cand_intent_map.status is IntentMapStatus.SUPPORTED:
                            self.popped_hyp = self.scoped_hyp.model_copy(
                                update={
                                    "card_hash": self.cand_card.card_hash,
                                    "status": HypothesisStatus.ACTIVE,
                                }
                            )
                            self.cand_card = self.cand_card.model_copy(
                                update={"card_hash": self.popped_hyp.card_hash}
                            )
                            self.cand_packet = self.cand_packet.model_copy(
                                update={"card_hash": self.popped_hyp.card_hash}
                            )
                            self.new_card = self.cand_card
                            self.new_intent_map = self.cand_intent_map
                            self.new_packet = self.cand_packet
                            self.updated_hyps_list.append(self.popped_hyp)
                            break
                        else:
                            self.unsupp_hyp = self.scoped_hyp.model_copy(
                                update={
                                    "status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE
                                }
                            )
                            self.updated_hyps_list.append(self.unsupp_hyp)

                    if (
                        self.popped_hyp is not None
                        and self.new_card is not None
                        and self.new_intent_map is not None
                        and self.new_packet is not None
                    ):
                        self.output = _with_event(
                            self.current,
                            "expression_agent",
                            "EXPRESSION_GATE_UNSUPPORTED_HYPOTHESIS_POPPED_NEXT",
                            unsupported_hypothesis_id=self.curr_hyp_id,
                            next_hypothesis_id=self.popped_hyp.hypothesis_id,
                            remaining_in_queue=len(self.unsupp_remaining_queue),
                        )
                        self.current.current_hypothesis = self.popped_hyp
                        self.current.hypothesis_card = self.new_card
                        self.current.field_intent_map = self.new_intent_map
                        self.current.research_packet = self.new_packet
                        self.current.hypotheses = self.updated_hyps_list
                        self.updated_contract = (
                            _sync_allocation_contract_with_hypothesis(
                                self.current.allocation_contract,
                                self.popped_hyp,
                                self.new_packet,
                                catalog=self.current.catalog,
                            )
                        )
                        self.popped_prompt_fields = list(
                            dict.fromkeys(
                                f
                                for b in (self.new_intent_map.bindings or [])
                                for f in (getattr(b, "selected_fields", []) or [])
                                if f
                            )
                        )
                        self.current.allocation_contract = self.updated_contract
                        self.current.hypothesis_queue = self.unsupp_remaining_queue
                        self.current.selected_prompt_fields = self.popped_prompt_fields
                        self.current.data_cartography_contract = None
                        self.current.cartography_context_hash = None
                        self.active_intent_map = self.new_intent_map
                        self.selected_prompt_fields = list(self.popped_prompt_fields)
                        self.packet_to_use = self.new_packet
                        if self.current.experiment_plan is not None:
                            self.current.experiment_plan = self.current.experiment_plan.model_copy(
                                update={
                                    "plan_id": f"plan-{self.popped_hyp.hypothesis_id}",
                                    "hypothesis_id": self.popped_hyp.hypothesis_id,
                                }
                            )
                        self.output.update(
                            {
                                "current_hypothesis": self.popped_hyp.model_dump(
                                    mode="json"
                                ),
                                "hypothesis_card": self.new_card.model_dump(
                                    mode="json"
                                ),
                                "field_intent_map": self.new_intent_map.model_dump(
                                    mode="json"
                                ),
                                "allocation_contract": self.updated_contract,
                                "selected_prompt_fields": self.popped_prompt_fields,
                                "data_cartography_contract": None,
                                "cartography_context_hash": None,
                                "research_packet": self.new_packet.model_dump(
                                    mode="json"
                                ),
                                "hypotheses": [
                                    h.model_dump(mode="json")
                                    for h in self.updated_hyps_list
                                ],
                                "hypothesis_queue": self.unsupp_remaining_queue,
                                "experiment_plan": self.current.experiment_plan.model_dump(
                                    mode="json"
                                )
                                if self.current.experiment_plan
                                else None,
                            }
                        )
                    else:
                        self.map_status = (
                            self.active_intent_map.status.value
                            if self.active_intent_map
                            else "UNSUPPORTED"
                        )
                        self.map_reasons = (
                            list(self.active_intent_map.reasons)
                            if self.active_intent_map
                            else ["ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED"]
                        ) or ["ACTIVE_CATALOG_INTENT_MAP_NOT_SUPPORTED"]
                        self.unsupp_output = _with_event(
                            self.current,
                            "expression_agent",
                            "EXPRESSION_GATE_UNSUPPORTED_QUEUE_EXHAUSTED",
                            gate="REQUIRED_INTENT_COVERAGE",
                            field_gate_status=self.map_status,
                            reasons=self.map_reasons,
                        )
                        self.unsupp_output.update(
                            {
                                "current_hypothesis": (
                                    self.current.current_hypothesis.model_copy(
                                        update={
                                            "status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE
                                        }
                                    ).model_dump(mode="json")
                                    if self.current.current_hypothesis
                                    else None
                                ),
                                "hypotheses": [
                                    h.model_dump(mode="json")
                                    for h in self.updated_hyps_list
                                ],
                                "candidate": (
                                    self.current.candidate.model_copy(
                                        update={"status": CandidateStatus.BLOCKED}
                                    ).model_dump(mode="json")
                                    if self.current.candidate
                                    else None
                                ),
                                "candidate_batch": [],
                                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                                "field_intent_map": (
                                    self.active_intent_map.model_dump(mode="json")
                                    if self.active_intent_map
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
                        return self.unsupp_output

                self.parent_candidate = self.current.parent_candidate or (
                    self.current.current_experiment
                    if self.mode == "exploitation"
                    else None
                )

                self.refl_directives = list(self.current.reflection_directives)
                self.diag_culprits = list(self.current.diagnostic_culprits)
                self.generation_constraints = list(
                    self.current.reflection_directives or []
                )
                if self.current.reflection_feedback:
                    self.generation_constraints.append(self.current.reflection_feedback)

                self.eval_metrics_map = (
                    self.current.simulation.metrics if self.current.simulation else {}
                )
                self.cand_pnl_val = float(self.eval_metrics_map.get("pnl", 0.0) or 0.0)
                self.cand_sharpe_val = (
                    float(self.eval_metrics_map.get("sharpe", 0.0) or 0.0)
                    if self.current.simulation
                    else 0.0
                )
                # Generation feedback must use the metric policy, not the run
                # execution policy.  The latter contains limits and browser
                # permissions but no Sharpe/fitness/turnover thresholds.
                self.active_evaluation_policy = self.current.evaluation_policy
                if not self.refl_directives and self.current.findings:
                    self.latest_finding = self.current.findings[-1]
                    if self.latest_finding.recommended_next_actions:
                        self.refl_directives = list(
                            self.latest_finding.recommended_next_actions
                        )
                if not self.diag_culprits:
                    if (
                        self.current.diagnostic_report
                        and self.current.diagnostic_report.fault_culprit
                    ):
                        self.diag_culprits = [
                            self.current.diagnostic_report.fault_culprit
                        ]
                    elif self.current.findings:
                        for self.finding in reversed(self.current.findings):
                            if self.finding.failure_patterns:
                                self.diag_culprits = list(self.finding.failure_patterns)
                                break

                self.compiler = ExpressionCompiler(
                    resolve_active_catalog(self.current.catalog)
                )
                self.valid_queue = []
                for self.qc in self.current.candidate_queue:
                    self.cand_obj = (
                        AlphaCandidate.model_validate(self.qc)
                        if isinstance(self.qc, dict)
                        else self.qc
                    )
                    if (
                        self.current.current_hypothesis
                        and self.cand_obj.hypothesis_id
                        and self.cand_obj.hypothesis_id
                        != self.current.current_hypothesis.hypothesis_id
                    ):
                        continue
                    self.v = self.compiler.validate(self.cand_obj.expression)
                    if not self.v.valid:
                        continue
                    self.bound_candidate = _bind_candidate_to_current_contract(
                        self.current,
                        self.cand_obj,
                        active_intent_map=self.active_intent_map,
                    )
                    if self.bound_candidate is not None:
                        self.valid_queue.append(self.bound_candidate)
                if self.valid_queue:
                    self.cand_obj = self.valid_queue[0]
                    self.remaining_queue = self.valid_queue[1:]
                    self.output = _with_event(
                        self.current,
                        "expression_agent",
                        "QUEUE_CANDIDATE_CONSUMED",
                        candidate_id=self.cand_obj.candidate_id,
                        remaining_in_queue=len(self.remaining_queue),
                    )
                    self.output.update(
                        {
                            "candidate": self.cand_obj.model_dump(mode="json"),
                            "candidate_id": self.cand_obj.candidate_id,
                            "candidate_queue": [
                                c.model_dump(mode="json") for c in self.remaining_queue
                            ],
                            "candidate_batch": [],
                            "next_candidate_queued": False,
                        }
                    )
                    return self.output

                try:
                    self.bounded_excluded = bound_excluded_expressions(
                        self.current.excluded_expressions,
                        limit=50,
                        hypothesis_id=self.current.current_hypothesis.hypothesis_id
                        if self.current.current_hypothesis
                        else None,
                        experiments=self.current.experiments,
                    )

                    # Determine normalized trade polarity
                    self.raw_direction: Any = None
                    if self.current.current_hypothesis and getattr(
                        self.current.current_hypothesis, "expected_direction", None
                    ):
                        self.raw_direction = (
                            self.current.current_hypothesis.expected_direction
                        )
                    elif self.current.hypothesis_card and getattr(
                        self.current.hypothesis_card, "expected_direction", None
                    ):
                        self.raw_direction = (
                            self.current.hypothesis_card.expected_direction
                        )
                    elif getattr(self.packet_to_use, "expected_direction", None):
                        self.raw_direction = self.packet_to_use.expected_direction

                    self.norm_direction = "POSITIVE"
                    if self.raw_direction is not None:
                        self.dir_str = (
                            getattr(
                                self.raw_direction, "value", str(self.raw_direction)
                            )
                            .strip()
                            .lower()
                        )
                        if self.dir_str == "negative":
                            self.norm_direction = "NEGATIVE"
                        elif self.dir_str in ("neutral", "null"):
                            self.norm_direction = "NEUTRAL"
                        else:
                            self.norm_direction = "POSITIVE"

                    # Extract concept mappings from DataCartographyContract
                    self.extracted_concept_mappings: dict[str, list[str]] = {}
                    if self.cartography_obj is not None:
                        self.mapped = getattr(
                            self.cartography_obj, "mapped_concepts", None
                        )
                        if isinstance(self.mapped, list):
                            for item in self.mapped:
                                self.c_name = getattr(item, "concept_name", None)
                                self.c_fields = getattr(item, "selected_fields", None)
                                if self.c_name and isinstance(self.c_fields, list):
                                    self.extracted_concept_mappings[
                                        str(self.c_name)
                                    ] = [str(f) for f in self.c_fields]

                    if self.alpha_agent is not None:
                        self.generated = self.alpha_agent.generate(
                            self.packet_to_use,
                            mode=self.mode,
                            parent_candidate=self.parent_candidate,
                            prior_experiments=self.current.experiments,
                            cartography=self.cartography_obj,
                            memory=self.memory_obj,
                            excluded_expressions=self.bounded_excluded,
                            temperature=self.dynamic_temp,
                            force_subspace=self.force_subspace,
                            region=self.target_reg,
                            delay=self.target_del,
                            universe=self.target_univ,
                            target_keywords=self.target_kws,
                            target_categories=self.target_cats,
                            allocation_contract=self.current.allocation_contract,
                            reflection_directives=self.refl_directives,
                            diagnostic_culprits=self.diag_culprits,
                            policy=self.active_evaluation_policy,
                            simulation_settings=self.current.simulation_settings,
                            canonical_hypothesis_card=self.current.hypothesis_card,
                            field_intent_map=self.active_intent_map,
                            pipeline_v2_mode=self.effective_mode.value,
                            excluded_field_names=list(
                                self.current.excluded_field_names or []
                            ),
                            quarantined_fields=list(
                                self.current.quarantined_fields or []
                            ),
                            negative_constraints=self.generation_constraints,
                            failure_context=self.current.failure_context
                            or state.get("failure_context"),
                            selected_prompt_fields=self.selected_prompt_fields,
                            expected_direction=self.norm_direction,
                            concept_mappings=self.extracted_concept_mappings,
                        )
                    else:
                        assert self.generator is not None
                        if isinstance(self.generator, AlphaGenerator):
                            self.gen_req = GenerationRequest(
                                packet=self.packet_to_use,
                                mode=self.mode,
                                parent_candidate=self.parent_candidate,
                                prior_experiments=self.current.experiments,
                                cartography=self.cartography_obj,
                                memory=self.memory_obj,
                                excluded_expressions=self.bounded_excluded,
                                temperature=self.dynamic_temp,
                                region=self.target_reg,
                                delay=self.target_del,
                                universe=self.target_univ,
                                target_keywords=self.target_kws,
                                target_categories=self.target_cats,
                                allocation_contract=self.current.allocation_contract,
                                reflection_directives=self.refl_directives,
                                diagnostic_culprits=self.diag_culprits,
                                policy=self.active_evaluation_policy,
                                simulation_settings=self.current.simulation_settings,
                                canonical_hypothesis_card=self.current.hypothesis_card,
                                field_intent_map=self.active_intent_map,
                                pipeline_v2_mode=self.effective_mode.value,
                                excluded_field_names=list(
                                    self.current.excluded_field_names or []
                                ),
                                quarantined_fields=list(
                                    self.current.quarantined_fields or []
                                ),
                                negative_constraints=self.generation_constraints,
                                failure_context=self.current.failure_context
                                or state.get("failure_context"),
                                selected_prompt_fields=self.selected_prompt_fields,
                                expected_direction=self.norm_direction,
                                concept_mappings=self.extracted_concept_mappings,
                            )
                            self.generated = self.generator.generate(self.gen_req)
                        else:
                            self.generated = self.generator.generate(
                                self.packet_to_use,
                                mode=self.mode,
                                parent_candidate=self.parent_candidate,
                                prior_experiments=self.current.experiments,
                                cartography=self.cartography_obj,
                                memory=self.memory_obj,
                                excluded_expressions=self.bounded_excluded,
                                temperature=self.dynamic_temp,
                                region=self.target_reg,
                                delay=self.target_del,
                                universe=self.target_univ,
                                target_keywords=self.target_kws,
                                target_categories=self.target_cats,
                                allocation_contract=self.current.allocation_contract,
                                reflection_directives=self.refl_directives,
                                diagnostic_culprits=self.diag_culprits,
                                policy=self.active_evaluation_policy,
                                simulation_settings=self.current.simulation_settings,
                                canonical_hypothesis_card=self.current.hypothesis_card,
                                field_intent_map=self.active_intent_map,
                                pipeline_v2_mode=self.effective_mode.value,
                                excluded_field_names=list(
                                    self.current.excluded_field_names or []
                                ),
                                quarantined_fields=list(
                                    self.current.quarantined_fields or []
                                ),
                                negative_constraints=self.generation_constraints,
                                failure_context=self.current.failure_context
                                or state.get("failure_context"),
                                selected_prompt_fields=self.selected_prompt_fields,
                                expected_direction=self.norm_direction,
                                concept_mappings=self.extracted_concept_mappings,
                            )
                except TypeError:
                    try:
                        if self.alpha_agent is not None:
                            self.generated = self.alpha_agent.generate(
                                self.packet_to_use,
                                mode=self.mode,
                                parent_candidate=self.parent_candidate,
                                prior_experiments=self.current.experiments,
                                cartography=self.cartography_obj,
                                memory=self.memory_obj,
                                reflection_directives=self.refl_directives,
                                diagnostic_culprits=self.diag_culprits,
                                policy=self.active_evaluation_policy,
                                excluded_field_names=list(
                                    self.current.excluded_field_names or []
                                ),
                                negative_constraints=self.generation_constraints,
                            )
                        else:
                            assert self.generator is not None
                            self.generated = self.generator.generate(
                                self.packet_to_use,
                                mode=self.mode,
                                parent_candidate=self.parent_candidate,
                                prior_experiments=self.current.experiments,
                                cartography=self.cartography_obj,
                                memory=self.memory_obj,
                                reflection_directives=self.refl_directives,
                                diagnostic_culprits=self.diag_culprits,
                                policy=self.active_evaluation_policy,
                                excluded_field_names=list(
                                    self.current.excluded_field_names or []
                                ),
                                negative_constraints=self.generation_constraints,
                            )
                    except TypeError:
                        try:
                            if self.alpha_agent is not None:
                                self.generated = self.alpha_agent.generate(
                                    self.packet_to_use,
                                    prior_experiments=self.current.experiments,
                                    cartography=self.cartography_obj,
                                    memory=self.memory_obj,
                                )
                            else:
                                assert self.generator is not None
                                self.generated = self.generator.generate(
                                    self.packet_to_use,
                                    prior_experiments=self.current.experiments,
                                    cartography=self.cartography_obj,
                                    memory=self.memory_obj,
                                )
                        except TypeError:
                            if self.alpha_agent is not None:
                                self.generated = self.alpha_agent.generate(
                                    self.packet_to_use
                                )
                            else:
                                assert self.generator is not None
                                self.generated = self.generator.generate(
                                    self.packet_to_use
                                )
            except (LLMContractError, ValueError, RuntimeError, Exception) as exc:
                self.error_message = str(exc)
                self.error_code = self.error_message.split(":", 1)[0].strip()[:128]

                # Check for Infrastructure / Network / Auth / Rate Limit errors
                self.is_infra_error = (
                    any(
                        code in self.error_message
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
                    or "rate limit" in self.error_message.lower()
                    or "service unavailable" in self.error_message.lower()
                    or "provider unavailable" in self.error_message.lower()
                    or "connection" in self.error_message.lower()
                    or "timeout" in self.error_message.lower()
                    or "auth_required" in self.error_message.lower()
                    or "authentication required" in self.error_message.lower()
                )
                if self.is_infra_error or isinstance(exc, LLMContractError):
                    if (
                        "429" in self.error_message
                        or "rate" in self.error_message.lower()
                    ):
                        self.event_type = "GENERATION_RATE_LIMITED"
                        self.status_val = RunStatus.RATE_LIMITED.value
                    elif (
                        "auth_required" in self.error_message.lower()
                        or "authentication required" in self.error_message.lower()
                    ):
                        self.event_type = "GENERATION_PAUSED"
                        self.status_val = RunStatus.PAUSED.value
                    else:
                        # Timeout, ReadTimeout, network disconnect, or LLM contract error:
                        if self.current.hypothesis_queue:
                            self.pop_res = _handle_hypothesis_queue_fallback(
                                self.current,
                                self.effective_mode,
                                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                                event_type="GENERATION_FAILED_HYPOTHESIS_POPPED_NEXT",
                                reason="INFRASTRUCTURE_OR_NETWORK_ERROR"
                                if self.is_infra_error
                                else "LLM_CONTRACT_ERROR",
                                error_code=self.error_code or type(exc).__name__,
                                error_type=type(exc).__name__,
                                error_message=self.error_message[:2048],
                            )
                            if self.pop_res is not None:
                                return cast(GraphState, self.pop_res)

                        self.event_type = "GENERATION_FAILED"
                        self.status_val = RunStatus.FAILED.value

                    self.output = _with_event(
                        self.current,
                        "expression_agent",
                        self.event_type,
                        reason="INFRASTRUCTURE_OR_NETWORK_ERROR"
                        if self.is_infra_error
                        else "LLM_CONTRACT_ERROR",
                        error_code=self.error_code or type(exc).__name__,
                        error_type=type(exc).__name__,
                        error_message=self.error_message[:2048],
                    )
                    self.output["status"] = self.status_val
                    self.output["candidate"] = None
                    self.output["candidate_batch"] = []
                    self.output["candidate_queue"] = []
                    if self.current.hypothesis_queue:
                        self.output["hypothesis_queue"] = [
                            h if isinstance(h, dict) else h.model_dump(mode="json")
                            for h in self.current.hypothesis_queue
                        ]
                    self.output["errors"] = bound_errors(
                        [*self.current.errors, self.error_message[:200]]
                    )
                    return self.output

                if isinstance(exc, GenerationScopeUnsupportedError):
                    self.incompatible_required_intent_fields = list(
                        exc.incompatible_required_intent_fields
                    )
                    self.unresolved_allocation_fields = list(
                        exc.unresolved_allocation_fields
                    )
                    self.allocation_diagnostics = list(exc.allocation_diagnostics)
                    self.blocked_reason = "REGULAR_INPUT_SCOPE_UNSUPPORTED"
                else:
                    self.blocked_reason = "LLM_CONTRACT_OR_RUNTIME_ERROR"

                self.pop_res = _handle_hypothesis_queue_fallback(
                    self.current,
                    self.effective_mode,
                    blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                    event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                    reason=self.blocked_reason,
                    error_code=self.error_code or type(exc).__name__,
                    error_type=type(exc).__name__,
                    error_message=self.error_message[:2048],
                )
                if self.pop_res is not None:
                    return cast(GraphState, self.pop_res)

                self.output = _with_event(
                    self.current,
                    "expression_agent",
                    "GENERATION_BLOCKED",
                    reason=self.blocked_reason,
                    error_code=self.error_code or type(exc).__name__,
                    error_type=type(exc).__name__,
                    error_message=self.error_message[:2048],
                    regular_inputs_only=self.regular_inputs_only,
                    excluded_field_names=self.excluded_field_names,
                    incompatible_required_intent_fields=self.incompatible_required_intent_fields,
                    unresolved_allocation_fields=self.unresolved_allocation_fields,
                    allocation_diagnostics=self.allocation_diagnostics,
                )
                self.output["status"] = (
                    RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                    if not self.current.hypothesis_queue
                    else RunStatus.BLOCKED.value
                )
                if self.current.candidate:
                    self.output["candidate"] = self.current.candidate.model_copy(
                        update={"status": CandidateStatus.BLOCKED}
                    ).model_dump(mode="json")
                self.output["errors"] = bound_errors(
                    [
                        *self.current.errors,
                        f"structured generation did not complete: {exc}",
                    ]
                )
                return self.output

            self.candidates = list(self.generated.candidates)
            self.prompt_model = (
                f"{self.generated.prompt_version}:{self.generated.model_name}"
            )
            self.prompt_hash = self.generated.prompt_hash
            self.rejected = self.generated.rejected_expressions
            self.raw_rejection_reasons = (
                getattr(self.generated, "rejection_reasons", {}) or {}
            )
            self.rejection_reasons = (
                {
                    str(key): int(value)
                    for key, value in self.raw_rejection_reasons.items()
                }
                if isinstance(self.raw_rejection_reasons, dict)
                else {}
            )
            self.rejection_diagnostics = [
                item
                for item in (
                    getattr(self.generated, "rejection_diagnostics", []) or []
                )[:8]
                if isinstance(item, dict)
            ]
            self.historical_exclusion_count = int(
                getattr(self.generated, "historical_exclusion_count", 0) or 0
            )
            self.selected_prompt_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(self.generated, "selected_prompt_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            self.allocation_candidate_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(self.generated, "allocation_candidate_fields", [])
                        or _allocation_candidate_fields(
                            self.current.allocation_contract
                        )
                    )
                    if str(value).strip()
                )
            )
            self.required_intent_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(self.generated, "required_intent_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            self.unresolved_allocation_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(self.generated, "unresolved_allocation_fields", [])
                        or []
                    )
                    if str(value).strip()
                )
            )
            self.allocation_diagnostics = [
                item
                for item in (
                    getattr(self.generated, "allocation_diagnostics", []) or []
                )[:8]
                if isinstance(item, dict)
            ]
            self.regular_inputs_only = bool(
                getattr(self.generated, "regular_inputs_only", True)
            )
            self.excluded_field_names = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(self.generated, "excluded_field_names", [])
                        or self.current.excluded_field_names
                        or []
                    )
                    if str(value).strip()
                )
            )
            self.incompatible_required_intent_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(
                            self.generated, "incompatible_required_intent_fields", []
                        )
                        or []
                    )
                    if str(value).strip()
                )
            )
            self.authoritative_scope_fields = list(
                dict.fromkeys(
                    str(value).strip()
                    for value in (
                        getattr(self.generated, "authoritative_scope_fields", []) or []
                    )
                    if str(value).strip()
                )
            )
            self.budget_usage = dict(self.current.budget_usage)
            for self.name, value in self.generated.usage.items():
                self.budget_usage[f"llm_{self.name}"] = self.budget_usage.get(
                    f"llm_{self.name}", 0.0
                ) + float(value)
            self.token_budget = self.current.policy.limits.max_llm_tokens
            self.total_tokens = self.budget_usage.get("llm_total_tokens", 0.0)
            if self.token_budget > 0 and self.total_tokens > self.token_budget:
                self.output = _with_event(
                    self.current,
                    "expression_agent",
                    "BUDGET_EXCEEDED",
                    budget="llm_tokens",
                    used=self.total_tokens,
                    limit=self.token_budget,
                )
                self.output["status"] = RunStatus.BLOCKED.value
                self.output["budget_usage"] = self.budget_usage
                self.output["errors"] = bound_errors(
                    [
                        *self.current.errors,
                        "llm token budget exceeded",
                    ]
                )
                return self.output
            self.cost_budget = self.current.policy.limits.max_llm_cost
            self.total_cost = self.budget_usage.get(
                "llm_total_cost",
                self.budget_usage.get(
                    "llm_cost", self.budget_usage.get("llm_cost_usd", 0.0)
                ),
            )
            if self.cost_budget > 0 and self.total_cost > self.cost_budget:
                self.output = _with_event(
                    self.current,
                    "expression_agent",
                    "BUDGET_EXCEEDED",
                    budget="llm_cost",
                    used=self.total_cost,
                    limit=self.cost_budget,
                )
                self.output["status"] = RunStatus.BLOCKED.value
                self.output["budget_usage"] = self.budget_usage
                self.output["errors"] = bound_errors(
                    [
                        *self.current.errors,
                        "llm cost budget exceeded",
                    ]
                )
                return self.output
        else:
            candidate = self.current.candidate
            if candidate is not None and self.current.current_hypothesis is not None:
                if candidate.hypothesis_id is None:
                    candidate = candidate.model_copy(
                        update={
                            "hypothesis_id": self.current.current_hypothesis.hypothesis_id
                        }
                    )
                elif (
                    candidate.hypothesis_id
                    != self.current.current_hypothesis.hypothesis_id
                ):
                    self.compiler = ExpressionCompiler(
                        resolve_active_catalog(self.current.catalog)
                    )
                    if (
                        self.current.experiment_plan is not None
                        and self.current.experiment_plan.proposed_expression
                    ):
                        self.val = self.compiler.validate(
                            self.current.experiment_plan.proposed_expression
                        )
                        if not self.val.valid:
                            self.output = _with_event(
                                self.current,
                                "expression_agent",
                                "GENERATION_BLOCKED",
                                reason="planned expression is invalid for active catalog",
                            )
                            self.output["status"] = (
                                RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                                if not self.current.hypothesis_queue
                                else RunStatus.BLOCKED.value
                            )
                            return self.output
                        self.expr = self.val.normalized_expression
                    else:
                        self.output = _with_event(
                            self.current,
                            "expression_agent",
                            "GENERATION_BLOCKED",
                            reason="hypothesis switch requires a new catalog-valid expression",
                        )
                        self.output["status"] = (
                            RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                            if not self.current.hypothesis_queue
                            else RunStatus.BLOCKED.value
                        )
                        return self.output
                    candidate = self.compiler.compile(
                        candidate_id=f"cand-{self.current.current_hypothesis.hypothesis_id[:8]}",
                        expression=self.expr,
                        hypothesis_id=self.current.current_hypothesis.hypothesis_id,
                    )
            self.candidates = [candidate] if candidate is not None else []
            self.prompt_model = self.current.prompt_model_version
            self.prompt_hash = self.current.prompt_hash
            self.rejected = []

        if not self.candidates:
            self.pop_res = _handle_hypothesis_queue_fallback(
                self.current,
                self.effective_mode,
                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                reason="NO_VALID_GENERATION_CANDIDATE",
                rejected_count=len(self.rejected),
                rejection_reasons=self.rejection_reasons,
                rejection_diagnostics=self.rejection_diagnostics,
            )
            if self.pop_res is not None:
                return cast(GraphState, self.pop_res)

            # When candidate generation produces no valid candidates and queue is exhausted, cleanly mark candidate as BLOCKED
            self.output = _with_event(
                self.current,
                "expression_agent",
                "GENERATION_BLOCKED",
                reason="NO_VALID_GENERATION_CANDIDATE",
                rejected_count=len(self.rejected),
                rejection_reasons=self.rejection_reasons,
                rejection_diagnostics=self.rejection_diagnostics,
                rejected_expression_sample=[
                    str(expression)[:600] for expression in self.rejected[:8]
                ],
                historical_exclusion_count=self.historical_exclusion_count,
                selected_prompt_fields=self.selected_prompt_fields,
                required_intent_fields=self.required_intent_fields,
                allocation_candidate_fields=self.allocation_candidate_fields,
                unresolved_allocation_fields=self.unresolved_allocation_fields,
                authoritative_scope_fields=self.authoritative_scope_fields,
                regular_inputs_only=self.regular_inputs_only,
                excluded_field_names=self.excluded_field_names,
                incompatible_required_intent_fields=self.incompatible_required_intent_fields,
                allocation_diagnostics=self.allocation_diagnostics,
            )
            self.output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            if self.current.candidate:
                self.blocked_cand = self.current.candidate.model_copy(
                    update={"status": CandidateStatus.BLOCKED}
                )
                self.output["candidate"] = self.blocked_cand.model_dump(mode="json")
                self.output["candidate_id"] = self.blocked_cand.candidate_id
            self.output["errors"] = bound_errors(
                [*self.current.errors, "no valid candidate generated"]
            )
            return self.output

        self.output = _with_event(
            self.current,
            "expression_agent",
            "CANDIDATES_GENERATED",
            candidate_count=len(self.candidates),
            rejected_count=len(self.rejected),
            candidate_ids=[candidate.candidate_id for candidate in self.candidates[:8]],
            candidate_expressions=[
                candidate.expression[:600] for candidate in self.candidates[:8]
            ],
            rejected_expressions=[
                str(expression)[:600] for expression in self.rejected[:8]
            ],
            rejection_reasons=self.rejection_reasons,
            rejection_diagnostics=self.rejection_diagnostics,
            historical_exclusion_count=self.historical_exclusion_count,
            packet_id=self.current.research_packet.packet_id
            if self.current.research_packet
            else None,
            plan_id=self.current.experiment_plan.plan_id
            if self.current.experiment_plan
            else None,
            required_intents=(
                list(self.current.hypothesis_card.required_intents)
                if self.current.hypothesis_card
                else []
            ),
            prompt_hash=self.prompt_hash,
            prompt_model_version=self.prompt_model,
            card_hash=self.current.hypothesis_card.card_hash
            if self.current.hypothesis_card
            else None,
            field_gate_status=self.active_intent_map.status.value
            if self.active_intent_map
            else None,
            selected_prompt_fields=self.selected_prompt_fields,
            allocation_candidate_fields=self.allocation_candidate_fields,
            required_intent_fields=self.required_intent_fields,
            unresolved_allocation_fields=self.unresolved_allocation_fields,
            authoritative_scope_fields=self.authoritative_scope_fields,
            regular_inputs_only=self.regular_inputs_only,
            excluded_field_names=self.excluded_field_names,
            incompatible_required_intent_fields=self.incompatible_required_intent_fields,
            allocation_diagnostics=self.allocation_diagnostics,
        )
        if self.current.hypothesis_card is not None and self.candidates:
            self.gate = ExpressionFeasibilityGate(
                resolve_active_catalog(self.current.catalog),
                mode=self.effective_mode.value,
            )
            self.passed_idx: int | None = None
            self.passed_coverage_result = None
            self.last_coverage_result = None

            for self.idx, self.candidate_item in enumerate(self.candidates):
                self.cov_result = self.gate.check(
                    self.current.hypothesis_card,
                    self.candidate_item.expression,
                    field_intent_map=self.active_intent_map,
                    structured_hypothesis=self.current.current_hypothesis,
                    packet=self.current.research_packet,
                    prior_experiments=self.current.experiments,
                    prior_fingerprints=[
                        experiment.candidate.fingerprint
                        for experiment in self.current.experiments
                    ],
                )
                self.last_coverage_result = self.cov_result
                # ADR-162 / ADR-182: Parity with generator.py semantic gate.
                # Allow simulation if simulation_allowed is True OR if the only blocking reason
                # is partial intent coverage (at least one required intent is covered).
                # Do NOT block mathematically valid, high-quality expressions just because the LLM
                # chose to focus on a subset of the hypothesis intents to keep formula depth clean.
                self.can_simulate = self.cov_result.simulation_allowed or (
                    self.cov_result.blocking_gate == "REQUIRED_INTENT_COVERAGE"
                    and bool(getattr(self.cov_result, "coverage", None))
                    and bool(getattr(self.cov_result.coverage, "covered_intents", []))
                )
                if self.can_simulate:
                    self.passed_idx = self.idx
                    self.passed_coverage_result = self.cov_result
                    break

            if self.passed_idx is not None and self.passed_coverage_result is not None:
                if self.passed_idx > 0:
                    self.valid_cand = self.candidates.pop(self.passed_idx)
                    self.candidates.insert(0, self.valid_cand)

                self.candidates[0] = self.candidates[0].model_copy(
                    update={
                        "card_hash": self.current.hypothesis_card.card_hash,
                        "semantic_signature": self.passed_coverage_result.semantic_signature,
                        "field_intents": self.passed_coverage_result.coverage.covered_intents,
                    }
                )
                self.output["expression_coverage"] = (
                    self.passed_coverage_result.coverage.model_dump(mode="json")
                )
            else:
                self.pop_res = _handle_hypothesis_queue_fallback(
                    self.current,
                    self.effective_mode,
                    blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                    event_type="EXPRESSION_GATE_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                    gate=self.last_coverage_result.blocking_gate
                    if self.last_coverage_result
                    else "FEASIBILITY",
                    reasons=self.last_coverage_result.reasons
                    if self.last_coverage_result
                    else [],
                )
                if self.pop_res is not None:
                    return cast(GraphState, self.pop_res)

                self.blocked = _with_event(
                    self.current,
                    "expression_agent",
                    "EXPRESSION_GATE_BLOCKED",
                    gate=self.last_coverage_result.blocking_gate
                    if self.last_coverage_result
                    else "FEASIBILITY",
                    reasons=self.last_coverage_result.reasons
                    if self.last_coverage_result
                    else [],
                    card_hash=self.current.hypothesis_card.card_hash,
                )
                self.blocked.update(
                    {
                        "expression_coverage": self.last_coverage_result.coverage.model_dump(
                            mode="json"
                        )
                        if self.last_coverage_result
                        else {},
                        "status": RunStatus.RUNNING.value,
                        "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                        "research_decision_reason": "EXPRESSION_GATE_NO_VALID_CANDIDATE",
                        "candidate": self.candidates[0]
                        .model_copy(update={"status": CandidateStatus.BLOCKED})
                        .model_dump(mode="json")
                        if self.candidates
                        else None,
                        "candidate_batch": [],
                        "errors": bound_errors(
                            [
                                *self.current.errors,
                                *(
                                    self.last_coverage_result.reasons
                                    if self.last_coverage_result
                                    else ["EXPRESSION_GATE_BLOCKED"]
                                ),
                            ]
                        ),
                    }
                )
                if self.active_intent_map is not None:
                    self.blocked["field_intent_map"] = (
                        self.active_intent_map.model_dump(mode="json")
                    )
                return self.blocked
        # Rebind every generated candidate, not only the primary candidate.
        # Otherwise a later queue-consumption step can dispatch an otherwise
        # valid expression without the active card hash or semantic signature.
        self.rebound_candidates: list[AlphaCandidate] = []
        self.compiler = ExpressionCompiler(resolve_active_catalog(self.current.catalog))
        for self.generated_candidate in self.candidates:
            self.validation = self.compiler.validate(
                self.generated_candidate.expression
            )
            if not self.validation.valid:
                continue
            self.bound_candidate = _bind_candidate_to_current_contract(
                self.current,
                self.generated_candidate,
                active_intent_map=self.active_intent_map,
            )
            if self.bound_candidate is not None:
                self.rebound_candidates.append(self.bound_candidate)
        self.candidates = self.rebound_candidates
        if not self.candidates:
            self.pop_res = _handle_hypothesis_queue_fallback(
                self.current,
                self.effective_mode,
                blocked_status=HypothesisStatus.CONTRACT_GATE_BLOCKED,
                event_type="GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
                reason="all generated candidates failed active contract rebinding",
            )
            if self.pop_res is not None:
                return cast(GraphState, self.pop_res)

            self.blocked = _with_event(
                self.current,
                "expression_agent",
                "GENERATION_BLOCKED",
                reason="all generated candidates failed active contract rebinding",
            )
            self.blocked.update(
                {
                    "status": (
                        RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
                        if not self.current.hypothesis_queue
                        else RunStatus.BLOCKED.value
                    ),
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "errors": bound_errors(
                        [
                            *self.current.errors,
                            "all generated candidates failed active contract rebinding",
                        ]
                    ),
                }
            )
            return self.blocked

        # ADR-112: 100% LLM Formula Sovereignty: Do not inject mechanical rank_variant wrappers.

        # Never populate candidate_queue with static fallback expressions to prevent duplicate queue loops
        self.is_fallback_batch = any(
            "-fb-" in getattr(c, "candidate_id", "") for c in self.candidates
        )
        self.queue_payload = (
            []
            if self.is_fallback_batch
            else (
                [c.model_dump(mode="json") for c in self.candidates[1:]]
                if len(self.candidates) > 1
                else [c.model_dump(mode="json") for c in self.current.candidate_queue]
            )
        )
        self.output.update(
            {
                "candidate": self.candidates[0].model_dump(mode="json"),
                "candidate_id": self.candidates[0].candidate_id,
                "candidate_queue": self.queue_payload,
                "candidate_batch": [c.model_dump(mode="json") for c in self.candidates],
                "next_candidate_queued": False,
                "prompt_model_version": self.prompt_model,
                "prompt_hash": self.prompt_hash,
                "excluded_field_names": list(self.current.excluded_field_names or []),
                "selected_prompt_fields": self.selected_prompt_fields,
                "allocation_contract": {
                    **self.current.allocation_contract,
                    "allocation_candidate_fields": self.allocation_candidate_fields,
                    "required_intent_fields": self.required_intent_fields,
                    "unresolved_allocation_fields": self.unresolved_allocation_fields,
                    "authoritative_scope_fields": self.authoritative_scope_fields,
                },
            }
        )
        if self.active_intent_map is not None:
            self.output["field_intent_map"] = self.active_intent_map.model_dump(
                mode="json"
            )
        if (
            self.alpha_agent is not None or self.generator is not None
        ) and self.current.research_packet is not None:
            self.output["budget_usage"] = self.budget_usage
            if getattr(self.generated, "hypothesis", None):
                self.gen_hyp = str(getattr(self.generated, "hypothesis", "")).strip()
                if (
                    self.gen_hyp
                    and self.current.hypothesis_card is not None
                    and self.gen_hyp != self.current.hypothesis_card.statement.strip()
                ):
                    self.blocked = _with_event(
                        self.current,
                        "expression_agent",
                        "CARD_PARITY_BLOCKED",
                        reason="generated structured hypothesis differs from canonical card",
                        card_hash=self.current.hypothesis_card.card_hash,
                    )
                    self.blocked.update(
                        {
                            "status": RunStatus.BLOCKED.value,
                            "candidate": self.candidates[0]
                            .model_copy(update={"status": CandidateStatus.BLOCKED})
                            .model_dump(mode="json"),
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "errors": bound_errors(
                                [
                                    *self.current.errors,
                                    "LINEAGE_MISMATCH: generated hypothesis differs from canonical card",
                                ]
                            ),
                        }
                    )
                    return self.blocked
                if self.gen_hyp and self.current.current_hypothesis is not None:
                    self.updated_hyp = self.current.current_hypothesis.model_copy(
                        update={"statement": self.gen_hyp}
                    )
                    self.output["current_hypothesis"] = self.updated_hyp.model_dump(
                        mode="json"
                    )
                if self.gen_hyp and self.current.research_packet is not None:
                    self.updated_pkt = self.current.research_packet.model_copy(
                        update={"hypothesis": self.gen_hyp}
                    )
                    self.output["research_packet"] = self.updated_pkt.model_dump(
                        mode="json"
                    )
        self.output["excluded_field_names"] = list(
            self.current.excluded_field_names or []
        )
        return self.output
