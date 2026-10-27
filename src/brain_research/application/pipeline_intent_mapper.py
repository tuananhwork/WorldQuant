"""Pipeline intent mapper: normalize_pipeline_mode, FieldIntentMapper."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable, Mapping, Sequence

from brain_research.application.pipeline_intent_phases import (
    _CandidateSearch,
    _field_authoritative,
    _IntentMapping,
    _norm,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentMap,
    MappingKind,
)
from brain_research.domain.pipeline_mode import (
    normalize_pipeline_mode,
)

logger = logging.getLogger(__name__)


class FieldIntentMapper:
    """Map all card intents to authoritative fields, failing closed in real mode."""

    _authoritative_rotation_pool_size = 3

    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        *,
        mode: str = "enforced",
        intent_hints: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.mode = normalize_pipeline_mode(mode)
        # Fields the LLM grounded per intent (IntentGroundingService); no static vocabulary.
        self.intent_hints: dict[str, set[str]] = {
            _norm(intent): {_norm(name) for name in names}
            for intent, names in (intent_hints or {}).items()
        }

    def _candidates(
        self,
        intent: str,
        *,
        excluded_field_keys: frozenset[str] = frozenset(),
        regular_only: bool = True,
    ) -> list[tuple[CatalogField, MappingKind, float, str]]:
        return _CandidateSearch(self).run(
            intent=intent,
            excluded_field_keys=excluded_field_keys,
            regular_only=regular_only,
        )

    @staticmethod
    def _candidate_name_key(
        candidate: tuple[CatalogField, MappingKind, float, str],
    ) -> tuple[str, str, str]:
        field = candidate[0]
        return (
            _norm(field.name),
            _norm(field.field_name),
            _norm(field.field_role),
        )

    def _proxy_is_approved(
        self,
        card: CanonicalHypothesisCard,
        candidate: tuple[CatalogField, MappingKind, float, str],
        intent: str = "",
    ) -> bool:
        _field, kind, _, _ = candidate
        if kind is not MappingKind.APPROVED_PROXY:
            return True
        approved = {_norm(value) for value in card.allowed_proxy_intents}
        if not approved:
            # When allowed_proxy_intents is empty (e.g. open LLM exploration),
            # admit catalog proxies that are marked as APPROVED_PROXY.
            return True
        return bool(
            _norm(_field.name) in approved
            or _norm(_field.field_name) in approved
            or _norm(_field.field_role) in approved
            or (intent and _norm(intent) in approved)
            # If card's allowed_proxy_intents contains abstract economic intents (from target_intents[4:])
            # rather than explicit catalog field names, allow catalog-approved proxies for the required intent.
            or any(
                _norm(_field.name) in self.intent_hints.get(_norm(value), set())
                for value in card.allowed_proxy_intents
            )
        )

    @staticmethod
    def _is_excluded(
        field: CatalogField,
        excluded_field_keys: frozenset[str],
    ) -> bool:
        return any(
            _norm(value) in excluded_field_keys
            for value in (field.name, field.field_name)
            if value
        )

    def _authoritative_regular_candidates(
        self,
        card: CanonicalHypothesisCard,
        candidates: list[tuple[CatalogField, MappingKind, float, str]],
        intent: str = "",
    ) -> list[tuple[CatalogField, MappingKind, float, str]]:
        return [
            candidate
            for candidate in candidates
            if _field_authoritative(candidate[0])
            and str(candidate[0].metadata_status or "").strip().lower()
            not in {"unknown", ""}
            and candidate[0].is_event is not True
            and self._proxy_is_approved(card, candidate, intent=intent)
        ]

    def _select_candidate(
        self,
        card: CanonicalHypothesisCard,
        intent: str,
        candidates: list[tuple[CatalogField, MappingKind, float, str]],
        *,
        exclusion_snapshot: tuple[str, ...] = (),
    ) -> tuple[CatalogField, MappingKind, float, str]:
        """Select a replayable candidate without widening the authority contract."""

        if len(candidates) < 2:
            return candidates[0]
        eligible = self._authoritative_regular_candidates(
            card, candidates, intent=intent
        )
        target_pool = eligible if eligible else candidates
        pool = target_pool[: self._authoritative_rotation_pool_size]
        seed = f"{card.card_hash}:{card.hypothesis_id}:{_norm(intent)}"
        if exclusion_snapshot:
            seed += f":{json.dumps(exclusion_snapshot, separators=(',', ':'))}"
        offset = int.from_bytes(
            hashlib.sha256(seed.encode()).digest()[:8], "big"
        ) % len(pool)
        return pool[offset]

    def has_authoritative_fields(self) -> bool:
        """Whether the catalog contains any field safe for real-mode planning."""

        return any(_field_authoritative(field) for field in self.catalog.fields)

    def supported_intents(
        self,
        intents: list[str] | tuple[str, ...],
        *,
        require_authoritative: bool = False,
        regular_only: bool = False,
    ) -> list[str]:
        """Return intents with a usable catalog mapping, preserving input order."""

        supported: list[str] = []
        for intent in intents:
            value = str(intent).strip()
            if not value or value in supported:
                continue
            candidates = self._candidates(value)
            if regular_only:
                candidates = [
                    candidate
                    for candidate in candidates
                    if str(candidate[0].data_type or "").lower() == "matrix"
                    and candidate[0].is_event is not True
                ]
            if require_authoritative:
                candidates = [
                    candidate
                    for candidate in candidates
                    if _field_authoritative(candidate[0])
                ]
            if candidates:
                supported.append(value)
        return supported

    def map(
        self,
        card: CanonicalHypothesisCard,
        *,
        excluded_field_names: Iterable[str] | None = None,
        regular_only: bool = True,
    ) -> FieldIntentMap:
        return _IntentMapping(self).run(
            card=card,
            excluded_field_names=excluded_field_names,
            regular_only=regular_only,
        )

    map_intents = map
