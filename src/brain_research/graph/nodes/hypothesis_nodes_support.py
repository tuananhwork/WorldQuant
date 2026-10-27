"""Hypothesis nodes support: _ensure_horizon_change_reason, _enforce_hypothesis_intent_feasibility."""

from __future__ import annotations

from typing import Any, TypeVar, cast

from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    PipelineV2Mode,
    ResearchPacket,
)
from brain_research.graph.nodes.common import (
    logger,
)

_FormulationT = TypeVar("_FormulationT")


def _ensure_horizon_change_reason(
    formulation: _FormulationT,
    packet: ResearchPacket | None,
) -> _FormulationT:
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
            return cast(_FormulationT, updated)
        if hasattr(formulation, "model_copy"):
            return cast(
                _FormulationT,
                formulation.model_copy(update={"horizon_change_reason": synth_reason}),
            )
    return formulation


def _enforce_hypothesis_intent_feasibility(
    card: CanonicalHypothesisCard,
    catalog: Any | None,
) -> CanonicalHypothesisCard:
    """Feasibility Gate: Ensure 100% of required_intents resolve to valid catalog fields."""
    if not catalog or not card.required_intents:
        return card

    from brain_research.domain.alpha_default_catalog import BrainCatalog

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

    from brain_research.application.pipeline_intent_phases import _field_authoritative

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
