"""Contract-first guards for the v2 alpha research pipeline.

The existing graph has a deliberately broad compatibility surface.  This
module adds the stricter contracts as pure, deterministic functions so they
can run in shadow mode, be tested without a browser/LLM, and become the sole
admission decision in enforced mode.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Iterable, Sequence
from typing import Any, Literal

from pydantic import Field

from brain_research.application.ast_validator import (
    check_add_accumulation,
    check_group_logical_operators,
    check_group_operator_unit_and_arity,
    check_normalize_arity,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    CandidateExperiment,
    CanonicalHypothesisCard,
    ExpressionCoverage,
    ExpressionCoverageStatus,
    FieldIntentBinding,
    FieldIntentMap,
    IntentMapStatus,
    MappingKind,
    ResearchHypothesis,
    ResearchPacket,
    StrictModel,
    TransferabilityStatus,
)
from brain_research.domain.transformations import has_unconstrained_divide

logger = logging.getLogger(__name__)


def _norm(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value or "").lower()).strip("_")


def _tokens(value: object) -> set[str]:
    return {
        token
        for token in re.split(r"[^a-z0-9]+", str(value or "").lower())
        if len(token) > 1
    }


def normalize_pipeline_mode(mode: object | None, *, default: str = "enforced") -> str:
    """Normalize rollout labels without allowing unknown modes to bypass gates."""

    normalized = str(mode or default).strip().lower()
    if normalized in {"live", "production", "real"}:
        return "enforced"
    if normalized in {"shadow", "canary", "enforced"}:
        return normalized
    return "enforced"


class CardParityResult(StrictModel):
    """Result of checking that every structured view agrees with the card."""

    passed: bool
    reasons: list[str] = Field(default_factory=list)
    hypothesis_id: str | None = None
    card_hash: str | None = None


class ClaimResolutionResult(StrictModel):
    """Resolution and transferability result for research claims."""

    status: TransferabilityStatus
    resolved_claim_ids: list[str] = Field(default_factory=list)
    unresolved_claim_ids: list[str] = Field(default_factory=list)
    relevant_claim_ids: list[str] = Field(default_factory=list)
    regime_context_claim_ids: list[str] = Field(default_factory=list)
    reason: str = ""


class ExpressionGateResult(StrictModel):
    """Ordered pre-simulation gate result."""

    passed: bool
    simulation_allowed: bool
    status: ExpressionCoverageStatus
    blocking_gate: str | None = None
    reasons: list[str] = Field(default_factory=list)
    coverage: ExpressionCoverage
    card_parity: CardParityResult | None = None
    semantic_signature: str = ""
    shadow_only: bool = False


def validate_card_parity(
    card: CanonicalHypothesisCard,
    *,
    structured_hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
    packet: ResearchPacket | dict[str, Any] | None = None,
) -> CardParityResult:
    """Reject a structured view that diverges from the immutable card."""

    reasons: list[str] = []
    for label, value in (
        ("structured_hypothesis", structured_hypothesis),
        ("research_packet", packet),
    ):
        if value is None:
            continue
        raw = (
            value.model_dump(mode="json")
            if isinstance(value, StrictModel)
            else dict(value)
        )
        identifier = raw.get("hypothesis_id")
        if identifier and str(identifier) != card.hypothesis_id:
            reasons.append(f"{label.upper()}_HYPOTHESIS_ID_MISMATCH")
        lineage = raw.get("lineage_id")
        if lineage and str(lineage) != card.lineage_id:
            reasons.append(f"{label.upper()}_LINEAGE_ID_MISMATCH")
        statement = raw.get("statement") or raw.get("hypothesis")
        if statement and str(statement).strip() != card.statement.strip():
            reasons.append(f"{label.upper()}_STATEMENT_MISMATCH")
        mechanism = raw.get("mechanism") or raw.get("economic_mechanism")
        if (
            mechanism
            and card.economic_mechanism
            and _norm(mechanism) != _norm(card.economic_mechanism)
        ):
            reasons.append(f"{label.upper()}_MECHANISM_MISMATCH")
        direction = raw.get("expected_direction")
        if isinstance(direction, dict):
            direction = direction.get("value")
        if direction and str(direction).lower() != str(card.expected_direction).lower():
            reasons.append(f"{label.upper()}_DIRECTION_MISMATCH")
        horizon = raw.get("holding_horizon_days")
        if horizon is None and isinstance(raw.get("horizon"), dict):
            horizon = raw["horizon"].get("value")
        if horizon is not None and int(horizon) != card.holding_horizon_days:
            reasons.append(f"{label.upper()}_HORIZON_MISMATCH")
        supplied_hash = raw.get("card_hash")
        if supplied_hash and str(supplied_hash) != card.card_hash:
            reasons.append(f"{label.upper()}_CARD_HASH_MISMATCH")
    return CardParityResult(
        passed=not reasons,
        reasons=list(dict.fromkeys(reasons)),
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
    )


def card_from_inputs(
    hypothesis: ResearchHypothesis | dict[str, Any],
    *,
    packet: ResearchPacket | None = None,
    goal: Any | None = None,
    **kwargs: Any,
) -> CanonicalHypothesisCard:
    """Small public adapter used by nodes and callers migrating from legacy state."""

    return CanonicalHypothesisCard.from_hypothesis(
        hypothesis,
        packet=packet,
        goal=goal,
        **kwargs,
    )


class ResearchSourceGate:
    """Resolve claims and classify source transferability before planning."""

    _macro_tiers = {"official-macro", "macro", "fred", "worldbank", "oecd"}

    def evaluate(
        self,
        card: CanonicalHypothesisCard,
        packet: ResearchPacket | None,
        *,
        target_asset_class: str = "equity",
        target_universe: str | None = None,
        field_intent_map: FieldIntentMap | None = None,
    ) -> ClaimResolutionResult:
        if packet is None:
            return ClaimResolutionResult(
                status=TransferabilityStatus.UNVERIFIED,
                reason="research packet is absent",
            )
        claims = {claim.claim_id: claim for claim in packet.claims}
        requested = list(card.supporting_claim_ids)
        resolved = [claim_id for claim_id in requested if claim_id in claims]
        unresolved = [claim_id for claim_id in requested if claim_id not in claims]
        if not requested:
            unresolved = ["<missing-supporting-claim-id>"]
        mechanism_terms = _tokens(card.economic_mechanism) | _tokens(
            card.required_intents
        )
        relevant: list[str] = []
        regime: list[str] = []
        source_tiers: list[str] = []
        for claim_id in resolved:
            claim = claims[claim_id]
            tier = str(claim.source_tier).lower()
            source_tiers.append(tier)
            claim_terms = _tokens(claim.text)
            if (
                tier in self._macro_tiers
                or "fred" in " ".join(claim.source_ids).lower()
            ):
                regime.append(claim_id)
            elif not mechanism_terms or mechanism_terms & claim_terms:
                relevant.append(claim_id)
        if unresolved:
            return ClaimResolutionResult(
                status=TransferabilityStatus.BLOCKED,
                resolved_claim_ids=resolved,
                unresolved_claim_ids=unresolved,
                relevant_claim_ids=relevant,
                regime_context_claim_ids=regime,
                reason="one or more supporting claim IDs do not resolve in the research packet",
            )
        if not relevant:
            if (
                field_intent_map is not None
                and field_intent_map.status is IntentMapStatus.SUPPORTED
            ):
                return ClaimResolutionResult(
                    status=TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION,
                    resolved_claim_ids=resolved,
                    unresolved_claim_ids=[],
                    relevant_claim_ids=[],
                    regime_context_claim_ids=regime,
                    reason=(
                        "Transferred with Catalog-Grounded Justification: "
                        "academic claims degraded but Brain catalog authoritatively supports required intents."
                    ),
                )
            status = (
                TransferabilityStatus.NOT_TRANSFERABLE
                if regime
                else TransferabilityStatus.UNVERIFIED
            )
            return ClaimResolutionResult(
                status=status,
                resolved_claim_ids=resolved,
                unresolved_claim_ids=[],
                relevant_claim_ids=[],
                regime_context_claim_ids=regime,
                reason=(
                    "macro evidence is regime context only and cannot be sole stock-level evidence"
                    if regime
                    else "resolved claims do not establish the card's economic mechanism"
                ),
            )
        source_universe = _norm(card.source_universe)
        target = _norm(target_universe or card.target_universe)
        same_universe = (
            not source_universe
            or source_universe == target
            or target in source_universe
        )
        if same_universe and not regime:
            status = TransferabilityStatus.DIRECT
            reason = (
                "resolved relevant evidence targets the active asset class/universe"
            )
        else:
            status = TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION
            reason = (
                "relevant mechanism is transferred across source scope with explicit justification; "
                "exploration only"
            )
        return ClaimResolutionResult(
            status=status,
            resolved_claim_ids=resolved,
            unresolved_claim_ids=[],
            relevant_claim_ids=relevant,
            regime_context_claim_ids=regime,
            reason=reason,
        )

    check = evaluate


SourceTransferabilityEvaluator = ResearchSourceGate


def set_card_transferability(
    card: CanonicalHypothesisCard,
    result: ClaimResolutionResult,
) -> CanonicalHypothesisCard:
    """Return a new card with transferability status and a recomputed hash."""

    data = card.model_dump(mode="json", exclude={"card_hash"})
    data["transferability_status"] = result.status
    data["transferability_reason"] = result.reason
    return CanonicalHypothesisCard.model_validate(data)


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


def _operator_authoritative(operator: CatalogOperator) -> bool:
    return bool(
        operator.name
        and operator.min_args <= operator.max_args
        and (operator.signature or operator.definition)
        and str(operator.category or "").strip()
        and str(operator.metadata_status or "authoritative").lower()
        not in {"unknown", ""}
    )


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
        intent_key = _norm(intent)
        intent_tokens = _tokens(intent)
        exact: list[tuple[CatalogField, MappingKind, float, str]] = []
        proxies: list[tuple[CatalogField, MappingKind, float, str]] = []
        for field in self.catalog.fields:
            if regular_only and getattr(field, "is_event", False) is True:
                continue
            if self._is_excluded(field, excluded_field_keys):
                continue
            if field.name.lower().endswith(("_currency", "_code", "_flag", "_id")):
                continue
            is_guidance = (
                "guidance" in field.name.lower()
                or "guidance" in str(field.description or "").lower()
            )
            if is_guidance and "guidance" not in intent_tokens:
                continue
            field_keys = {
                _norm(field.name),
                _norm(field.field_name),
                _norm(field.field_role),
            }
            if intent_key in field_keys:
                exact.append(
                    (
                        field,
                        MappingKind.DIRECT,
                        1.0,
                        "field name directly matches the economic intent",
                    )
                )
                continue
            if _norm(field.name) in self._approved_proxy_names.get(intent_key, set()):
                proxies.append(
                    (
                        field,
                        MappingKind.APPROVED_PROXY,
                        0.85,
                        "field is an explicitly recognized economic proxy",
                    )
                )
                continue
            generic_intent_tokens = {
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
            meaningful_intent_tokens = intent_tokens - generic_intent_tokens
            searchable = _tokens(
                " ".join(
                    [
                        field.name,
                        field.field_name or "",
                        field.field_role or "",
                        field.category or "",
                        field.description,
                    ]
                )
            )

            if meaningful_intent_tokens:
                overlap = len(meaningful_intent_tokens & searchable) / max(
                    1, len(meaningful_intent_tokens)
                )
            else:
                overlap = len(intent_tokens & searchable) / max(1, len(intent_tokens))

            if overlap >= 0.6:
                proxies.append(
                    (
                        field,
                        MappingKind.APPROVED_PROXY,
                        round(min(0.95, overlap), 3),
                        "catalog description/role supports an approved proxy",
                    )
                )
            elif intent_key in (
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
                if str(field.category or "").upper() in (
                    "FUNDAMENTAL",
                    "FUNDAMENTAL_BASIC",
                    "FINANCIAL_RATIOS",
                    "ANALYST",
                    "ANALYST_ESTIMATES",
                ):
                    proxies.append(
                        (
                            field,
                            MappingKind.APPROVED_PROXY,
                            0.70,
                            "fundamental catalog field serves as financial ratio proxy",
                        )
                    )
        if not exact and not proxies:
            # Finding 2 Fix: Fallback to proxy catalog fields in the same category
            category_keywords = {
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
            fallback_matches: list[tuple[CatalogField, MappingKind, float, str]] = []
            for field in self.catalog.fields:
                if self._is_excluded(field, excluded_field_keys):
                    continue
                if field.name.lower().endswith(("_currency", "_code", "_flag", "_id")):
                    continue
                f_cat = (field.category or "").lower()
                f_name = (field.name or "").lower()
                for token in intent_tokens:
                    if token in category_keywords:
                        kw_targets = category_keywords[token]
                        if any(
                            target in f_cat or target in f_name for target in kw_targets
                        ):
                            fallback_matches.append(
                                (
                                    field,
                                    MappingKind.APPROVED_PROXY,
                                    0.70,
                                    f"category proxy fallback for novel intent '{intent}'",
                                )
                            )
                            break
            if not fallback_matches:
                # Ultimate fallback: return any valid matrix catalog fields
                for field in self.catalog.fields:
                    if self._is_excluded(field, excluded_field_keys):
                        continue
                    if field.name.lower().endswith(
                        ("_currency", "_code", "_flag", "_id")
                    ):
                        continue
                    fallback_matches.append(
                        (
                            field,
                            MappingKind.APPROVED_PROXY,
                            0.60,
                            f"general catalog field proxy for intent '{intent}'",
                        )
                    )
            proxies = fallback_matches

        # Prefer regular matrix inputs for ordinary cross-sectional intents.
        # Event vectors remain available when explicitly requested, but should
        # not win merely because the live endpoint returns them first.
        exact.sort(key=lambda item: self._candidate_name_key(item))
        proxies.sort(
            key=lambda item: (
                _field_authoritative(item[0]),
                str(item[0].data_type or "").lower() == "matrix",
                item[0].is_event is False,
                item[0].coverage if item[0].coverage is not None else -1.0,
                item[2],
                self._candidate_name_key(item),
            ),
            reverse=True,
        )
        if exact:
            return exact
        if proxies and any(candidate[2] >= 0.85 for candidate in proxies):
            return proxies
        return []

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
        required = list(dict.fromkeys(card.required_intents))
        required_intent_fields_set = set()
        for intent in required:
            raw_cands = self._candidates(intent, regular_only=regular_only)
            auth_cands = self._authoritative_regular_candidates(
                card, raw_cands, intent=intent
            )
            for f in auth_cands:
                required_intent_fields_set.add(_norm(f))

        excluded_field_keys = frozenset(
            normalized
            for value in (excluded_field_names or ())
            if (normalized := _norm(value))
            and normalized not in required_intent_fields_set
        )
        exclusion_snapshot = tuple(sorted(excluded_field_keys))
        required = list(dict.fromkeys(card.required_intents))
        bindings: list[FieldIntentBinding] = []
        covered: list[str] = []
        missing: list[str] = []
        reasons: list[str] = []
        excluded_pool_empty = False
        for intent in required:
            raw_candidates = self._candidates(intent, regular_only=regular_only)
            candidates = self._candidates(
                intent,
                excluded_field_keys=excluded_field_keys,
                regular_only=regular_only,
            )
            raw_authoritative_regular = self._authoritative_regular_candidates(
                card, raw_candidates, intent=intent
            )
            remaining_authoritative_regular = self._authoritative_regular_candidates(
                card, candidates, intent=intent
            )
            if raw_authoritative_regular and not remaining_authoritative_regular:
                reason = f"EXCLUDED_FIELD_POOL_EMPTY:{_norm(intent)}"
                excluded_pool_empty = True
                missing.append(intent)
                reasons.append(reason)
                bindings.append(
                    FieldIntentBinding(
                        intent=intent,
                        mapping_kind=MappingKind.UNSUPPORTED,
                        rationale=reason,
                    )
                )
                continue
            if raw_candidates and not candidates:
                reason = f"EXCLUDED_FIELD_POOL_EMPTY:{_norm(intent)}"
                excluded_pool_empty = True
                missing.append(intent)
                reasons.append(reason)
                bindings.append(
                    FieldIntentBinding(
                        intent=intent,
                        mapping_kind=MappingKind.UNSUPPORTED,
                        rationale=reason,
                    )
                )
                continue
            if _norm(intent) == "sentiment_score":
                target_categories = {
                    _norm(category) for category in (card.target_categories or [])
                }
                has_regular_news_matrix = any(
                    _norm(item[0].category) == "news"
                    and str(item[0].data_type or "").lower() == "matrix"
                    and item[0].is_event is not True
                    for item in candidates
                )
                if "news" in target_categories and has_regular_news_matrix:
                    # Financial-news evidence should not silently resolve to a
                    # social-media proxy when an authoritative News matrix is
                    # with regular (non-event) operator semantics is available.
                    candidates = sorted(
                        candidates,
                        key=lambda item: (
                            _norm(item[0].category) != "news",
                            str(item[0].data_type or "").lower() != "matrix",
                            item[0].is_event is not True,
                            -float(item[0].coverage or 0.0),
                            self._candidate_name_key(item),
                        ),
                    )
            if not candidates:
                missing.append(intent)
                bindings.append(
                    FieldIntentBinding(
                        intent=intent,
                        mapping_kind=MappingKind.UNSUPPORTED,
                        rationale="no catalog field is semantically mapped to this required intent",
                    )
                )
                continue
            field, kind, score, rationale = self._select_candidate(
                card,
                intent,
                candidates,
                exclusion_snapshot=exclusion_snapshot,
            )
            authoritative = _field_authoritative(field)
            if kind is MappingKind.APPROVED_PROXY:
                approved = {_norm(value) for value in card.allowed_proxy_intents}
                has_abstract_proxies = any(
                    _norm(field.name)
                    in FieldIntentMapper._approved_proxy_names.get(_norm(value), set())
                    for value in card.allowed_proxy_intents
                )
                if (
                    approved
                    and not has_abstract_proxies
                    and _norm(field.name) not in approved
                    and _norm(intent) not in approved
                ):
                    missing.append(intent)
                    bindings.append(
                        FieldIntentBinding(
                            intent=intent,
                            selected_fields=[field.name],
                            mapping_kind=MappingKind.UNSUPPORTED,
                            economic_equivalence_score=score,
                            category=field.category,
                            data_type=field.data_type,
                            unit=field.unit,
                            is_event=field.is_event,
                            supported_horizons=list(field.supported_horizons),
                            delay=field.delay,
                            coverage=field.coverage,
                            approved_operators=list(field.recommended_operators),
                            rationale="proxy is not explicitly approved by the hypothesis card",
                            metadata_authoritative=authoritative,
                        )
                    )
                    continue
            if not authoritative and self.mode in {"canary", "enforced"}:
                reasons.append(f"CATALOG_METADATA_UNKNOWN:{field.name}")
                bindings.append(
                    FieldIntentBinding(
                        intent=intent,
                        selected_fields=[field.name],
                        mapping_kind=MappingKind.UNSUPPORTED,
                        economic_equivalence_score=score,
                        category=field.category,
                        data_type=field.data_type,
                        unit=field.unit,
                        is_event=field.is_event,
                        supported_horizons=list(field.supported_horizons),
                        delay=field.delay,
                        coverage=field.coverage,
                        approved_operators=list(field.recommended_operators),
                        rationale="field metadata is not authoritative enough for real-mode feasibility",
                        metadata_authoritative=False,
                    )
                )
                covered.append(intent)
                continue
            bindings.append(
                FieldIntentBinding(
                    intent=intent,
                    selected_fields=[field.name],
                    mapping_kind=kind,
                    economic_equivalence_score=score,
                    category=field.category,
                    data_type=field.data_type,
                    unit=field.unit,
                    is_event=field.is_event,
                    supported_horizons=list(field.supported_horizons),
                    delay=field.delay,
                    coverage=field.coverage,
                    approved_operators=list(field.recommended_operators),
                    rationale=rationale,
                    metadata_authoritative=authoritative,
                )
            )
            covered.append(intent)
        if excluded_pool_empty:
            status = (
                IntentMapStatus.UNSUPPORTED if not covered else IntentMapStatus.PARTIAL
            )
        elif reasons:
            status = IntentMapStatus.UNSUPPORTED_METADATA
        elif not required or not covered:
            status = IntentMapStatus.UNSUPPORTED
        elif missing:
            status = IntentMapStatus.PARTIAL
        else:
            status = IntentMapStatus.SUPPORTED
        return FieldIntentMap(
            hypothesis_id=card.hypothesis_id,
            card_hash=card.card_hash,
            bindings=bindings,
            required_intents=required,
            covered_intents=list(dict.fromkeys(covered)),
            missing_intents=list(dict.fromkeys(missing)),
            status=status,
            reasons=list(dict.fromkeys(reasons)),
        )

    map_intents = map


def semantic_signature(
    expression: str,
    *,
    card: CanonicalHypothesisCard | None = None,
    catalog: BrainCatalog | None = None,
    settings: dict[str, Any] | None = None,
) -> str:
    """Create a stable exact/semantic dedupe identity."""

    active_catalog = catalog or default_catalog()
    validation = ExpressionCompiler(active_catalog).validate(expression)
    normalized = (
        validation.normalized_expression
        if validation.valid
        else " ".join(expression.split())
    )
    if validation.valid:
        try:
            from brain_research.domain.portfolio import ASTDistanceCalculator

            canonical_norm = ASTDistanceCalculator._parse_and_canonicalize(
                normalized, abstract_constants=False
            )
            if canonical_norm and canonical_norm != normalized:
                canon_val = ExpressionCompiler(active_catalog).validate(canonical_norm)
                if canon_val.valid:
                    validation = canon_val
                    normalized = canon_val.normalized_expression
                else:
                    normalized = canonical_norm
            else:
                normalized = canonical_norm
        except Exception:
            logger.debug("Suppressed exception in semantic_signature()", exc_info=True)
            pass
    fields = []
    for name in validation.referenced_fields:
        field = active_catalog.field_map.get(name)
        fields.append(
            _norm(field.field_role or field.category or name) if field else _norm(name)
        )
    operators = sorted(_norm(value) for value in validation.referenced_operators)
    payload = {
        "canonical_ast": normalized,
        "field_families": sorted(fields),
        "operator_families": operators,
        "hypothesis_id": card.hypothesis_id if card else None,
        "card_hash": card.card_hash if card else None,
        "settings": settings or {},
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


class ExpressionFeasibilityGate:
    """Run the ordered card, intent, metadata, AST, and novelty gates."""

    def __init__(
        self, catalog: BrainCatalog | None = None, *, mode: str = "enforced"
    ) -> None:
        self.raw_mode = str(mode or "").strip().lower()
        self.catalog = catalog or default_catalog()
        self.mode = normalize_pipeline_mode(mode)
        self.compiler = ExpressionCompiler(self.catalog)

    def _is_field_matching_intent(self, field_name: str, intent: str) -> bool:
        """Dynamically determine if a catalog field aligns with the given economic intent."""
        intent_norm = _norm(intent)
        field_norm = _norm(field_name)
        if field_norm == intent_norm:
            return True

        standard_price_volume_fields = {
            "open",
            "close",
            "high",
            "low",
            "volume",
            "vwap",
            "returns",
            "adv20",
            "adv60",
            "turnover",
            "cap",
            "market_cap",
        }
        if (
            intent_norm
            in (
                "returns",
                "price",
                "price_volume",
                "volume",
                "liquidity",
                "volatility",
                "cross_sectional_factor",
                "momentum",
            )
            and field_norm in standard_price_volume_fields
        ):
            return True

        if field_norm in FieldIntentMapper._approved_proxy_names.get(
            intent_norm, set()
        ):
            return True

        f_obj = self.catalog.field_map.get(field_name)
        if not f_obj:
            return False

        intent_tokens = _tokens(intent)
        field_tokens = _tokens(
            " ".join(
                [
                    f_obj.name,
                    f_obj.field_name or "",
                    f_obj.field_role or "",
                    f_obj.description or "",
                    f_obj.category or "",
                ]
            )
        )

        if intent_tokens and (intent_tokens & field_tokens):
            return True

        standard_price_volume_fields = {
            "open",
            "close",
            "high",
            "low",
            "volume",
            "vwap",
            "returns",
            "adv20",
            "adv60",
            "turnover",
            "cap",
            "market_cap",
        }

        category_upper = str(f_obj.category or "").upper()
        if intent_norm in (
            "returns",
            "price",
            "price_volume",
            "volume",
            "liquidity",
            "volatility",
            "cross_sectional_factor",
            "momentum",
        ):
            if field_norm in standard_price_volume_fields or category_upper in (
                "PRICE_VOLUME",
                "TECHNICAL",
                "MODEL",
            ):
                return True
        elif intent_norm in (
            "earnings",
            "analyst_estimates",
            "revision_velocity",
            "consensus_migration",
            "surprise",
            "disagreement",
            "dispersion",
            "upgrade",
        ):
            if category_upper in (
                "ANALYST",
                "ANALYST_ESTIMATES",
                "FUNDAMENTAL_BASIC",
                "FINANCIAL_RATIOS",
            ):
                return True
        elif intent_norm in (
            "operating_profitability",
            "capital_efficiency",
            "cash_flow",
            "operating_cash_flow",
            "free_cash_flow",
            "roe",
            "roa",
            "roic",
            "gross_margin",
            "operating_margin",
            "net_margin",
            "asset_turnover",
        ):
            if category_upper in (
                "FUNDAMENTAL",
                "FUNDAMENTAL_BASIC",
                "FINANCIAL_RATIOS",
                "ANALYST",
                "ANALYST_ESTIMATES",
            ):
                return True
        elif intent_norm in ("sentiment", "sentiment_score", "social", "news"):
            if category_upper in (
                "SENTIMENT",
                "NEWS",
                "NEWS_SENTIMENT",
                "SOCIAL",
                "SOCIAL MEDIA",
                "SOCIAL_MEDIA",
            ):
                return True
        elif intent_norm in (
            "volatility",
            "option",
            "options",
            "skew",
            "implied_volatility",
            "variance",
        ):
            if category_upper in ("OPTION", "OPTIONS", "VOLATILITY"):
                return True
        elif intent_norm in (
            "debt_equity",
            "fnd_debt_to_equity",
            "leverage",
            "solvency",
            "debt",
            "interest",
        ):
            if category_upper in (
                "FUNDAMENTAL",
                "FUNDAMENTAL_BASIC",
                "FINANCIAL_RATIOS",
            ):
                return True
        elif intent_norm in ("liquidity", "turnover", "volume_liquidity", "adv"):
            if category_upper in ("PRICE_VOLUME", "PRICE VOLUME", "LIQUIDITY"):
                return True

        return False

    def check(
        self,
        card: CanonicalHypothesisCard,
        expression: str,
        *,
        field_intent_map: FieldIntentMap | None = None,
        structured_hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        prior_experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        prior_fingerprints: Iterable[str] | None = None,
        settings: dict[str, Any] | None = None,
        external_simulation: bool = False,
    ) -> ExpressionGateResult:
        parity = validate_card_parity(
            card, structured_hypothesis=structured_hypothesis, packet=packet
        )
        intent_map = field_intent_map or FieldIntentMapper(
            self.catalog, mode=self.mode
        ).map(card)
        validation = self.compiler.validate(expression)
        used_fields = list(validation.referenced_fields)
        reasons: list[str] = []
        blocking_gate: str | None = None
        if not parity.passed:
            blocking_gate = "CARD_PARITY"
            reasons.extend(["CARD_PARITY:" + reason for reason in parity.reasons])
        is_transferable = card.transferability_status in {
            TransferabilityStatus.DIRECT,
            TransferabilityStatus.TRANSFERABLE_WITH_JUSTIFICATION,
        }
        if not is_transferable:
            if intent_map is not None and (
                intent_map.status is IntentMapStatus.SUPPORTED
                or (
                    intent_map.status is IntentMapStatus.PARTIAL
                    and bool(intent_map.covered_intents)
                )
            ):
                is_transferable = True
                reasons.append("SOURCE_TRANSFERABILITY:CATALOG_JUSTIFIED")
            else:
                if self.mode in {"canary", "enforced"}:
                    blocking_gate = blocking_gate or "SOURCE_TRANSFERABILITY"
                reasons.append(
                    f"SOURCE_TRANSFERABILITY:{card.transferability_status.value}"
                )
        if (
            intent_map.card_hash != card.card_hash
            or intent_map.hypothesis_id != card.hypothesis_id
        ):
            blocking_gate = blocking_gate or "CARD_PARITY"
            reasons.append("FIELD_INTENT_MAP_CARD_MISMATCH")
        if intent_map.status is IntentMapStatus.UNSUPPORTED:
            if self.mode in {"canary", "enforced"}:
                blocking_gate = blocking_gate or "REQUIRED_INTENT_COVERAGE"
            reasons.extend(
                [f"UNSUPPORTED_INTENT:{value}" for value in intent_map.missing_intents]
            )
        elif intent_map.status is IntentMapStatus.PARTIAL:
            reasons.extend(
                [
                    f"PARTIAL_INTENT_MAPPED:{value}"
                    for value in intent_map.covered_intents
                ]
            )
            reasons.extend(
                [
                    f"UNSUPPORTED_INTENT_INFO:{value}"
                    for value in intent_map.missing_intents
                ]
            )
        if intent_map.status is IntentMapStatus.UNSUPPORTED_METADATA:
            blocking_gate = blocking_gate or "CATALOG_METADATA_UNKNOWN"
            reasons.extend(intent_map.reasons)

        binding_by_field = {
            field_name: binding
            for binding in intent_map.bindings
            for field_name in binding.selected_fields
        }
        authoritative_bound_fields = {
            field_name
            for binding in intent_map.bindings
            if (
                intent_map.status is IntentMapStatus.SUPPORTED
                and binding.intent in intent_map.required_intents
                and binding.mapping_kind is not MappingKind.UNSUPPORTED
                and binding.metadata_authoritative
            )
            for field_name in binding.selected_fields
        }

        target_kws: set[str] = set()
        if card is not None:
            for attr in ("required_intents", "allowed_proxy_intents"):
                target_kws.update(
                    re.sub(r"[^a-z0-9]+", "_", str(kw).lower()).strip("_")
                    for kw in (getattr(card, attr, []) or [])
                    if str(kw).strip()
                    and str(kw).lower()
                    not in (
                        "fundamental",
                        "price_volume",
                        "technical",
                        "analyst",
                        "usa",
                        "top3000",
                    )
                )
        if structured_hypothesis is not None:
            struct_kws = (
                structured_hypothesis.target_field_keywords
                if hasattr(structured_hypothesis, "target_field_keywords")
                else (
                    structured_hypothesis.get("target_field_keywords", [])
                    if isinstance(structured_hypothesis, dict)
                    else []
                )
            )
            target_kws.update(
                re.sub(r"[^a-z0-9]+", "_", str(kw).lower()).strip("_")
                for kw in (struct_kws or [])
                if str(kw).strip()
                and str(kw).lower()
                not in (
                    "fundamental",
                    "price_volume",
                    "technical",
                    "analyst",
                    "usa",
                    "top3000",
                )
            )
        # Authoritative intent bindings already establish the semantic link even
        # when the catalog field name shares no lexical tokens with the intent.
        # Keep the lexical check strict for any referenced fields outside that
        # binding contract.
        standard_market_fields = {
            "returns",
            "volume",
            "close",
            "open",
            "high",
            "low",
            "cap",
            "adv20",
            "adv60",
            "sharesout",
            "market",
            "vwap",
            "turnover",
        }
        alignment_fields = [
            field
            for field in used_fields
            if field not in authoritative_bound_fields
            and field.lower() not in standard_market_fields
        ]
        if alignment_fields and target_kws:
            used_kw_tokens = {
                token
                for f in alignment_fields
                for token in re.split(r"[^a-z0-9]+", f.lower())
                if len(token) > 2
            }
            # [INVARIANT:SEMANTIC_ALIGNMENT] Tokenize target keywords to match atomic concept stems
            semantic_stopwords = {
                "score",
                "ratio",
                "rate",
                "index",
                "total",
                "mean",
                "value",
                "level",
                "days",
                "rank",
                "diff",
                "delta",
            }
            target_kw_tokens = {
                token
                for kw in target_kws
                for token in re.split(r"[^a-z0-9]+", str(kw).lower())
                if len(token) > 2
                and token not in standard_market_fields
                and token not in semantic_stopwords
            }
            overlap = target_kws.intersection(
                used_kw_tokens
            ) or target_kw_tokens.intersection(used_kw_tokens)
            has_token_substring = any(
                any(token in f.lower() for token in target_kw_tokens)
                for f in alignment_fields
            )
            has_kw_substring = any(
                any(kw in f.lower() for kw in target_kws) for f in alignment_fields
            )
            if not overlap and not has_token_substring and not has_kw_substring:
                reasons.append(
                    "INTENT_ALIGNMENT_LOW:referenced_fields_disjoint_from_hypothesis"
                )
        group_fields = {
            field.name
            for field in self.catalog.fields
            if str(field.data_type or "").lower() in {"group", "classification"}
            or _norm(field.unit) == "group"
        }
        unsupported_fields = [
            field
            for field in used_fields
            if field not in group_fields
            and (
                field not in binding_by_field
                or (
                    not binding_by_field[field].metadata_authoritative
                    and self.mode in {"canary", "enforced"}
                )
            )
            and not (
                self.catalog
                and (f_obj := self.catalog.field_map.get(field))
                and _field_authoritative(f_obj)
            )
        ]
        if unsupported_fields:
            blocking_gate = blocking_gate or (
                "CATALOG_METADATA_UNKNOWN"
                if self.mode in {"canary", "enforced"}
                else "FIELD_COVERAGE"
            )
            reasons.extend(
                [f"UNSUPPORTED_FIELD:{value}" for value in unsupported_fields]
            )
        covered_intents = [
            binding.intent
            for binding in intent_map.bindings
            if (
                set(binding.selected_fields) & set(used_fields)
                or any(
                    self._is_field_matching_intent(f, binding.intent)
                    for f in used_fields
                )
            )
            and binding.mapping_kind is not MappingKind.UNSUPPORTED
        ]
        # ADR-153: Only require coverage for intents that are supported by catalog bindings.
        # When an intent has mapping_kind == UNSUPPORTED (no catalog field), it must not block expression coverage.
        supported_required_intents = [
            binding.intent
            for binding in intent_map.bindings
            if binding.intent in intent_map.required_intents
            and binding.mapping_kind is not MappingKind.UNSUPPORTED
            and bool(binding.selected_fields)
        ]
        unsupported_required_intents = [
            binding.intent
            for binding in intent_map.bindings
            if binding.intent in intent_map.required_intents
            and binding.mapping_kind is MappingKind.UNSUPPORTED
        ]
        total_required_count = len(intent_map.required_intents)
        unsupported_majority = (
            total_required_count >= 2
            and len(supported_required_intents) >= 1
            and len(unsupported_required_intents) > len(supported_required_intents)
        )
        intents_to_check = (
            supported_required_intents
            if supported_required_intents
            else intent_map.required_intents
        )
        missing_intents = [
            value for value in intents_to_check if value not in covered_intents
        ]
        if missing_intents:
            if unsupported_majority and not unsupported_fields:
                reasons.append(
                    f"REQUIRED_INTENT_COVERAGE_RELAXED_UNSUPPORTED_MAJORITY:"
                    f"{len(unsupported_required_intents)}/{total_required_count}_unsupported"
                )
                if covered_intents:
                    reasons.extend(
                        [f"PARTIAL_INTENT_COVERED:{value}" for value in covered_intents]
                    )
                else:
                    reasons.append(
                        "EXPRESSION_MISSING_INTENTS:" + ",".join(missing_intents)
                    )
            else:
                blocking_gate = blocking_gate or "REQUIRED_INTENT_COVERAGE"
                if not covered_intents:
                    reasons.append("EXPRESSION_MISSING_ALL_INTENTS")
                else:
                    reasons.append(
                        "EXPRESSION_MISSING_INTENTS:" + ",".join(missing_intents)
                    )
                    reasons.extend(
                        [f"PARTIAL_INTENT_COVERED:{value}" for value in covered_intents]
                    )
        if has_unconstrained_divide(expression):
            blocking_gate = blocking_gate or "UNCONSTRAINED_DIVIDE"
            reasons.append(
                "UNCONSTRAINED_DIVIDE: division operation requires denominator protection"
            )
        has_add_trap, add_err = check_add_accumulation(expression)
        if has_add_trap and add_err:
            blocking_gate = blocking_gate or "ADDITIVE_ACCUMULATION_TRAP"
            reasons.append(add_err)
        has_grp_err, grp_err = check_group_logical_operators(expression, self.catalog)
        if has_grp_err and grp_err:
            blocking_gate = blocking_gate or "SEMANTIC_LOGICAL_GROUP_MISMATCH"
            reasons.append(grp_err)
        has_norm_err, norm_err = check_normalize_arity(expression)
        if has_norm_err and norm_err:
            blocking_gate = blocking_gate or "OPERATOR_OR_AST_CONTRACT"
            reasons.append(norm_err)
        has_grp_unit_err, grp_unit_err = check_group_operator_unit_and_arity(
            expression, self.catalog
        )
        if has_grp_unit_err and grp_unit_err:
            blocking_gate = blocking_gate or (
                "OPERATOR_OR_AST_CONTRACT"
                if "OPERATOR_ARITY" in grp_unit_err
                else "SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH"
            )
            reasons.append(grp_unit_err)
        if not validation.valid:
            blocking_gate = blocking_gate or "OPERATOR_OR_AST_CONTRACT"
            reasons.extend(validation.errors)
        for operator_name in validation.referenced_operators:
            operator = self.catalog.operator_map.get(operator_name)
            if operator is None:
                continue
            if not _operator_authoritative(operator) and self.mode in {
                "canary",
                "enforced",
            }:
                blocking_gate = blocking_gate or "CATALOG_METADATA_UNKNOWN"
                reasons.append(f"CATALOG_METADATA_UNKNOWN:operator:{operator_name}")
        signature = semantic_signature(
            expression, card=card, catalog=self.catalog, settings=settings
        )
        prior_sigs: set[str] = set(str(value) for value in (prior_fingerprints or []))
        for prior in prior_experiments or []:
            raw = (
                prior.model_dump(mode="json")
                if isinstance(prior, StrictModel)
                else dict(prior)
            )
            candidate = raw.get("candidate") or {}
            prior_sigs.add(
                str(
                    raw.get("semantic_signature")
                    or candidate.get("semantic_signature")
                    or ""
                )
            )
            prior_expression = candidate.get("expression") or raw.get("expression")
            if prior_expression:
                prior_sigs.add(
                    semantic_signature(
                        str(prior_expression),
                        card=card,
                        catalog=self.catalog,
                        settings=settings,
                    )
                )
        if signature in prior_sigs or (
            validation.valid and validation.normalized_expression in set(prior_sigs)
        ):
            blocking_gate = blocking_gate or "DUPLICATE"
            reasons.append("SEMANTIC_DUPLICATE")
        status = ExpressionCoverageStatus.SUPPORTED
        if not validation.valid:
            status = ExpressionCoverageStatus.INVALID
        elif (
            unsupported_fields
            or intent_map.status is IntentMapStatus.UNSUPPORTED_METADATA
        ):
            status = ExpressionCoverageStatus.UNSUPPORTED_METADATA
        elif missing_intents or intent_map.status is not IntentMapStatus.SUPPORTED:
            status = ExpressionCoverageStatus.PARTIAL
        if "DUPLICATE" == blocking_gate:
            status = ExpressionCoverageStatus.DUPLICATE
        coverage = ExpressionCoverage(
            expression=expression,
            used_fields=used_fields,
            covered_intents=list(dict.fromkeys(covered_intents)),
            missing_intents=list(dict.fromkeys(missing_intents)),
            unsupported_fields=list(dict.fromkeys(unsupported_fields)),
            status=status,
            reasons=list(dict.fromkeys(reasons)),
            semantic_signature=signature,
        )
        blocked = blocking_gate is not None
        shadow_only = self.mode == "shadow" and blocked
        # A simulation settings payload is supplied at the external dispatch
        # boundary.  Shadow remains useful for fixture/observability callers
        # that omit that boundary context, but it must not authorize a live
        # request when the semantic contract is blocked.
        external_context = external_simulation or settings is not None
        return ExpressionGateResult(
            passed=not blocked,
            simulation_allowed=(not blocked) or (shadow_only and not external_context),
            status=status,
            blocking_gate=blocking_gate,
            reasons=list(dict.fromkeys(reasons)),
            coverage=coverage,
            card_parity=parity,
            semantic_signature=signature,
            shadow_only=shadow_only,
        )

    evaluate = check
    validate = check


class ResearchValidationResult(StrictModel):
    """Quality validation result for an incoming ResearchPacket."""

    status: Literal["PASS", "FAIL", "EXHAUSTED"]
    reason: str
    validated_claims_count: int = 0
    missing_requirements: list[str] = Field(default_factory=list)
    evidence_dossier: Any | None = None


class ResearchValidator:
    """Validate research packets for evidence quality, provenance, and data catalog feasibility before hypothesis planning."""

    _allowed_tiers = {
        "official-macro",
        "macro",
        "academic-arxiv",
        "academic",
        "sec-filing",
        "sec",
        "oecd",
        "fred",
        "worldbank",
        "quantpedia",
        "nber",
        "boe",
        "ecb",
        "fed",
    }

    def validate(
        self,
        packet: ResearchPacket | None,
        catalog: Any | None = None,
    ) -> ResearchValidationResult:
        if packet is None:
            return ResearchValidationResult(
                status="FAIL",
                reason="research packet is absent",
                missing_requirements=["research_packet"],
            )

        if not packet.claims:
            return ResearchValidationResult(
                status="FAIL",
                reason="research packet has no claims",
                missing_requirements=["claims"],
            )

        valid_claims = []
        for claim in packet.claims:
            tier = str(claim.source_tier).lower()
            text = (claim.text or "").strip()
            if tier and tier not in self._allowed_tiers and tier != "unknown":
                continue
            if not text or len(text) < 15:
                continue
            if not claim.source_ids:
                continue
            valid_claims.append(claim)

        if not valid_claims:
            return ResearchValidationResult(
                status="FAIL",
                reason="no claims meet minimum quality, provenance, or text length requirements",
                missing_requirements=["valid_claims"],
            )

        from brain_research.application.hypothesis_planning import (
            build_evidence_dossier,
        )

        dossier = build_evidence_dossier(packet)

        if not dossier.claims:
            return ResearchValidationResult(
                status="FAIL",
                reason="evidence dossier contains no addressable claims",
                missing_requirements=["dossier_claims"],
            )

        return ResearchValidationResult(
            status="PASS",
            reason="research packet passed quality validation",
            validated_claims_count=len(dossier.claims),
            evidence_dossier=dossier,
        )


__all__ = [
    "CardParityResult",
    "ClaimResolutionResult",
    "ExpressionFeasibilityGate",
    "ExpressionGateResult",
    "FieldIntentMapper",
    "ResearchSourceGate",
    "ResearchValidationResult",
    "ResearchValidator",
    "card_from_inputs",
    "normalize_pipeline_mode",
    "semantic_signature",
    "set_card_transferability",
    "validate_card_parity",
]
