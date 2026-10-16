"""Identity and validation of the mapping for one research context."""

import hashlib
import json

from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    _norm,
    _tokens,
)
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchHypothesis,
)
from brain_research.llm_contracts.cartography.schemas import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)


def _concept_matches_intent(
    mapping: DataCartographyConceptMapping,
    intent: str,
    catalog: BrainCatalog | None = None,
) -> bool:
    """Determine whether a cartography concept mapping satisfies a required intent."""
    it_norm = _norm(intent)
    c_norm = _norm(mapping.concept_name)
    if it_norm == c_norm:
        return True
    if it_norm in c_norm or c_norm in it_norm:
        return True

    it_tokens = _tokens(intent)
    c_tokens = _tokens(mapping.concept_name)
    if it_tokens and (it_tokens <= c_tokens or c_tokens <= it_tokens):
        return True
    if len(it_tokens) >= 2 and len(it_tokens & c_tokens) >= 2:
        return True

    r_tokens = _tokens(mapping.rationale)
    if it_tokens and (it_tokens <= (c_tokens | r_tokens)):
        return True

    approved_proxies = FieldIntentMapper._approved_proxy_names.get(it_norm, set())
    for f in mapping.selected_fields:
        f_norm = _norm(f)
        if f_norm == it_norm or f_norm in approved_proxies:
            return True
        if catalog and (f_obj := catalog.field_map.get(f)):
            f_tokens = _tokens(
                " ".join(
                    [
                        f_obj.name,
                        f_obj.field_name or "",
                        f_obj.description or "",
                        f_obj.category or "",
                    ]
                )
            )
            if it_tokens and (it_tokens & f_tokens):
                return True
    return False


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
    catalog: BrainCatalog | None = None,
) -> FieldIntentMap:
    """Build coherent bindings; field count alone never establishes support."""
    selected = set(contract.final_selected_fields)
    active_catalog = catalog or default_catalog()

    bindings: list[FieldIntentBinding] = []
    covered: list[str] = []
    missing: list[str] = []

    for intent in card.required_intents:
        matching_mappings = [
            m
            for m in contract.mapped_concepts
            if _concept_matches_intent(m, intent, active_catalog)
            and any(f in selected for f in m.selected_fields)
        ]
        if matching_mappings:
            matched_fields: list[str] = []
            matched_rationales: list[str] = []
            for m in matching_mappings:
                for f in m.selected_fields:
                    if f in selected and f not in matched_fields:
                        matched_fields.append(f)
                if m.rationale and m.rationale not in matched_rationales:
                    matched_rationales.append(m.rationale)
            covered.append(intent)
            bindings.append(
                FieldIntentBinding(
                    intent=intent,
                    selected_fields=matched_fields,
                    mapping_kind=MappingKind.APPROVED_PROXY,
                    rationale="; ".join(matched_rationales),
                )
            )
        else:
            missing.append(intent)
            bindings.append(
                FieldIntentBinding(
                    intent=intent,
                    selected_fields=[],
                    mapping_kind=MappingKind.UNSUPPORTED,
                    rationale="CARTOGRAPHY_INTENT_UNMAPPED",
                )
            )

    existing_intent_names = {b.intent.casefold() for b in bindings}
    for mapping in contract.mapped_concepts:
        if mapping.concept_name.casefold() not in existing_intent_names:
            valid_fields = [f for f in mapping.selected_fields if f in selected]
            if valid_fields:
                bindings.append(
                    FieldIntentBinding(
                        intent=mapping.concept_name,
                        selected_fields=valid_fields,
                        mapping_kind=MappingKind.APPROVED_PROXY,
                        rationale=mapping.rationale,
                    )
                )

    if not card.required_intents:
        for b in bindings:
            if b.selected_fields:
                covered.append(b.intent)
            else:
                missing.append(b.intent)

    return FieldIntentMap(
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        bindings=bindings,
        required_intents=list(card.required_intents)
        if card.required_intents
        else covered + missing,
        covered_intents=covered,
        missing_intents=missing,
        status=IntentMapStatus.SUPPORTED if not missing else IntentMapStatus.PARTIAL,
        reasons=[] if not missing else ["CARTOGRAPHY_REQUIRED_CONCEPTS_MISSING"],
    )


def restrict_cartography_contract(
    contract: DataCartographyContract,
    catalog: BrainCatalog,
    excluded_fields: list[str],
) -> DataCartographyContract:
    """Reject incomplete mappings after applying catalog and field restrictions."""
    excluded = {name.casefold() for name in excluded_fields}
    fields = [name for name in contract.final_selected_fields
              if name in catalog.field_names and name.casefold() not in excluded]
    mappings = [mapping.model_copy(update={
        "selected_fields": [name for name in mapping.selected_fields if name in fields],
    }) for mapping in contract.mapped_concepts
        if any(name in fields for name in mapping.selected_fields)]
    lost_components = any(
        name not in fields
        for mapping in contract.mapped_concepts
        for name in mapping.selected_fields
    )
    if not fields or lost_components or contract.cartography_status != "COMPLETED":
        raise ValueError("INVALID_OR_INCOMPLETE_MAPPING")
    return DataCartographyContract.model_validate({
        **contract.model_dump(mode="json"),
        "final_selected_fields": fields,
        "mapped_concepts": [mapping.model_dump(mode="json") for mapping in mappings],
        "field_specifications": {name: spec.model_dump(mode="json") for name, spec in
                                 contract.field_specifications.items() if name in fields},
    })
