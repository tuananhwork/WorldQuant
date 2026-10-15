"""Identity and validation of the mapping for one research context."""

import hashlib
import json

from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchHypothesis,
)
from brain_research.llm_contracts.cartography.schemas import DataCartographyContract


def cartography_context_identity(
    hypothesis: ResearchHypothesis,
    card: CanonicalHypothesisCard | None,
    catalog: BrainCatalog,
    settings: dict[str, str],
    excluded_fields: list[str],
) -> str:
    """Bind mapping to thesis, catalog, execution scope, and field restrictions."""
    payload = {
        "hypothesis": hypothesis.model_dump(mode="json"),
        "card": card.model_dump(mode="json") if card else None,
        "catalog": catalog.model_dump(mode="json"),
        "scope": {key: str(settings.get(key, default)) for key, default in
                  (("region", "USA"), ("universe", "TOP3000"), ("delay", "1"))},
        "excluded_fields": sorted({name.lower() for name in excluded_fields}),
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def cartography_intent_map(
    contract: DataCartographyContract,
    card: CanonicalHypothesisCard,
) -> FieldIntentMap:
    """Build coherent bindings; field count alone never establishes support."""
    selected = set(contract.final_selected_fields)
    bindings = [
        FieldIntentBinding(
            intent=mapping.concept_name,
            selected_fields=[name for name in mapping.selected_fields if name in selected],
            mapping_kind=MappingKind.APPROVED_PROXY,
            rationale=mapping.rationale,
        )
        for mapping in contract.mapped_concepts
        if any(name in selected for name in mapping.selected_fields)
    ]
    covered_names = {binding.intent.casefold() for binding in bindings}
    covered = [intent for intent in card.required_intents if intent.casefold() in covered_names]
    missing = [intent for intent in card.required_intents if intent not in covered]
    return FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        bindings=bindings,
        required_intents=list(card.required_intents),
        covered_intents=covered,
        missing_intents=missing,
        status=IntentMapStatus.SUPPORTED if not missing else IntentMapStatus.PARTIAL,
        reasons=[] if not missing else ["CARTOGRAPHY_REQUIRED_CONCEPTS_MISSING"],
    )
