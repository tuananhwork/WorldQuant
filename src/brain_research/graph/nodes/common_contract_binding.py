"""Common contract binding: _graph_lineage_payload, _resolve_contract_intent_map, _gate_admits_candidate, _merged_field_intents and related definitions."""

from __future__ import annotations

import logging
from typing import Any

from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import (
    resolve_active_catalog,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    IntentMapStatus,
    PipelineV2Mode,
)
from brain_research.domain.run_state import (
    GraphStateModel,
    pipeline_mode_for_run,
)

logger = logging.getLogger(__name__)


def _graph_lineage_payload(state: GraphStateModel) -> dict[str, str]:
    """Collect provenance already present at the graph boundary.

    ``GraphStateModel`` intentionally keeps allocation metadata in the opaque
    ``allocation_contract`` mapping.  Resolve it here once so every autonomous
    node audit event carries the same join keys without rebuilding context from
    a topic or expression.
    """

    contract = state.allocation_contract or {}
    allocation = state.research_allocation
    metadata = (
        allocation.metadata
        if allocation is not None and isinstance(allocation.metadata, dict)
        else {}
    )
    values = {
        "opportunity_id": (
            contract.get("opportunity_id")
            or getattr(allocation, "selected_opportunity_id", None)
            or metadata.get("opportunity_id")
        ),
        "allocation_id": (
            contract.get("allocation_id") or getattr(allocation, "allocation_id", None)
        ),
        "packet_id": (
            state.research_packet.packet_id
            if state.research_packet is not None
            else None
        ),
        "hypothesis_id": (
            state.current_hypothesis.hypothesis_id
            if state.current_hypothesis is not None
            else (
                state.hypothesis_card.hypothesis_id
                if state.hypothesis_card is not None
                else None
            )
        ),
        "card_hash": (
            state.hypothesis_card.card_hash
            if state.hypothesis_card is not None
            else None
        ),
        "plan_id": (
            state.experiment_plan.plan_id
            if state.experiment_plan is not None
            else (state.candidate.plan_id if state.candidate is not None else None)
        ),
        "candidate_id": state.candidate.candidate_id
        if state.candidate is not None
        else None,
    }
    return {
        key: str(value)
        for key, value in values.items()
        if value is not None and str(value).strip()
    }


def _resolve_contract_intent_map(
    current: GraphStateModel,
    card: CanonicalHypothesisCard,
    catalog: Any,
    effective_mode: PipelineV2Mode,
    active_intent_map: FieldIntentMap | None,
) -> FieldIntentMap | None:
    """Resolve the intent map: explicit, then state, then a fresh mapping."""
    # Prioritize active_intent_map if provided directly; otherwise fallback to current context
    intent_map = active_intent_map
    if intent_map is None and current.field_intent_map is not None:
        if isinstance(current.field_intent_map, FieldIntentMap):
            intent_map = current.field_intent_map
        elif isinstance(current.field_intent_map, dict):
            try:
                intent_map = FieldIntentMap.model_validate(current.field_intent_map)
            except Exception:
                intent_map = None

    if intent_map is None:
        intent_map = FieldIntentMapper(
            catalog,
            mode=effective_mode.value,
            intent_hints=current.intent_field_hints,
        ).map(
            card,
            excluded_field_names=current.excluded_field_names,
        )

    # [GUARD:CARTOGRAPHY_PRIMACY] Parity check: preserve SUPPORTED status when
    # multiple fields are selected for prompting or cartographer resolved authoritative fields.
    if (
        intent_map is not None
        and intent_map.status != IntentMapStatus.SUPPORTED
        and (
            (
                current.selected_prompt_fields
                and len(current.selected_prompt_fields) >= 2
            )
            or active_intent_map is not None
        )
    ):
        intent_map = intent_map.model_copy(update={"status": IntentMapStatus.SUPPORTED})
    return intent_map


