"""Pipeline intent mapper: normalize_pipeline_mode, FieldIntentMapper."""

from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Iterable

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

logger = logging.getLogger(__name__)


def normalize_pipeline_mode(mode: object | None, *, default: str = "enforced") -> str:
    """Normalize rollout labels without allowing unknown modes to bypass gates."""

    normalized = str(mode or default).strip().lower()
    if normalized in {"live", "production", "real"}:
        return "enforced"
    if normalized in {"shadow", "canary", "enforced"}:
        return normalized
    return "enforced"


class FieldIntentMapper:
    """Map all card intents to authoritative fields, failing closed in real mode."""

    _authoritative_rotation_pool_size = 3

    def __init__(
        self, catalog: BrainCatalog | None = None, *, mode: str = "enforced"
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.mode = normalize_pipeline_mode(mode)

    _approved_proxy_names: dict[str, set[str]] = {
        "capital_efficiency": {
            "roic",
            "roa",
            "asset_turnover",
            "capital_turnover",
            "operating_income",
            "ebitda",
            "assets",
            "working_capital",
        },
        "operating_profitability": {
            "operating_income",
            "operating_margin",
            "ebit",
            "ebitda",
            "roic",
            "gross_profit",
            "sales",
            "net_income",
        },
        "sentiment_score": {
            "sent_sentiment_score",
            "news_sentiment",
            "sentiment",
            "snt_social_value",
            "snt_value",
        },
        "liquidity": {"adv20", "adv60", "turnover", "bid_ask_spread"},
        "volatility": {"returns", "realized_volatility", "volatility"},
        "cross_sectional_factor": {
            "returns",
            "close",
            "open",
            "volume",
            "vwap",
            "cap",
            "market_cap",
            "adv20",
            "turnover",
        },
        "roe": {"equity", "net_income", "roe", "fnd_roe", "operating_income"},
        "fnd_roe": {"equity", "net_income", "roe", "fnd_roe", "operating_income"},
        "roa": {"assets", "net_income", "roa", "fnd_roa", "operating_income"},
        "fnd_roa": {"assets", "net_income", "roa", "fnd_roa", "operating_income"},
        "roic": {
            "operating_income",
            "ebitda",
            "ebit",
            "assets",
            "working_capital",
            "roic",
        },
        "gross_margin": {"gross_profit", "sales", "gross_margin", "operating_income"},
        "operating_margin": {
            "operating_income",
            "ebit",
            "ebitda",
            "sales",
            "operating_margin",
        },
        "net_margin": {"net_income", "sales", "net_margin"},
        "asset_turnover": {"sales", "assets", "asset_turnover", "turnover"},
        "current_ratio": {"working_capital", "assets", "liabilities", "current_ratio"},
        "fnd_current_ratio": {
            "working_capital",
            "assets",
            "liabilities",
            "current_ratio",
        },
        "debt_equity": {"liabilities", "equity", "debt", "debt_equity"},
        "fnd_debt_to_equity": {"liabilities", "equity", "debt", "debt_equity"},
        "target_price": {
            "target_price_mean",
            "target_price",
            "eps_estimate_value",
            "analyst_revision_rank_derivative",
            "anl4_detailrecv4_est",
            "anl4_buy",
        },
        "revision_velocity": {
            "analyst_revision_rank_derivative",
            "eps_estimate_value",
            "eps_previous_estimate_value",
            "sales_estimate_average",
            "composite_factor_score_derivative",
        },
        "disagreement": {
            "sales_estimate_dispersion",
            "sales_estimate_standard_deviation",
            "net_income_stddev",
            "adj_net_income_stddev",
            "pretax_income_stddev",
            "shareholders_equity_stddev",
            "eps_revisions",
            "eps_est_revision",
        },
        "dispersion": {
            "sales_estimate_dispersion",
            "sales_estimate_standard_deviation",
            "net_income_stddev",
            "adj_net_income_stddev",
            "pretax_income_stddev",
            "shareholders_equity_stddev",
        },
        "surprise": {
            "analyst_revision_rank_derivative",
            "eps_estimate_value",
            "eps_previous_estimate_value",
            "sales_estimate_average",
            "composite_factor_score_derivative",
        },
        "earnings_drift": {
            "analyst_revision_rank_derivative",
            "eps_estimate_value",
            "eps_previous_estimate_value",
            "sales_estimate_average",
            "composite_factor_score_derivative",
        },
        "consensus_migration": {
            "analyst_revision_rank_derivative",
            "eps_estimate_value",
            "eps_previous_estimate_value",
            "sales_estimate_average",
            "sales_estimate_count_2",
        },
        "upgrade": {
            "analyst_revision_rank_derivative",
            "anl4_buy",
            "anl4_detailrecv4_est",
            "eps_estimate_value",
        },
        "analyst_estimates": {
            "analyst_revision_rank_derivative",
            "eps_estimate_value",
            "eps_previous_estimate_value",
            "sales_estimate_average",
            "sales_estimate_dispersion",
        },
        "earnings": {
            "operating_income",
            "net_income",
            "ebitda",
            "ebit",
            "sales",
            "cashflow_op",
        },
        "operating_cash_flow": {
            "cashflow_op",
            "fnd6_fcf",
            "operating_income",
            "ebitda",
        },
        "cash_flow": {"cashflow_op", "fnd6_fcf", "operating_income", "ebitda"},
        "free_cash_flow": {"cashflow_op", "fnd6_fcf", "operating_income"},
        "enterprise_value": {"cap", "assets", "debt", "equity"},
        "beta": {
            "beta_last_30_days_spy",
            "beta_last_360_days_spy",
            "beta_last_60_days_spy",
            "beta_last_90_days_spy",
        },
        "market_beta": {
            "beta_last_30_days_spy",
            "beta_last_360_days_spy",
            "beta_last_60_days_spy",
            "beta_last_90_days_spy",
        },
        "correlation": {
            "correlation_last_30_days_spy",
            "correlation_last_360_days_spy",
            "correlation_last_60_days_spy",
            "correlation_last_90_days_spy",
        },
        "market_correlation": {
            "correlation_last_30_days_spy",
            "correlation_last_360_days_spy",
            "correlation_last_60_days_spy",
            "correlation_last_90_days_spy",
        },
        "systematic_risk": {
            "systematic_risk_last_30_days",
            "beta_last_30_days_spy",
            "correlation_last_30_days_spy",
        },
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

    @staticmethod
    def _proxy_is_approved(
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
                _norm(_field.name)
                in FieldIntentMapper._approved_proxy_names.get(_norm(value), set())
                or _norm(_field.field_role)
                in FieldIntentMapper._approved_proxy_names.get(_norm(value), set())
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
