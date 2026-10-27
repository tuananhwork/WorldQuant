"""Expression stage context recovery: _ExpressionGenerationStageContextRecovery."""

from __future__ import annotations

from typing import Any, cast

from brain_research.application.llm import LLMContractError
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import ExpressionCompiler, resolve_active_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate, ExperimentType
from brain_research.domain.models_core import CandidateStatus, RunStatus
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    HypothesisStatus,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.domain.run_state import (
    GraphState,
    bound_errors,
    pipeline_mode_for_run,
)
from brain_research.graph.nodes.common import (
    _allocation_candidate_fields,
    _with_event,
)
from brain_research.graph.nodes.common_contract_binding import (
    _bind_candidate_to_current_contract,
)
from brain_research.graph.nodes.expression_stage_generation_dispatch import (
    _ExpressionGenerationStageGenerationDispatch,
)
from brain_research.graph.nodes.hypothesis_nodes import (
    _handle_hypothesis_queue_fallback,
)
from brain_research.graph.operation_keys import _run_budget_expired


class _ExpressionGenerationStageContextRecovery(
    _ExpressionGenerationStageGenerationDispatch
):
    def _guard_run_budget_and_cartography(self) -> GraphState | None:
        """Block the run on an expired budget or a stale cartography context."""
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
        return None

    def _init_scope_state(self) -> GraphState | None:
        """Initialise scope/allocation state and bind the field intent map."""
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
                    intent_hints=self.current.intent_field_hints,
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
                    intent_hints=self.current.intent_field_hints,
                ).map(
                    self.hyp_card,
                    excluded_field_names=self.current.excluded_field_names,
                )
        return None

    def _generate_candidates(self) -> GraphState | None:
        """Generate candidates via the LLM (queue-first, recovery on failure)."""
        assert self.current.research_packet is not None
        early = self._prepare_generation_packet()
        if early is not None:
            return early
        try:
            early = self._select_generation_mode()
            if early is not None:
                return early

            # Queue-First Consumption: consume remaining valid candidates from batch before calling LLM
            early = self._consume_queue_first()
            if early is not None:
                return early

            early = self._detect_unsupported_intent_gate()
            if early is not None:
                return early

            early = self._pop_hypothesis_on_unsupported_gate()
            if early is not None:
                return early

            early = self._prepare_generation_context()
            if early is not None:
                return early

            early = self._invoke_generation()
            if early is not None:
                return early
        except (LLMContractError, ValueError, RuntimeError, Exception) as exc:
            return self._handle_generation_failure(exc)

        early = self._absorb_generation_result()
        if early is not None:
            return early
        return None

    def _reuse_current_candidate(self) -> GraphState | None:
        """Reuse the already-present candidate when no generator is configured."""
        candidate = self.current.candidate
        if candidate is not None and self.current.current_hypothesis is not None:
            if candidate.hypothesis_id is None:
                candidate = candidate.model_copy(
                    update={
                        "hypothesis_id": self.current.current_hypothesis.hypothesis_id
                    }
                )
            elif (
                candidate.hypothesis_id != self.current.current_hypothesis.hypothesis_id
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
        return None

    def _handle_no_candidates(self) -> GraphState | None:
        """Block or pop the hypothesis queue when generation produced nothing."""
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
        return None

    def _rebind_candidates(self) -> GraphState | None:
        """Rebind candidates to the active contract; block when none survive."""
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
        return None

    def _prepare_generation_packet(self) -> GraphState | None:
        """Adopt the active hypothesis into the packet and resolve region/universe/delay targets."""
        assert self.current.research_packet is not None
        self.packet_to_use = self.current.research_packet
        if self.current.current_hypothesis is not None:
            self.hyp_cats = list(
                getattr(self.current.current_hypothesis, "target_categories", [])
                or getattr(self.current.research_packet, "target_categories", [])
            )[:16]
            self.hyp_kws = list(
                getattr(self.current.current_hypothesis, "target_field_keywords", [])
                or getattr(self.current.research_packet, "target_field_keywords", [])
            )[:32]
            self.hyp_descs = list(
                getattr(self.current.current_hypothesis, "target_data_descriptions", [])
                or getattr(self.current.research_packet, "target_data_descriptions", [])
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
                    "conditioning": list(self.current.current_hypothesis.conditioning)[
                        :64
                    ],
                    "formula_patterns": list(
                        getattr(self.current.research_packet, "formula_patterns", [])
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
        return None

    def _select_generation_mode(self) -> GraphState | None:
        """Load memory/cartography context and choose exploration vs exploitation."""
        self.memory_obj = (
            ResearchMemory.from_payload(self.current.research_memory)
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
        return None

    def _pop_hypothesis_on_unsupported_gate(self) -> GraphState | None:
        """Advance to the next supported hypothesis when the intent gate is unsupported."""
        assert self.current.research_packet is not None
        if (
            self.current.workflow_mode == "autonomous"
            and self.current.adapter_mode == "direct_api"
            and self.is_unsupported_intent_gate
        ):
            self._start_unsupported_recovery()

            self._find_next_supported_hypothesis()

            early = self._apply_or_block_unsupported()
            if early is not None:
                return early
        return None

    def _prepare_generation_context(self) -> GraphState | None:
        """Collect reflection directives, culprits and metrics; consume valid queued candidates."""
        self.parent_candidate = self.current.parent_candidate or (
            self.current.current_experiment if self.mode == "exploitation" else None
        )

        self.refl_directives = list(self.current.reflection_directives)
        self.diag_culprits = list(self.current.diagnostic_culprits)
        self.generation_constraints = list(self.current.reflection_directives or [])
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
                self.diag_culprits = [self.current.diagnostic_report.fault_culprit]
            elif self.current.findings:
                for self.finding in reversed(self.current.findings):
                    if self.finding.failure_patterns:
                        self.diag_culprits = list(self.finding.failure_patterns)
                        break

        self.compiler = ExpressionCompiler(resolve_active_catalog(self.current.catalog))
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
        return None

    def _start_unsupported_recovery(self) -> None:
        """Mark the current hypothesis unsupported and seed the recovery queue state."""
        self.current_hyp_obj = self.current.current_hypothesis
        self.curr_hyp_id = (
            self.current_hyp_obj.hypothesis_id if self.current_hyp_obj else None
        )
        self.updated_hyps_list: list[ResearchHypothesis] = []
        for h in self.current.hypotheses:
            if self.curr_hyp_id and h.hypothesis_id == self.curr_hyp_id:
                self.updated_hyps_list.append(
                    h.model_copy(
                        update={"status": HypothesisStatus.UNSUPPORTED_CATALOG_GATE}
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
