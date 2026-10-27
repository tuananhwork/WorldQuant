"""Expression stage generation dispatch: _ExpressionGenerationStageGenerationDispatch."""

from __future__ import annotations

from typing import Any, cast

from brain_research.application.context_compiler import bound_excluded_expressions
from brain_research.application.generation import (
    AlphaGenerator,
    GenerationRequest,
    GenerationScopeUnsupportedError,
)
from brain_research.application.llm import LLMContractError
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.models import ExperimentDecision
from brain_research.domain.models_core import (
    INFRASTRUCTURE_FAILURE_REASON,
    CandidateStatus,
    RunStatus,
)
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    HypothesisStatus,
    IntentMapStatus,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.domain.run_state import (
    GraphState,
    bound_errors,
)
from brain_research.graph.nodes.common import (
    _target_scope,
    _with_event,
    logger,
)
from brain_research.graph.nodes.expression_stage_output_assembly import (
    _ExpressionGenerationStageOutputAssembly,
)
from brain_research.graph.nodes.generation_failure import (
    is_auth_required,
    is_rate_limited,
)
from brain_research.graph.nodes.hypothesis_nodes import (
    _handle_hypothesis_queue_fallback,
    _scope_hypothesis_to_run,
    _sync_allocation_contract_with_hypothesis,
)


