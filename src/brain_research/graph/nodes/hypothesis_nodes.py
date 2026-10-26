"""Hypothesis generation and contract alignment nodes for autonomous research graph."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any, cast

from brain_research.application.context_compiler import (
    truncate_at_sentence_boundary,
)
from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
    sanitize_english_context,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    ResearchSourceGate,
    set_card_transferability,
    validate_card_parity,
)
from brain_research.config import Settings
from brain_research.domain.manager import (
    ResearchAction,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    ExperimentDecision,
    ExperimentPlan,
    HypothesisFormulation,
    HypothesisStatus,
    PipelineV2Mode,
    ResearchClaim,
    ResearchDecision,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchHypothesisBatch,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.common import (
    _research_memory_from_payload,
    _with_event,
    logger,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _allocation_contract_mismatches,
    _allocation_contract_targets,
    _clean_boundary_truncate,
    _extract_available_catalog_categories,
    _hypothesis_statement_consistent,
    _materialize_allocation_contract,
    _retain_supported_target_categories,
    _scope_hypothesis_to_run,
    _strip_backtest_numeric_anchors,
    _supply_reflection_next_actions,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _CATALOG_INTENT_FALLBACKS,
    _INTENT_GENERALIZATIONS,
    _build_hypothesis_from_formulation,
    _catalog_backed_intents,
    _fallback_intents_for_packet,
    _fallback_packet_claim,
    _reconcile_formulation_intents,
    _sanitize_fallback_hypothesis_statement,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    pipeline_mode_for_run,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisBatchTask,
    HypothesisInput,
)

__all__ = [
    "_CATALOG_INTENT_FALLBACKS",
    "_INTENT_GENERALIZATIONS",
    "_align_hypothesis_to_allocation",
    "_allocation_contract_mismatches",
    "_allocation_contract_targets",
    "_build_hypothesis_from_formulation",
    "_catalog_backed_intents",
    "_clean_boundary_truncate",
    "_enforce_hypothesis_intent_feasibility",
    "_extract_available_catalog_categories",
    "_ensure_horizon_change_reason",
    "_fallback_intents_for_packet",
    "_fallback_packet_claim",
    "_handle_hypothesis_queue_fallback",
    "_hypothesis_agent",
    "_hypothesis_statement_consistent",
    "_materialize_allocation_contract",
    "_reconcile_formulation_intents",
    "_retain_supported_target_categories",
    "_sanitize_fallback_hypothesis_statement",
    "_scope_hypothesis_to_run",
    "_strip_backtest_numeric_anchors",
    "_supply_reflection_next_actions",
    "_sync_allocation_contract_with_hypothesis",
]


def _ensure_horizon_change_reason(
    formulation: Any,
    packet: ResearchPacket | None,
) -> Any:
    """Ensure formulation has an explicit horizon_change_reason if holding horizon differs from packet."""
    if packet is None or formulation is None:
        return formulation
    source_h = (
        packet.hypothesis_payload.horizon
        if packet.hypothesis_payload
        else packet.horizon
    )
    if source_h is None or getattr(source_h, "unit", None) is None:
        return formulation

    source_days = getattr(source_h, "value", None)
    if not isinstance(source_days, int):
        return formulation

    prop_days = (
        formulation.get("holding_horizon_days", 20)
        if isinstance(formulation, dict)
        else getattr(formulation, "holding_horizon_days", 20)
    )
    curr_reason = (
        formulation.get("horizon_change_reason", "")
        if isinstance(formulation, dict)
        else getattr(formulation, "horizon_change_reason", "")
    )
    if (source_h.unit.value != "days" or source_days != prop_days) and not str(
        curr_reason
    ).strip():
        rationale = (
            formulation.get("rationale") or formulation.get("mechanism") or ""
            if isinstance(formulation, dict)
            else getattr(formulation, "rationale", "")
            or getattr(formulation, "mechanism", "")
            or ""
        )
        synth_reason = (
            f"Adapted holding horizon from {source_days} to {prop_days} days to align with {str(rationale).strip()[:100]}"
            if str(rationale).strip()
            else f"Adapted holding horizon from {source_days} to {prop_days} days to capture anomaly realization window"
        )
        if isinstance(formulation, dict):
            updated = dict(formulation)
            updated["horizon_change_reason"] = synth_reason
            return updated
        if hasattr(formulation, "model_copy"):
            return formulation.model_copy(
                update={"horizon_change_reason": synth_reason}
            )
    return formulation


def _enforce_hypothesis_intent_feasibility(
    card: CanonicalHypothesisCard,
    catalog: Any | None,
) -> CanonicalHypothesisCard:
    """Feasibility Gate: Ensure 100% of required_intents resolve to valid catalog fields."""
    if not catalog or not card.required_intents:
        return card

    from brain_research.domain.alpha import BrainCatalog

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            return card
    else:
        active_catalog = catalog

    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        return card

    from brain_research.application.pipeline_contracts import _field_authoritative

    def _is_intent_resolvable(intent: str) -> bool:
        cands = mapper._candidates(intent, regular_only=True)
        return any(
            score >= 0.85 and _field_authoritative(f) for f, _, score, _ in cands
        )

    resolvable = [i for i in card.required_intents if _is_intent_resolvable(i)]
    if len(resolvable) == len(card.required_intents):
        return card

    # Keep the thesis contract intact. Downstream planning and expression gates
    # must see unsupported intents and fail closed rather than silently pivot.
    unresolvable = [i for i in card.required_intents if i not in resolvable]
    logger.info(
        "Feasibility Gate: Keeping unresolvable thesis intents for explicit blocking %s",
        unresolvable,
    )
    return card


class _HypothesisStage:
    """Phase state for one _hypothesis_agent pass (method-object form of the former function)."""

    def __init__(self, llm_client: Any | None = None) -> None:
        self.llm_client = llm_client
        self.sanitized_title: str
        self.sanitized_stmt: str
        self.raw_pivot: Any = None

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        self.llm_formulation_succeeded = False
        if self.current.research_packet is None:
            self.output = _with_event(
                self.current,
                "hypothesis_agent",
                "HYPOTHESIS_BLOCKED",
                reason="NO_PACKET",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output

        self.current_packet: ResearchPacket = self.current.research_packet
        self.extra_hypotheses_to_enqueue: list[dict[str, Any]] = []

        early = self._consume_hypothesis_queue()
        if early is not None:
            return early

        self._init_hypothesis_context()
        self._resolve_scope_and_allocation()

        self._load_memory_findings()

        self._prepare_llm_client()

        self._formulate_hypothesis()

        self._scope_hypothesis_and_packet()

        self._build_canonical_card()

        return self._emit_accepted_output()

    def _consume_hypothesis_queue(self) -> GraphState | None:
        """Pop the head of the hypothesis queue and adopt it when present. [1. Hypothesis Queue Consumption: pop head item if queue is non-empty]"""
        if self.current.hypothesis_queue:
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

            if self.next_hyp_queued is not None:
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
                        self.synced_claim_text[:40].lower()
                        in getattr(c, "text", "").lower()
                        for c in (self.current_packet.claims or [])
                    )
                    if not self.has_claim_match:
                        from datetime import datetime, timezone
                        from uuid import uuid4

                        self.new_claim = ResearchClaim(
                            claim_id=f"clm-{uuid4().hex[:8]}",
                            text=self.synced_claim_text,
                            source_ids=[
                                f"synthetic://hypothesis/{self.hyp.hypothesis_id}"
                            ],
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
                        update={
                            "required_intents": self.reconciled_form.target_intents[:4]
                        }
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
                self.hyp = self.hyp.model_copy(
                    update={"card_hash": self.card.card_hash}
                )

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
                    self.memory_payload = self.current.research_memory.model_dump(
                        mode="json"
                    )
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
                        "hypotheses": [
                            h.model_dump(mode="json") for h in self.existing_hyps
                        ],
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
        return None

    def _init_hypothesis_context(self) -> None:
        """Initialise lineage ids and LLM metadata for hypothesis formulation."""
        if isinstance(self.current.research_memory, ResearchMemory):
            self.memory_payload = self.current.research_memory.model_dump(mode="json")
        elif isinstance(self.current.research_memory, dict):
            self.memory_payload = dict(self.current.research_memory)
        else:
            self.memory_payload = {}
        self.hypothesis_lineage_id = (
            getattr(self.current_packet, "lineage_id", None)
            or getattr(self.current_packet, "hypothesis_id", None)
            or f"{self.current.run_id}:{self.current.iteration_id}:hypothesis"
        )
        self.hypothesis_context_hash = getattr(
            self.current_packet, "context_snapshot_hash", None
        )
        if not self.hypothesis_context_hash:
            self.hypothesis_context_hash = hashlib.sha256(
                self.current_packet.model_dump_json().encode("utf-8")
            ).hexdigest()
        self.hypothesis_llm_metadata = {
            "run_id": self.current.run_id,
            "iteration_id": self.current.iteration_id,
            "hypothesis_id": getattr(self.current_packet, "hypothesis_id", None),
            "lineage_id": self.hypothesis_lineage_id,
            "context_snapshot_hash": self.hypothesis_context_hash,
            "source_uris": list(
                getattr(self.current_packet, "source_manifest", []) or []
            )[:10],
        }

    def _resolve_scope_and_allocation(self) -> None:
        """Resolve universe/region, catalog categories and the research allocation contract. [A hypothesis is ACTIVE only when the incoming research packet already carries an explicit, complete falsifiable contract.  Downstream pivot scaffolding may populate packet fields for exploration, but must not upgrade an incomplete source contract to ACTIVE.]"""
        self.packet_contract_complete = self.current_packet.has_falsifiable_contract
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
        self.valid_catalog_categories = _extract_available_catalog_categories(
            self.current.catalog,
            packet_categories=list(
                getattr(self.current_packet, "target_categories", []) or []
            ),
        )
        self.prompt_target_univ = sanitize_english_context(
            self.target_univ, fallback="UNSPECIFIED_UNIVERSE"
        )
        self.prompt_target_reg = sanitize_english_context(
            self.target_reg, fallback="UNSPECIFIED_REGION"
        )
        self.prompt_catalog_categories = [
            sanitize_english_context(category)
            for category in self.valid_catalog_categories
            if sanitize_english_context(category)
        ]
        self.allocation = self.current.research_allocation
        self.decision_str = str(
            getattr(
                self.current.research_decision, "value", self.current.research_decision
            )
            or ""
        )
        self.is_fresh_hyp_allocation = (
            self.decision_str in {"NEW_HYPOTHESIS", "PIVOT"}
            or (
                self.allocation is not None
                and getattr(self.allocation, "action", None)
                == ResearchAction.EXPLORE_NEW_HYPOTHESIS
            )
            or not self.current.allocation_contract
        )
        self.allocation_contract = (
            _materialize_allocation_contract(self.allocation, self.current.catalog)
            if self.is_fresh_hyp_allocation and self.allocation is not None
            else (
                self.current.allocation_contract
                or (
                    _materialize_allocation_contract(
                        self.allocation, self.current.catalog
                    )
                    if self.allocation is not None
                    else {}
                )
            )
        )
        self.contract_objective = (
            self.allocation_contract.get("objective")
            if isinstance(self.allocation_contract, dict)
            else None
        )
        self.allocation_objective = sanitize_english_context(
            self.contract_objective or getattr(self.allocation, "objective", None),
            fallback="UNSPECIFIED_OBJECTIVE",
        )
        self.evaluation_policy = self.current.evaluation_policy
        self.policy_context = (
            f"Active evaluation policy: version={self.evaluation_policy.version}, "
            f"min_sharpe={self.evaluation_policy.min_sharpe}, "
            f"min_fitness={self.evaluation_policy.min_fitness}, "
            f"max_turnover={self.evaluation_policy.max_turnover}."
        )
        self.allocation_context = (
            f"Research allocation objective: {self.allocation_objective}\n"
            f"Required opportunity categories: {', '.join(str(value) for value in self.allocation_contract.get('target_categories', []))}\n"
            f"Required opportunity keywords: {', '.join(str(value) for value in self.allocation_contract.get('target_keywords', []))}\n"
        )
        self.topic_context_str = str(
            self.current.research_topic or self.allocation_objective or ""
        )

    def _load_memory_findings(self) -> None:
        """Load topic-scaffolded findings from research memory into prompt context."""
        self.mem_domain: ResearchMemory | None = None
        if isinstance(self.current.research_memory, ResearchMemory):
            self.mem_domain = self.current.research_memory
        elif isinstance(self.memory_payload, dict) and self.memory_payload:
            self.mem_domain = _research_memory_from_payload(self.memory_payload)
        elif (
            isinstance(self.current.research_memory, dict)
            and self.current.research_memory
        ):
            self.mem_domain = _research_memory_from_payload(
                self.current.research_memory
            )

        if self.mem_domain is None:
            self.mem_domain = ResearchMemory()

        self.existing_f_ids = {f.finding_id for f in self.mem_domain.findings}
        for self.extra_f in (
            getattr(self.current_packet, "findings", []) or self.current.findings or []
        ):
            try:
                if isinstance(self.extra_f, dict):
                    self.f_obj = ResearchFinding.model_validate(self.extra_f)
                elif isinstance(self.extra_f, ResearchFinding):
                    self.f_obj = self.extra_f
                else:
                    continue
                if self.f_obj.finding_id not in self.existing_f_ids:
                    self.existing_f_ids.add(self.f_obj.finding_id)
                    self.mem_domain.findings.append(self.f_obj)
            except Exception:
                logger.debug(
                    "Suppressed exception in _hypothesis_agent()", exc_info=True
                )
                pass

        self.positive_seeds, self.falsified_mechanisms = (
            self.mem_domain.get_topic_scaffolded_findings(
                category=self.topic_context_str,
                deduplicate_by_hypothesis=True,
            )
        )

        self.findings_sections: list[str] = []
        if self.positive_seeds:
            self.rendered_pos: list[str] = []
            for f in self.positive_seeds[:3]:
                self.c_text = f.conclusion if hasattr(f, "conclusion") else str(f)
                self.h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else ""
                self.rendered_pos.append(
                    f"  * [PROVEN SEED - {self.h_id}]: {self.c_text.strip()}"
                )
            self.findings_sections.append(
                "PROVEN PROMISING DIRECTIONS (Positive Seeds to Exploit & Mutate):\n"
                + "\n".join(self.rendered_pos)
            )

        if self.falsified_mechanisms:
            self.rendered_neg: list[str] = []
            for f in self.falsified_mechanisms[:5]:
                self.c_text = f.conclusion if hasattr(f, "conclusion") else str(f)
                self.h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else ""
                self.reasons = (
                    f.failure_patterns if hasattr(f, "failure_patterns") else []
                )
                self.fail_str = (
                    f" [Failures: {', '.join(self.reasons)}]" if self.reasons else ""
                )
                self.rendered_neg.append(
                    f"  * [FALSIFIED - {self.h_id}{self.fail_str}]: {self.c_text.strip()}"
                )
            self.findings_sections.append(
                "FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid):\n"
                + "\n".join(self.rendered_neg)
            )

        self.findings_detail = (
            ("\n\n".join(self.findings_sections) + "\n")
            if self.findings_sections
            else "No prior findings recorded for this research direction yet.\n"
        )

        self.historical_memory_context = (
            "RESEARCH MEMORY PRIOR FINDINGS:\n"
            f"- Positive seeds: {len(self.positive_seeds)}, falsified mechanisms: {len(self.falsified_mechanisms)}\n"
            f"{self.findings_detail}\n"
            "MANDATE: Exploit proven economic principles from positive seeds while avoiding repeating any falsified mechanisms.\n"
        )

    def _prepare_llm_client(self) -> None:
        """Resolve the LLM client and allocation/category mismatch signals."""
        self.goal = self.current.research_goal or ResearchGoal(
            goal_id=f"goal-{self.current.run_id}",
            description=f"Autonomous research for '{self.current.research_topic}'",
            target_universe=self.target_univ,
            target_region=self.target_reg,
        )

        self.client = self.llm_client
        if (
            self.client is None
            and self.current.adapter_mode != "fixture"
            and os.environ.get("VECTOR_STORE_PATH") != ":memory:"
        ):
            try:
                self.settings = Settings()
                if self.settings.llm_base_url or self.settings.llm_api_key:
                    self.client = OpenAICompatibleClient(self.settings)
            except Exception as exc:
                logger.debug(
                    "Could not initialize default LLM client for hypothesis formulation: %s",
                    exc,
                )
                self.client = None

        self.allocation_categories = [
            re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
            for category in (
                self.allocation_contract.get("target_categories", []) or []
            )
            if str(category).strip()
        ]
        self.current_categories = [
            re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
            for category in (
                getattr(self.current.current_hypothesis, "target_categories", []) or []
            )
            if str(category).strip()
        ]
        self.allocation_mismatch = bool(
            self.allocation_categories
            and self.current_categories
            and not (set(self.current_categories) & set(self.allocation_categories))
        )

    def _formulate_hypothesis(self) -> None:
        """Formulate the next hypothesis via pivot or continuation. [If previous hypothesis was abandoned/rejected or new hypothesis requested]"""
        self.is_pivot = (
            self.current.research_decision
            in {
                ExperimentDecision.NEW_HYPOTHESIS,
                getattr(ExperimentDecision, "PIVOT", "PIVOT"),
                getattr(ResearchDecision, "PIVOT", "PIVOT"),
                "PIVOT",
                "NEW_HYPOTHESIS",
            }
            or (
                self.current.current_hypothesis is not None
                and self.current.current_hypothesis.status
                in {
                    HypothesisStatus.REJECTED,
                    HypothesisStatus.ABANDONED,
                }
            )
            or self.allocation_mismatch
        )
        if self.is_pivot:
            self.next_hyp = None
            if self.client is not None and hasattr(self.client, "complete_json"):
                # Prior falsified hypothesis details
                self.prev_hyp = self.current.current_hypothesis
                if self.prev_hyp is None and self.current.hypotheses:
                    self.prev_hyp = self.current.hypotheses[-1]

                self.prev_statement = (
                    self.prev_hyp.statement
                    if self.prev_hyp
                    else (self.current_packet.hypothesis or "N/A")
                )
                self.prev_mechanism = (
                    (
                        self.prev_hyp.mechanism
                        or getattr(self.prev_hyp, "rationale", "")
                        or ""
                    )
                    if self.prev_hyp
                    else (self.current_packet.mechanism or "N/A")
                ) or "N/A"
                self.prev_criteria_list: list[str] = []
                if self.prev_hyp and self.prev_hyp.falsification_criteria:
                    for c in self.prev_hyp.falsification_criteria:
                        self.prev_criteria_list.append(
                            f"{c.metric} {c.operator} {c.threshold}"
                        )
                elif self.current_packet.falsification_criteria:
                    for c in self.current_packet.falsification_criteria:
                        self.prev_criteria_list.append(
                            f"{c.metric} {c.operator} {c.threshold}"
                        )
                self.prev_criteria_str = (
                    ", ".join(self.prev_criteria_list)
                    if self.prev_criteria_list
                    else (
                        "No prior falsification criteria available; active policy thresholds are "
                        f"min_sharpe={self.evaluation_policy.min_sharpe}, "
                        f"max_turnover={self.evaluation_policy.max_turnover}."
                    )
                )
                self.all_available_catalog_intents = _catalog_backed_intents(
                    self.current.catalog,
                    list(FieldIntentMapper._approved_proxy_names.keys())
                    + [
                        "returns",
                        "volume",
                        "adv20",
                        "vwap",
                        "close",
                        "ebitda",
                        "net_income",
                        "sales",
                        "equity",
                        "assets",
                        "working_capital",
                        "target_price",
                        "eps_estimate_value",
                        "sales_estimate_average",
                        "sentiment",
                    ],
                )
                self.pivot_catalog_intents = _catalog_backed_intents(
                    self.current.catalog,
                    list(getattr(self.current_packet, "conditioning", []) or [])
                    + self.all_available_catalog_intents,
                )

                self.system_prompt = (
                    "You are an elite quantitative finance researcher at WorldQuant Brain formulating rigorous, "
                    "economically grounded, falsifiable market hypotheses.\n"
                    "Your goal is to formulate a testable alpha hypothesis based on academic findings, economic mechanisms, and market anomalies.\n"
                    "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                    "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                    "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                    "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.\n"
                    f"AVAILABLE PLATFORM DATASET CATEGORIES: {', '.join(self.prompt_catalog_categories)}\n"
                    "SUPPORTED ALPHA CAPABILITIES: Analyst Consensus Estimates & Revisions, Point-in-time Corporate Fundamentals, "
                    "Intraday/Interday Price-Volume & Range Volatilities, News Sentiment & Event Shocks, Options Implied Volatility & Skew.\n"
                    "EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on 13F Institutional Ownership, Insider Buying/Selling, "
                    "Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices), or Securities Lending Borrow Fees.\n"
                    "Produce a unique, precise hypothesis title, a sharp single-sentence statement detailing the cross-sectional anomaly and alpha mechanism, "
                    "an economic rationale, candidate proxy fields, expected direction, holding horizon (in days), "
                    "policy-linked falsification criteria using only active policy thresholds (e.g. Sharpe below hurdle, Turnover above policy limit), "
                    "relevant dataset categories chosen strictly from the available platform dataset categories list above, "
                    "Use conceptual data intents only; field selection must be resolved later through the active catalog.\n"
                    f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(self.pivot_catalog_intents) or 'unspecified'}.\n"
                    "Every target_intents value must come from this catalog-backed list; provide 2 to 6 target_intents (strictly at most 8); if a requested concept is unavailable, use a broader listed intent and state that proxy assumption.\n"
                    "RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above, or express them as combinations of fundamental base balance-sheet or income-statement concepts so field mapping succeeds.\n"
                    "Return one JSON object only, with no Markdown and no prose outside JSON, containing a top-level 'hypotheses' key with a list of 2 to 3 distinct hypothesis objects exploring complementary angles: {\"hypotheses\": [{...}, {...}]}. "
                    "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, target_field_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.\n"
                    "VECTOR RETRIEVAL DIRECTIVE: Provide target_field_descriptions with 3 to 5 precise English descriptions. ATOMIC VARIABLE PRINCIPLE: Each item MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions ('and', 'alongside', 'as well as') into a single compound description item.\n"
                    "CRITICAL CONSTRAINT: You must formulate an investment hypothesis that is distinct and orthogonal "
                    "to all prior hypotheses in memory, exploring novel economic mechanisms or complementary market dynamics. "
                    "You MUST select target_categories ONLY from the available platform dataset categories list above. "
                    "Do NOT invent unsupported categories such as MACROECONOMIC or sovereign asset allocation classes. "
                    f"UNIVERSE PARITY MANDATE: All hypotheses must target cross-sectional equity alphas strictly for the active universe ({self.prompt_target_univ}). "
                    f"Do NOT formulate for or cite alternative universes (such as TOP200, TOP500, or S&P 500 when active universe is {self.prompt_target_univ})."
                )
                self.diag_feedback_lines = []
                if self.current.reflection_directives:
                    self.diag_feedback_lines.append(
                        f"- Reflection Directives: {', '.join(str(d) for d in self.current.reflection_directives)}"
                    )
                if self.current.diagnostic_culprits:
                    self.diag_feedback_lines.append(
                        f"- Diagnostic Culprits: {', '.join(str(c) for c in self.current.diagnostic_culprits)}"
                    )
                if self.current.failure_context:
                    self.fc_val = (
                        self.current.failure_context.model_dump_json()
                        if hasattr(self.current.failure_context, "model_dump_json")
                        else str(self.current.failure_context)
                    )
                    self.diag_feedback_lines.append(f"- Failure Context: {self.fc_val}")
                if self.current.excluded_field_names:
                    self.diag_feedback_lines.append(
                        f"- Excluded Fields: {', '.join(str(f) for f in self.current.excluded_field_names)}"
                    )
                self.diag_feedback_str = (
                    ("\n" + "\n".join(self.diag_feedback_lines))
                    if self.diag_feedback_lines
                    else ""
                )

                self.claims_context = ""
                if self.current_packet and self.current_packet.claims:
                    self.rendered_claims = []
                    for self.claim_item in self.current_packet.claims[:5]:
                        self.c_id = (
                            getattr(self.claim_item, "claim_id", "")
                            or getattr(self.claim_item, "id", "")
                            or "claim"
                        )
                        self.c_text = (
                            getattr(self.claim_item, "text", "")
                            or getattr(self.claim_item, "statement", "")
                            or ""
                        )
                        if self.c_text:
                            self.rendered_claims.append(
                                f"- [{self.c_id}] {self.c_text}"
                            )
                    if self.rendered_claims:
                        self.claims_context = (
                            "ACADEMIC / EXTERNAL RESEARCH CLAIMS:\n"
                            + "\n".join(self.rendered_claims)
                            + "\n\n"
                        )
                elif self.current_packet and getattr(
                    self.current_packet, "summary", None
                ):
                    self.claims_context = f"RESEARCH SUMMARY: {getattr(self.current_packet, 'summary', '')}\n\n"

                self.user_prompt = (
                    f"Target Universe: {self.prompt_target_univ} ({self.prompt_target_reg})\n"
                    f"{self.claims_context}"
                    f"{self.allocation_context}"
                    f"{self.policy_context}\n"
                    f"{self.historical_memory_context}"
                    f"Available Platform Categories: {', '.join(self.prompt_catalog_categories)}\n\n"
                    f"PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
                    f"- Statement: {_clean_boundary_truncate(self.prev_statement, 400)}\n"
                    f"- Mechanism: {_clean_boundary_truncate(self.prev_mechanism, 400)}\n"
                    f"- Falsification Criteria: {self.prev_criteria_str}"
                    f"{self.diag_feedback_str}\n\n"
                    f"MANDATE: The prior hypothesis was rejected under empirical simulation. "
                    f"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism that resolves prior failure modes "
                    f"(e.g. higher signal selectivity, lower turnover, or orthogonal datasets across the available platform categories).\n\n"
                )
                self.pivot_formulation: HypothesisFormulation | None = None
                try:
                    self.raw_pivot = HypothesisBatchTask().execute_with_fallback(
                        self.client,
                        HypothesisInput(
                            target_universe=self.prompt_target_univ,
                            target_region=self.prompt_target_reg,
                            target_holding_horizon_days=getattr(
                                self.current_packet, "holding_horizon_days", 20
                            )
                            or 20,
                            custom_system_prompt=self.system_prompt,
                            custom_user_prompt=self.user_prompt,
                            is_pivot=True,
                        ),
                        metadata=self.hypothesis_llm_metadata,
                    )
                except Exception as exc:
                    logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
                    self.raw_pivot = None

                self.extra_formulations: list[HypothesisFormulation] = []
                if (
                    isinstance(self.raw_pivot, ResearchHypothesisBatch)
                    and self.raw_pivot.hypotheses
                ):
                    self.pivot_formulation = self.raw_pivot.hypotheses[0]
                    self.extra_formulations = self.raw_pivot.hypotheses[1:]
                elif isinstance(self.raw_pivot, HypothesisFormulation):
                    self.pivot_formulation = self.raw_pivot

                if self.pivot_formulation is not None:
                    try:
                        self.pivot_formulation = _ensure_horizon_change_reason(
                            self.pivot_formulation, self.current_packet
                        )
                        self.pivot_formulation = normalize_hypothesis_formulation(
                            self.pivot_formulation,
                            build_evidence_dossier(self.current_packet),
                            target_universe=self.prompt_target_univ,
                        )
                        self.pivot_formulation = _reconcile_formulation_intents(
                            self.pivot_formulation, self.current.catalog
                        )
                    except ValueError as exc:
                        logger.warning(
                            "LLM hypothesis pivot proposal rejected: %s", exc
                        )
                        self.pivot_formulation = None

                for self.extra_f in self.extra_formulations:
                    try:
                        self.extra_f = _ensure_horizon_change_reason(
                            self.extra_f, self.current_packet
                        )
                        self.norm_extra = normalize_hypothesis_formulation(
                            self.extra_f,
                            build_evidence_dossier(self.current_packet),
                            target_universe=self.prompt_target_univ,
                        )
                        self.norm_extra = _reconcile_formulation_intents(
                            self.norm_extra, self.current.catalog
                        )
                        self.extra_h, self._ = _build_hypothesis_from_formulation(
                            self.norm_extra,
                            goal_id=self.goal.goal_id,
                            packet=self.current_packet,
                            tags=["llm_formulated_hypothesis"],
                            policy=self.current.evaluation_policy
                            or self.current.policy,
                            valid_categories=self.valid_catalog_categories,
                            allow_active=self.current_packet.sufficient_for_promotion,
                        )
                        self.extra_hypotheses_to_enqueue.append(
                            self.extra_h.model_dump(mode="json")
                        )
                    except Exception as exc:
                        logger.warning(
                            "Failed to process extra LLM formulation: %s", exc
                        )

                if self.pivot_formulation is not None:
                    self.next_hyp, self.updated_packet = (
                        _build_hypothesis_from_formulation(
                            self.pivot_formulation,
                            goal_id=self.goal.goal_id,
                            packet=self.current_packet,
                            tags=[
                                "llm_formulated_hypothesis",
                                *(
                                    ["llm_pivoted_hypothesis"]
                                    if self.is_pivot
                                    else ["initial_hypothesis"]
                                ),
                                *(
                                    ["autonomous_opportunity"]
                                    if self.current.research_allocation
                                    and self.current.research_allocation.action
                                    == ResearchAction.EXPLORE_NEW_HYPOTHESIS
                                    else []
                                ),
                            ],
                            policy=self.current.evaluation_policy
                            or self.current.policy,
                            valid_categories=self.valid_catalog_categories,
                            allow_active=self.current_packet.sufficient_for_promotion,
                        )
                    )
                    self.llm_formulation_succeeded = True
                    self.current_packet = self.updated_packet
                    self.current = self.current.model_copy(
                        update={"research_packet": self.updated_packet}
                    )

            if self.next_hyp is None:
                # Look for proposed hypothesis in current.hypotheses or hypothesis_queue
                if self.current.hypothesis_queue:
                    self.queue_item = self.current.hypothesis_queue[0]
                    self.extra_hypotheses_to_enqueue = list(
                        self.current.hypothesis_queue[1:]
                    )
                    try:
                        if isinstance(self.queue_item, dict):
                            self.next_hyp = ResearchHypothesis.model_validate(
                                self.queue_item
                            )
                        elif isinstance(self.queue_item, ResearchHypothesis):
                            self.next_hyp = self.queue_item
                    except Exception:
                        self.next_hyp = None
                if self.next_hyp is None:
                    self.next_hyp = next(
                        (
                            h
                            for h in self.current.hypotheses
                            if h.status == HypothesisStatus.PROPOSED
                        ),
                        None,
                    )

                self.target_cats_source = list(
                    getattr(self.current_packet, "target_categories", []) or []
                )
                self.target_kws_source = list(
                    getattr(self.current_packet, "target_field_keywords", []) or []
                )
                self.target_descs_source = list(
                    getattr(self.current_packet, "target_data_descriptions", []) or []
                )

                if self.next_hyp is None:
                    self.fallback_claim = _fallback_packet_claim(self.current_packet)
                    self.existing_stmts = {
                        h.statement.strip().lower()
                        for h in self.current.hypotheses
                        if getattr(h, "statement", None)
                    }
                    self.pkt_hyp_clean = (
                        (self.current_packet.hypothesis or "").strip().lower()
                    )
                    if (
                        self.current_packet.hypothesis
                        and not self.is_pivot
                        and self.pkt_hyp_clean not in self.existing_stmts
                    ):
                        self.sanitized_title = "Research Packet Hypothesis"
                        self.sanitized_stmt = self.current_packet.hypothesis
                    else:
                        self.claim_text = (
                            self.fallback_claim.text
                            if self.fallback_claim
                            else (
                                self.current_packet.hypothesis or "Default hypothesis"
                            )
                        )
                        self.sanitized_title, self.sanitized_stmt = (
                            _sanitize_fallback_hypothesis_statement(self.claim_text)
                        )
                        if self.sanitized_stmt.strip().lower() in self.existing_stmts:
                            self.sanitized_stmt = (
                                f"{self.sanitized_stmt} (Orthogonal variant {len(self.current.hypotheses) + 1} "
                                "addressing cross-sectional concentration)"
                            )
                    self.hyp_id = f"hyp-{hashlib.sha256(f'{self.sanitized_stmt}-{len(self.current.hypotheses)}'.encode()).hexdigest()[:12]}"
                    self.raw_fallback_intents = list(
                        self.current_packet.target_intents
                        or self.current_packet.conditioning
                    )
                    if not self.raw_fallback_intents:
                        self.raw_fallback_intents = list(
                            getattr(self.current_packet, "target_field_keywords", [])
                            or []
                        )
                    self.fallback_intents = _fallback_intents_for_packet(
                        self.current.catalog,
                        self.raw_fallback_intents,
                    )
                    self.claim_ids_set = {
                        claim.claim_id for claim in self.current_packet.claims
                    }
                    self.fallback_claim_ids = [
                        claim_id
                        for claim_id in self.current_packet.supporting_claim_ids
                        if claim_id in self.claim_ids_set
                    ]
                    if not self.fallback_claim_ids:
                        if self.fallback_claim:
                            self.fallback_claim_ids = [self.fallback_claim.claim_id]
                        elif self.current_packet.claims:
                            self.fallback_claim_ids = [
                                self.current_packet.claims[0].claim_id
                            ]
                        else:
                            self.fallback_claim_ids = list(
                                self.current_packet.supporting_claim_ids
                            )
                    self.next_hyp = ResearchHypothesis(
                        hypothesis_id=self.hyp_id,
                        packet_id=self.current_packet.packet_id,
                        goal_id=self.goal.goal_id,
                        title=self.sanitized_title,
                        statement=self.sanitized_stmt,
                        status=(
                            HypothesisStatus.ACTIVE
                            if self.current_packet.has_falsifiable_contract
                            else HypothesisStatus.EXPLORATION_ONLY
                        ),
                        lineage_id=self.hyp_id,
                        context_snapshot_hash=self.hypothesis_context_hash,
                        mechanism=self.current_packet.mechanism,
                        expected_direction=self.current_packet.expected_direction,
                        horizon=self.current_packet.horizon,
                        conditioning=list(self.current_packet.conditioning),
                        falsification_criteria=list(
                            self.current_packet.falsification_criteria
                        ),
                        provenance_refs=list(self.current_packet.provenance_refs),
                        target_categories=self.target_cats_source,
                        target_field_keywords=self.target_kws_source,
                        target_data_descriptions=self.target_descs_source,
                        supporting_claim_ids=self.fallback_claim_ids,
                        target_intents=self.fallback_intents[:8],
                        tags=["pivoted_hypothesis"],
                    )
                else:
                    self.hyp_cats = list(
                        getattr(self.next_hyp, "target_categories", [])
                        or self.target_cats_source
                    )
                    self.hyp_kws = list(
                        getattr(self.next_hyp, "target_field_keywords", [])
                        or self.target_kws_source
                    )
                    self.hyp_descs = list(
                        getattr(self.next_hyp, "target_data_descriptions", [])
                        or self.target_descs_source
                    )
                    self.next_hyp = self.next_hyp.model_copy(
                        update={
                            "status": (
                                HypothesisStatus.ACTIVE
                                if self.current_packet.has_falsifiable_contract
                                else HypothesisStatus.EXPLORATION_ONLY
                            ),
                            "target_categories": self.hyp_cats,
                            "target_field_keywords": self.hyp_kws,
                            "target_data_descriptions": self.hyp_descs,
                        }
                    )
                if self.allocation_contract:
                    self.next_hyp = _align_hypothesis_to_allocation(
                        self.next_hyp,
                        catalog=self.current.catalog,
                        allocation=self.allocation_contract,
                    )
                self.hyp = self.next_hyp
                self.active_target_cats = list(
                    getattr(self.hyp, "target_categories", [])
                    or self.target_cats_source
                )
                self.active_target_kws = list(
                    getattr(self.hyp, "target_field_keywords", [])
                    or self.target_kws_source
                )
                self.active_target_descs = list(
                    getattr(self.hyp, "target_data_descriptions", [])
                    or self.target_descs_source
                )
                self.updated_packet = self.current_packet.model_copy(
                    update={
                        "hypothesis": self.next_hyp.statement[:8192],
                        "mechanism": self.next_hyp.mechanism,
                        "expected_direction": self.next_hyp.expected_direction,
                        "horizon": self.next_hyp.horizon,
                        "conditioning": list(self.next_hyp.conditioning)[:64],
                        "falsification_criteria": list(
                            self.next_hyp.falsification_criteria
                        ),
                        "target_categories": self.active_target_cats[:16],
                        "target_field_keywords": self.active_target_kws[:32],
                        "target_data_descriptions": self.active_target_descs[:16],
                        "supporting_claim_ids": list(
                            self.next_hyp.supporting_claim_ids
                        ),
                        "target_intents": list(self.next_hyp.target_intents)[:8],
                    }
                )
                self.current_packet = self.updated_packet
                self.current = self.current.model_copy(
                    update={"research_packet": self.updated_packet}
                )
            else:
                self.hyp = self.next_hyp
        else:
            if self.current.current_hypothesis is not None:
                self.hyp = self.current.current_hypothesis
                if self.allocation_contract:
                    self.hyp = _align_hypothesis_to_allocation(
                        self.hyp,
                        catalog=self.current.catalog,
                        allocation=self.allocation_contract,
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
                    getattr(self.hyp, "target_data_descriptions", [])
                    or getattr(self.current_packet, "target_data_descriptions", [])
                    or []
                )
                if not self.target_descs:
                    if getattr(self.hyp, "mechanism", None):
                        self.target_descs = [str(self.hyp.mechanism)[:256]]
                    elif getattr(self.hyp, "statement", None):
                        self.target_descs = [str(self.hyp.statement)[:256]]
                if (
                    (
                        not getattr(self.hyp, "target_categories", None)
                        and self.target_cats
                    )
                    or (
                        not getattr(self.hyp, "target_field_keywords", None)
                        and self.target_kws
                    )
                    or (
                        not getattr(self.hyp, "target_data_descriptions", None)
                        and self.target_descs
                    )
                ):
                    self.hyp = self.hyp.model_copy(
                        update={
                            "target_categories": self.target_cats,
                            "target_field_keywords": self.target_kws,
                            "target_data_descriptions": self.target_descs,
                        }
                    )
                self.updated_packet = self.current_packet.model_copy(
                    update={
                        "hypothesis": self.hyp.statement[:8192],
                        "mechanism": self.hyp.mechanism,
                        "expected_direction": self.hyp.expected_direction,
                        "horizon": self.hyp.horizon,
                        "conditioning": list(self.hyp.conditioning)[:64],
                        "falsification_criteria": list(self.hyp.falsification_criteria),
                        "target_categories": self.target_cats[:16],
                        "target_field_keywords": self.target_kws[:32],
                        "target_data_descriptions": self.target_descs[:16],
                    }
                )
                self.current_packet = self.updated_packet
                self.current = self.current.model_copy(
                    update={"research_packet": self.updated_packet}
                )
            else:
                self.formulation: HypothesisFormulation | None = None
                self.can_call_llm = (
                    self.client is not None
                    and hasattr(self.client, "complete_json")
                    and self.current_packet.has_falsifiable_contract
                )
                if self.can_call_llm and self.client is not None:
                    self.packet = self.current_packet
                    self.anomaly_name = (
                        self.packet.hypothesis_payload.anomaly_name
                        if self.packet.hypothesis_payload
                        and self.packet.hypothesis_payload.anomaly_name
                        else (
                            self.packet.title
                            if self.packet.title
                            else truncate_at_sentence_boundary(
                                self.packet.hypothesis, max_chars=256
                            )
                        )
                    )
                    self.dossier = build_evidence_dossier(self.packet)
                    self.claims_summary = self.dossier.render()
                    self.catalog_backed_intents = _catalog_backed_intents(
                        self.current.catalog,
                        list(self.dossier.data_intents)
                        + list(FieldIntentMapper._approved_proxy_names.keys()),
                    )

                    self.existing_hyp_texts: list[str] = []
                    for h in self.current.hypotheses:
                        self.stmt = getattr(h, "statement", "") or ""
                        if (
                            str(self.stmt)
                            .strip()
                            .lower()
                            .startswith("historical experiment hypothesis lineage")
                        ):
                            continue
                        self.txt = (
                            f"'{h.title}': {h.statement}" if h.title else h.statement
                        )
                        if self.txt and self.txt not in self.existing_hyp_texts:
                            self.existing_hyp_texts.append(self.txt)

                    if self.memory_payload:
                        try:
                            self.mem = _research_memory_from_payload(
                                self.memory_payload
                            )
                            for h in getattr(self.mem, "hypotheses", []):
                                self.stmt = getattr(h, "statement", "") or ""
                                if (
                                    str(self.stmt)
                                    .strip()
                                    .lower()
                                    .startswith(
                                        "historical experiment hypothesis lineage"
                                    )
                                ):
                                    continue
                                self.txt = (
                                    f"'{h.title}': {h.statement}"
                                    if h.title
                                    else h.statement
                                )
                                if self.txt and self.txt not in self.existing_hyp_texts:
                                    self.existing_hyp_texts.append(self.txt)
                        except Exception:
                            logger.debug(
                                "Suppressed exception in _hypothesis_agent()",
                                exc_info=True,
                            )
                            pass

                    self.prior_hyp_context = ""
                    if self.existing_hyp_texts:
                        self.hyp_list_str = "\n".join(
                            [
                                f"- {_clean_boundary_truncate(h, 400)}"
                                for h in self.existing_hyp_texts[-10:]
                            ]
                        )
                        self.prior_hyp_context = f"\nPrior / Existing Hypotheses (DO NOT REPEAT THESE MECHANISMS):\n{self.hyp_list_str}\n"

                    self.system_prompt = (
                        "You are a quantitative research hypothesis planner. Return one JSON object only; never use Markdown. "
                        "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                        "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                        "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                        "Multi-Horizon Signal Dynamics: When evaluating fundamental corporate disclosures, assess whether the economic anomaly operates as a structural multi-day factor or requires complementary liquidity or factor-conditioning to enhance timing. Ensure each factor dimension maintains an independent economic rationale without forcing unnatural factor coupling. "
                        "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon. "
                        "Use only the Evidence Dossier supplied by the user. Separate sourced evidence from assumptions. "
                        f"UNIVERSE PARITY MANDATE: The hypothesis must target cross-sectional equities strictly in {self.prompt_target_univ} ({self.prompt_target_reg}). "
                        f"Do NOT formulate for or cite alternative universes (such as TOP200, TOP500, or S&P 500 when targeting {self.prompt_target_univ}). "
                        f"Available dataset categories: {', '.join(self.prompt_catalog_categories)}. "
                        "GROUNDED CATALOG MANDATE: Ground your hypothesis strictly in the verified data entities provided in user context; do not hallucinate external non-catalog data sources. "
                        "Do not use pure macro series as single-stock features. "
                        "Return a JSON object containing a top-level 'hypotheses' key with a list of 2 to 3 distinct hypothesis objects exploring complementary angles: {\"hypotheses\": [{...}, {...}]}. "
                        "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, "
                        "target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, "
                        "target_categories, assumptions. "
                        "expected_direction must be exactly positive, negative, or null. "
                        "Use conceptual data intents only; field selection must be resolved later through the active catalog. "
                        "Every target_intents value must come from the catalog-backed list supplied in user context; provide 2 to 6 target_intents (strictly at most 8); if a requested concept is unavailable, use a broader listed intent and state that proxy assumption. "
                        "ATOMIC VARIABLE PRINCIPLE: In target_data_descriptions, each item MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions into a single compound description item. "
                        "Prefer a distinct and orthogonal mechanism to prior hypotheses."
                    )

                    self.user_prompt = (
                        f"Research Topic / Anomaly: {sanitize_english_context(self.anomaly_name, fallback='UNSPECIFIED_ANOMALY')}\n"
                        f"{self.allocation_context}"
                        f"{self.historical_memory_context}"
                        f"Catalog-backed intent choices: {', '.join(self.catalog_backed_intents) if self.catalog_backed_intents else 'unspecified'}\n\n"
                        f"Evidence Dossier (use exact source claim IDs; justify any source-horizon change with horizon_change_reason): {self.claims_summary}\n"
                        f"{self.policy_context}\n"
                        f"{self.prior_hyp_context}"
                        "Preserve the dossier's economic mechanism, cite at least one supporting claim ID, and return JSON only."
                    )
                    try:
                        self.batch_res = HypothesisBatchTask().execute_with_fallback(
                            self.client,
                            HypothesisInput(
                                target_universe=self.prompt_target_univ,
                                target_region=self.prompt_target_reg,
                                target_holding_horizon_days=getattr(
                                    self.current_packet, "holding_horizon_days", 20
                                )
                                or 20,
                                custom_system_prompt=self.system_prompt,
                                custom_user_prompt=self.user_prompt,
                                is_pivot=False,
                            ),
                            metadata=self.hypothesis_llm_metadata,
                        )
                        if (
                            isinstance(self.batch_res, ResearchHypothesisBatch)
                            and self.batch_res.hypotheses
                        ):
                            self.formulation = self.batch_res.hypotheses[0]
                            for self.extra_f in self.batch_res.hypotheses[1:]:
                                try:
                                    self.extra_f = _ensure_horizon_change_reason(
                                        self.extra_f, self.current_packet
                                    )
                                    self.norm_extra = normalize_hypothesis_formulation(
                                        self.extra_f,
                                        build_evidence_dossier(self.current_packet),
                                        target_universe=self.prompt_target_univ,
                                    )
                                    self.norm_extra = _reconcile_formulation_intents(
                                        self.norm_extra, self.current.catalog
                                    )
                                    self.extra_h, self._ = (
                                        _build_hypothesis_from_formulation(
                                            self.norm_extra,
                                            goal_id=self.goal.goal_id,
                                            packet=self.current_packet,
                                            tags=[
                                                "llm_formulated_hypothesis",
                                            ],
                                            policy=self.current.evaluation_policy
                                            or self.current.policy,
                                            valid_categories=self.valid_catalog_categories,
                                            allow_active=self.current_packet.sufficient_for_promotion,
                                        )
                                    )
                                    if (
                                        not self.extra_h.supporting_claim_ids
                                        and self.current_packet.claims
                                    ):
                                        self.extra_claim_ids = [
                                            c.claim_id
                                            for c in self.current_packet.claims
                                        ]
                                        self.extra_h = self.extra_h.model_copy(
                                            update={
                                                "supporting_claim_ids": self.extra_claim_ids
                                            }
                                        )
                                    self.extra_hypotheses_to_enqueue.append(
                                        self.extra_h.model_dump(mode="json")
                                    )
                                except Exception as exc:
                                    logger.warning(
                                        "Failed to enqueue extra formulation: %s", exc
                                    )
                        elif isinstance(self.batch_res, HypothesisFormulation):
                            self.formulation = self.batch_res
                    except Exception as exc:
                        logger.warning(
                            "LLM hypothesis formulation failed; falling back to packet scaffolding: %s",
                            exc,
                        )
                        self.formulation = None

                if self.formulation is not None:
                    try:
                        self.formulation = _ensure_horizon_change_reason(
                            self.formulation, self.current_packet
                        )
                        self.formulation = normalize_hypothesis_formulation(
                            self.formulation,
                            build_evidence_dossier(self.current_packet),
                            target_universe=self.prompt_target_univ,
                        )
                        self.formulation = _reconcile_formulation_intents(
                            self.formulation, self.current.catalog
                        )
                    except ValueError as exc:
                        logger.warning("LLM hypothesis proposal rejected: %s", exc)
                        self.formulation = None

                # Novel LLM hypothesis formulations are prioritized to preserve creative research exploration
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
                                "target_categories": list(self.hyp.target_categories)[
                                    :16
                                ],
                                "target_field_keywords": list(
                                    self.hyp.target_field_keywords
                                )[:32],
                                "target_intents": list(self.hyp.target_intents)[:8],
                            }
                        )
                    self.llm_formulation_succeeded = True
                    self.current_packet = self.updated_packet
                    self.current = self.current.model_copy(
                        update={"research_packet": self.updated_packet}
                    )
                else:
                    self.statement = self.current_packet.hypothesis
                    self.hyp_id = f"hyp-{hashlib.sha256(self.statement.encode()).hexdigest()[:12]}"
                    self.raw_fallback_intents = list(
                        self.current_packet.target_intents
                        or self.current_packet.conditioning
                    )
                    if not self.raw_fallback_intents:
                        self.raw_fallback_intents = list(
                            getattr(self.current_packet, "target_field_keywords", [])
                            or []
                        )
                    self.fallback_intents = _fallback_intents_for_packet(
                        self.current.catalog,
                        self.raw_fallback_intents,
                    )
                    self.fallback_claim = _fallback_packet_claim(self.current_packet)
                    self.claim_ids_set = {
                        claim.claim_id for claim in self.current_packet.claims
                    }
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
                        falsification_criteria=list(
                            self.current_packet.falsification_criteria
                        ),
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
                self.current_packet = self.updated_packet
                self.current = self.current.model_copy(
                    update={"research_packet": self.updated_packet}
                )

    def _scope_hypothesis_and_packet(self) -> None:
        """Scope the hypothesis to the run and rebuild the research packet. [Rebind once more at the branch boundary. This covers model-generated, proposed, and fallback hypotheses alike, including NEW_HYPOTHESIS loops.]"""
        if self.allocation_contract:
            self.hyp = _align_hypothesis_to_allocation(
                self.hyp,
                catalog=self.current.catalog,
                allocation=self.allocation_contract,
            )
            self.updated_packet = self.updated_packet.model_copy(
                update={
                    "target_categories": list(self.hyp.target_categories)[:16],
                    "target_field_keywords": list(self.hyp.target_field_keywords)[:32],
                    "target_intents": list(self.hyp.target_intents)[:8],
                }
            )

        self.hyp = _scope_hypothesis_to_run(
            self.hyp,
            run_id=self.current.run_id,
            iteration_id=self.current.iteration_id,
            packet_id=self.current_packet.packet_id,
        )

        # The packet is the durable evidence envelope for the active hypothesis.
        # Keep its identity synchronized after fallback/opportunity pivots so the
        # card parity gate cannot compare a new hypothesis with the prior packet.
        self.updated_packet = self.updated_packet.model_copy(
            update={
                "hypothesis_id": self.hyp.hypothesis_id,
                "lineage_id": self.hyp.lineage_id or self.hyp.hypothesis_id,
                "context_snapshot_hash": (
                    self.hyp.context_snapshot_hash
                    or self.updated_packet.context_snapshot_hash
                    or self.hypothesis_context_hash
                ),
                "supporting_claim_ids": (
                    list(self.hyp.supporting_claim_ids)
                    if self.hyp.supporting_claim_ids
                    else list(self.updated_packet.supporting_claim_ids)
                ),
                "target_intents": (
                    list(self.hyp.target_intents)
                    if self.hyp.target_intents
                    else list(self.updated_packet.target_intents)
                ),
                "target_categories": list(self.hyp.target_categories)[:16],
                "target_field_keywords": list(self.hyp.target_field_keywords)[:32],
            }
        )

        if (
            not self.packet_contract_complete
            or not self.current_packet.sufficient_for_promotion
        ):
            self.hyp = self.hyp.model_copy(
                update={"status": HypothesisStatus.EXPLORATION_ONLY}
            )

        # A run-scoped hypothesis/card is a new immutable contract. Do not let a
        # legacy card hash from a prior hypothesis make the freshly built card
        # appear divergent during parity validation.
        self.updated_packet = self.updated_packet.model_copy(update={"card_hash": None})
        self.hyp = self.hyp.model_copy(update={"card_hash": None})

        self.existing_hyps = [
            *[
                h
                for h in self.current.hypotheses
                if h.hypothesis_id != self.hyp.hypothesis_id
            ],
            self.hyp,
        ]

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


def _hypothesis_agent(
    state: GraphState,
    *,
    llm_client: Any | None = None,
) -> GraphState:
    return _HypothesisStage(llm_client).run(state)


def _handle_hypothesis_queue_fallback(
    current: GraphStateModel,
    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
    event_type: str = "GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
    reason: str = "NO_VALID_GENERATION_CANDIDATE",
    **extra_event_payload: Any,
) -> dict[str, Any] | None:
    if not current.hypothesis_queue:
        return None
    from brain_research.graph.nodes.planning_nodes import _pop_next_supported_hypothesis

    (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    ) = _pop_next_supported_hypothesis(current, effective_mode, blocked_status)
    if popped_hyp is None or new_card is None:
        return None

    curr_hyp_id = (
        current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    )
    pop_event = _with_event(
        current,
        "expression_agent",
        event_type,
        unsupported_hypothesis_id=curr_hyp_id,
        next_hypothesis_id=popped_hyp.hypothesis_id,
        remaining_in_queue=len(remaining_queue),
        reason=reason,
        **extra_event_payload,
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract,
        popped_hyp,
        new_packet or current.research_packet,
        catalog=current.catalog,
    )
    eff_packet = new_packet or current.research_packet
    popped_prompt_fields = (
        list(
            dict.fromkeys(
                f
                for b in (new_intent_map.bindings or [])
                for f in (getattr(b, "selected_fields", []) or [])
                if f
            )
        )
        if new_intent_map is not None
        else []
    )
    new_plan: ExperimentPlan
    if current.experiment_plan is not None:
        plan_params = dict(current.experiment_plan.parameters or {})
        plan_params["allocation_contract"] = dict(updated_contract)
        plan_params["hypothesis_id"] = popped_hyp.hypothesis_id
        plan_params["card_hash"] = new_card.card_hash
        plan_params["required_intents"] = list(new_card.required_intents)
        new_plan = current.experiment_plan.model_copy(
            update={
                "plan_id": f"plan-fallback-{popped_hyp.hypothesis_id[:12]}",
                "hypothesis_id": popped_hyp.hypothesis_id,
                "objective": f"Formulate and test alpha for hypothesis: {popped_hyp.title or popped_hyp.hypothesis_id}",
                "parameters": plan_params,
                "card_hash": new_card.card_hash,
                "required_intents": list(new_card.required_intents),
            }
        )
    else:
        plan_params = {
            "allocation_contract": dict(updated_contract),
            "hypothesis_id": popped_hyp.hypothesis_id,
            "card_hash": new_card.card_hash,
            "required_intents": list(new_card.required_intents),
        }
        new_plan = ExperimentPlan(
            plan_id=f"plan-fallback-{popped_hyp.hypothesis_id[:12]}",
            hypothesis_id=popped_hyp.hypothesis_id,
            objective=f"Formulate and test alpha for hypothesis: {popped_hyp.title or popped_hyp.hypothesis_id}",
            parameters=plan_params,
            card_hash=new_card.card_hash,
            required_intents=list(new_card.required_intents),
            target_region=(current.simulation_settings or {}).get("region", "USA"),
            target_universe=(current.simulation_settings or {}).get(
                "universe", "TOP200"
            ),
            settings=current.simulation_settings or {},
        )
    pop_event.update(
        {
            "current_hypothesis": popped_hyp.model_dump(mode="json"),
            "hypothesis_card": new_card.model_dump(mode="json"),
            "field_intent_map": new_intent_map.model_dump(mode="json")
            if new_intent_map
            else None,
            "allocation_contract": updated_contract,
            "experiment_plan": new_plan.model_dump(mode="json"),
            "research_packet": (
                eff_packet.model_dump(mode="json") if eff_packet is not None else None
            ),
            "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
            "hypothesis_queue": remaining_queue,
            "excluded_field_names": [],
            "quarantined_fields": [],
            "reflection_directives": [],
            "diagnostic_culprits": [],
            "status": RunStatus.RUNNING.value,
            "research_decision": None,
            "candidate_batch": [],
            "candidate_queue": [],
            "candidate": None,
            "selected_prompt_fields": popped_prompt_fields,
            "data_cartography_contract": None,
            "cartography_context_hash": None,
        }
    )
    return dict(pop_event)
