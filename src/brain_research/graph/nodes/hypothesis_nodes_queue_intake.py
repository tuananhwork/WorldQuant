"""Hypothesis nodes queue intake: _HypothesisStageQueueIntake."""

from __future__ import annotations

import hashlib
from typing import Any, cast

from brain_research.application.intent_grounding import IntentGroundingService
from brain_research.application.pipeline_cards import validate_card_parity
from brain_research.application.pipeline_contracts import (
    ResearchSourceGate,
    set_card_transferability,
)
from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import AlphaCandidate, HypothesisFormulation
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    HypothesisStatus,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.domain.run_state import (
    GraphState,
    pipeline_mode_for_run,
)
from brain_research.graph.nodes.common import (
    _target_scope,
    _with_event,
    logger,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _retain_supported_target_categories,
    _scope_hypothesis_to_run,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _build_hypothesis_from_formulation,
    _fallback_intents_for_packet,
    _fallback_packet_claim,
    _reconcile_formulation_intents,
)
from brain_research.graph.nodes.hypothesis_nodes_base import _HypothesisStageBase
from brain_research.graph.nodes.hypothesis_nodes_support import (
    _enforce_hypothesis_intent_feasibility,
)


class _HypothesisStageQueueIntake(_HypothesisStageBase):
    def _consume_hypothesis_queue(self) -> GraphState | None:
        """Pop the head of the hypothesis queue and adopt it when present. [1. Hypothesis Queue Consumption: pop head item if queue is non-empty]"""
        if self.current.hypothesis_queue:
            self._pop_queue_head()

            if self.next_hyp_queued is not None:
                self._scope_queued_hypothesis()

                self._build_queued_card()

                return self._emit_queued_hypothesis_accepted()
        return None

    def _build_canonical_card(self) -> None:
        """Build and validate the canonical hypothesis card and source gate. [v2 canonicalization is additive: legacy packet/hypothesis fields remain persisted, while every downstream node can now bind to one immutable card hash.  Source transferability is evaluated here so macro context or unresolved claims cannot silently become stock-level evidence.]"""
        self.card = CanonicalHypothesisCard.from_hypothesis(
            self.hyp,
            packet=self.updated_packet,
            goal=self.goal,
            target_region=self.target_reg,
            target_universe=self.target_univ,
            target_delay=self.current.simulation_settings.get("delay", "1"),
        )
        self.card = _enforce_hypothesis_intent_feasibility(
            self.card, self.current.catalog
        )
        self.source_result = ResearchSourceGate().evaluate(
            self.card,
            self.updated_packet,
            target_universe=self.target_univ,
        )
        self.card = set_card_transferability(self.card, self.source_result)
        self.parity = validate_card_parity(
            self.card, structured_hypothesis=self.hyp, packet=self.updated_packet
        )
        self.updated_packet = self.updated_packet.model_copy(
            update={"card_hash": self.card.card_hash}
        )
        self.hyp = self.hyp.model_copy(update={"card_hash": self.card.card_hash})
        self.existing_hyps = [
            *[
                h
                for h in self.existing_hyps
                if h.hypothesis_id != self.hyp.hypothesis_id
            ],
            self.hyp,
        ]
        self.effective_mode = pipeline_mode_for_run(
            self.current.run_id, self.current.pipeline_v2_mode
        )

        self.res_mem = dict(self.memory_payload)

    def _ground_intents(self) -> None:
        """Let the LLM ground every intent of the active and queued hypotheses onto catalog fields."""
        queued_intents = [
            str(intent)
            for item in self.extra_hypotheses_to_enqueue
            for intent in (item.get("target_intents") or [])
        ]
        self.grounded_hints = IntentGroundingService(self.client).ground(
            resolve_active_catalog(self.current.catalog),
            [*self.card.required_intents, *queued_intents],
            statement=self.hyp.statement,
            known=self.current.intent_field_hints,
        )

    def _emit_accepted_output(self) -> GraphState:
        """Emit the HYPOTHESIS_ACCEPTED output and optional pending candidate."""
        self.output = _with_event(
            self.current,
            "hypothesis_agent",
            "HYPOTHESIS_ACCEPTED",
            hypothesis=self.hyp.statement,
            hypothesis_id=self.hyp.hypothesis_id,
            hypothesis_status=self.hyp.status.value,
            contract_complete=self.hyp.has_falsifiable_contract,
            evidence_eligible=(
                self.hyp.status == HypothesisStatus.ACTIVE
                and self.hyp.has_falsifiable_contract
            ),
            card_hash=self.card.card_hash,
            transferability_status=self.card.transferability_status.value,
            card_parity=self.parity.passed,
            pipeline_v2_mode=self.effective_mode.value,
            **(
                {
                    "reason": (
                        "INCOMPLETE_FALSIFIABLE_CONTRACT"
                        if not self.hyp.has_falsifiable_contract
                        else "INCOMPLETE_OR_UNVERIFIED_HYPOTHESIS"
                    )
                }
                if self.hyp.status != HypothesisStatus.ACTIVE
                else {}
            ),
        )
        self.updated_contract = _sync_allocation_contract_with_hypothesis(
            self.current.allocation_contract,
            self.hyp,
            self.updated_packet,
            catalog=self.current.catalog,
        )
        self.output.update(
            {
                "research_packet": self.updated_packet.model_dump(mode="json"),
                "current_hypothesis": self.hyp.model_dump(mode="json"),
                "hypothesis_card": self.card.model_dump(mode="json"),
                "pipeline_v2_mode": self.effective_mode.value,
                "allocation_contract": self.updated_contract,
                "hypotheses": [h.model_dump(mode="json") for h in self.existing_hyps],
                "hypothesis_queue": self.extra_hypotheses_to_enqueue,
                "intent_field_hints": self.grounded_hints,
                "research_decision": cast(Any, None),
                "research_memory": self.res_mem,
                "reflection_directives": [],
                "diagnostic_culprits": [],
                "failure_context": (
                    self.current.failure_context.model_dump(mode="json")
                    if self.current.failure_context is not None
                    else None
                ),
                "excluded_field_names": [],
                "quarantined_fields": [],
            }
        )
        if (
            self.current.workflow_mode == "autonomous"
            and self.current.adapter_mode == "direct_api"
        ):
            self.pending_key = hashlib.sha256(
                f"{self.current.run_id}:{self.current.iteration_id}:{self.hyp.hypothesis_id}".encode()
            ).hexdigest()[:12]
            self.pending_candidate = AlphaCandidate(
                candidate_id=f"candidate-pending-{self.pending_key}",
                expression="PENDING_GENERATION",
                fingerprint=f"pending-{self.pending_key}",
                hypothesis_id=self.hyp.hypothesis_id,
                card_hash=self.card.card_hash,
                plan_id=None,
            )
            self.output.update(
                {
                    "candidate": self.pending_candidate.model_dump(mode="json"),
                    "candidate_id": self.pending_candidate.candidate_id,
                    "candidate_queue": [],
                    "candidate_batch": [],
                    "simulation": cast(Any, None),
                    "simulation_batch": [],
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "current_experiment": cast(Any, None),
                    "next_candidate_queued": False,
                }
            )
        return self.output

    def _adopt_continuation_formulation(self) -> None:
        """Adopt the LLM formulation, or build a packet-derived hypothesis."""
        if self.formulation is not None:
            self.hyp, self.updated_packet = _build_hypothesis_from_formulation(
                self.formulation,
                goal_id=self.goal.goal_id,
                packet=self.current_packet,
                tags=[
                    "llm_formulated_hypothesis",
                    "initial_hypothesis",
                ],
                policy=self.current.evaluation_policy or self.current.policy,
                valid_categories=self.valid_catalog_categories,
                allow_active=self.current_packet.sufficient_for_promotion,
            )
            if self.allocation_contract:
                self.hyp = _align_hypothesis_to_allocation(
                    self.hyp,
                    catalog=self.current.catalog,
                    allocation=self.allocation_contract,
                )
                self.updated_packet = self.updated_packet.model_copy(
                    update={
                        "target_categories": list(self.hyp.target_categories)[:16],
                        "target_field_keywords": list(self.hyp.target_field_keywords)[
                            :32
                        ],
                        "target_intents": list(self.hyp.target_intents)[:8],
                    }
                )
            self.llm_formulation_succeeded = True
            self.current_packet = self.updated_packet
            self.current = self.current.model_copy(
                update={"research_packet": self.updated_packet}
            )
        else:
            self._derive_packet_hypothesis()

    def _pop_queue_head(self) -> None:
        """Pop the head hypothesis and drop it when its packet id is stale."""
        self.queue_item = self.current.hypothesis_queue[0]
        self.remaining_queue = [
            item
            if isinstance(item, dict)
            else (
                item.model_dump(mode="json")
                if hasattr(item, "model_dump")
                else dict(item)
            )
            for item in self.current.hypothesis_queue[1:]
        ]
        self.next_hyp_queued: ResearchHypothesis | None = None
        try:
            if isinstance(self.queue_item, dict):
                self.next_hyp_queued = ResearchHypothesis.model_validate(
                    self.queue_item
                )
            elif isinstance(self.queue_item, ResearchHypothesis):
                self.next_hyp_queued = self.queue_item
            else:
                self.next_hyp_queued = ResearchHypothesis.model_validate(
                    dict(self.queue_item)
                )
        except Exception as exc:
            logger.warning(
                "Failed to validate hypothesis from hypothesis_queue: %s", exc
            )
            self.next_hyp_queued = None

        # ADR-208: Invalidate stale hypothesis_queue when a fresh ResearchPacket arrives
        self.queue_packet_id = (
            getattr(self.next_hyp_queued, "packet_id", None)
            if self.next_hyp_queued
            else (
                self.queue_item.get("packet_id")
                if isinstance(self.queue_item, dict)
                else None
            )
        )
        if (
            self.queue_packet_id
            and self.current_packet
            and self.queue_packet_id != self.current_packet.packet_id
        ):
            logger.info(
                "Fresh ResearchPacket '%s' arrived; invalidating stale hypothesis_queue from packet '%s'.",
                self.current_packet.packet_id,
                self.queue_packet_id,
            )
            self.next_hyp_queued = None
            self.current = self.current.model_copy(update={"hypothesis_queue": []})

    def _scope_queued_hypothesis(self) -> None:
        """Scope the queued hypothesis to the run and rebuild the packet."""
        assert self.next_hyp_queued is not None
        if self.current_packet:
            self.packet_claim_ids = (
                [c.claim_id for c in self.current_packet.claims]
                if self.current_packet.claims
                else list(self.current_packet.supporting_claim_ids)
            )
            if not self.packet_claim_ids and self.current_packet.claims:
                self.fallback_c = _fallback_packet_claim(self.current_packet)
                if self.fallback_c:
                    self.packet_claim_ids = [self.fallback_c.claim_id]
            self.valid_claim_ids = set(self.packet_claim_ids)
            if self.packet_claim_ids and (
                not self.next_hyp_queued.supporting_claim_ids
                or not any(
                    cid in self.valid_claim_ids
                    for cid in self.next_hyp_queued.supporting_claim_ids
                )
            ):
                self.next_hyp_queued = self.next_hyp_queued.model_copy(
                    update={"supporting_claim_ids": self.packet_claim_ids[:8]}
                )
        self.hyp = _scope_hypothesis_to_run(
            self.next_hyp_queued,
            run_id=self.current.run_id,
            iteration_id=self.current.iteration_id,
            packet_id=self.current_packet.packet_id,
        )
        self.target_cats = list(
            getattr(self.hyp, "target_categories", [])
            or getattr(self.current_packet, "target_categories", [])
            or []
        )
        self.target_kws = list(
            getattr(self.hyp, "target_field_keywords", [])
            or getattr(self.current_packet, "target_field_keywords", [])
            or []
        )
        self.target_descs = list(
            getattr(self.hyp, "target_field_descriptions", [])
            or getattr(self.hyp, "target_data_descriptions", [])
            or getattr(self.current_packet, "target_field_descriptions", [])
            or getattr(self.current_packet, "target_data_descriptions", [])
            or []
        )
        if not self.target_descs:
            if getattr(self.hyp, "mechanism", None):
                self.target_descs = [str(self.hyp.mechanism)[:256]]
            elif getattr(self.hyp, "statement", None):
                self.target_descs = [str(self.hyp.statement)[:256]]
        self.updated_packet = self.current_packet.model_copy(
            update={
                "hypothesis": self.hyp.statement[:8192],
                "mechanism": self.hyp.mechanism,
                "expected_direction": self.hyp.expected_direction,
                "horizon": self.hyp.horizon,
                "conditioning": list(self.hyp.conditioning)[:64],
                "falsification_criteria": list(self.hyp.falsification_criteria),
                "hypothesis_id": self.hyp.hypothesis_id,
                "lineage_id": self.hyp.lineage_id or self.hyp.hypothesis_id,
                "context_snapshot_hash": self.hyp.context_snapshot_hash
                or getattr(self.current_packet, "context_snapshot_hash", None),
                "target_categories": self.target_cats[:16],
                "target_field_keywords": self.target_kws[:32],
                "target_data_descriptions": self.target_descs[:16],
                "target_field_descriptions": self.target_descs[:16],
                "supporting_claim_ids": list(self.hyp.supporting_claim_ids),
                "target_intents": list(self.hyp.target_intents)[:8],
                "card_hash": None,
            }
        )
        if self.hyp.rationale or self.hyp.statement:
            self.synced_claim_text = f"Economic Rationale: {self.hyp.rationale or self.hyp.mechanism or self.hyp.statement}"
            self.has_claim_match = any(
                self.synced_claim_text[:40].lower() in getattr(c, "text", "").lower()
                for c in (self.current_packet.claims or [])
            )
            if not self.has_claim_match:
                from datetime import datetime, timezone
                from uuid import uuid4

                self.new_claim = ResearchClaim(
                    claim_id=f"clm-{uuid4().hex[:8]}",
                    text=self.synced_claim_text,
                    source_ids=[f"synthetic://hypothesis/{self.hyp.hypothesis_id}"],
                    as_of=datetime.now(timezone.utc),
                    leakage_checked=True,
                )
                self.updated_packet = self.updated_packet.model_copy(
                    update={
                        "claims": [self.new_claim],
                        "supporting_claim_ids": [self.new_claim.claim_id],
                    }
                )
                self.hyp = self.hyp.model_copy(
                    update={"supporting_claim_ids": [self.new_claim.claim_id]}
                )
        self.hyp = self.hyp.model_copy(update={"card_hash": None})

    def _build_queued_card(self) -> None:
        """Build and validate the canonical card for the queued hypothesis."""
        self.target_univ, self.target_reg = _target_scope(self.current)
        self.goal = self.current.research_goal or ResearchGoal(
            goal_id=f"goal-{self.current.run_id}",
            description=f"Autonomous research for '{self.current.research_topic}'",
            target_universe=self.target_univ,
            target_region=self.target_reg,
        )

        self.card = CanonicalHypothesisCard.from_hypothesis(
            self.hyp,
            packet=self.updated_packet,
            goal=self.goal,
            target_region=self.target_reg,
            target_universe=self.target_univ,
            target_delay=self.current.simulation_settings.get("delay", "1"),
        )
        if self.current.catalog and self.card.required_intents:
            self.reconciled_form = _reconcile_formulation_intents(
                HypothesisFormulation(
                    title=self.card.statement[:64],
                    statement=self.card.statement,
                    rationale=self.card.economic_mechanism,
                    expected_direction=str(self.card.expected_direction),
                    holding_horizon_days=self.card.holding_horizon_days,
                    target_proxies=self.card.allowed_proxy_intents,
                    target_intents=self.card.required_intents,
                ),
                self.current.catalog,
            )
            self.card = self.card.model_copy(
                update={"required_intents": self.reconciled_form.target_intents[:4]}
            )
        self.card = _enforce_hypothesis_intent_feasibility(
            self.card, self.current.catalog
        )
        self.source_result = ResearchSourceGate().evaluate(
            self.card,
            self.updated_packet,
            target_universe=self.target_univ,
        )
        self.card = set_card_transferability(self.card, self.source_result)
        self.parity = validate_card_parity(
            self.card,
            structured_hypothesis=self.hyp,
            packet=self.updated_packet,
        )
        self.updated_packet = self.updated_packet.model_copy(
            update={"card_hash": self.card.card_hash}
        )
        self.hyp = self.hyp.model_copy(update={"card_hash": self.card.card_hash})

    def _emit_queued_hypothesis_accepted(self) -> GraphState | None:
        """Emit HYPOTHESIS_ACCEPTED for the queued hypothesis."""
        self.existing_hyps = [
            *[
                h
                for h in self.current.hypotheses
                if h.hypothesis_id != self.hyp.hypothesis_id
            ],
            self.hyp,
        ]
        self.effective_mode = pipeline_mode_for_run(
            self.current.run_id, self.current.pipeline_v2_mode
        )

        if isinstance(self.current.research_memory, ResearchMemory):
            self.memory_payload = self.current.research_memory.model_dump(mode="json")
        elif isinstance(self.current.research_memory, dict):
            self.memory_payload = dict(self.current.research_memory)
        else:
            self.memory_payload = {}

        self.updated_contract = _sync_allocation_contract_with_hypothesis(
            self.current.allocation_contract,
            self.hyp,
            self.updated_packet,
            catalog=self.current.catalog,
        )
        self.output = _with_event(
            self.current,
            "hypothesis_agent",
            "HYPOTHESIS_ACCEPTED",
            hypothesis=self.hyp.statement,
            hypothesis_id=self.hyp.hypothesis_id,
            hypothesis_status=self.hyp.status.value,
            contract_complete=self.hyp.has_falsifiable_contract,
            evidence_eligible=(
                self.hyp.status == HypothesisStatus.ACTIVE
                and self.hyp.has_falsifiable_contract
            ),
            card_hash=self.card.card_hash,
            transferability_status=self.card.transferability_status.value,
            card_parity=self.parity.passed,
            pipeline_v2_mode=self.effective_mode.value,
            from_hypothesis_queue=True,
            queue_remaining=len(self.remaining_queue),
        )
        self.output.update(
            {
                "research_packet": self.updated_packet.model_dump(mode="json"),
                "current_hypothesis": self.hyp.model_dump(mode="json"),
                "hypothesis_card": self.card.model_dump(mode="json"),
                "pipeline_v2_mode": self.effective_mode.value,
                "allocation_contract": self.updated_contract,
                "hypotheses": [h.model_dump(mode="json") for h in self.existing_hyps],
                "hypothesis_queue": self.remaining_queue,
                "research_decision": cast(Any, None),
                "research_memory": self.memory_payload,
                "reflection_directives": [],
                "diagnostic_culprits": [],
                "failure_context": (
                    self.current.failure_context.model_dump(mode="json")
                    if self.current.failure_context is not None
                    else None
                ),
                "excluded_field_names": [],
                "quarantined_fields": [],
            }
        )
        if (
            self.current.workflow_mode == "autonomous"
            and self.current.adapter_mode == "direct_api"
        ):
            self.pending_key = hashlib.sha256(
                f"{self.current.run_id}:{self.current.iteration_id}:{self.hyp.hypothesis_id}".encode()
            ).hexdigest()[:12]
            self.pending_candidate = AlphaCandidate(
                candidate_id=f"candidate-pending-{self.pending_key}",
                expression="PENDING_GENERATION",
                fingerprint=f"pending-{self.pending_key}",
                hypothesis_id=self.hyp.hypothesis_id,
                card_hash=self.card.card_hash,
                plan_id=None,
            )
            self.output.update(
                {
                    "candidate": self.pending_candidate.model_dump(mode="json"),
                    "candidate_id": self.pending_candidate.candidate_id,
                    "candidate_queue": [],
                    "candidate_batch": [],
                    "simulation": cast(Any, None),
                    "simulation_batch": [],
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "current_experiment": cast(Any, None),
                    "next_candidate_queued": False,
                }
            )
        return self.output

    def _derive_packet_hypothesis(self) -> None:
        """Create a ResearchHypothesis from the packet when the LLM gave none."""
        self.statement = self.current_packet.hypothesis
        self.hyp_id = f"hyp-{hashlib.sha256(self.statement.encode()).hexdigest()[:12]}"
        self.raw_fallback_intents = list(
            self.current_packet.target_intents or self.current_packet.conditioning
        )
        if not self.raw_fallback_intents:
            self.raw_fallback_intents = list(
                getattr(self.current_packet, "target_field_keywords", []) or []
            )
        self.fallback_intents = _fallback_intents_for_packet(
            self.current.catalog,
            self.raw_fallback_intents,
        )
        self.fallback_claim = _fallback_packet_claim(self.current_packet)
        self.claim_ids_set = {claim.claim_id for claim in self.current_packet.claims}
        self.fallback_claim_ids = [
            claim_id
            for claim_id in self.current_packet.supporting_claim_ids
            if claim_id in self.claim_ids_set
        ] or [self.fallback_claim.claim_id]
        self.target_cats = list(
            getattr(self.current_packet, "target_categories", []) or []
        )
        self.target_kws = list(
            getattr(self.current_packet, "target_field_keywords", []) or []
        )
        if self.valid_catalog_categories:
            self.target_cats = _retain_supported_target_categories(
                self.target_cats, self.valid_catalog_categories
            )
        self.hyp = ResearchHypothesis(
            hypothesis_id=self.hyp_id,
            packet_id=self.current_packet.packet_id,
            goal_id=self.goal.goal_id,
            title=self.statement[:60],
            statement=self.statement,
            status=(
                HypothesisStatus.ACTIVE
                if self.current_packet.has_falsifiable_contract
                and self.current_packet.sufficient_for_promotion
                and self.llm_formulation_succeeded
                else HypothesisStatus.EXPLORATION_ONLY
            ),
            mechanism=self.current_packet.mechanism,
            expected_direction=self.current_packet.expected_direction,
            horizon=self.current_packet.horizon,
            conditioning=list(self.current_packet.conditioning),
            falsification_criteria=list(self.current_packet.falsification_criteria),
            provenance_refs=list(self.current_packet.provenance_refs),
            target_categories=self.target_cats,
            target_field_keywords=self.target_kws,
            supporting_claim_ids=self.fallback_claim_ids,
            target_intents=self.fallback_intents,
            lineage_id=self.hyp_id,
            context_snapshot_hash=self.hypothesis_context_hash,
            tags=["initial_hypothesis"],
        )
        if self.allocation_contract:
            self.hyp = _align_hypothesis_to_allocation(
                self.hyp,
                catalog=self.current.catalog,
                allocation=self.allocation_contract,
            )
            self.target_cats = list(self.hyp.target_categories)
            self.target_kws = list(self.hyp.target_field_keywords)
            self.fallback_intents = list(self.hyp.target_intents)
        self.updated_packet = self.current_packet.model_copy(
            update={
                "target_categories": self.target_cats[:16],
                "target_field_keywords": self.target_kws[:32],
                "supporting_claim_ids": self.fallback_claim_ids,
                "target_intents": self.fallback_intents,
            }
        )