class _ExpressionGenerationStageGenerationDispatch(
    _ExpressionGenerationStageOutputAssembly
):
    def _invoke_generation(self) -> GraphState | None:
        """Call the alpha agent / generator and record the generated batch."""
        try:
            self._resolve_generation_inputs()

            self._generate_with_full_signature()
        except TypeError:
            self._generate_with_legacy_signature()
        return None

    def _handle_generation_failure(self, exc: Any) -> GraphState | None:
        """Map a generation exception to a blocked/failed output."""
        self.error_message = str(exc)
        self.error_code = self.error_message.split(":", 1)[0].strip()[:128]

        # Check for Infrastructure / Network / Auth / Rate Limit errors
        self._classify_infra_error()
        early = self._infra_error_output(exc)
        if early is not None:
            return early

        if isinstance(exc, GenerationScopeUnsupportedError):
            self.incompatible_required_intent_fields = list(
                exc.incompatible_required_intent_fields
            )
            self.unresolved_allocation_fields = list(exc.unresolved_allocation_fields)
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

    def _resolve_generation_inputs(self) -> None:
        """Bound excluded expressions, normalise expected direction and concept mappings."""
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
            self.raw_direction = self.current.current_hypothesis.expected_direction
        elif self.current.hypothesis_card and getattr(
            self.current.hypothesis_card, "expected_direction", None
        ):
            self.raw_direction = self.current.hypothesis_card.expected_direction
        elif getattr(self.packet_to_use, "expected_direction", None):
            self.raw_direction = self.packet_to_use.expected_direction

        self.norm_direction = "POSITIVE"
        if self.raw_direction is not None:
            self.dir_str = (
                getattr(self.raw_direction, "value", str(self.raw_direction))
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
            self.mapped = getattr(self.cartography_obj, "mapped_concepts", None)
            if isinstance(self.mapped, list):
                for item in self.mapped:
                    self.c_name = getattr(item, "concept_name", None)
                    self.c_fields = getattr(item, "selected_fields", None)
                    if self.c_name and isinstance(self.c_fields, list):
                        self.extracted_concept_mappings[str(self.c_name)] = [
                            str(f) for f in self.c_fields
                        ]

    def _generate_with_full_signature(self) -> None:
        """Generate via the alpha agent or generator using the full keyword signature."""
        if self.alpha_agent is not None:
            self._generate_via_alpha_agent()
        else:
            assert self.generator is not None
            self._generate_via_generator()

    def _generate_with_legacy_signature(self) -> None:
        """Retry generation with progressively narrower keyword signatures."""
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
                    excluded_field_names=list(self.current.excluded_field_names or []),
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
                    excluded_field_names=list(self.current.excluded_field_names or []),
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
                    self.generated = self.alpha_agent.generate(self.packet_to_use)
                else:
                    assert self.generator is not None
                    self.generated = self.generator.generate(self.packet_to_use)

    def _find_next_supported_hypothesis(self) -> None:
        """Pop queued hypotheses until one maps to a supported intent set."""
        assert self.current.research_packet is not None
        while self.unsupp_remaining_queue:
            self.q_item = self.unsupp_remaining_queue.pop(0)
            try:
                if isinstance(self.q_item, dict):
                    self.candidate_hyp = ResearchHypothesis.model_validate(self.q_item)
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

            self._build_candidate_card_state()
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
                    update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE}
                )
                self.updated_hyps_list.append(self.unsupp_hyp)

    def _apply_or_block_unsupported(self) -> GraphState | None:
        """Adopt the popped hypothesis, or block when none is supported."""
        if (
            self.popped_hyp is not None
            and self.new_card is not None
            and self.new_intent_map is not None
            and self.new_packet is not None
        ):
            self._adopt_popped_hypothesis()
        else:
            return self._block_unsupported_hypothesis()
        return None

    def _build_candidate_card_state(self) -> None:
        """Scope the queued hypothesis and derive its packet, card and intent map."""
        assert self.current.research_packet is not None
        self.scoped_hyp = _scope_hypothesis_to_run(
            self.candidate_hyp,
            run_id=self.current.run_id,
            iteration_id=self.current.iteration_id,
        )
        self.target_cats = list(
            getattr(self.scoped_hyp, "target_categories", [])
            or getattr(self.current.research_packet, "target_categories", [])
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
                "falsification_criteria": list(self.scoped_hyp.falsification_criteria),
                "hypothesis_id": self.scoped_hyp.hypothesis_id,
                "lineage_id": self.scoped_hyp.lineage_id
                or self.scoped_hyp.hypothesis_id,
                "target_categories": self.target_cats[:16],
                "target_field_keywords": self.target_kws[:32],
                "target_data_descriptions": self.target_descs[:16],
                "supporting_claim_ids": list(self.scoped_hyp.supporting_claim_ids),
                "target_intents": list(self.scoped_hyp.target_intents)[:8],
                "card_hash": None,
            }
        )
        self.target_univ, self.target_reg = _target_scope(self.current)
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
            target_delay=self.current.simulation_settings.get("delay", "1"),
        )
        self.cand_intent_map = FieldIntentMapper(
            resolve_active_catalog(self.current.catalog),
            mode=self.effective_mode.value,
            intent_hints=self.current.intent_field_hints,
        ).map(
            self.cand_card,
            excluded_field_names=self.current.excluded_field_names,
        )

    def _infra_error_output(self, exc: Any) -> GraphState | None:
        """Map infrastructure / LLM-contract failures to a blocked output."""
        if self.is_infra_error or isinstance(exc, LLMContractError):
            if is_rate_limited(self.error_message):
                self.event_type = "GENERATION_RATE_LIMITED"
                self.status_val = RunStatus.RATE_LIMITED.value
            elif is_auth_required(self.error_message):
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
                        reason=INFRASTRUCTURE_FAILURE_REASON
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
                reason=INFRASTRUCTURE_FAILURE_REASON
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
        return None

    def _adopt_popped_hypothesis(self) -> None:
        """Swap the stage onto the popped hypothesis and emit the pop event."""
        assert self.popped_hyp is not None
        assert self.new_card is not None
        assert self.new_intent_map is not None
        assert self.new_packet is not None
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
        self.updated_contract = _sync_allocation_contract_with_hypothesis(
            self.current.allocation_contract,
            self.popped_hyp,
            self.new_packet,
            catalog=self.current.catalog,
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
                "current_hypothesis": self.popped_hyp.model_dump(mode="json"),
                "hypothesis_card": self.new_card.model_dump(mode="json"),
                "field_intent_map": self.new_intent_map.model_dump(mode="json"),
                "allocation_contract": self.updated_contract,
                "selected_prompt_fields": self.popped_prompt_fields,
                "data_cartography_contract": None,
                "cartography_context_hash": None,
                "research_packet": self.new_packet.model_dump(mode="json"),
                "hypotheses": [
                    h.model_dump(mode="json") for h in self.updated_hyps_list
                ],
                "hypothesis_queue": self.unsupp_remaining_queue,
                "experiment_plan": self.current.experiment_plan.model_dump(mode="json")
                if self.current.experiment_plan
                else None,
            }
        )

    def _block_unsupported_hypothesis(self) -> GraphState | None:
        """Block the run when no queued hypothesis is supported."""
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
                        update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE}
                    ).model_dump(mode="json")
                    if self.current.current_hypothesis
                    else None
                ),
                "hypotheses": [
                    h.model_dump(mode="json") for h in self.updated_hyps_list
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

    def _generate_via_alpha_agent(self) -> None:
        """Generate through the alpha agent."""
        assert self.alpha_agent is not None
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
            excluded_field_names=list(self.current.excluded_field_names or []),
            quarantined_fields=list(self.current.quarantined_fields or []),
            negative_constraints=self.generation_constraints,
            failure_context=self.current.failure_context
            or self.state.get("failure_context"),
            selected_prompt_fields=self.selected_prompt_fields,
            expected_direction=self.norm_direction,
            concept_mappings=self.extracted_concept_mappings,
        )

    def _generate_via_generator(self) -> None:
        """Generate through the AlphaGenerator or a legacy generator."""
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
                excluded_field_names=list(self.current.excluded_field_names or []),
                quarantined_fields=list(self.current.quarantined_fields or []),
                negative_constraints=self.generation_constraints,
                failure_context=self.current.failure_context
                or self.state.get("failure_context"),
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
                excluded_field_names=list(self.current.excluded_field_names or []),
                quarantined_fields=list(self.current.quarantined_fields or []),
                negative_constraints=self.generation_constraints,
                failure_context=self.current.failure_context
                or self.state.get("failure_context"),
                selected_prompt_fields=self.selected_prompt_fields,
                expected_direction=self.norm_direction,
                concept_mappings=self.extracted_concept_mappings,
            )
