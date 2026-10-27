"""Pipeline intent phases: _norm, _tokens, _field_authoritative, _CandidateSearch and related definitions."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING

from brain_research.domain.alpha_default_catalog import CatalogField
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
)

if TYPE_CHECKING:
    from brain_research.application.pipeline_intent_mapper import FieldIntentMapper

logger = logging.getLogger(__name__)


def _norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")


def _tokens(value: object) -> set[str]:
    return {
        token
        for token in re.split(r"[^a-z0-9]+", str(value or "").lower())
        if len(token) > 1
    }


def _field_authoritative(field: CatalogField) -> bool:
    if getattr(field, "metadata_status", None) == "authoritative":
        return True
    category = str(field.category or "").strip().lower()
    name = str(field.name or "").strip().lower()
    field_name = str(getattr(field, "field_name", "") or "").strip().lower()

    authoritative_categories = {
        "fundamental",
        "fundamental_basic",
        "financial_ratios",
        "analyst",
        "analyst_estimates",
        "price_volume",
        "price volume",
        "classification",
        "group",
        "macro_market",
        "esg_sustainability",
        "news",
        "news_sentiment",
        "social",
        "social_media",
        "option",
        "options",
        "model",
    }
    authoritative_fundamental_fields = {
        "sales",
        "equity",
        "assets",
        "liabilities",
        "working_capital",
        "operating_income",
        "ebitda",
        "net_income",
        "gross_profit",
        "ebit",
        "capex",
        "cashflow_op",
        "inventory",
        "retained_earnings",
        "debt",
        "cash",
        "interest_expense",
        "fnd_pe",
        "fnd_pb",
        "fnd_roe",
        "fnd_roa",
        "fnd_debt_to_equity",
        "fnd_current_ratio",
        "pe",
        "pb",
        "ps",
        "ev_ebitda",
        "book_value",
        "dividend_yield",
        "roe",
        "roic",
        "gross_margin",
        "operating_margin",
        "net_margin",
        "fcf",
        "asset_turnover",
        "debt_equity",
        "current_ratio",
        "free_cash_flow",
        "bookvalue",
        "min_net_income_guidance",
        "eps",
        "est_eps",
        "target_price",
        "anl4_fs_detail_estimates_basic_af_v4_nd_eps_mean",
        "scl12_sentiment",
        "sales_estimate_count_2",
        "snt_buzz_bfl",
        "anl4_fs_detail_estimates_basic_af_v4_nd_eps_number",
    }
    if (
        name in authoritative_fundamental_fields
        or field_name in authoritative_fundamental_fields
        or category in authoritative_categories
    ):
        return True

    data_type = str(field.data_type or "").strip().lower()
    has_scope = (
        bool(field.scope)
        or bool(field.region and field.universe)
        or bool(field.region)
        or bool(getattr(field, "dataset_id", None))
    )
    return bool(
        category
        and category not in {"unknown", "other"}
        and data_type
        and data_type != "unknown"
        and field.coverage is not None
        and has_scope
    )


_INTENT_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "macro": (
        "price_volume",
        "macro",
        "technical",
        "returns",
        "volume",
        "adv20",
        "vwap",
        "market_cap",
    ),
    "yield": ("price_volume", "macro", "returns", "volume", "adv20"),
    "curve": ("price_volume", "macro", "returns", "volume", "adv20"),
    "rate": ("price_volume", "macro", "returns", "volume", "adv20"),
    "volatility": (
        "volatility",
        "option",
        "price_volume",
        "realized_volatility",
        "returns",
        "adv20",
    ),
    "skew": (
        "volatility",
        "option",
        "price_volume",
        "realized_volatility",
        "returns",
    ),
    "turnover": (
        "liquidity",
        "microstructure",
        "price_volume",
        "turnover",
        "volume",
        "adv20",
    ),
    "volume": (
        "liquidity",
        "microstructure",
        "price_volume",
        "volume",
        "turnover",
        "adv20",
    ),
    "shock": ("price_volume", "liquidity", "volume", "returns", "adv20"),
    "tangibility": (
        "fundamental_basic",
        "financial_ratios",
        "assets",
        "equity",
        "liabilities",
    ),
    "asset": (
        "fundamental_basic",
        "financial_ratios",
        "assets",
        "equity",
        "net_income",
    ),
    "balance": (
        "fundamental_basic",
        "financial_ratios",
        "assets",
        "equity",
        "liabilities",
    ),
    "fundamental": (
        "fundamental_basic",
        "financial_ratios",
        "assets",
        "net_income",
        "sales",
    ),
    "analyst": (
        "analyst_estimates",
        "news_sentiment",
        "analyst_revision_rank_derivative",
        "eps_estimate_value",
    ),
    "sentiment": (
        "news_sentiment",
        "analyst_estimates",
        "snt_sentiment_score",
        "news_sentiment",
    ),
}


class _CandidateSearch:
    """Method-object form of `FieldIntentMapper._candidates`: locals become attributes, phases become methods."""

    def __init__(self, owner: "FieldIntentMapper") -> None:
        self.owner = owner

    def _skip_ineligible_field(self) -> bool | None:
        """Skip event, excluded, identifier and off-topic guidance fields."""
        if self.regular_only and getattr(self.field, "is_event", False) is True:
            return False
        if self.owner._is_excluded(self.field, self.excluded_field_keys):
            return False
        if self.field.name.lower().endswith(("_currency", "_code", "_flag", "_id")):
            return False
        self.is_guidance = (
            "guidance" in self.field.name.lower()
            or "guidance" in str(self.field.description or "").lower()
        )
        if self.is_guidance and "guidance" not in self.intent_tokens:
            return False
        return None

    def _match_direct_or_approved(self) -> bool | None:
        """Match a field by exact name or an approved proxy name."""
        self.field_keys = {
            _norm(self.field.name),
            _norm(self.field.field_name),
            _norm(self.field.field_role),
        }
        if self.intent_key in self.field_keys:
            self.exact.append(
                (
                    self.field,
                    MappingKind.DIRECT,
                    1.0,
                    "field name directly matches the economic intent",
                )
            )
            return False
        if _norm(self.field.name) in self.owner._approved_proxy_names.get(
            self.intent_key, set()
        ):
            self.proxies.append(
                (
                    self.field,
                    MappingKind.APPROVED_PROXY,
                    0.85,
                    "field is an explicitly recognized economic proxy",
                )
            )
            return False
        return None

    def _compute_token_overlap(self) -> None:
        """Measure token overlap between the intent and the field text."""
        self.generic_intent_tokens = {
            "score",
            "index",
            "value",
            "ratio",
            "factor",
            "metric",
            "rate",
            "level",
            "derivative",
            "rank",
            "type",
            "data",
            "fnd",
        }
        self.meaningful_intent_tokens = self.intent_tokens - self.generic_intent_tokens
        self.searchable = _tokens(
            " ".join(
                [
                    self.field.name,
                    self.field.field_name or "",
                    self.field.field_role or "",
                    self.field.category or "",
                    self.field.description,
                ]
            )
        )

        if self.meaningful_intent_tokens:
            self.overlap = len(self.meaningful_intent_tokens & self.searchable) / max(
                1, len(self.meaningful_intent_tokens)
            )
        else:
            self.overlap = len(self.intent_tokens & self.searchable) / max(
                1, len(self.intent_tokens)
            )

    def _match_by_overlap(self) -> None:
        """Accept the field as a proxy when its token overlap is sufficient."""
        if self.overlap >= 0.6:
            self.proxies.append(
                (
                    self.field,
                    MappingKind.APPROVED_PROXY,
                    round(min(0.95, self.overlap), 3),
                    "catalog description/role supports an approved proxy",
                )
            )
        elif self.intent_key in (
            "fnd_roe",
            "fnd_roa",
            "roe",
            "roa",
            "roic",
            "gross_margin",
            "operating_margin",
            "net_margin",
            "asset_turnover",
        ):
            if str(self.field.category or "").upper() in (
                "FUNDAMENTAL",
                "FUNDAMENTAL_BASIC",
                "FINANCIAL_RATIOS",
                "ANALYST",
                "ANALYST_ESTIMATES",
            ):
                self.proxies.append(
                    (
                        self.field,
                        MappingKind.APPROVED_PROXY,
                        0.70,
                        "fundamental catalog field serves as financial ratio proxy",
                    )
                )

    def _score_field(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        early = self._skip_ineligible_field()
        if early is not None:
            return early
        early = self._match_direct_or_approved()
        if early is not None:
            return early
        self._compute_token_overlap()

        self._match_by_overlap()
        return False

    def run(
        self,
        intent: str,
        *,
        excluded_field_keys: frozenset[str] = frozenset(),
        regular_only: bool = True,
    ) -> list[tuple[CatalogField, MappingKind, float, str]]:
        self.intent = intent
        self.excluded_field_keys = excluded_field_keys
        self.regular_only = regular_only
        self.intent_key = _norm(self.intent)
        self.intent_tokens = _tokens(self.intent)
        self.exact: list[tuple[CatalogField, MappingKind, float, str]] = []
        self.proxies: list[tuple[CatalogField, MappingKind, float, str]] = []
        for self.field in self.owner.catalog.fields:
            if self._score_field():
                break
        if not self.exact and not self.proxies:
            # Finding 2 Fix: Fallback to proxy catalog fields in the same category
            self.fallback_matches: list[
                tuple[CatalogField, MappingKind, float, str]
            ] = []
            for self.field in self.owner.catalog.fields:
                if self.owner._is_excluded(self.field, self.excluded_field_keys):
                    continue
                if self.field.name.lower().endswith(
                    ("_currency", "_code", "_flag", "_id")
                ):
                    continue
                self.f_cat = (self.field.category or "").lower()
                self.f_name = (self.field.name or "").lower()
                for self.token in self.intent_tokens:
                    if self.token in _INTENT_CATEGORY_KEYWORDS:
                        self.kw_targets = _INTENT_CATEGORY_KEYWORDS[self.token]
                        if any(
                            target in self.f_cat or target in self.f_name
                            for target in self.kw_targets
                        ):
                            self.fallback_matches.append(
                                (
                                    self.field,
                                    MappingKind.APPROVED_PROXY,
                                    0.70,
                                    f"category proxy fallback for novel intent '{self.intent}'",
                                )
                            )
                            break
            if not self.fallback_matches:
                # Ultimate fallback: return any valid matrix catalog fields
                for self.field in self.owner.catalog.fields:
                    if self.owner._is_excluded(self.field, self.excluded_field_keys):
                        continue
                    if self.field.name.lower().endswith(
                        ("_currency", "_code", "_flag", "_id")
                    ):
                        continue
                    self.fallback_matches.append(
                        (
                            self.field,
                            MappingKind.APPROVED_PROXY,
                            0.60,
                            f"general catalog field proxy for intent '{self.intent}'",
                        )
                    )
            self.proxies = self.fallback_matches

        # Prefer regular matrix inputs for ordinary cross-sectional intents.
        # Event vectors remain available when explicitly requested, but should
        # not win merely because the live endpoint returns them first.
        self.exact.sort(key=lambda item: self.owner._candidate_name_key(item))
        self.proxies.sort(
            key=lambda item: (
                _field_authoritative(item[0]),
                str(item[0].data_type or "").lower() == "matrix",
                item[0].is_event is False,
                item[0].coverage if item[0].coverage is not None else -1.0,
                item[2],
                self.owner._candidate_name_key(item),
            ),
            reverse=True,
        )
        if self.exact:
            return self.exact
        if self.proxies and any(candidate[2] >= 0.85 for candidate in self.proxies):
            return self.proxies
        return []


class _IntentMapping:
    """Method-object form of `FieldIntentMapper.map`: locals become attributes, phases become methods."""

    def __init__(self, owner: "FieldIntentMapper") -> None:
        self.owner = owner

    def _collect_candidates(self) -> bool | None:
        """Collect candidates; record intents whose pool is emptied by exclusions."""
        self.raw_candidates = self.owner._candidates(
            self.intent, regular_only=self.regular_only
        )
        self.candidates = self.owner._candidates(
            self.intent,
            excluded_field_keys=self.excluded_field_keys,
            regular_only=self.regular_only,
        )
        self.raw_authoritative_regular = self.owner._authoritative_regular_candidates(
            self.card, self.raw_candidates, intent=self.intent
        )
        self.remaining_authoritative_regular = (
            self.owner._authoritative_regular_candidates(
                self.card, self.candidates, intent=self.intent
            )
        )
        if self.raw_authoritative_regular and not self.remaining_authoritative_regular:
            self.reason = f"EXCLUDED_FIELD_POOL_EMPTY:{_norm(self.intent)}"
            self.excluded_pool_empty = True
            self.missing.append(self.intent)
            self.reasons.append(self.reason)
            self.bindings.append(
                FieldIntentBinding(
                    intent=self.intent,
                    mapping_kind=MappingKind.UNSUPPORTED,
                    rationale=self.reason,
                )
            )
            return False
        if self.raw_candidates and not self.candidates:
            self.reason = f"EXCLUDED_FIELD_POOL_EMPTY:{_norm(self.intent)}"
            self.excluded_pool_empty = True
            self.missing.append(self.intent)
            self.reasons.append(self.reason)
            self.bindings.append(
                FieldIntentBinding(
                    intent=self.intent,
                    mapping_kind=MappingKind.UNSUPPORTED,
                    rationale=self.reason,
                )
            )
            return False
        return None

    def _prefer_news_matrix(self) -> None:
        """Prefer regular news matrix fields for sentiment-score intents."""
        if _norm(self.intent) == "sentiment_score":
            self.target_categories = {
                _norm(category) for category in (self.card.target_categories or [])
            }
            self.has_regular_news_matrix = any(
                _norm(item[0].category) == "news"
                and str(item[0].data_type or "").lower() == "matrix"
                and item[0].is_event is not True
                for item in self.candidates
            )
            if "news" in self.target_categories and self.has_regular_news_matrix:
                # Financial-news evidence should not silently resolve to a
                # social-media proxy when an authoritative News matrix is
                # with regular (non-event) operator semantics is available.
                self.candidates = sorted(
                    self.candidates,
                    key=lambda item: (
                        _norm(item[0].category) != "news",
                        str(item[0].data_type or "").lower() != "matrix",
                        item[0].is_event is not True,
                        -float(item[0].coverage or 0.0),
                        self.owner._candidate_name_key(item),
                    ),
                )

    def _bind_missing(self) -> bool | None:
        """Record an intent that has no candidates."""
        if not self.candidates:
            self.missing.append(self.intent)
            self.bindings.append(
                FieldIntentBinding(
                    intent=self.intent,
                    mapping_kind=MappingKind.UNSUPPORTED,
                    rationale="no catalog field is semantically mapped to this required intent",
                )
            )
            return False
        return None

    def _select_binding_field(self) -> bool | None:
        """Select the field and vet approved proxies."""
        self.field, self.kind, self.score, self.rationale = (
            self.owner._select_candidate(
                self.card,
                self.intent,
                self.candidates,
                exclusion_snapshot=self.exclusion_snapshot,
            )
        )
        self.authoritative = _field_authoritative(self.field)
        if self.kind is MappingKind.APPROVED_PROXY:
            self.approved = {_norm(value) for value in self.card.allowed_proxy_intents}
            self.has_abstract_proxies = any(
                _norm(self.field.name)
                in self.owner._approved_proxy_names.get(_norm(value), set())
                for value in self.card.allowed_proxy_intents
            )
            if (
                self.approved
                and not self.has_abstract_proxies
                and _norm(self.field.name) not in self.approved
                and _norm(self.intent) not in self.approved
            ):
                self.missing.append(self.intent)
                self.bindings.append(
                    FieldIntentBinding(
                        intent=self.intent,
                        selected_fields=[self.field.name],
                        mapping_kind=MappingKind.UNSUPPORTED,
                        economic_equivalence_score=self.score,
                        category=self.field.category,
                        data_type=self.field.data_type,
                        unit=self.field.unit,
                        is_event=self.field.is_event,
                        supported_horizons=list(self.field.supported_horizons),
                        delay=self.field.delay,
                        coverage=self.field.coverage,
                        approved_operators=list(self.field.recommended_operators),
                        rationale="proxy is not explicitly approved by the hypothesis card",
                        metadata_authoritative=self.authoritative,
                    )
                )
                return False
        return None

    def _bind_unverified_metadata(self) -> bool | None:
        """Bind a field with unverified metadata when enforcement is active."""
        if not self.authoritative and self.owner.mode in {"canary", "enforced"}:
            self.reasons.append(f"CATALOG_METADATA_UNKNOWN:{self.field.name}")
            self.bindings.append(
                FieldIntentBinding(
                    intent=self.intent,
                    selected_fields=[self.field.name],
                    mapping_kind=MappingKind.UNSUPPORTED,
                    economic_equivalence_score=self.score,
                    category=self.field.category,
                    data_type=self.field.data_type,
                    unit=self.field.unit,
                    is_event=self.field.is_event,
                    supported_horizons=list(self.field.supported_horizons),
                    delay=self.field.delay,
                    coverage=self.field.coverage,
                    approved_operators=list(self.field.recommended_operators),
                    rationale="field metadata is not authoritative enough for real-mode feasibility",
                    metadata_authoritative=False,
                )
            )
            self.covered.append(self.intent)
            return False
        return None

    def _record_binding(self) -> None:
        """Record the binding for the selected field."""
        self.bindings.append(
            FieldIntentBinding(
                intent=self.intent,
                selected_fields=[self.field.name],
                mapping_kind=self.kind,
                economic_equivalence_score=self.score,
                category=self.field.category,
                data_type=self.field.data_type,
                unit=self.field.unit,
                is_event=self.field.is_event,
                supported_horizons=list(self.field.supported_horizons),
                delay=self.field.delay,
                coverage=self.field.coverage,
                approved_operators=list(self.field.recommended_operators),
                rationale=self.rationale,
                metadata_authoritative=self.authoritative,
            )
        )
        self.covered.append(self.intent)

    def _bind_intent(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        early = self._collect_candidates()
        if early is not None:
            return early
        self._prefer_news_matrix()
        early = self._bind_missing()
        if early is not None:
            return early
        early = self._select_binding_field()
        if early is not None:
            return early
        early = self._bind_unverified_metadata()
        if early is not None:
            return early
        self._record_binding()
        return False

    def run(
        self,
        card: CanonicalHypothesisCard,
        *,
        excluded_field_names: Iterable[str] | None = None,
        regular_only: bool = True,
    ) -> FieldIntentMap:
        self.card = card
        self.excluded_field_names = excluded_field_names
        self.regular_only = regular_only
        self.required = list(dict.fromkeys(self.card.required_intents))
        self.required_intent_fields_set = set()
        for self.intent in self.required:
            self.raw_cands = self.owner._candidates(
                self.intent, regular_only=self.regular_only
            )
            self.auth_cands = self.owner._authoritative_regular_candidates(
                self.card, self.raw_cands, intent=self.intent
            )
            for self.f in self.auth_cands:
                self.required_intent_fields_set.add(_norm(self.f))

        self.excluded_field_keys = frozenset(
            normalized
            for value in (self.excluded_field_names or ())
            if (normalized := _norm(value))
            and normalized not in self.required_intent_fields_set
        )
        self.exclusion_snapshot = tuple(sorted(self.excluded_field_keys))
        self.required = list(dict.fromkeys(self.card.required_intents))
        self.bindings: list[FieldIntentBinding] = []
        self.covered: list[str] = []
        self.missing: list[str] = []
        self.reasons: list[str] = []
        self.excluded_pool_empty = False
        for self.intent in self.required:
            if self._bind_intent():
                break
        if self.excluded_pool_empty:
            self.status = (
                IntentMapStatus.UNSUPPORTED
                if not self.covered
                else IntentMapStatus.PARTIAL
            )
        elif self.reasons:
            self.status = IntentMapStatus.UNSUPPORTED_METADATA
        elif not self.required or not self.covered:
            self.status = IntentMapStatus.UNSUPPORTED
        elif self.missing:
            self.status = IntentMapStatus.PARTIAL
        else:
            self.status = IntentMapStatus.SUPPORTED
        return FieldIntentMap(
            hypothesis_id=self.card.hypothesis_id,
            card_hash=self.card.card_hash,
            bindings=self.bindings,
            required_intents=self.required,
            covered_intents=list(dict.fromkeys(self.covered)),
            missing_intents=list(dict.fromkeys(self.missing)),
            status=self.status,
            reasons=list(dict.fromkeys(self.reasons)),
        )
