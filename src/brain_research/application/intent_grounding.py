"""LLM-owned grounding of economic intents onto catalog datafields.

Retrieval only narrows the catalog to a shortlist; the model decides which shortlisted
fields measure each intent and the result is validated against the catalog. Without a
model (or on any failure) nothing is grounded, so an intent stays unresolved instead of
being bound by a hardcoded vocabulary.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence

from brain_research.application.pipeline_intent_phases import (
    _field_authoritative,
    _field_metadata_tokens,
    _norm,
    _tokens,
)
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.llm_contracts.base import LLMClientProtocol
from brain_research.llm_contracts.intent_grounding import (
    GroundingCandidate,
    IntentGroundingInput,
    IntentGroundingRequest,
    IntentGroundingTask,
)

logger = logging.getLogger(__name__)

SHORTLIST_SIZE = 30
MAX_FIELDS_PER_INTENT = 6
_DESCRIPTION_CHARS = 200


def _eligible(field: CatalogField) -> bool:
    return (
        _field_authoritative(field)
        and str(field.data_type or "").lower() == "matrix"
        and field.is_event is not True
    )


def shortlist_fields(
    catalog: BrainCatalog, intent: str, *, limit: int = SHORTLIST_SIZE
) -> list[CatalogField]:
    """Metadata-overlap candidates for an intent, padded with each category's best covered fields."""
    intent_tokens = _tokens(intent)
    pool = [field for field in catalog.fields if _eligible(field)]

    def coverage(field: CatalogField) -> float:
        return field.coverage or 0.0

    matched = sorted(
        (f for f in pool if intent_tokens & _field_metadata_tokens(f)),
        key=lambda f: (
            -len(intent_tokens & _field_metadata_tokens(f)),
            -coverage(f),
            f.name,
        ),
    )[:limit]
    chosen = {f.name for f in matched}
    by_category: dict[str, list[CatalogField]] = {}
    for field in sorted(pool, key=lambda f: (-coverage(f), f.name)):
        by_category.setdefault(str(field.category or ""), []).append(field)
    categories = sorted(by_category, key=lambda c: (-len(by_category[c]), c))
    depth = 0
    while len(matched) < limit and any(depth < len(by_category[c]) for c in categories):
        for category in categories:
            if len(matched) >= limit:
                break
            if depth < len(by_category[category]):
                field = by_category[category][depth]
                if field.name not in chosen:
                    chosen.add(field.name)
                    matched.append(field)
        depth += 1
    return matched


def _brief(field: CatalogField) -> GroundingCandidate:
    return GroundingCandidate(
        name=field.name,
        category=str(field.category or ""),
        description=str(field.description or "")[:_DESCRIPTION_CHARS],
        data_type=str(field.data_type or ""),
        coverage=field.coverage,
    )


class IntentGroundingService:
    """Ask the model which catalog fields measure each not-yet-grounded intent."""

    def __init__(self, client: LLMClientProtocol | None) -> None:
        self.client = client
        self.task = IntentGroundingTask()

    def ground(
        self,
        catalog: BrainCatalog,
        intents: Sequence[str],
        *,
        statement: str = "",
        known: Mapping[str, Sequence[str]] | None = None,
    ) -> dict[str, list[str]]:
        """Return ``known`` extended with validated groundings for the missing intents."""
        hints: dict[str, list[str]] = {k: list(v) for k, v in (known or {}).items()}
        pending = list(
            dict.fromkeys(
                i.strip() for i in intents if i.strip() and _norm(i) not in hints
            )
        )
        if not pending or self.client is None:
            return hints
        shortlists = {i: shortlist_fields(catalog, i) for i in pending}
        payload = IntentGroundingInput(
            hypothesis_statement=statement[:1024],
            requests=[
                IntentGroundingRequest(
                    intent=intent, candidates=[_brief(f) for f in shortlists[intent]]
                )
                for intent in pending
            ][:16],
        )
        try:
            output = self.task.execute(self.client, payload)
        except Exception:
            logger.warning(
                "Intent grounding failed; intents stay unresolved", exc_info=True
            )
            return hints
        by_key = {_norm(i): i for i in pending}
        for grounding in output.groundings:
            intent = by_key.get(_norm(grounding.intent))
            if intent is None:
                continue
            allowed = {f.name.lower(): f.name for f in shortlists[intent]}
            selected = list(
                dict.fromkeys(
                    allowed[name.strip().lower()]
                    for name in grounding.selected_fields
                    if name.strip().lower() in allowed
                )
            )[:MAX_FIELDS_PER_INTENT]
            hints[_norm(intent)] = selected
        return hints
