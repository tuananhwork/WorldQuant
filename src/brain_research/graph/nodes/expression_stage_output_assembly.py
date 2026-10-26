"""ExpressionGenerationStage phase methods: output assembly."""

from __future__ import annotations

from typing import Any, cast

from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.alpha import ExpressionCompiler, resolve_active_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    ExperimentDecision,
    ExperimentType,
)
from brain_research.domain.models_core import CandidateStatus, RunStatus
from brain_research.domain.models_research import (
    HypothesisStatus,
    IntentMapStatus,
    MappingKind,
)
from brain_research.graph.nodes.common import _allocation_candidate_fields, _with_event
from brain_research.graph.nodes.common_contract_binding import (
    _bind_candidate_to_current_contract,
)
from brain_research.graph.nodes.expression_stage_base import (
    _ExpressionGenerationStageBase,
)
from brain_research.graph.nodes.hypothesis_nodes import (
    _handle_hypothesis_queue_fallback,
)
from brain_research.graph.state import (
    GraphState,
    bound_errors,
)


class _ExpressionGenerationStageOutputAssembly(_ExpressionGenerationStageBase):
    def _build_generated_output(self) -> GraphState | None:
        """Build the CANDIDATES_GENERATED output and base state update."""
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
        return None

    def _apply_feasibility_gate(self) -> GraphState | None:
        """Run the semantic feasibility gate and select the first passing candidate."""
        if self.current.hypothesis_card is not None and self.candidates:
            self.gate = ExpressionFeasibilityGate(
                resolve_active_catalog(self.current.catalog),
                mode=self.effective_mode.value,
            )
            self.passed_idx: int | None = None
            self.passed_coverage_result: Any = None
            self.last_coverage_result: Any = None

            self._scan_candidates_for_coverage()

            early = self._select_or_block_on_gate()
            if early is not None:
                return early
        return None

    def _finalize_output(self) -> GraphState:
        """Assemble the final batch/queue payload and generator hypothesis adoption."""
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

    def _consume_queue_first(self) -> GraphState | None:
        """Queue-first consumption: reuse valid queued candidates before calling the LLM."""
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
                self.bound_candidate = (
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
                            c.model_dump(mode="json") for c in self.remaining_queue
                        ],
                        "candidate_batch": [],
                        "next_candidate_queued": False,
                    }
                )
                return self.output
        return None

    def _detect_unsupported_intent_gate(self) -> GraphState | None:
        """Detect that no required intent has a supported binding."""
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
                (self.total_intents_count > 0 and self.supported_intents_count == 0)
                or (
                    self.active_intent_map.status == IntentMapStatus.UNSUPPORTED
                    and self.supported_intents_count == 0
                )
            )
        )
        return None

    def _absorb_generation_result(self) -> GraphState | None:
        """Copy generator output into stage state and enforce token/cost budgets."""
        self._copy_generation_fields()
        early = self._enforce_llm_budgets()
        if early is not None:
            return early
        return None

    def _copy_generation_fields(self) -> None:
        """Copy generator output fields into stage state."""
        self._copy_batch_metadata()
        self._copy_scope_fields()

    def _enforce_llm_budgets(self) -> GraphState | None:
        """Block when LLM token or cost budgets are exceeded."""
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
        return None

    def _classify_infra_error(self) -> None:
        """Flag infrastructure-level errors from the error message."""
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

    def _copy_batch_metadata(self) -> None:
        """Copy candidates, prompt identity and rejection data from the generated batch."""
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
            {str(key): int(value) for key, value in self.raw_rejection_reasons.items()}
            if isinstance(self.raw_rejection_reasons, dict)
            else {}
        )
        self.rejection_diagnostics = [
            item
            for item in (getattr(self.generated, "rejection_diagnostics", []) or [])[:8]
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

    def _copy_scope_fields(self) -> None:
        """Copy allocation/intent/scope field lists from the generated batch."""
        self.allocation_candidate_fields = list(
            dict.fromkeys(
                str(value).strip()
                for value in (
                    getattr(self.generated, "allocation_candidate_fields", [])
                    or _allocation_candidate_fields(self.current.allocation_contract)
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
                    getattr(self.generated, "unresolved_allocation_fields", []) or []
                )
                if str(value).strip()
            )
        )
        self.allocation_diagnostics = [
            item
            for item in (getattr(self.generated, "allocation_diagnostics", []) or [])[
                :8
            ]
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
                    getattr(self.generated, "incompatible_required_intent_fields", [])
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

    def _scan_candidates_for_coverage(self) -> None:
        """Find the first candidate that passes the feasibility gate."""
        assert self.current.hypothesis_card is not None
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

    def _select_or_block_on_gate(self) -> GraphState | None:
        """Promote the passing candidate or pop/block on gate failure."""
        assert self.current.hypothesis_card is not None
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
                self.blocked["field_intent_map"] = self.active_intent_map.model_dump(
                    mode="json"
                )
            return self.blocked
        return None