def _gate_admits_candidate(
    current: GraphStateModel, gate: Any, is_mutation_variant: bool
) -> bool:
    """Relaxed admission (ADR-162 / ADR-182) for partially covered or mutated variants."""
    # Relaxed intent coverage check (ADR-162 / ADR-182): allow simulation if simulation_allowed is True
    # OR if the only blocking reason is partial intent coverage with at least one covered intent.
    gate_admitted = (
        gate.passed
        or bool(getattr(gate, "simulation_allowed", False))
        or (
            gate.blocking_gate == "REQUIRED_INTENT_COVERAGE"
            and bool(getattr(gate, "coverage", None))
            and bool(getattr(gate.coverage, "covered_intents", []))
        )
    )
    if not gate_admitted and is_mutation_variant and current.candidate is not None:
        # Optimization/mutation variant inherits semantic clearance if all fields exist in catalog
        cat = resolve_active_catalog(current.catalog)
        used_f = gate.coverage.used_fields if gate.coverage else []
        has_invalid_fields = any(
            f not in cat.field_map
            for f in used_f
            if f
            and f.lower()
            not in {
                "open",
                "close",
                "high",
                "low",
                "volume",
                "vwap",
                "returns",
                "cap",
                "market_cap",
                "adv20",
            }
        )
        if not has_invalid_fields and gate.blocking_gate in {
            "REQUIRED_INTENT_COVERAGE",
            "FIELD_COVERAGE",
            None,
        }:
            gate_admitted = True
    return gate_admitted


def _merged_field_intents(
    current: GraphStateModel,
    candidate: AlphaCandidate,
    card: CanonicalHypothesisCard,
    gate: Any,
) -> list[str]:
    """Union of candidate, current candidate, card, hypothesis and covered intents."""
    return list(
        dict.fromkeys(
            (candidate.field_intents or [])
            + (
                current.candidate.field_intents
                if current.candidate and current.candidate.field_intents
                else []
            )
            + (
                card.required_intents
                if card and getattr(card, "required_intents", None)
                else []
            )
            + (
                current.current_hypothesis.target_intents
                if current.current_hypothesis
                and getattr(current.current_hypothesis, "target_intents", None)
                else []
            )
            + (
                gate.coverage.covered_intents
                if gate
                and gate.coverage
                and getattr(gate.coverage, "covered_intents", None)
                else []
            )
        )
    )


def _bind_candidate_to_current_contract(
    current: GraphStateModel,
    candidate: AlphaCandidate,
    active_intent_map: FieldIntentMap | None = None,
) -> AlphaCandidate | None:
    """Keep queued/mutated candidates attached to the active semantic contract."""
    graph_lineage = _graph_lineage_payload(current)
    candidate_lineage = list(candidate.lineage)
    for key in ("opportunity_id", "allocation_id", "packet_id"):
        value = graph_lineage.get(key)
        if value and value not in candidate_lineage:
            candidate_lineage.append(value)
    card = current.hypothesis_card
    hypothesis_id = (
        card.hypothesis_id
        if card is not None
        else (
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis is not None
            else candidate.hypothesis_id
        )
    )
    if card is None:
        return candidate.model_copy(
            update={
                "hypothesis_id": hypothesis_id,
                "plan_id": current.experiment_plan.plan_id
                if current.experiment_plan
                else candidate.plan_id,
                "lineage": candidate_lineage,
            }
        )

    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
    catalog = resolve_active_catalog(current.catalog)

    intent_map = _resolve_contract_intent_map(
        current, card, catalog, effective_mode, active_intent_map
    )

    gate = ExpressionFeasibilityGate(catalog, mode=effective_mode.value).check(
        card,
        candidate.expression,
        field_intent_map=intent_map,
        structured_hypothesis=current.current_hypothesis,
        packet=current.research_packet,
        prior_experiments=current.experiments,
        prior_fingerprints=[
            experiment.candidate.fingerprint for experiment in current.experiments
        ],
        settings=current.simulation_settings,
    )
    is_mutation_variant = bool(
        any(
            isinstance(tok, str)
            and (tok.startswith("opt-s") or tok.startswith("refine") or tok == "mutate")
            for tok in (candidate.lineage or [])
        )
        or (
            current.candidate is not None
            and current.candidate.card_hash == card.card_hash
            and candidate.candidate_id.startswith(current.candidate.candidate_id)
        )
    )
    gate_admitted = _gate_admits_candidate(current, gate, is_mutation_variant)

    if (
        effective_mode in {PipelineV2Mode.CANARY, PipelineV2Mode.ENFORCED}
        and not gate_admitted
    ):
        return None
    return candidate.model_copy(
        update={
            "hypothesis_id": card.hypothesis_id,
            "plan_id": current.experiment_plan.plan_id
            if current.experiment_plan
            else candidate.plan_id,
            "card_hash": card.card_hash,
            "semantic_signature": gate.semantic_signature,
            "field_intents": _merged_field_intents(current, candidate, card, gate),
            "lineage": candidate_lineage,
        }
    )
