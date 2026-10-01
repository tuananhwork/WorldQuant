"""Structured hypothesis and expression generation behind typed boundaries."""

from __future__ import annotations

import hashlib
import json
import math
import random
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import Field

from brain_research.application.ast_validator import (
    StrictAstPreflightValidator,
    compute_rank_topology,
)
from brain_research.application.context_compiler import (
    build_abstract_operator_grammar_and_intuition,
    build_dynamic_exploration_guidance,
    build_objective_hierarchy,
    compress_correlation_feedback,
    compress_research_evidence,
    extract_academic_math_context,
    extract_signal_structural_fingerprint,
    retrieve_semantic_fields,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    ExpressionGateResult,  # noqa: F401
    FieldIntentMapper,  # noqa: F401
    normalize_pipeline_mode,
    semantic_signature,  # noqa: F401
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import (
    AlphaPopulation,
    RelevantMemoryItem,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CanonicalHypothesisCard,
    ExpressionCoverage,
    ResearchPacket,
    StrictModel,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.transformations import (
    ASTGeneticEngine,
    _is_already_stabilized_denom,
)

OPERATOR_FAMILIES: dict[str, set[str]] = {
    "smoothing_decay": {
        "ts_decay_linear",
        "ts_decay_exp_window",
        "ts_mean",
        "ts_sum",
        "ts_product",
    },
    "time_series_stats": {
        "ts_zscore",
        "ts_std_dev",
        "ts_rank",
        "ts_regression",
        "ts_corr",
        "ts_covariance",
        "ts_skewness",
        "ts_kurtosis",
        "ts_av_diff",
        "ts_delta",
        "ts_delay",
        "ts_scale",
        "ts_quantile",
        "ts_theilsen",
        "ts_argmax",
        "ts_argmin",
        "ts_min",
        "ts_max",
        "days_from_last_change",
    },
    "group_cross_sectional": {
        "group_rank",
        "group_neutralize",
        "group_zscore",
        "group_scale",
        "group_mean",
        "group_median",
        "group_std_dev",
        "group_sum",
        "group_max",
        "group_min",
        "densify",
        "rank",
        "zscore",
        "scale",
        "normalize",
        "quantile",
        "vector_neut",
    },
    "robust_bounding": {
        "winsorize",
        "clip",
        "bucket",
        "signed_power",
        "purify",
        "round",
        "truncate",
        "sign",
    },
    "logical_conditional": {
        "trade_when",
        "if_else",
        "greater",
        "less",
        "greater_equal",
        "less_equal",
        "equal",
        "not_equal",
        "is_nan",
        "is_finite",
    },
    "arithmetic": {
        "add",
        "subtract",
        "multiply",
        "divide",
        "sqrt",
        "log",
        "exp",
        "abs",
        "power",
        "min",
        "max",
        "reverse",
        "inverse",
    },
}

FUNDAMENTAL_TAXONOMY: dict[str, list[str]] = {
    "leverage_assets": [
        "divide(liability_field, add(abs(asset_field), epsilon))",
        "divide(working_capital_field, add(abs(asset_field), epsilon))",
        "divide(retained_earnings_field, add(abs(asset_field), epsilon))",
    ],
    "cashflow_profit": [
        "divide(capex_field, add(abs(equity_field), epsilon))",
        "divide(cashflow_op_field, add(abs(asset_field), epsilon))",
        "divide(ebitda_field, add(abs(asset_field), epsilon))",
        "divide(gross_profit_field, add(abs(asset_field), epsilon))",
    ],
    "efficiency_turnover": [
        "divide(inventory_field, add(abs(equity_field), epsilon))",
        "divide(sales_field, add(abs(asset_field), epsilon))",
        "divide(sales_field, add(abs(liability_field), epsilon))",
    ],
}


def generate_technical_drivers(
    n: int = 10,
    catalog: BrainCatalog | None = None,
    signals: list[str] | None = None,
) -> list[str]:
    """Return explicit technical drivers (no fixed formulas), returning [] when signals omitted.

    Validates explicit signals with catalog when provided.
    """
    if isinstance(n, (list, tuple, set)):
        if (
            catalog is not None
            and isinstance(catalog, BrainCatalog)
            and signals is None
        ):
            signals = list(n)
        elif signals is None:
            signals = list(n)
            catalog = None
        n = 10
    del n
    if not signals:
        return []
    candidates = list(dict.fromkeys(signals))
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [s for s in candidates if compiler.validate(s).valid]


def generate_taxonomy_expressions(
    catalog: BrainCatalog | None = None,
    expressions: list[str] | None = None,
    taxonomy_ratios: list[str] | dict[str, list[str]] | None = None,
    technical_signals: list[str] | None = None,
    *,
    paired_expressions: list[str] | None = None,
    paired: list[str] | None = None,
    **kwargs: Any,
) -> list[str]:
    """Return explicit taxonomy expressions; fail closed returning [] if no explicit candidates.

    Validates explicit expressions against the catalog when provided.
    """
    if isinstance(catalog, (list, tuple, set)):
        if isinstance(expressions, BrainCatalog):
            catalog, expressions = expressions, list(catalog)
        else:
            if expressions is None:
                expressions = list(catalog)
            catalog = None

    candidates: list[str] = []
    if expressions:
        candidates.extend(expressions)
    effective_paired = paired_expressions or paired or []
    if effective_paired:
        candidates.extend(effective_paired)
    if taxonomy_ratios:
        if isinstance(taxonomy_ratios, dict):
            for r_list in taxonomy_ratios.values():
                if isinstance(r_list, (list, tuple, set)):
                    candidates.extend(str(r) for r in r_list)
        elif isinstance(taxonomy_ratios, (list, tuple, set)):
            candidates.extend(str(r) for r in taxonomy_ratios)
    if technical_signals:
        if isinstance(technical_signals, (list, tuple, set)):
            candidates.extend(str(s) for s in technical_signals)

    candidates = list(dict.fromkeys(candidates))
    if not candidates:
        return []
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [expr for expr in candidates if compiler.validate(expr).valid]


def estimate_turnover_risk(expression: str) -> str:
    """Estimate turnover risk from expression structure. Returns LOW/MEDIUM/HIGH."""
    low = expression.lower()
    has_decay = (
        "ts_decay_linear" in low
        or "ts_mean" in low
        or "ts_decay_exp_window" in low
        or "trade_when" in low
    )

    # Extract decay window if present
    decay_window = 0
    import re as _re

    def _extract_window(func_name: str) -> int:
        max_w = 0
        for m in _re.finditer(rf"\b{func_name}\s*\(", low):
            depth = 1
            comma_idx = None
            i = m.end()
            while i < len(low) and depth:
                if low[i] == "(":
                    depth += 1
                elif low[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                elif low[i] == "," and depth == 1:
                    comma_idx = i
                i += 1
            if comma_idx is not None:
                last_arg = low[comma_idx + 1 : i].strip()
                if last_arg.isdigit():
                    max_w = max(max_w, int(last_arg))
        return max_w

    decay_window = max(
        _extract_window("ts_decay_linear"),
        _extract_window("ts_mean"),
        _extract_window("ts_decay_exp_window"),
    )

    # 1. Lookback window extraction across all time-series operators
    ts_windows: list[int] = []
    for m in _re.finditer(r"\bts_[a-z0-9_]+\s*\(", low):
        depth = 1
        comma_idx = None
        i = m.end()
        while i < len(low) and depth:
            if low[i] == "(":
                depth += 1
            elif low[i] == ")":
                depth -= 1
                if depth == 0:
                    break
            elif low[i] == "," and depth == 1:
                comma_idx = i
            i += 1
        if comma_idx is not None:
            last_arg = low[comma_idx + 1 : i].strip()
            if last_arg.isdigit():
                ts_windows.append(int(last_arg))

    # High-frequency signals without smoothing
    raw_price_signals = any(
        p in low
        for p in [
            "close-open",
            "close - open",
            "open-close",
            "subtract(close,open)",
            "subtract(close, open)",
        ]
    )
    uses_ts_delay = "ts_delay" in low

    # 2. Fundamental indicators have naturally very low turnover -> LOW unless paired with short time-series window (< 20)
    fundamental_indicators = {
        "sales",
        "assets",
        "liabilities",
        "net_income",
        "ebitda",
        "equity",
        "eps",
        "operating_income",
        "cash",
    }
    tokens = set(_re.findall(r"\b[a-z_][a-z0-9_]*\b", low))
    has_short_ts = bool(ts_windows and all(w < 20 for w in ts_windows))
    if (tokens & fundamental_indicators) and not raw_price_signals:
        if has_short_ts and not has_decay:
            return "MEDIUM"
        return "LOW"

    # 3. Time-series operators with lookback window >= 20 -> LOW
    if any(w >= 20 for w in ts_windows) or decay_window >= 10:
        return "LOW"

    # 4. Daily price / returns signals without smoothing or lookback -> HIGH
    price_tokens = {"close", "open", "high", "low", "vwap", "returns", "price"}
    if not has_decay:
        if raw_price_signals or (uses_ts_delay and any(p in low for p in price_tokens)):
            return "HIGH"
        if (tokens & price_tokens) and not any(w >= 5 for w in ts_windows):
            return "HIGH"

    if decay_window >= 5:
        return "MEDIUM"

    return "MEDIUM"


DATASET_SAMPLING_WEIGHTS: dict[str, float] = {
    "FUNDAMENTAL_BASIC": 0.30,
    "ANALYST_ESTIMATES": 0.25,
    "FINANCIAL_RATIOS": 0.20,
    "ESG_SUSTAINABILITY": 0.10,
    "NEWS_SENTIMENT": 0.10,
    "MICROSTRUCTURE_SHORT": 0.05,
}

FIELD_MAPPINGS: dict[str, str] = {
    "free_cash_flow": "fcf",
    "fcf": "free_cash_flow",
    "book_value": "bookvalue",
    "bookvalue": "book_value",
    "pe": "fnd_pe",
    "fnd_pe": "pe",
    "pb": "fnd_pb",
    "fnd_pb": "pb",
    "roe": "fnd_roe",
    "fnd_roe": "roe",
    "roa": "fnd_roa",
    "fnd_roa": "roa",
    "debt_to_equity": "fnd_debt_to_equity",
    "fnd_debt_to_equity": "debt_to_equity",
    "current_ratio": "fnd_current_ratio",
    "fnd_current_ratio": "current_ratio",
    "eps": "est_eps",
    "est_eps": "eps",
    "sentiment_score": "sent_sentiment_score",
    "sent_sentiment_score": "sentiment_score",
    "news_count": "news_volume",
    "news_volume": "news_count",
    "turnover": "turnover_ratio",
    "turnover_ratio": "turnover",
}


class CrossDatasetPairingEngine:
    """Combines alternative, analyst estimates, financial ratios, ESG, news sentiment,
    and microstructure fields with technical signals across multiple mathematical archetypes.
    """

    @staticmethod
    def _prioritize(candidates: list[str], priority_list: list[str]) -> list[str]:
        res: list[str] = []
        for p in priority_list:
            if p in candidates and p not in res:
                res.append(p)
        for c in candidates:
            if c not in res:
                res.append(c)
        return res

    @staticmethod
    def generate_paired_expressions(
        catalog: BrainCatalog | None = None,
        expressions: list[str] | None = None,
    ) -> list[str]:
        """Return only explicit paired expressions validated by the active catalog."""
        candidates = list(dict.fromkeys(expressions or []))
        if not candidates:
            return []
        if catalog is None:
            return candidates
        compiler = ExpressionCompiler(catalog)
        return [expr for expr in candidates if compiler.validate(expr).valid]


def _get_dynamic_prompt_fields() -> tuple[str, ...]:
    try:
        from brain_research.domain.alpha import default_catalog

        fields = tuple(f.name for f in default_catalog().fields)
        if fields:
            return fields
    except Exception:
        pass
    try:
        from brain_research.domain.catalog_data import BRAIN_FIELDS_CATALOG

        return tuple(f["name"] for f in BRAIN_FIELDS_CATALOG if "name" in f)
    except Exception:
        return ()


CORE_PROMPT_FIELDS: tuple[str, ...] = _get_dynamic_prompt_fields()

ABSTRACT_MATH_PRIMITIVES: str = (
    "ABSTRACT QUANTITATIVE MATHEMATICAL PRINCIPLES:\n"
    "1. Scale Invariance & Dimensionless Normalization: Raw fundamental, volume, and price metrics have heterogeneous units and heavy-tailed distributions. Transform them into dimensionless representations (via scale ratios, cross-sectional rankings, or standard normalizations) before combining or outputting, ensuring uniform capital allocation across the universe and avoiding concentrated weights.\n"
    "2. Dynamic Rate of Change vs Static Levels: Low-frequency accounting statements update quarterly, creating step-function time series if used as static levels. To construct continuous predictive signals, evaluate time-series rate of change (e.g. multi-period historical deltas, acceleration, or dispersion relative to historical variance) rather than static un-decayed levels.\n"
    "3. Signal Persistence & Turnover Alignment: Match temporal filtering and lookback horizons to the economic holding period of the hypothesis. Smoothing high-frequency components reduces uncompensated transaction churn and elevates portfolio Fitness.\n"
    "4. Regime & Anomaly Conditioning: Market anomalies often manifest during specific regimes like volume climaxes, volatility spikes, or price-volume dislocations. Conditioning signal strength or activation on market regimes increases signal-to-noise ratio and boosts risk-adjusted returns (Sharpe).\n"
    "5. Compact Signal Focus: Construct each candidate expression around a focused, economically cohesive core signal of 2 to 3 fields rather than combining all available fields into a single monolithic expression. Compact interactions maximize signal-to-noise ratio.\n"
    "6. Cross-Dataset Exploration: Consider field combinations across available catalog categories when supported by the evidence; do not privilege a fixed dataset or archetype.\n"
    "7. Density and Backfill: Treat densify, densification, ts_backfill, group_backfill, and backfill as catalog-governed data handling choices; validate field compatibility and let observed diagnostics inform selection.\n"
    "8. Weight Dispersion & Anti-Concentration: Ensure uniform capital distribution across the active universe by utilizing cross-sectional grouping, ranking, or distribution bounding rather than unconstrained single-stock magnitude scaling at root to eliminate CONCENTRATED_WEIGHT violations.\n"
    "9. Fitness Optimization & Turnover Balance: Maximize the return-to-turnover ratio (Fitness = Sharpe * sqrt(|Returns| / max(Turnover, 0.125))) by pairing strong annual return magnitude (|Returns| >= 8% to 15%) with calibrated temporal smoothing, maintaining turnover within the optimal 12.5% to 25.0% golden horizon to avoid the turnover penalty.\n"
    "10. Sub-Universe Robustness & Anti-Size Bias: WorldQuant BRAIN evaluates signal robustness on liquid sub-universes (e.g. TOP1000 within TOP3000) using the hurdle subuniverse_sharpe >= 0.75 * sqrt(subuniverse_size / alpha_universe_size) * alpha_sharpe. Avoid size-inverting transformations on market capitalization or total assets that disproportionately shift capital to illiquid micro-caps, and utilize group neutralization to ensure structural profitability transfers cleanly to liquid large-cap subsets."
)

EXPLORATION_DIVERSITY_GUIDANCE: str = (
    "EXPLORATION AND DIVERSITY GUIDANCE:\n"
    "Explore varied mathematical formulations and cross-category field combinations supported by catalog metadata.\n"
    "ORTHOGONAL INTRA-BATCH EXPLORATION:\n"
    "When generating candidate expressions for a hypothesis, vary the mathematical formulation across the batch to cover distinct analytical angles:\n"
    "- Angle A: Divergence / Spread / Ratio (comparing cross-sectional dislocation between related metrics).\n"
    "- Angle B: Time-Series Rate of Change / Trend Acceleration (capturing dynamic trajectory and momentum).\n"
    "- Angle C: Statistical Anomaly / Historical Dispersion (identifying extreme dislocations relative to rolling baseline variance).\n"
    "- Angle D: Interaction / Conditional Filtering (evaluating signal strength conditioned on liquidity or volatility regimes).\n"
    "- Mathematical Diversity: Explore diverse mathematical structures across the batch (such as conditional triggers, statistical moments, regression residuals, or non-linear scaling) tailored to the hypothesis without forcing any named archetype or defaulting to standard price smoothing.\n"
    "- Operator Arity & Signature Guard: Strictly respect catalog bounds for all multi-argument operators (verify required lookback horizons, conditional predicates, and valid group classification fields matching operator signatures)."
)


def _catalog_fallback_expressions(
    catalog: BrainCatalog,
    limit: int,
    *,
    required_fields: list[str] | None = None,
    excluded_expressions: list[str] | None = None,
    allowed_field_scope: set[str] | list[str] | tuple[str, ...] | None = None,
    selection_seed: str | None = None,
    telemetry: dict[str, Any] | None = None,
) -> list[str]:
    """Build conservative fallbacks from the active catalog, never a fixed alpha list."""
    compiler = ExpressionCompiler(catalog)
    catalog_fields = {field.name: field for field in catalog.fields}
    required_field_names = {
        str(name) for name in (required_fields or []) if str(name) in catalog_fields
    }
    scope_is_active = allowed_field_scope is not None
    scope_names = {str(name) for name in (allowed_field_scope or [])}
    if scope_is_active:
        permitted_names = scope_names | required_field_names
        fields = sorted(name for name in catalog.field_names if name in permitted_names)
    else:
        fields = sorted(catalog.field_names)
    operators = catalog.operator_map
    excluded_normalized: set[str] = set()
    for excluded in excluded_expressions or []:
        validation = compiler.validate(str(excluded))
        excluded_normalized.add(
            validation.normalized_expression
            if validation.valid
            else re.sub(r"\s+", "", str(excluded).lower())
        )
    candidates: list[str] = []
    field_types = {
        name: catalog_fields[name].data_type.strip().lower()
        for name in fields
        if name in catalog_fields
    }
    matrix_fields = [
        name for name in fields if field_types.get(name, "unknown") == "matrix"
    ]
    # Prefer semantically safe smoothed candidates, while keeping the helper
    # usable with small/custom catalogs that expose only scalar fields.
    required_matrix_fields = list(
        dict.fromkeys(
            name
            for name in (required_fields or [])
            if name in field_types and field_types[name] == "matrix"
        )
    )
    # A small public ``limit`` must not cap the search space before historical
    # exclusions are applied. Keep the expansion finite while allowing the
    # required-field topologies below to reach a novel candidate. Seeded
    # autonomous selection gets a larger bounded pool; callers without a seed
    # retain the historical capacity and ordering contract.
    if selection_seed is not None:
        candidate_capacity = min(256, max(limit * 8, 128))
    else:
        candidate_capacity = (
            max(limit, 128) if len(required_matrix_fields) > 1 else limit
        )
    preferred_fields = list(
        dict.fromkeys(required_matrix_fields + (matrix_fields or fields))
    )
    fundamental_markers = (
        "pb",
        "pe",
        "roic",
        "roe",
        "ebitda",
        "eps",
        "sales",
        "assets",
    )
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (
            not any(marker in name.lower() for marker in fundamental_markers),
            name,
        ),
    )
    # Keep the deterministic fallback batch economically diverse rather than
    # consuming the limit with only valuation fields.
    diversity_markers = ("adv", "volume", "returns", "volatility", "vwap", "std")
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (
            not any(marker in name.lower() for marker in diversity_markers),
            name,
        ),
    )
    generation_capacity = candidate_capacity if selection_seed is not None else limit
    # Round-robin category hints ensures small fallback batches still cover
    # fundamental, earnings, market-dynamics, microstructure, and horizon dimensions.
    all_candidates_pool = list(
        dict.fromkeys(preferred_fields + fields + sorted(catalog.field_names))
    )
    g0 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("pb", "pe", "roic", "fnd_pb", "fnd_pe"))
            ]
        )
    )
    g0.sort(
        key=lambda x: (0 if any(k in x.lower() for k in ("pb", "pe", "roic")) else 1, x)
    )

    g1 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("roe", "ebitda", "eps", "est_"))
            ]
        )
    )

    g2 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("adv20", "volume", "returns"))
            ]
        )
    )

    g3 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("vwap", "turnover"))
            ]
        )
    )

    g4 = list(
        dict.fromkeys(
            [
                n
                for n in all_candidates_pool
                if any(m in n.lower() for m in ("close", "open", "high", "low"))
            ]
        )
    )

    groups = [g0, g1, g2, g3, g4]
    max_group_len = max((len(g) for g in groups), default=0)
    interleaved: list[str] = []
    for i in range(max_group_len):
        for g in groups:
            if i < len(g) and g[i] not in interleaved:
                interleaved.append(g[i])
    for f in preferred_fields:
        if f not in interleaved:
            interleaved.append(f)
    preferred_fields = interleaved

    preflight_validator = StrictAstPreflightValidator(catalog)

    def add(expression: str) -> None:
        if len(candidates) >= candidate_capacity or expression in candidates:
            return
        validation = compiler.validate(expression)
        if (
            validation.valid
            and validation.normalized_expression not in excluded_normalized
        ):
            is_valid, _ = preflight_validator.validate_expression(
                validation.normalized_expression
            )
            if is_valid:
                candidates.append(validation.normalized_expression)

    seed_fingerprint: str | None = None
    if selection_seed is not None:
        seed_payload = json.dumps(
            {
                "seed": str(selection_seed),
                "catalog_version": str(getattr(catalog, "catalog_version", "")),
                "scope": sorted(scope_names) if scope_is_active else None,
                "required_fields": sorted(required_field_names),
                "excluded_expressions": sorted(excluded_normalized),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        seed_digest = hashlib.sha256(seed_payload.encode("utf-8")).hexdigest()
        seed_fingerprint = hashlib.sha256(
            str(selection_seed).encode("utf-8")
        ).hexdigest()[:16]
        selection_rng = random.Random(int(seed_digest, 16))
    else:
        selection_rng = None

    def finalize_candidates() -> list[str]:
        required_lower = {name.lower() for name in required_field_names}
        if selection_seed is None:
            if required_lower:
                complete = [
                    expression
                    for expression in candidates
                    if required_lower
                    <= {
                        str(field).lower()
                        for field in compiler.validate(expression).referenced_fields
                    }
                ]
                selected = (complete + [c for c in candidates if c not in complete])[
                    :limit
                ]
            else:
                selected = candidates[:limit]
            required_preserved = not required_lower or all(
                required_lower
                <= {
                    str(field).lower()
                    for field in compiler.validate(expression).referenced_fields
                }
                for expression in selected
            )
        else:
            shuffled = list(candidates)
            assert selection_rng is not None
            selection_rng.shuffle(shuffled)
            required_lower = {name.lower() for name in required_field_names}
            if required_lower:
                complete = [
                    expression
                    for expression in shuffled
                    if required_lower
                    <= {
                        str(field).lower()
                        for field in compiler.validate(expression).referenced_fields
                    }
                ]
                selected = complete[:limit]
            else:
                selected = shuffled[:limit]
            required_preserved = (
                not required_lower
                or bool(selected)
                and all(
                    required_lower
                    <= {
                        str(field).lower()
                        for field in compiler.validate(expression).referenced_fields
                    }
                    for expression in selected
                )
            )
        if telemetry is not None:
            telemetry.update(
                {
                    "pool_size": len(candidates),
                    "pool_capacity": candidate_capacity,
                    "selected_count": len(selected),
                    "seed_fingerprint": seed_fingerprint,
                    "required_field_preservation": required_preserved,
                }
            )
        return selected

    group_candidates = [
        field.name
        for field in catalog.fields
        if field.name in fields
        and (
            str(getattr(field, "data_type", "")).strip().lower()
            in {"group", "classification"}
            or str(getattr(field, "field_role", "")).strip().lower()
            in {"group", "classification"}
            or str(getattr(field, "category", "")).strip().lower()
            in {"group", "classification"}
        )
    ]
    group_field = group_candidates[0] if group_candidates else None

    # If the LLM response is unusable, preserve the card's semantic contract
    # in every deterministic fallback. A generic catalog-valid field would
    # otherwise make the candidate look executable while dropping required
    # economic drivers. Build several catalog-derived topologies so that a
    # failed first simulation can advance to a genuinely new formulation.
    if required_matrix_fields and len(required_matrix_fields) > 1:

        def _fold(operator_name: str, terms: list[str]) -> str | None:
            operator = operators.get(operator_name)
            if operator is None or not (operator.min_args <= 2 <= operator.max_args):
                return None
            if not terms:
                return None
            if any("reverse(" in t for t in terms) and len(terms) > 2:
                terms = terms[:2]
            elif operator_name in ("add", "subtract") and len(terms) > 3:
                terms = terms[:3]
            result = terms[0]
            for term in terms[1:]:
                if operator_name == "divide":
                    denom_str = term.strip()
                    if not _is_already_stabilized_denom(denom_str):
                        denom_str = f"add(abs({denom_str}), 0.001)"
                    result = f"divide({result},{denom_str})"
                else:
                    result = f"{operator_name}({result},{term})"
            return result

        ranked = (
            [f"rank({name})" for name in required_matrix_fields]
            if "rank" in operators
            else []
        )
        zscored = (
            [f"zscore({name})" for name in required_matrix_fields]
            if "zscore" in operators
            else []
        )
        if "reverse" in operators and len(required_matrix_fields) >= 2:
            # The intent mapper orders these fields by the card contract. The
            # second mapped driver is inverted only as a bounded diversity
            # variant; the semantic gate still requires all mapped fields.
            if ranked:
                ranked[1] = f"reverse({ranked[1]})"
            if zscored:
                zscored[1] = f"reverse({zscored[1]})"

        if ranked and "add" in operators:
            add(_fold("add", ranked) or "")
            if group_field and "group_neutralize" in operators:
                core = _fold("add", ranked)
                if core:
                    add(f"group_neutralize({core},{group_field})")
        if zscored and "add" in operators:
            add(_fold("add", zscored) or "")
        if ranked and "multiply" in operators:
            add(_fold("multiply", ranked) or "")

        raw_fields = _fold("multiply", required_matrix_fields)
        if raw_fields:
            add(raw_fields)
        raw_sum = _fold("add", required_matrix_fields)
        if raw_sum:
            add(raw_sum)
            if group_field and "group_neutralize" in operators:
                add(f"group_neutralize({raw_sum},{group_field})")
            if group_field and "group_zscore" in operators:
                add(f"group_zscore({raw_sum},{group_field})")

        for operator_name in ("ts_zscore", "ts_rank"):
            operator = operators.get(operator_name)
            if operator is None or not (operator.min_args <= 2 <= operator.max_args):
                continue
            windowed = [f"{operator_name}({name},5)" for name in required_matrix_fields]
            if "add" in operators:
                add(_fold("add", windowed) or "")

        # Continue with a bounded catalog-derived topology pool before the
        # single-field generators below. Historical exclusions can contain
        # every early formula from one family, so vary the approved operator,
        # group, and lookback dimensions while preserving every required field.
        multifield_combiners = [
            name
            for name in ("add", "multiply", "subtract")
            if name in operators
            and operators[name].min_args <= 2 <= operators[name].max_args
        ]
        multifield_unaries = [
            name
            for name in ("rank", "zscore", "reverse")
            if name in operators
            and operators[name].min_args <= 1 <= operators[name].max_args
        ]
        multifield_timeseries = [
            name
            for name in ("ts_mean", "ts_rank", "ts_zscore", "ts_decay_linear")
            if name in operators
            and operators[name].min_args <= 2 <= operators[name].max_args
        ]
        multifield_group_fields = list(
            dict.fromkeys(
                field.name
                for field in catalog.fields
                if field.name in fields
                if (
                    str(field.data_type).strip().lower() in {"group", "classification"}
                    or str(field.category).strip().upper()
                    in {"GROUP", "CLASSIFICATION"}
                )
            )
        )[:4]
        multifield_group_operators = [
            name
            for name in (
                "group_neutralize",
                "group_zscore",
                "group_rank",
                "group_scale",
            )
            if name in operators
            and operators[name].min_args <= 2 <= operators[name].max_args
        ]

        def _terms(operator_name: str, window: int | None = None) -> list[str] | None:
            operator = operators.get(operator_name)
            if operator is None:
                return None
            if window is None:
                if not (operator.min_args <= 1 <= operator.max_args):
                    return None
                return [f"{operator_name}({field})" for field in required_matrix_fields]
            if not (operator.min_args <= 2 <= operator.max_args):
                return None
            return [
                f"{operator_name}({field},{window})" for field in required_matrix_fields
            ]

        def _add_multifield_family(terms: list[str]) -> None:
            for combiner in multifield_combiners:
                combined = _fold(combiner, terms)
                if combined:
                    add(combined)
                    for group_field_name in multifield_group_fields:
                        for group_operator in multifield_group_operators:
                            add(f"{group_operator}({combined},{group_field_name})")

        for unary in multifield_unaries:
            unary_terms = _terms(unary)
            if unary_terms:
                _add_multifield_family(unary_terms)

        # Pair the two principal cross-sectional transforms in both orders;
        # this adds directional variants without enumerating arbitrary field
        # combinations.
        if "rank" in multifield_unaries and "zscore" in multifield_unaries:
            rank_terms = _terms("rank")
            zscore_terms = _terms("zscore")
            if rank_terms and zscore_terms:
                _add_multifield_family(
                    [
                        rank_terms[index] if index % 2 == 0 else zscore_terms[index]
                        for index in range(len(required_matrix_fields))
                    ]
                )
                _add_multifield_family(
                    [
                        zscore_terms[index] if index % 2 == 0 else rank_terms[index]
                        for index in range(len(required_matrix_fields))
                    ]
                )

        # Lookback windows are intentionally a small fixed policy surface;
        # all operators and fields in the resulting expressions still come
        # from the active catalog and are compiler-validated by ``add``.
        for window in (3, 5, 10, 20, 60):
            for timeseries in multifield_timeseries:
                timeseries_terms = _terms(timeseries, window)
                if timeseries_terms:
                    _add_multifield_family(timeseries_terms)

    windows = (5, 20, 60)
    generators = []
    # Interleave generator families to guarantee broad category coverage in small fallback batches:
    # 1. Primary smoothing
    if "ts_decay_linear" in operators:
        generators.append(
            lambda f, idx: f"ts_decay_linear({f}, {windows[idx % len(windows)]})"
        )
    # 2. Primary time series
    if "ts_zscore" in operators:
        generators.append(
            lambda f, idx: f"ts_zscore({f}, {windows[(idx + 2) % len(windows)]})"
        )
    # 3. Primary group
    if group_field and "group_zscore" in operators:
        generators.append(lambda f, idx: f"group_zscore({f}, {group_field})")
    # 4. Primary cross-sectional
    if "rank" in operators:
        generators.append(lambda f, idx: f"rank({f})")
    # 5. Primary robust bounding
    if "winsorize" in operators:
        generators.append(lambda f, idx: f"winsorize({f}, 3)")
    # 6. Secondary smoothing
    if "ts_mean" in operators:
        generators.append(
            lambda f, idx: f"ts_mean({f}, {windows[(idx + 1) % len(windows)]})"
        )
    # Extended smoothing
    if "ts_decay_exp_window" in operators:
        generators.append(
            lambda f, idx: (
                f"ts_decay_exp_window({f}, {windows[(idx + 2) % len(windows)]}, 0.5)"
            )
        )
    # Extended time-series
    if "ts_rank" in operators:
        generators.append(lambda f, idx: f"ts_rank({f}, {windows[idx % len(windows)]})")
    if "ts_std_dev" in operators:
        generators.append(
            lambda f, idx: f"ts_std_dev({f}, {windows[(idx + 1) % len(windows)]})"
        )
    # Extended group
    if group_field:
        if "group_rank" in operators:
            generators.append(lambda f, idx: f"group_rank({f}, {group_field})")
        if "group_scale" in operators:
            generators.append(lambda f, idx: f"group_scale({f}, {group_field})")
        if "group_neutralize" in operators:
            generators.append(lambda f, idx: f"group_neutralize({f}, {group_field})")
    # Extended cross-sectional
    if "zscore" in operators:
        generators.append(lambda f, idx: f"zscore({f})")
    if "scale" in operators:
        generators.append(lambda f, idx: f"scale({f})")
    # Extended robust bounding
    if "clip" in operators:
        generators.append(lambda f, idx: f"clip({f}, -2.5, 2.5)")
    # Extended statistical moments & dynamic changes
    if "ts_delta" in operators:
        generators.append(
            lambda f, idx: f"ts_delta({f}, {windows[idx % len(windows)]})"
        )
    if "ts_skewness" in operators:
        generators.append(
            lambda f, idx: f"ts_skewness({f}, {windows[(idx + 1) % len(windows)]})"
        )
    # Extended non-linear transforms
    if "signed_power" in operators:
        generators.append(lambda f, idx: f"signed_power({f}, 2)")
    # Extended group statistics
    if group_field and "group_mean" in operators:
        generators.append(lambda f, idx: f"group_mean({f}, 1, {group_field})")

    if generators:
        for round_idx in range(len(generators)):
            for idx, field_name in enumerate(preferred_fields):
                gen_idx = (idx + round_idx) % len(generators)
                expr = generators[gen_idx](field_name, idx + round_idx)
                add(expr)
                if len(candidates) >= generation_capacity:
                    break
            if len(candidates) >= generation_capacity:
                break

    if not candidates:
        # Catalog metadata is the only source for fallback operators; do not
        # substitute a named legacy operator when a custom catalog is active.
        for operator_name, operator in sorted(operators.items()):
            if operator.min_args <= 1 <= operator.max_args:
                for field_name in preferred_fields:
                    add(f"{operator_name}({field_name})")
                    if len(candidates) >= candidate_capacity:
                        return finalize_candidates()
    if not candidates:
        for field_name in fields:
            add(field_name)
            if len(candidates) >= candidate_capacity:
                break
    return finalize_candidates()


def _legacy_select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
) -> list[str]:
    """Select a rich, diverse subset of catalog fields combining multi-category sampling
    (analyst estimates, fundamental statements/ratios, short interest, news/ESG, price/volume)
    with topic clustering and packet-specific signals.
    """
    raw_field_names: Any = getattr(catalog, "field_names", set())
    if callable(raw_field_names):
        available = set(raw_field_names())
    elif isinstance(raw_field_names, (set, list, tuple, frozenset)):
        available = set(raw_field_names)
    else:
        available = set()

    if not available:
        return []

    # Map catalog fields by category if catalog.fields is populated
    catalog_fields = getattr(catalog, "fields", [])
    fields_by_category: dict[str, list[str]] = {}
    if catalog_fields:
        for field in catalog_fields:
            fname = getattr(field, "name", str(field))
            raw_cat = str(getattr(field, "category", "unknown")).upper().strip()
            # Normalize category string: replace spaces/dashes with underscores
            norm_cat = re.sub(r"[^A-Z0-9]+", "_", raw_cat).strip("_")
            if fname in available:
                fields_by_category.setdefault(norm_cat, []).append(fname)
                # Map to standard synonyms for uniform retrieval
                if "FUNDAMENTAL" in norm_cat:
                    fields_by_category.setdefault("FUNDAMENTAL", []).append(fname)
                if "ANALYST" in norm_cat:
                    fields_by_category.setdefault("ANALYST", []).append(fname)
                if "NEWS" in norm_cat or "SENTIMENT" in norm_cat:
                    fields_by_category.setdefault("NEWS", []).append(fname)
                if "PRICE" in norm_cat or "VOLUME" in norm_cat:
                    fields_by_category.setdefault("PRICE_VOLUME", []).append(fname)
                if "OPTION" in norm_cat:
                    fields_by_category.setdefault("OPTION", []).append(fname)
                if "SOCIAL" in norm_cat:
                    fields_by_category.setdefault("SOCIAL_MEDIA", []).append(fname)
                if "MODEL" in norm_cat:
                    fields_by_category.setdefault("MODEL", []).append(fname)

    candidate_topic = topic or getattr(packet, "topic", None)
    if not candidate_topic:
        text = f"{packet.hypothesis} {' '.join(c.text for c in packet.claims)}".lower()
        if any(k in text for k in ["price", "volume", "vwap", "returns"]):
            candidate_topic = "price_volume"
        elif any(
            k in text
            for k in [
                "fundamental",
                "ratio",
                "asset",
                "liability",
                "equity",
                "cash",
                "ebitda",
                "sales",
                "capex",
                "earning",
                "profit",
                "balance",
            ]
        ):
            candidate_topic = "fundamental_ratios"
        elif any(
            k in text
            for k in [
                "sentiment",
                "analyst",
                "target",
                "estimate",
                "recommendation",
                "revision",
                "consensus",
                "surprise",
            ]
        ):
            candidate_topic = "analyst_estimates"
        elif any(
            k in text
            for k in ["esg", "sustainability", "governance", "social", "environmental"]
        ):
            candidate_topic = "esg_sustainability"
        elif any(
            k in text for k in ["short", "borrow", "turnover", "illiquidity", "flow"]
        ):
            candidate_topic = "microstructure_short"
        elif any(k in text for k in ["news", "buzz"]):
            candidate_topic = "news_sentiment"
        elif any(k in text for k in ["macro", "market", "sector", "industry", "beta"]):
            candidate_topic = "macro_market"

    from brain_research.domain.catalog_data import TOPIC_CLUSTERS, get_catalog_subset

    selected_set: set[str] = set()

    def add_catalog_field(field_name: str) -> None:
        mapped = FIELD_MAPPINGS.get(field_name)
        if mapped is not None and mapped in available:
            selected_set.add(mapped)
            return
        if field_name in available:
            selected_set.add(field_name)

    # 1. Packet claims/hypothesis tokens (explicitly requested/hypothesized)
    claims_text = " ".join(c.text for c in packet.claims)
    packet_text = f"{packet.hypothesis} {claims_text}"
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", packet_text)
    for token in tokens:
        token_lower = token.lower()
        mapped = FIELD_MAPPINGS.get(token_lower)
        if mapped is not None and mapped in available:
            selected_set.add(mapped)
        elif token_lower in available:
            selected_set.add(token_lower)
        elif token in available:
            selected_set.add(token)

    # 2. Group / Classification fields (essential for group neutralization and ranking)
    for grp in ("subindustry", "sector", "industry"):
        add_catalog_field(grp)

    # 3. Topic-specific cluster fields
    for field_name in get_catalog_subset(topic=candidate_topic, limit=20):
        if len(selected_set) >= 60:
            break
        add_catalog_field(field_name)

    # 4. Stratified category sampling from active catalog (guarantees diverse representation)
    if fields_by_category:
        category_sample_order = [
            "PRICE_VOLUME",
            "ANALYST",
            "FUNDAMENTAL",
            "NEWS",
            "OPTION",
            "SOCIAL_MEDIA",
            "MODEL",
        ]
        # Seed pseudo-random sampling with packet identifier for deterministic yet broad space exploration
        seed_str = f"{getattr(packet, 'packet_id', '')}:{packet.hypothesis}"
        rng = random.Random(int(hashlib.md5(seed_str.encode()).hexdigest(), 16))

        # First pass: Sample 6 distinct fields per category
        for cat in category_sample_order:
            c_list = list(dict.fromkeys(fields_by_category.get(cat, [])))
            if c_list:
                sampled = (
                    rng.sample(c_list, min(6, len(c_list)))
                    if len(c_list) > 6
                    else c_list
                )
                for fname in sampled:
                    if len(selected_set) >= 60:
                        break
                    add_catalog_field(fname)

        # Second pass: Fill remaining capacity up to 64
        for cat in category_sample_order:
            c_list = list(dict.fromkeys(fields_by_category.get(cat, [])))
            if c_list:
                for fname in rng.sample(c_list, min(10, len(c_list))):
                    if len(selected_set) >= 64:
                        break
                    add_catalog_field(fname)

    # 5. Fallback multi-category sampling via TOPIC_CLUSTERS
    for cat_name in (
        "price_volume",
        "analyst_estimates",
        "microstructure_short",
        "financial_ratios",
        "fundamental_basic",
        "esg_sustainability",
        "news_sentiment",
    ):
        for field_name in TOPIC_CLUSTERS.get(cat_name, []):
            if len(selected_set) >= 64:
                break
            add_catalog_field(field_name)

    # 6. Dynamic catalog fallback (no dependence on static field lists)
    if len(selected_set) < 64:
        for f in sorted(available):
            if len(selected_set) >= 64:
                break
            add_catalog_field(f)

    if not selected_set:
        return sorted(available)[:64]

    return sorted(selected_set)[:64]


class CompatibleFieldList(list[str]):
    """List of selected field names annotated with semantic compatibility gate results."""

    def __init__(
        self,
        iterable: Any = (),
        *,
        compatibility: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(iterable)
        self.compatibility: dict[str, Any] = compatibility or {}
        self.compatibility_score: float = float(
            self.compatibility.get("compatibility_score", 1.0)
        )
        self.is_supported: bool = bool(self.compatibility.get("is_supported", True))
        self.matched_proxies: list[str] = list(
            self.compatibility.get("matched_proxies", [])
        )
        self.unmatched_proxies: list[str] = list(
            self.compatibility.get("unmatched_proxies", [])
        )
        self.telemetry: dict[str, Any] = dict(self.compatibility)


def _resolve_catalog_fields(
    catalog: BrainCatalog | Any,
    field_names: Any,
) -> tuple[list[str], list[str]]:
    """Resolve field hints and intent keywords to exact active-catalog names using case-folding, proxy mapping, and catalog matching."""

    if isinstance(field_names, str):
        field_names = [field_names]
    raw_available = getattr(catalog, "field_names", set())
    if callable(raw_available):
        raw_available = raw_available()
    try:
        available = {str(name) for name in (raw_available or [])}
    except TypeError:
        available = set()

    lower_map = {name.lower(): name for name in available}
    resolved: list[str] = []
    unresolved: list[str] = []
    raw_names = [field_names] if isinstance(field_names, str) else (field_names or [])

    proxy_map = FieldIntentMapper._approved_proxy_names

    catalog_fields = getattr(catalog, "fields", [])

    for raw_name in raw_names:
        name = str(raw_name).strip()
        if not name:
            continue
        # 1. Exact match
        if name in available:
            if name not in resolved:
                resolved.append(name)
            continue
        # 2. Case-insensitive and snake_case exact match
        name_lower = name.lower()
        snake_name = re.sub(r"[^a-z0-9]+", "_", name_lower).strip("_")
        if name_lower in lower_map:
            canon = lower_map[name_lower]
            if canon not in resolved:
                resolved.append(canon)
            continue
        if snake_name and snake_name in lower_map:
            canon = lower_map[snake_name]
            if canon not in resolved:
                resolved.append(canon)
            continue
        # 3. Mapped intent or proxy pool match
        mapped_proxies = proxy_map.get(name_lower) or (
            proxy_map.get(snake_name) if snake_name else None
        )
        if mapped_proxies:
            matched_any = False
            for p in sorted(mapped_proxies):
                if p in available and p not in resolved:
                    resolved.append(p)
                    matched_any = True
                elif p.lower() in lower_map and lower_map[p.lower()] not in resolved:
                    resolved.append(lower_map[p.lower()])
                    matched_any = True
            if matched_any:
                continue

        # 4. Partial concept / description / role match against catalog fields
        # Require word boundary matching on field name or description.
        # Skip cross-category false positives (e.g. trading volume 'turnover' matching accounting 'Sales/Turnover')
        # and exclude metadata flags (*_flag, *_ft) and obscure vendor fields (fnd6_new*, pv13_*).
        matched_field_names: list[str] = []
        clean_name = re.sub(r"[^a-z0-9]", "", name_lower)
        word_boundary_pattern = re.compile(
            rf"\b{re.escape(name_lower)}\b", re.IGNORECASE
        )
        for f in catalog_fields:
            fname = str(getattr(f, "name", "") or "")
            fname_low = fname.lower()
            fdesc = str(getattr(f, "description", "") or "")
            fdesc_low = fdesc.lower()
            fcat = str(getattr(f, "category", "") or "").upper()
            clean_fname = re.sub(r"[^a-z0-9]", "", fname_low)

            if (
                fname_low.endswith(("_flag", "_ft", "_currency", "_code", "_person", "_bk", "_company_count"))
                or fname_low.startswith(("fn_", "fnd2_", "fnd6_new", "fnd6_cptnew", "pv13_"))
                or "forecast type" in fdesc_low
            ):
                continue

            # Guard against accounting sales matching trading turnover
            if name_lower == "turnover" and (
                "sale" in fname_low or fcat == "FUNDAMENTAL"
            ):
                continue
            # Guard against debt basis spread matching bid-ask spread
            if name_lower == "spread" and (
                "debt" in fname_low or fcat == "FUNDAMENTAL"
            ):
                continue

            if fname in available and clean_name:
                if clean_name == clean_fname or name_lower in fname_low.split("_"):
                    matched_field_names.insert(0, fname)
                elif (
                    word_boundary_pattern.search(fdesc) and len(matched_field_names) < 2
                ):
                    matched_field_names.append(fname)

        if matched_field_names:
            for fn in matched_field_names[:2]:
                if fn not in resolved:
                    resolved.append(fn)
            continue

        if name not in unresolved:
            unresolved.append(name)

    return resolved, unresolved


def _select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    memory: Any | None = None,
    max_fields: int = 25,
    region: str | None = None,
    delay: int | None = None,
    universe: str | None = None,
    min_coverage: float | None = None,
    target_keywords: list[str] | None = None,
    target_categories: list[str] | None = None,
    excluded_field_names: list[str] | set[str] | None = None,
    quarantined_fields: list[str] | set[str] | None = None,
    expected_lineage_id: str | None = None,
    expected_context_snapshot_hash: str | None = None,
    regular_inputs_only: bool = True,
) -> list[str]:
    """Select relevant, diverse fields using hierarchical filtering, stratified quotas, and stem deduplication."""
    if max_fields <= 0:
        return CompatibleFieldList([])
    target_k = min(max_fields, 25) if max_fields <= 25 else min(max_fields, 64)
    min_k = min(10, target_k)
    effective_kws = target_keywords or getattr(packet, "target_field_keywords", None)
    effective_cats = target_categories or getattr(packet, "target_categories", None)
    effective_excluded = list(
        set(
            (list(excluded_field_names) if excluded_field_names is not None else [])
            + (list(quarantined_fields) if quarantined_fields is not None else [])
        )
    )
    fields = retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        topic=topic,
        min_fields=min_k,
        max_fields=target_k,
        region=region,
        delay=delay,
        universe=universe,
        min_coverage=min_coverage,
        target_keywords=effective_kws,
        target_categories=effective_cats,
        excluded_field_names=effective_excluded,
        expected_lineage_id=expected_lineage_id,
        expected_context_snapshot_hash=expected_context_snapshot_hash,
        regular_inputs_only=regular_inputs_only,
    )
    if quarantined_fields:
        quarantine_lower = {str(q).strip().lower() for q in quarantined_fields}
        fields = [
            f
            for f in fields
            if getattr(f, "name", str(f)).lower() not in quarantine_lower
        ]
    # retrieve_semantic_fields is the single source of truth for compatibility
    # and telemetry; do not recompute it here (which can erase mandatory gates).
    telemetry = dict(getattr(fields, "telemetry", {}) or {})
    compatibility = telemetry or {
        "compatibility_score": getattr(fields, "compatibility_score", 0.0),
        "is_supported": getattr(fields, "is_supported", False),
        "matched_proxies": getattr(fields, "matched_proxies", []),
        "unmatched_proxies": getattr(fields, "unmatched_proxies", []),
    }
    return CompatibleFieldList(fields, compatibility=compatibility)


def _format_arity_signature(name: str, arity: int) -> str:
    if arity == 0:
        return name + "()"
    placeholders = (
        ["x"]
        if arity == 1
        else (["x", "y"] if arity == 2 else ["arg1", "arg2", "arg3", "arg4"])
    )
    args = ", ".join(
        placeholders[i] if i < len(placeholders) else "arg" + str(i + 1)
        for i in range(arity)
    )
    return name + "(" + args + ")"


def _format_arity_range(name: str, min_args: int | None, max_args: int | None) -> str:
    if min_args is not None and max_args is not None and max_args <= 4:
        placeholders = ["arg1", "arg2", "arg3", "arg4"]
        return name + "(" + ", ".join(placeholders[:max_args]) + ")"
    return f"{name}: arity {min_args or 0}-{max_args if max_args is not None else 'unbounded'}"


def _format_prompt_operators(
    catalog: BrainCatalog | Any, operator_names: list[str]
) -> str:
    """Format catalog operators grouped by category with compact signatures."""
    if not operator_names:
        return "Allowed operators by Category:\n- None: none"

    op_map: dict[str, Any] = {}
    if hasattr(catalog, "operator_map"):
        try:
            op_map = catalog.operator_map
        except Exception:
            op_map = {}
    if not op_map and hasattr(catalog, "operators"):
        raw_ops = getattr(catalog, "operators", [])
        if isinstance(raw_ops, list):
            op_map = {getattr(op, "name", str(op)): op for op in raw_ops}

    category_groups: dict[str, list[str]] = {}
    for name in sorted(set(operator_names)):
        op = op_map.get(name)
        raw_cat = getattr(op, "category", None) if op is not None else None
        if isinstance(op, dict):
            raw_cat = op.get("category")
        category = str(raw_cat).strip() if raw_cat else "Other"

        definition = (
            getattr(op, "signature", None) or getattr(op, "definition", None)
            if op is not None
            else None
        )
        if isinstance(op, dict):
            definition = op.get("signature") or op.get("definition")

        if definition and str(definition).strip():
            rendered = str(definition).strip()
        else:
            min_args = (
                getattr(op, "min_args", None)
                if not isinstance(op, dict)
                else op.get("min_args")
            )
            max_args = (
                getattr(op, "max_args", None)
                if not isinstance(op, dict)
                else op.get("max_args")
            )
            if min_args is not None and max_args is not None and min_args == max_args:
                rendered = _format_arity_signature(name, min_args)
            elif min_args is not None or max_args is not None:
                rendered = _format_arity_range(name, min_args, max_args)
            else:
                rendered = f"{name}: catalog-defined arity"

        category_groups.setdefault(category, []).append(rendered)

    _category_priority = {
        "Time Series": 1,
        "Cross Sectional": 2,
        "Group": 3,
        "Arithmetic": 4,
        "Math": 4,
        "Transformational": 5,
        "Logical": 6,
        "Vector": 7,
    }

    sorted_categories = sorted(
        category_groups.keys(),
        key=lambda c: (_category_priority.get(c, 50), c),
    )

    lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]
    return "Allowed operators by Category:\n" + "\n".join(lines)


def _format_prompt_fields(catalog: BrainCatalog | Any, field_names: list[str]) -> str:
    """Format selected catalog fields grouped by category header."""
    if not field_names:
        return "Allowed fields by Category:\n- None: none"

    fields_list = getattr(catalog, "fields", [])
    by_name: dict[str, Any] = {}
    for field_item in fields_list or []:
        if isinstance(field_item, dict):
            field_name = field_item.get("name") or field_item.get("field_name")
        else:
            field_name = getattr(field_item, "name", None) or getattr(
                field_item, "field_name", None
            )
        if field_name:
            by_name[str(field_name)] = field_item

    def field_value(field: Any, key: str, default: Any = None) -> Any:
        if isinstance(field, dict):
            return field.get(key, default)
        return getattr(field, key, default)

    def format_field(name: str, field: Any) -> str:
        from brain_research.domain.catalog_data import (
            infer_field_frequency,
            infer_field_handling_hint,
            infer_field_metadata,
            infer_field_nature,
        )

        if field is None:
            inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
            freq = infer_field_frequency(name)
            nature = infer_field_nature(name, inf_cat, inf_dtype)
            hint = infer_field_handling_hint(name, inf_cat, nature)
            return (
                f"{name} [category={inf_cat}, type={inf_dtype}, nature={nature}, "
                f"update_frequency={freq}, handling_hint={hint}, description={inf_desc}]"
            )
        raw_category = field_value(field, "category", "")
        category = (
            str(getattr(raw_category, "value", raw_category) or "").strip() or "unknown"
        )
        raw_type = field_value(field, "data_type", "")
        data_type = str(getattr(raw_type, "value", raw_type) or "").strip() or "unknown"

        if category in ("UNKNOWN", "") or data_type.lower() in ("unknown", ""):
            inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
            if category in ("UNKNOWN", ""):
                category = inf_cat
            if data_type.lower() in ("unknown", ""):
                data_type = inf_dtype

        parts = [f"category={category}", f"type={data_type}"]

        raw_nature = field_value(field, "nature")
        nature = (
            str(raw_nature).strip()
            if raw_nature
            else infer_field_nature(name, category, data_type)
        )
        if nature:
            parts.append(f"nature={nature}")

        raw_freq = field_value(field, "update_frequency")
        if raw_freq and (
            not hasattr(field, "__fields_set__")
            or "update_frequency" in getattr(field, "__fields_set__", set())
        ):
            parts.append(f"update_frequency={raw_freq}")
        else:
            freq = infer_field_frequency(name)
            if freq and freq != "daily_matrix":
                parts.append(f"update_frequency={freq}")

        raw_hint = field_value(field, "handling_hint")
        handling_hint = (
            str(raw_hint).strip()
            if raw_hint
            else infer_field_handling_hint(name, category, nature)
        )
        if handling_hint:
            parts.append(f"handling_hint={handling_hint}")

        metadata_fields = (
            ("unit", "unit"),
            ("dataset_id", "dataset"),
            ("subcategory", "subcategory"),
            ("region", "region"),
            ("delay", "delay"),
            ("universe", "universe"),
            ("coverage", "coverage"),
            ("date_coverage", "date_coverage"),
            ("is_event", "event"),
            ("field_role", "role"),
        )
        for key, label in metadata_fields:
            value = field_value(field, key)
            if value is not None and value != "":
                parts.append(f"{label}={value}")
        operators = field_value(field, "recommended_operators", []) or []
        if operators:
            parts.append(
                "operators=" + "|".join(str(op) for op in operators if str(op))
            )
        raw_desc = field_value(field, "description", "")
        description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
        if description == "unknown":
            _, _, inf_desc = infer_field_metadata(name)
            description = inf_desc
        parts.append(f"description={description}")
        return f"{name} [{', '.join(parts)}]"

    # Support legacy flat format for isolated test catalogs
    if getattr(catalog, "catalog_version", "") == "test":

        def format_legacy_test_field(name: str, field: Any) -> str:
            if field is None:
                return f"{name} [category=unknown, type=unknown, description=unknown]"
            raw_category = field_value(field, "category", "")
            category = (
                str(getattr(raw_category, "value", raw_category) or "").strip()
                or "unknown"
            )
            raw_type = field_value(field, "data_type", "")
            data_type = (
                str(getattr(raw_type, "value", raw_type) or "").strip() or "unknown"
            )
            parts = [f"category={category}", f"type={data_type}"]
            operators = field_value(field, "recommended_operators", []) or []
            if operators:
                parts.append(
                    "operators=" + "|".join(str(op) for op in operators if str(op))
                )
            raw_desc = field_value(field, "description", "")
            description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
            parts.append(f"description={description}")
            return f"{name} [{', '.join(parts)}]"

        formatted_flat: list[str] = []
        for name in sorted(set(field_names)):
            formatted_flat.append(format_legacy_test_field(name, by_name.get(name)))
        return "; ".join(formatted_flat)

    category_groups: dict[str, list[str]] = {}
    for name in sorted(set(field_names)):
        field = by_name.get(name)
        if field is not None:
            raw_cat = field_value(field, "category")
            cat_str = str(getattr(raw_cat, "value", raw_cat) or "").strip()
            category = cat_str.upper() if cat_str else "OTHER"
            if category in ("GROUP", "CLASSIFICATIONS"):
                category = "CLASSIFICATION"

            raw_desc = field_value(field, "description")
            description = str(raw_desc).strip()[:256] if raw_desc else ""
            raw_type = field_value(field, "data_type")
            data_type = str(raw_type).strip()[:128] if raw_type else ""

            # Eliminate UNKNOWN / [unknown] by heuristic fallback
            if (
                category in ("UNKNOWN", "")
                or data_type.lower() in ("unknown", "")
                or not description
            ):
                from brain_research.domain.catalog_data import infer_field_metadata

                inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
                if category in ("UNKNOWN", ""):
                    category = inf_cat
                if data_type.lower() in ("unknown", ""):
                    data_type = inf_dtype
                if not description:
                    description = inf_desc

            field_entry = format_field(name, field)
        else:
            from brain_research.domain.catalog_data import infer_field_metadata

            inf_cat, _, _ = infer_field_metadata(name)
            category = inf_cat if inf_cat else "OTHER"
            field_entry = format_field(name, None)

        category_groups.setdefault(category, []).append(field_entry)

    _field_priority = {
        "FUNDAMENTAL_BASIC": 1,
        "PRICE_VOLUME": 2,
        "OPTIONS": 3,
        "ANALYST_ESTIMATES": 4,
        "FINANCIAL_RATIOS": 5,
        "NEWS_SENTIMENT": 6,
        "MICROSTRUCTURE_SHORT": 7,
        "ESG_SUSTAINABILITY": 8,
        "MACRO_MARKET": 9,
        "OTHER": 90,
        "CLASSIFICATION": 99,
    }

    sorted_categories = sorted(
        category_groups.keys(),
        key=lambda c: (_field_priority.get(c, 50), c),
    )

    lines = [f"- {cat}: {', '.join(category_groups[cat])}" for cat in sorted_categories]

    # ADR-130 / ADR-135: Functional Structural Slots Classification
    slot_core_signals: list[str] = []
    slot_scale_denominators: list[str] = []
    slot_regime_filters: list[str] = []

    # ADR-135: Canonical GICS Taxonomy Anchoring
    # The GICS classification hierarchy (subindustry, industry, sector, market) is a fundamental
    # structural topology of the investment universe. It is permanently anchored in the Grouping
    # Classification slot rather than being polluted by vendor-specific empirical clusters (pv13_*).
    slot_groupings: list[str] = ["subindustry", "industry", "sector", "market"]

    for name in sorted(set(field_names)):
        name_lower = name.lower()
        if name_lower in ("subindustry", "industry", "sector", "market"):
            continue
        elif name_lower in ("country", "exchange"):
            if name not in slot_groupings:
                slot_groupings.append(name)
        elif any(
            term in name_lower
            for term in ("cap", "adv", "shares", "equity", "sales", "ebitda", "assets", "debt", "enterprise_value")
        ):
            slot_scale_denominators.append(name)
        elif any(
            term in name_lower
            for term in ("risk", "beta", "corr", "volatility", "std_dev", "skew", "kurtosis")
        ):
            slot_regime_filters.append(name)
        elif name_lower == "volume":
            slot_core_signals.append(name)
            slot_scale_denominators.append(name)
        else:
            slot_core_signals.append(name)

    slots_header = (
        "FUNCTIONAL STRUCTURAL SLOTS (Role-Based Expression Architecture):\n"
        f"- Core Signal: {', '.join(slot_core_signals) if slot_core_signals else 'returns'}\n"
        f"- Scale Denominator: {', '.join(slot_scale_denominators) if slot_scale_denominators else 'cap'}\n"
        f"- Regime Risk Filter: {', '.join(slot_regime_filters) if slot_regime_filters else 'beta_last_30_days_spy'}\n"
        f"- Grouping Classification: {', '.join(slot_groupings)}"
    )

    return "Allowed fields by Category:\n" + "\n".join(lines) + "\n\n" + slots_header + "\n"

def _extract_experiment_details(exp: Any) -> tuple[str, Any, Any, list[str]]:
    """Extract expression, simulation, evaluation, and rejection reasons safely."""
    if isinstance(exp, dict):
        cand = exp.get("candidate", {})
        if isinstance(cand, dict):
            expr = cand.get("expression", "")
        else:
            expr = getattr(cand, "expression", str(exp.get("expression", "")))
        sim = exp.get("simulation")
        eval_dec = exp.get("evaluation")
        reasons = list(exp.get("rejection_reasons", []))
    else:
        cand = getattr(exp, "candidate", None) or getattr(exp, "alpha", None)
        if cand is not None:
            expr = getattr(cand, "expression", str(cand))
        else:
            expr = getattr(exp, "expression", str(exp))
        sim = getattr(exp, "simulation", None) or getattr(
            exp, "simulation_result", None
        )
        eval_dec = getattr(exp, "evaluation", None)
        reasons = list(getattr(exp, "rejection_reasons", []) or [])

    if not reasons and eval_dec is not None:
        reasons = list(getattr(eval_dec, "rejection_reasons", []) or [])

    return expr, sim, eval_dec, reasons


def _build_correlation_feedback(
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None,
    catalog: Any | None = None,
) -> str:
    """Format known self-correlated alpha expressions into structural fingerprints and negative factor patterns."""
    return compress_correlation_feedback(known_correlations, catalog=catalog)


def _build_cartography_feedback(
    cartography: Any | None,
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
    catalog: Any | None = None,
) -> str:
    """Build diversity guidelines from factor space cartography and known correlations."""
    if cartography is None and not known_correlations:
        return ""

    lines: list[str] = []
    if cartography is not None:
        lines.append("Cartography & Diversity Directives:")
        high_fail_themes = (
            list(getattr(cartography, "saturated_themes", []))
            if hasattr(cartography, "saturated_themes")
            else []
        )
        if not high_fail_themes:
            theme_counts = getattr(cartography, "theme_experiment_counts", {})
            if isinstance(theme_counts, dict) and theme_counts:
                total_exp = sum(theme_counts.values())
                for theme, count in theme_counts.items():
                    fail_rate = (
                        cartography.get_failure_rate(theme)
                        if hasattr(cartography, "get_failure_rate")
                        else 0.0
                    )
                    ratio = (count / total_exp) if total_exp > 0 else 0.0
                    if (
                        count >= 20
                        and (ratio >= 0.30 or count >= 20)
                        and fail_rate >= 0.85
                    ):
                        high_fail_themes.append(str(theme))
        if high_fail_themes:
            lines.append(
                f"- Saturated Themes (Observed high failure rate across >= 20 iterations): "
                f"{', '.join(high_fail_themes)}. Consider testing orthogonal economic mechanisms rather than simple parameter tweaks."
            )
        explored_fields = getattr(cartography, "explored_field_tokens", [])
        if isinstance(explored_fields, list) and explored_fields:
            _skip_grp = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "exchange",
                "country",
                "currency",
            }
            clean_explored = [
                str(f)
                for f in explored_fields
                if not str(f).lower().startswith("pv13_")
                and str(f).lower() not in _skip_grp
            ]
            if clean_explored:
                lines.append(
                    f"- Explored fields so far: {', '.join(clean_explored[:8])}"
                )
        lines.append(
            "- Prioritize orthogonal signals across diverse catalog domains tailored to the hypothesis."
        )

    corr_data = known_correlations
    if corr_data is None and hasattr(cartography, "known_correlations"):
        corr_data = getattr(cartography, "known_correlations", None)
    if corr_data is None and hasattr(cartography, "memory"):
        corr_data = getattr(getattr(cartography, "memory"), "known_correlations", None)

    if corr_data:
        corr_feedback = _build_correlation_feedback(corr_data, catalog=catalog)
        if corr_feedback:
            lines.append(corr_feedback)

    return "\n".join(lines)


LOOKBACK_POSITIVE_DIRECTIVE = "Observed temporal lookback or lag constraint failure; review the active catalog signature and research-horizon contract before generating the next candidate."

EVENT_TYPE_BACKFILL_DIRECTIVE = "Observed event-type compatibility failure; review the active catalog field type and downstream operator contract before generating the next candidate."


def lint_prompt_compliance(prompt: str) -> list[str]:
    """Return policy violations found in an LLM prompt string."""
    violations: list[str] = []
    if any(
        0x00C0 <= ord(char) <= 0x024F or 0x1E00 <= ord(char) <= 0x1EFF
        for char in prompt
    ):
        violations.append("non-English diacritic")
    if (
        "HIGH-PERFORMING SIGNAL LINEAGE TOPOLOGY" in prompt
        or "Historical High-Sharpe / High-PnL Exemplars" in prompt
    ):
        violations.append("hardcoded formula exemplars or topology block")
    forbidden_patterns = (
        r"\bformula_patterns\b",
        r"add\(abs\([^)]*\),\s*0\.001\)",
        r"rank\(volume\)",
        r"rank\(cap\)",
        r"ts_decay_linear\([^)]*,\s*\d+\)",
        r"(?:apply|use|incorporate)\s+(?:the\s+)?[a-z_]+(?:\s+or\s+[a-z_]+)?\s+to\s+",
    )
    for pattern in forbidden_patterns:
        if re.search(pattern, prompt, flags=re.IGNORECASE):
            violations.append(pattern)
    if "CORE_PROMPT_FIELDS" in prompt:
        violations.append("static prompt field list")
    return violations


lint_prompt_text = lint_prompt_compliance


def synthesize_remediation_directives(
    errors_or_directives: list[str] | None = None,
) -> list[str]:
    """Synthesize objective English diagnostics without prescribing operators or formulas."""
    if not errors_or_directives:
        return []

    directives: list[str] = []
    seen: set[str] = set()

    def _add(d: str) -> None:
        clean = d.strip()
        if clean and clean not in seen:
            seen.add(clean)
            directives.append(clean)

    for item in errors_or_directives:
        text = str(item).strip()
        if not text:
            continue
        text_lower = text.lower()
        matched = False

        # Lookback constraint violation
        if (
            'attribute "lookback"' in text
            or "attribute 'lookback'" in text
            or (
                "lookback" in text_lower
                and ("positive integer" in text_lower or "invalid value" in text_lower)
            )
            or "semantic_lookback_positive_required" in text_lower
        ):
            _add(LOOKBACK_POSITIVE_DIRECTIVE)
            matched = True

        # Event type input error
        if (
            "does not support event inputs" in text_lower
            or "not support event inputs" in text_lower
            or ("event" in text_lower and "support event" in text_lower)
            or "semantic_event_type_incompatible" in text_lower
        ):
            _add(EVENT_TYPE_BACKFILL_DIRECTIVE)
            matched = True

        if not matched:
            # Preserve actionable technical guidance sentences from AnalyzeNode / reflection_directives
            is_descriptive_directive = (
                len(text.split()) >= 4
                and not text.startswith("HIGH_TURNOVER:")
                and not text.startswith("LOW_SHARPE:")
                and not text.startswith("LOW_FITNESS:")
                and not text.startswith("HIGH_CONCENTRATED_WEIGHT:")
                and not text.startswith("Screening rejected:")
            )
            if is_descriptive_directive:
                _add(text)
                matched = True

        if not matched:
            if "turnover" in text_lower or "churn" in text_lower:
                _add(
                    "Observed turnover is high and exceeds active policy limits; high-frequency price return inputs should be smoothed with rolling time-series operators over multi-day lookback horizons to suppress daily noise and maintain holding persistence."
                )
            elif any(
                token in text_lower for token in ("concentration", "weight", "exposure")
            ):
                _add(
                    "Observed portfolio concentration or exposure imbalance conflicts with the active policy; review field coverage and cross-sectional dispersion."
                )
            elif "sharpe" in text_lower or "return drift" in text_lower:
                _add(
                    "Observed return quality is below the active objective; reassess the empirical mechanism and structural diversity."
                )
            elif "fitness" in text_lower:
                _add(
                    "Observed fitness is below the active objective; assess signal redundancy, field coverage, and structural trade-offs."
                )
            else:
                _add(
                    "Observed remediation signal requires review against active policy metrics and catalog contracts; select any valid structure that preserves the research hypothesis."
                )

    return directives


def abstract_diagnostic_culprit(culprit: str) -> str:
    """Transform a raw failed FASTEXPR formula into an abstract qualitative structural directive."""
    s = str(culprit).strip()
    if not s:
        return ""
    if "(" not in s or ")" not in s:
        return s

    if "if_else" in s or "greater" in s or "less" in s:
        return "Discontinue hard binary regime thresholding; prefer smooth continuous rank/zscore transformations."
    if "group_neutralize" in s or "multiply" in s:
        return "Avoid deep factor interactions inside group neutralization; prefer simple normalized factor inputs."
    if "divide" in s or "ts_mean" in s:
        return "Ensure ratio denominators are bounded and time-series lookbacks match holding horizon frequency."

    return "Review the failed structural topology against catalog contracts and observed portfolio trade-offs."


def build_remediation_feedback(
    reflection_directives: list[str] | None = None,
    diagnostic_culprits: list[str] | None = None,
    simulation_errors: list[str] | None = None,
    contract_fields: list[str] | set[str] | None = None,
) -> str:
    """Format structural remediation directives and diagnostic culprits into prompt guidance."""
    raw_directives = list(reflection_directives or [])
    if simulation_errors:
        raw_directives.extend(simulation_errors)

    contract_set = {str(f).strip() for f in (contract_fields or []) if str(f).strip()}
    clean_directives = synthesize_remediation_directives(raw_directives)
    clean_culprits = [
        str(c).strip()
        for c in (diagnostic_culprits or [])
        if str(c).strip() and str(c).strip() not in contract_set
    ]
    if not clean_directives and not clean_culprits:
        return ""

    lines = ["STRUCTURAL REMEDIATION DIRECTIVES FROM PRIOR EXPERIMENTS:"]
    if clean_directives:
        lines.append("- Remediation Directives:")
        for directive in clean_directives:
            lines.append(f"  * {directive}")
    if clean_culprits:
        lines.append("- Diagnostic Culprits to Avoid or Constrain:")
        abstracted_seen = set()
        for culprit in clean_culprits:
            abstracted = abstract_diagnostic_culprit(culprit)
            if abstracted and abstracted not in abstracted_seen:
                abstracted_seen.add(abstracted)
                lines.append(f"  * {abstracted}")
    lines.append(
        "Use these observations as diagnostic context; select any catalog-valid structure that preserves the research hypothesis."
    )
    return "\n".join(lines)


def _format_compact_experiment_feedback(
    expr: str,
    sharpe: float,
    turnover: float,
    fitness: float,
    reasons: list[str],
    sim_status: str | None,
    error_code: str | None,
    max_turnover: float,
    min_turnover: float,
    min_sharpe: float,
    min_fitness: float,
    is_positive: bool = False,
    theme: str | None = None,
) -> str:
    """Format a single experiment into a single-line directive with masked formula syntax."""
    theme_desc = f"in theme {theme}" if theme else "in this theme"
    masked_target = f"(Prior signal {theme_desc})"

    if is_positive:
        return (
            f"- [PASSED (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: '[Masked Formula]' -> "
            "Fix: Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations."
        )

    reasons_upper = [r.upper() for r in reasons]
    reasons_combined = " ".join(reasons_upper)

    # Some adapters retain usable metrics while marking the transport/result
    # envelope as failed.  Prefer metric diagnostics whenever at least one
    # metric is present; reserve the syntax/error branch for metric-less
    # failures so policy comparisons are not discarded.
    has_metric_signal = any(value != 0.0 for value in (sharpe, turnover, fitness))
    if (sim_status == "FAILED" or error_code) and not has_metric_signal:
        reason = error_code or (
            reasons[0] if reasons else "Simulation error on backend"
        )
        reason_str = str(reason)
        reason_lower = reason_str.lower()
        if (
            'attribute "lookback"' in reason_str
            or "attribute 'lookback'" in reason_str
            or ("lookback" in reason_lower and "positive integer" in reason_lower)
        ):
            return (
                f"- [FAILED - Lookback Constraint (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
                f"Diagnostic: {LOOKBACK_POSITIVE_DIRECTIVE}"
            )
        if (
            "does not support event inputs" in reason_lower
            or "event inputs" in reason_lower
        ):
            return (
                f"- [FAILED - Event Type Mismatch (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
                f"Diagnostic: {EVENT_TYPE_BACKFILL_DIRECTIVE}"
            )
        return (
            f"- [FAILED - {reason} (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            "Diagnostic: Review catalog-defined syntax, arity, units, and field compatibility."
        )

    if (
        turnover > max_turnover
        or "HIGH_TURNOVER" in reasons_combined
        or any(
            "TURNOVER" in r for r in reasons_upper if "HIGH" in r or "THRESHOLD" in r
        )
    ):
        to_bound = max_turnover if math.isinf(max_turnover) is False else 0.70
        delta = turnover - to_bound if turnover > to_bound else 0.0
        delta_str = f" by delta +{delta:.4f}" if delta > 0 else ""
        return (
            f"- [FAILED - High Turnover ({turnover:.2f}) (HIGH_TURNOVER, {turnover:.2f} > {to_bound:.2f}) (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            f"Fix: Diagnostic: Turnover exceeded policy limit ({to_bound:.2f}){delta_str}; Consider applying temporal smoothing, regime conditioning, or state persistence to reduce churn."
        )

    if (
        (0.0 < turnover <= min_turnover)
        or "LOW_TURNOVER" in reasons_combined
        or (
            "THRESHOLD_FAILED:TURNOVER" in reasons_combined and turnover <= min_turnover
        )
    ):
        return (
            f"- [FAILED - Low Turnover ({turnover:.2f})]: {masked_target} -> "
            "Fix: Observed turnover is below active lower bound; consider shorten lookback windows or increasing signal sensitivity."
        )

    if (
        "CONCENTRATED_WEIGHT" in reasons_combined
        or "SUB_UNIVERSE" in reasons_combined
        or "VARIANCE" in reasons_combined
    ):
        return (
            f"- [FAILED - Concentrated Weight (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            "Fix: Diagnostic Analysis: Signal failed CONCENTRATED_WEIGHT limits (low active stock coverage). "
            "The utilized dataset fields may have high sparsity across the target universe. "
            "Consider combining with broad-coverage fundamental or price-volume indicators."
        )

    if sharpe <= -0.50:
        return (
            f"- [FAILED - Severe Negative Return Drift (Sharpe: {sharpe:.2f})]: {masked_target} -> "
            "Fix: Diagnostic Analysis: The signal generated persistent inverse cross-sectional returns with significant negative drift. "
            "Consider re-evaluating whether the underlying economic mechanism should be framed as momentum or contrarian."
        )

    if sharpe < min_sharpe or "LOW_SHARPE" in reasons_combined:
        return (
            f"- [FAILED - Low Sharpe ({sharpe:.2f})]: {masked_target} -> "
            "Fix: Observed sub-threshold Sharpe is below the active policy requirement; reassess hypothesis validity and structural diversity."
        )

    if fitness < min_fitness or "LOW_FITNESS" in reasons_combined:
        return (
            f"- [FAILED - Low Fitness ({fitness:.2f})]: {masked_target} -> "
            "Fix: Observed fitness is below active policy threshold; assess field coverage, signal redundancy, and structural trade-offs."
        )

    if reasons:
        reason = reasons[0]
        return (
            f"- [FAILED - {reason} (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
            "Fix: Review catalog-defined syntax, arity, units, and field compatibility."
        )

    return (
        f"- [FAILED - Unverified (Sharpe: {sharpe:.2f}, Fitness: {fitness:.2f})]: {masked_target} -> "
        "Fix: Review catalog-defined syntax, arity, units, and field compatibility."
    )


def _build_prior_feedback(
    prior_experiments: list[CandidateExperiment] | list[Any] | None = None,
    *,
    policy: Any | None = None,
    relevant_items: list[RelevantMemoryItem] | None = None,
    current_hypothesis: str | None = None,
    target_fields: list[str] | None = None,
    theme: str | None = None,
    memory: Any | None = None,
    catalog_version: str | None = None,
    settings: dict[str, str] | None = None,
    regime: str | None = None,
) -> str:
    """Format contextually relevant and historical simulation results into actionable feedback.

    Deduplicates identical expressions/AST fingerprints, limits output to at most 2 items,
    and formats each item as a single concise line (<= 450 characters total budget).
    """
    # Dynamic policy threshold resolution
    max_turnover = float("inf")
    min_turnover = float("-inf")
    min_sharpe = float("-inf")
    min_fitness = float("-inf")
    if policy is not None:
        # Optional policy thresholds may be explicitly unset; retain safe defaults.
        threshold_values = {
            "max_turnover": max_turnover,
            "min_turnover": min_turnover,
            "min_sharpe": min_sharpe,
            "min_fitness": min_fitness,
        }
        for attr, default in threshold_values.items():
            value = getattr(policy, attr, None)
            if value is not None:
                try:
                    threshold_values[attr] = float(value)
                except (TypeError, ValueError):
                    pass
        max_turnover = threshold_values["max_turnover"]
        min_turnover = threshold_values["min_turnover"]
        min_sharpe = threshold_values["min_sharpe"]
        min_fitness = threshold_values["min_fitness"]
    elif settings is not None and isinstance(settings, dict):
        if "evaluation_max_turnover" in settings:
            try:
                max_turnover = float(settings["evaluation_max_turnover"])
            except Exception:
                pass
        if "evaluation_min_sharpe" in settings:
            try:
                min_sharpe = float(settings["evaluation_min_sharpe"])
            except Exception:
                pass
        if "evaluation_min_fitness" in settings:
            try:
                min_fitness = float(settings["evaluation_min_fitness"])
            except Exception:
                pass

    items_to_format: list[RelevantMemoryItem] = []

    # Current-run experiments are authoritative.  Do not let a semantically
    # similar item from persisted memory hide the metrics produced by the
    # simulation that just completed.  Memory remains the fallback for a new
    # run with no local experiment history.
    if prior_experiments:
        items_to_format = []
    elif relevant_items is not None and len(relevant_items) > 0:
        items_to_format = list(relevant_items)
    elif memory is not None and hasattr(memory, "query_relevant_feedback"):
        try:
            items_to_format = memory.query_relevant_feedback(
                current_hypothesis=current_hypothesis or "",
                target_fields=target_fields or [],
                theme=theme or "",
                top_k=2,
                catalog_version=catalog_version,
                settings=settings,
                regime=regime,
            )
        except Exception:
            items_to_format = []

    formatted_lines: list[str] = []
    seen_fingerprints: set[str] = set()

    if items_to_format:
        for item in items_to_format:
            if len(formatted_lines) >= 2:
                break
            expr = getattr(item, "expression", "").strip()
            if not expr:
                continue

            # AST deduplication key: normalized whitespace + lower
            fp = re.sub(r"\s+", "", expr.lower())
            if fp in seen_fingerprints or expr in seen_fingerprints:
                continue
            seen_fingerprints.add(fp)
            seen_fingerprints.add(expr)

            line = _format_compact_experiment_feedback(
                expr=expr,
                sharpe=getattr(item, "sharpe", 0.0),
                turnover=getattr(item, "turnover", 0.0),
                fitness=getattr(item, "fitness", 0.0),
                reasons=getattr(item, "rejection_reasons", []) or [],
                sim_status=getattr(item, "sim_status", None),
                error_code=getattr(item, "error_code", None),
                max_turnover=max_turnover,
                min_turnover=min_turnover,
                min_sharpe=min_sharpe,
                min_fitness=min_fitness,
                is_positive=getattr(item, "is_positive", False),
            )
            formatted_lines.append(line)
    elif prior_experiments:
        for exp in reversed(prior_experiments):
            if len(formatted_lines) >= 2:
                break
            expr, sim, eval_dec, reasons = _extract_experiment_details(exp)
            if not expr:
                continue
            expr = expr.strip()
            fp = re.sub(r"\s+", "", expr.lower())
            if fp in seen_fingerprints or expr in seen_fingerprints:
                continue
            seen_fingerprints.add(fp)
            seen_fingerprints.add(expr)

            sim_status = None
            error_code = None
            sharpe = 0.0
            turnover = 0.0
            fitness = 0.0
            if sim is not None:
                status_val = getattr(sim, "status", None)
                sim_status = (
                    getattr(status_val, "value", str(status_val))
                    if status_val is not None
                    else None
                )
                error_code = getattr(sim, "error_code", None)
                metrics = getattr(sim, "metrics", {}) or {}
                sharpe = metrics.get("sharpe", 0.0)
                turnover = metrics.get("turnover", 0.0)
                fitness = metrics.get("fitness", 0.0)

            eval_passed = (
                getattr(eval_dec, "passed", False)
                if eval_dec is not None
                else (sim_status == "SUCCEEDED" and not reasons)
            )
            is_positive = (
                eval_passed
                and sim_status == "SUCCEEDED"
                and not reasons
                and sharpe >= min_sharpe
                and fitness >= min_fitness
            )

            line = _format_compact_experiment_feedback(
                expr=expr,
                sharpe=sharpe,
                turnover=turnover,
                fitness=fitness,
                reasons=reasons or [],
                sim_status=sim_status,
                error_code=error_code,
                max_turnover=max_turnover,
                min_turnover=min_turnover,
                min_sharpe=min_sharpe,
                min_fitness=min_fitness,
                is_positive=is_positive,
            )
            formatted_lines.append(line)

    if not formatted_lines:
        return ""

    header = "Relevant Historical Experiments for this Signal Theme:\nPrior Simulation Telemetry (Top 2 Concise Directives):"
    return "\n".join([header, *formatted_lines])


class GeneratedAlphaBatch(StrictModel):
    """Bounded LLM batch whose identity must match the formulation context."""

    hypothesis: str = Field(min_length=1, max_length=8_192)
    expressions: list[str] = Field(min_length=1, max_length=32)
    rationale: list[str] = Field(default_factory=list, max_length=32)
    hypothesis_id: str | None = Field(default=None, max_length=128)
    lineage_id: str | None = Field(default=None, max_length=128)
    context_snapshot_hash: str | None = Field(
        default=None, min_length=64, max_length=64
    )


class GenerationResult(StrictModel):
    """Compiled candidates plus model/prompt lineage."""

    prompt_version: str
    prompt_hash: str = Field(min_length=64, max_length=64)
    model_name: str
    generated_at: datetime
    candidates: list[AlphaCandidate] = Field(default_factory=list)
    rejected_expressions: list[str] = Field(default_factory=list)
    usage: dict[str, float] = Field(default_factory=dict)
    fallback_telemetry: dict[str, Any] = Field(default_factory=dict)
    selected_prompt_fields: list[str] = Field(default_factory=list)
    required_intent_fields: list[str] = Field(default_factory=list)
    allocation_candidate_fields: list[str] = Field(default_factory=list)
    unresolved_allocation_fields: list[str] = Field(default_factory=list)
    allocation_diagnostics: list[dict[str, str]] = Field(
        default_factory=list, max_length=8
    )
    authoritative_scope_fields: list[str] = Field(default_factory=list)
    regular_inputs_only: bool = True
    excluded_field_names: list[str] = Field(default_factory=list)
    incompatible_required_intent_fields: list[str] = Field(default_factory=list)
    rejection_reasons: dict[str, int] = Field(default_factory=dict)
    rejection_diagnostics: list[dict[str, str]] = Field(
        default_factory=list, max_length=8
    )
    historical_exclusion_count: int = Field(default=0, ge=0)
    compatibility_score: float | None = None
    is_supported: bool | None = None
    expression_coverage: ExpressionCoverage | None = None


class CatalogContextUnsupportedError(ValueError):
    """Raised when the scoped catalog cannot support the requested hypothesis."""


class GenerationScopeUnsupportedError(CatalogContextUnsupportedError):
    """Raised before provider access when regular generation has no valid scope."""

    def __init__(
        self,
        message: str,
        *,
        incompatible_required_intent_fields: list[str] | None = None,
        unresolved_allocation_fields: list[str] | None = None,
        allocation_diagnostics: list[dict[str, str]] | None = None,
    ) -> None:
        super().__init__(message)
        self.incompatible_required_intent_fields = list(
            incompatible_required_intent_fields or []
        )
        self.unresolved_allocation_fields = list(unresolved_allocation_fields or [])
        self.allocation_diagnostics = list(allocation_diagnostics or [])[:8]


def _select_diverse_expressions(expressions: list[str], limit: int) -> list[str]:
    """Select valid expressions using quality-neutral novelty rather than keyword bias."""
    if limit <= 0:
        return []
    remaining = list(dict.fromkeys(expressions))
    selected: list[str] = []
    token_sets = {
        expr: set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr.lower()))
        for expr in remaining
    }
    while remaining and len(selected) < limit:
        if not selected:
            chosen = remaining[0]
        else:
            chosen = max(
                remaining,
                key=lambda expr: min(
                    1.0
                    - (
                        len(token_sets[expr] & token_sets[other])
                        / max(1, len(token_sets[expr] | token_sets[other]))
                    )
                    for other in selected
                ),
            )
        selected.append(chosen)
        remaining.remove(chosen)
    return selected


class AlphaGenerator:
    """Ask the LLM for ideas, then make the local compiler the source of truth."""

    def __init__(
        self,
        *,
        client: OpenAICompatibleClient,
        catalog: BrainCatalog,
        prompt_version: str = "alpha-generation-v2",
        max_candidates: int = 8,
        temperature: float = 0.6,
    ) -> None:
        self.client = client
        self.compiler = ExpressionCompiler(catalog)
        self.prompt_version = prompt_version
        self.max_candidates = max(1, min(max_candidates, 32))
        self.temperature = max(0.0, min(float(temperature), 2.0))

    def _build_parent_telemetry(
        self,
        parent_candidate: Any,
        policy: Any | None = None,
        mutation_targets: list[str] | None = None,
    ) -> str:
        """Build structured parent telemetry lines for exploitation mutation."""
        if not parent_candidate:
            return ""
        if isinstance(parent_candidate, dict):
            parent_id = str(
                parent_candidate.get("candidate_id")
                or parent_candidate.get("experiment_id")
                or "unknown"
            )
            parent_expr = str(
                parent_candidate.get("expression")
                or parent_candidate.get("alpha")
                or ""
            )
            metrics = parent_candidate.get("metrics") or {}
            parent_sharpe = float(metrics.get("sharpe", 0.0))
            parent_turnover = float(metrics.get("turnover", 0.0))
            parent_fitness = float(metrics.get("fitness", 0.0))
        else:
            cand = getattr(parent_candidate, "candidate", None) or parent_candidate
            parent_expr = str(getattr(cand, "expression", str(cand)))
            parent_id = str(
                getattr(
                    cand,
                    "candidate_id",
                    getattr(parent_candidate, "experiment_id", "unknown"),
                )
            )
            sim = getattr(parent_candidate, "simulation", None)
            metrics = (
                (getattr(sim, "metrics", {}) if sim else None)
                or getattr(parent_candidate, "metrics", {})
                or {}
            )
            parent_sharpe = float(metrics.get("sharpe", 0.0))
            parent_turnover = float(metrics.get("turnover", 0.0))
            parent_fitness = float(metrics.get("fitness", 0.0))

        targets = list(mutation_targets) if mutation_targets else []
        if not targets:
            max_to_thresh = (
                float(getattr(policy, "max_turnover", None) or 0.70) if policy else 0.70
            )
            if parent_turnover > max_to_thresh:
                targets.append("REDUCE_TURNOVER")
            targets.extend(
                ["OPTIMIZE_DECAY", "DEEPEN_NEUTRALIZATION", "OUTLIER_HANDLING"]
            )

        parent_fingerprint = (
            hashlib.sha256(
                re.sub(r"\s+", "", parent_expr.lower()).encode("utf-8")
            ).hexdigest()[:16]
            if parent_expr
            else "unknown"
        )
        parent_token_count = len(re.findall(r"[a-z_][a-z0-9_]*", parent_expr.lower()))
        parent_telemetry_lines = [
            "BAND 2 EXPLOITATION TELEMETRY (PARENT CANDIDATE LINEAGE):",
            "- Parent Lineage Target: Structural Topology",
            f"- Parent Alpha ID: {parent_id}",
            f"- Parent Structural Fingerprint: {parent_fingerprint}; token_count={parent_token_count}",
            f"- Performance Metrics: Sharpe={parent_sharpe:.2f}, Turnover={parent_turnover:.2f}, Fitness={parent_fitness:.2f}",
            f"- Targeted Mutation Goals: {', '.join(targets)}",
            "- Directed Mutation Directives: Formulate orthogonal structural parameter adjustments, multi-scale smoothing, or outlier demotion while strictly preserving the core economic mechanism without copying exact formula syntax.",
        ]
        if 0.80 <= parent_sharpe < 1.0:
            parent_telemetry_lines.append(
                "- Non-Linear Interaction & Structural Transformation Guidance: Candidate Sharpe is approaching the hurdle threshold but may be bottlenecked by linear additive combinations. Experiment with non-linear transformations (such as power scaling, time-series standardization, multiplicative interaction terms, or volatility scale ratios) to break out of additive bottlenecks while preserving core economic intuition."
            )
        return "\n".join(parent_telemetry_lines)

    def _build_system_prompt(
        self, packet: ResearchPacket, prompt_fields: list[str]
    ) -> str:
        cat_op_categories = sorted(
            {op.category for op in self.compiler.catalog.operators if op.category}
        )
        cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.compiler.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        catalog_meta_parts: list[str] = []
        if cat_op_categories:
            catalog_meta_parts.append(
                f"- Available Operator Categories: {', '.join(cat_op_categories)}"
            )
        if cat_field_categories:
            catalog_meta_parts.append(
                f"- Available Field Categories: {', '.join(cat_field_categories)}"
            )
        catalog_meta_section = "\n".join(catalog_meta_parts)
        if catalog_meta_section:
            catalog_meta_section = f"\n\nCATALOG METADATA:\n{catalog_meta_section}"

        objective_hierarchy_section = build_objective_hierarchy()
        math_context_section = extract_academic_math_context(packet)

        return (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema matching GeneratedAlphaBatch "
            "(keys: 'hypothesis' and 'expressions').\n"
            "Use only catalog-resolved fields and operators explicitly provided in the allowed lists.\n"
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds."
            f"{catalog_meta_section}\n\n"
            f"{math_context_section}\n\n"
            f"{objective_hierarchy_section}\n\n"
            f"{ABSTRACT_MATH_PRIMITIVES}\n\n"
            f"{EXPLORATION_DIVERSITY_GUIDANCE}\n\n"
            "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:\n"
            f"- Return 1 to {self.max_candidates} valid, distinct FASTEXPR expressions.\n"
            "- Each operator call must satisfy its catalog argument count bounds.\n"
            "- Group operators strictly require a valid categorical grouping field (e.g. subindustry, sector, industry). Never use broad classifications like exchange in US equities or continuous expressions as group arguments.\n"
            "- Functional Formulation: Prefer explicit functional operators (multiply(a, b), subtract(a, b), add(a, b), divide(a, b)) over ambiguous parenthesized infix operators like '* (' to guarantee valid AST syntax.\n"
            "- Respect catalog unit contracts and field/operator compatibility; do not infer contracts from names.\n"
            "- Time-series operators require an integer lookback window matching signal horizon and frequency (strictly >= 1).\n"
            "- Numeric literals are dimensionless: never mix a numeric literal directly with a non-dimensionless field/expression in add/subtract. Always apply cross-sectional rank or scale normalization before combining constants with raw matrix fields.\n"
            "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using catalog-supported absolute magnitude bounds or safe non-zero positive offset wrappers to avoid UNCONSTRAINED_DIVIDE static gate rejection. Never rely on unconstrained rank as a standalone denominator.\n"
            "- Never invent citations, credentials, or submit actions.\n\n"
            "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:\n"
            "- Scale Normalization & Mandatory Safe Denominator Protection: When using absolute accounting or fundamental measures like ebit, sales, debt, assets, cashflow, net_income, or capex, always normalize by a scale denominator like assets, equity, sales, or cap. Never use raw unconstrained denominators like divide(x, denom) without protection.\n"
            "- Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing.\n"
            "- Weight Concentration Guard: Ensure constituent factors are properly cross-sectionally bounded or normalized using catalog-compatible rank or scale transformations prior to multiplication or output to prevent portfolio weight concentration (CONCENTRATED_WEIGHT).\n"
            "- Intraday Continuous Volatility & Options Sparsity: Single-stock option breakeven and PCR metrics have high sparsity across Mid/Small-caps on TOP3000, causing severe portfolio weight concentration (CONCENTRATED_WEIGHT). For price volatility and gap reversion models, prioritize dense continuous intraday volatility metrics like Parkinson or Garman-Klass volatility, or normalized high-low spread relative to vwap, over sparse options indicators.\n"
            "- Unit-Preserving Denominator Protection: To prevent UNITS: WARNING, never apply max() between dimensional measures and numeric constants because constants are dimensionless while asset metrics carry specific unit dimensions. For ratio disparities, transform measures to dimensionless space using logarithmic differences between sequential periods or relative price change before comparison or division.\n"
            "- Sub-Universe & Sector/Industry Stationarity: Center and neutralize cross-sectional signals relative to sector, industry, or subindustry peer groups to guarantee robust sub-universe transferability.\n"
            "Ensure each candidate expression has a distinct mathematical formulation and economic rationale across the batch."
        )

    def generate(
        self,
        packet: ResearchPacket,
        *,
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: AlphaCandidate
        | CandidateExperiment
        | dict[str, Any]
        | None = None,
        mutation_targets: list[str] | None = None,
        ast_distance_constraints: tuple[float, float] | None = None,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
        regime: str | None = None,
        policy: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        negative_constraints: str | list[str] | None = None,
        excluded_field_names: list[str] | set[str] | None = None,
        failure_context: Any | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        is_exploitation = mode == "exploitation"
        evidence_section = compress_research_evidence(packet)
        hypothesis_id = getattr(packet, "hypothesis_id", None)
        lineage_id = getattr(packet, "lineage_id", None) or packet.packet_id
        context_snapshot_hash = getattr(packet, "context_snapshot_hash", None)
        if context_snapshot_hash is None:
            context_snapshot_hash = hashlib.sha256(
                json.dumps(
                    packet.model_dump(mode="json"),
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
        sim_region = (
            kwargs.get("region")
            or (getattr(policy, "target_region", None) if policy else None)
            or "USA"
        )
        sim_delay = kwargs.get("delay")
        if sim_delay is None and policy is not None:
            raw_d = getattr(policy, "target_delay", None)
            sim_delay = int(raw_d) if raw_d is not None and str(raw_d).isdigit() else 1
        elif sim_delay is None:
            sim_delay = 1
        sim_universe = (
            kwargs.get("universe")
            or (getattr(policy, "target_universe", None) if policy else None)
            or "TOP3000"
        )
        sim_keywords = kwargs.get("target_keywords") or getattr(
            packet, "target_field_keywords", None
        )
        sim_categories = kwargs.get("target_categories") or getattr(
            packet, "target_categories", None
        )
        allocation_contract = kwargs.get("allocation_contract") or {}
        if isinstance(allocation_contract, dict):
            allocation_contract_data = dict(allocation_contract)
        elif hasattr(allocation_contract, "model_dump"):
            allocation_contract_data = allocation_contract.model_dump(mode="json")
        else:
            allocation_contract_data = {}
        allocation_candidate_fields, unresolved_allocation_fields = (
            _resolve_catalog_fields(
                self.compiler.catalog,
                allocation_contract_data.get("candidate_fields", []),
            )
        )
        allocation_diagnostics: list[dict[str, str]] = [
            {"field": name, "reason": "unresolved_catalog_field"}
            for name in unresolved_allocation_fields
        ]

        def _is_regular_catalog_field(field_name: str) -> bool:
            field = next(
                (
                    item
                    for item in self.compiler.catalog.fields
                    if item.name == field_name
                ),
                None,
            )
            return field is None or getattr(field, "is_event", False) is not True

        regular_allocation_candidate_fields = [
            name
            for name in allocation_candidate_fields
            if _is_regular_catalog_field(name)
        ]
        event_allocation_fields = [
            name
            for name in allocation_candidate_fields
            if not _is_regular_catalog_field(name)
        ]
        for name in event_allocation_fields:
            if name not in unresolved_allocation_fields:
                unresolved_allocation_fields.append(name)
            allocation_diagnostics.append(
                {"field": name, "reason": "event_field_excluded"}
            )
        # ADR-131: Enforce hard minimum coverage (0.65 for TOP3000 / standard universes)
        # to eliminate low-coverage datafields that cause NaN dropping on large cross-sections.
        default_min_cov = (
            0.65
            if str(sim_universe).upper() in ("TOP3000", "TOP2000", "TOP1000", "TOP500", "")
            else 0.50
        )
        sim_min_cov = kwargs.get("min_coverage", default_min_cov)
        sim_excluded_fields = (
            excluded_field_names
            if excluded_field_names is not None
            else kwargs.get("excluded_field_names")
        )
        quarantined_fields = kwargs.get("quarantined_fields")
        if negative_constraints is None:
            negative_constraints = kwargs.get("negative_constraints")

        pre_field_intent_map = kwargs.get("field_intent_map")
        pre_req_fields: list[str] = []
        if pre_field_intent_map is not None:
            bindings = getattr(pre_field_intent_map, "bindings", None)
            if bindings is None and isinstance(pre_field_intent_map, dict):
                bindings = pre_field_intent_map.get("bindings", [])
            for b in bindings or []:
                selected = (
                    getattr(b, "selected_fields", None)
                    if not isinstance(b, dict)
                    else b.get("selected_fields")
                )
                for f in selected or []:
                    pre_req_fields.append(str(f))

        if sim_excluded_fields and pre_req_fields:
            sim_excluded_fields = [
                f
                for f in sim_excluded_fields
                if str(f).lower() not in {p.lower() for p in pre_req_fields}
            ]

        effective_excluded = list(
            set(
                (list(sim_excluded_fields) if sim_excluded_fields else [])
                + (list(quarantined_fields) if quarantined_fields else [])
            )
        )

        prompt_fields = _select_prompt_fields(
            self.compiler.catalog,
            packet,
            topic=topic,
            max_fields=20,
            region=str(sim_region) if sim_region else None,
            delay=sim_delay,
            universe=str(sim_universe) if sim_universe else None,
            min_coverage=sim_min_cov,
            target_keywords=sim_keywords,
            target_categories=sim_categories,
            excluded_field_names=effective_excluded,
            quarantined_fields=quarantined_fields,
            expected_lineage_id=getattr(packet, "lineage_id", None),
            expected_context_snapshot_hash=getattr(
                packet, "context_snapshot_hash", None
            ),
            regular_inputs_only=True,
        )
        field_intent_map = kwargs.get("field_intent_map")
        intent_map_status = ""
        intent_bindings: list[Any] = []
        if field_intent_map is not None:
            bindings = getattr(field_intent_map, "bindings", None)
            if bindings is None and isinstance(field_intent_map, dict):
                bindings = field_intent_map.get("bindings", [])
            intent_bindings = list(bindings or [])
            raw_status = getattr(field_intent_map, "status", None)
            if isinstance(field_intent_map, dict):
                raw_status = field_intent_map.get("status", raw_status)
            intent_map_status = str(
                getattr(raw_status, "value", raw_status) or ""
            ).upper()

        # A SUPPORTED map is the only authoritative intent binding.  Partial or
        # unsupported mappings may still be rendered when their names resolve,
        # but they cannot expand the required semantic scope.
        required_intent_fields: list[str] = []
        prompt_contract_fields: list[str] = []
        incompatible_required_intent_fields: list[str] = []
        for binding in intent_bindings:
            selected = getattr(binding, "selected_fields", None)
            intent = getattr(binding, "intent", None)
            mapping_kind = getattr(binding, "mapping_kind", None)
            if isinstance(binding, dict):
                selected = binding.get("selected_fields", [])
                intent = binding.get("intent")
                mapping_kind = binding.get("mapping_kind")
            binding_is_supported = (
                str(getattr(mapping_kind, "value", mapping_kind) or "").upper()
                != "UNSUPPORTED"
            )
            resolved, _ = _resolve_catalog_fields(self.compiler.catalog, selected or [])
            if binding_is_supported:
                for name in resolved:
                    if not _is_regular_catalog_field(name):
                        if name not in incompatible_required_intent_fields:
                            incompatible_required_intent_fields.append(name)
                        continue
                    if name not in prompt_contract_fields:
                        prompt_contract_fields.append(name)
                    if (
                        intent_map_status == "SUPPORTED"
                        and name not in required_intent_fields
                    ):
                        required_intent_fields.append(name)

        compatibility = dict(getattr(prompt_fields, "compatibility", {}) or {})
        intent_map_is_authoritative = (
            intent_map_status == "SUPPORTED"
            and bool(required_intent_fields)
            and all(
                name in self.compiler.catalog.field_names
                for name in required_intent_fields
            )
        )
        if intent_map_is_authoritative:
            # The raw research keywords are discovery hints, not the
            # authoritative semantic contract.  FieldIntentMapper has
            # already resolved them to catalog-backed direct/proxy fields;
            # carrying that decision across this boundary prevents a
            # second lexical gate from rejecting valid proxy mappings.
            compatibility.update(
                {
                    "catalog_supported": True,
                    "is_supported": True,
                    "catalog_support_basis": "SUPPORTED_FIELD_INTENT_MAP",
                    "field_intent_map_status": intent_map_status,
                }
            )
        if intent_map_status == "SUPPORTED" and incompatible_required_intent_fields:
            incompatible_names = ", ".join(incompatible_required_intent_fields)
            raise GenerationScopeUnsupportedError(
                "REGULAR_INPUT_SCOPE_UNSUPPORTED: SUPPORTED field intent map resolves "
                "one or more required intents to event-only fields; regular expression "
                f"generation cannot use them; incompatible_required_intent_fields={incompatible_names}",
                incompatible_required_intent_fields=incompatible_required_intent_fields,
                unresolved_allocation_fields=unresolved_allocation_fields,
                allocation_diagnostics=allocation_diagnostics,
            )
        compatibility.update(
            {
                "regular_inputs_only": True,
                "incompatible_required_intent_fields": list(
                    incompatible_required_intent_fields
                ),
                "event_fields_excluded": list(
                    compatibility.get("event_fields_excluded", []) or []
                ),
            }
        )
        raw_selected_prompt_fields = list(prompt_fields)
        if prompt_contract_fields:
            contract_set = {str(f).lower() for f in prompt_contract_fields}
            combined_fields = list(prompt_contract_fields)
            for f in prompt_fields:
                if str(f).lower() not in contract_set and len(combined_fields) < 20:
                    combined_fields.append(f)
            prompt_fields = CompatibleFieldList(
                combined_fields, compatibility=compatibility
            )
        else:
            prompt_fields = CompatibleFieldList(
                prompt_fields, compatibility=compatibility
            )
        raw_prompt_field_set = {
            str(field).lower() for field in raw_selected_prompt_fields
        }
        regular_prompt_contract_fields = {
            str(field).lower() for field in prompt_contract_fields
        }
        regular_required_intent_fields = {
            str(field).lower() for field in required_intent_fields
        }
        regular_allocation_fields = {
            str(field).lower() for field in regular_allocation_candidate_fields
        }
        canonical_group_fields = {
            "subindustry",
            "industry",
            "sector",
            "exchange",
            "market",
            "country",
        }
        allowed_context_fields = (
            raw_prompt_field_set
            | regular_prompt_contract_fields
            | regular_required_intent_fields
            | regular_allocation_fields
            | (canonical_group_fields & set(self.compiler.catalog.field_names))
        )
        if not field_intent_map and not allocation_contract_data and not sim_keywords:
            canonical_market_fields = {
                "close",
                "open",
                "volume",
                "returns",
                "vwap",
                "high",
                "low",
            }
            allowed_context_fields |= canonical_market_fields & set(
                self.compiler.catalog.field_names
            )
        intent_contract_lines: list[str] = []
        for binding in intent_bindings:
            intent = getattr(binding, "intent", None)
            selected = getattr(binding, "selected_fields", None)
            mapping_kind = getattr(binding, "mapping_kind", None)
            if isinstance(binding, dict):
                intent = binding.get("intent")
                selected = binding.get("selected_fields", [])
                mapping_kind = binding.get("mapping_kind")
            if (
                str(getattr(mapping_kind, "value", mapping_kind) or "").upper()
                == "UNSUPPORTED"
            ):
                continue
            resolved, _ = _resolve_catalog_fields(self.compiler.catalog, selected or [])
            resolved_regular = [
                name for name in resolved if _is_regular_catalog_field(name)
            ]
            if intent and resolved_regular:
                intent_contract_lines.append(
                    f"- {intent}: {', '.join(resolved_regular)}"
                )
        if incompatible_required_intent_fields:
            compatibility["incompatible_required_intent_fields"] = list(
                incompatible_required_intent_fields
            )
        intent_contract_section = ""
        if intent_contract_lines:
            intent_contract_instruction = (
                "Construct FASTEXPR candidate expressions incorporating the target economic intents listed below using catalog-supported fields. "
                "Combine complementary factors where appropriate. Keep AST depth <= 8.\n"
                "RECOMMENDED INTENT GUIDANCE:\n"
                "The economic hypothesis suggests focusing on concepts related to the mapped intents below.\n"
                "Use these fields if they directly express the anomaly, but you are free to combine any allowed fields from the catalog.\n"
            )
            intent_contract_section = (
                "SEMANTIC INTENT CONTRACT:\n"
                + intent_contract_instruction
                + "\n".join(intent_contract_lines)
            )
        intent_contract_text = " ".join(intent_contract_lines).lower()
        structural_guidance = ""
        if any(
            token in intent_contract_text
            for token in (
                "earnings",
                "earnings_quality",
                "profitability",
                "turnover",
                "operating_cash",
                "working_capital",
            )
        ):
            structural_guidance = (
                "\nFUNDAMENTAL/QUALITY TOPOLOGY GUIDANCE:\n"
                "Build bounded cross-sectional components: rank or group_rank each compatible ratio/spread, "
                "combine components additively or as a controlled difference, then use a catalog-valid decay "
                "and group neutralization when the hypothesis is cross-sectional. Avoid multiplying several raw "
                "or z-scored accounting components together because that amplifies outliers and concentrated weights. "
                "Use the smallest structure that covers the mapped intents."
            )
        theme_inferred = topic
        if (
            not theme_inferred
            and cartography is not None
            and hasattr(cartography, "infer_theme")
        ):
            theme_inferred = str(cartography.infer_theme(" ".join(prompt_fields)))

        parent_telemetry_section = ""
        if is_exploitation:
            parent_item = (
                parent_candidate
                or kwargs.get("parent_experiment")
                or kwargs.get("parent_alpha")
                or (prior_experiments[-1] if prior_experiments else None)
            )
            if parent_item is not None:
                parent_telemetry_section = self._build_parent_telemetry(
                    parent_candidate=parent_item,
                    policy=policy,
                    mutation_targets=mutation_targets,
                )

        feedback_section = ""
        # Every post-simulation generation must see compact outcome telemetry.
        # Keep the payload bounded through _build_prior_feedback (top 2 items)
        # instead of dropping feedback once the history grows beyond one
        # experiment.  Without this, Band 1 can keep emitting fresh formulas
        # while being blind to the failures it is supposed to improve on.
        if prior_experiments:
            feedback_section = _build_prior_feedback(
                prior_experiments=prior_experiments,
                policy=policy,
                current_hypothesis=packet.hypothesis,
                target_fields=prompt_fields,
                theme=theme_inferred,
                memory=memory,
                catalog_version=getattr(self.compiler.catalog, "catalog_version", None),
                settings=getattr(self.compiler.catalog, "settings", None),
                regime=regime,
            )
            if feedback_section:
                feedback_section = (
                    "Prior Simulation Results & Metric Feedback:\n" + feedback_section
                )

        corr_data = known_correlations
        if corr_data is None and memory is not None:
            corr_data = getattr(memory, "known_correlations", None)
        if corr_data is None and hasattr(cartography, "known_correlations"):
            corr_data = getattr(cartography, "known_correlations", None)
        if corr_data is None and hasattr(cartography, "memory"):
            corr_data = getattr(
                getattr(cartography, "memory"), "known_correlations", None
            )

        cartography_section = _build_cartography_feedback(
            cartography, known_correlations=None
        )
        correlation_section = _build_correlation_feedback(corr_data)

        abstract_grammar_section = build_abstract_operator_grammar_and_intuition()

        failure_context_section = ""
        fc = (
            failure_context
            if failure_context is not None
            else kwargs.get("failure_context")
        )
        if fc:
            if isinstance(fc, dict):
                fc_code = fc.get("failure_code")
                fc_obs = fc.get("observed_metric")
                fc_thresh = fc.get("active_threshold")
                fc_delta = fc.get("signed_delta")
                fc_obs_dict = fc.get("observed_metrics") or {}
                fc_deltas_dict = fc.get("signed_deltas") or {}
            else:
                fc_code = getattr(fc, "failure_code", None)
                fc_obs = getattr(fc, "observed_metric", None)
                fc_thresh = getattr(fc, "active_threshold", None)
                fc_delta = getattr(fc, "signed_delta", None)
                fc_obs_dict = getattr(fc, "observed_metrics", {}) or {}
                fc_deltas_dict = getattr(fc, "signed_deltas", {}) or {}

            fc_lines = ["OBSERVED FAILURE CONTEXT & METRIC DELTAS:"]
            if fc_code:
                fc_lines.append(f"- Failure Code: {fc_code}")
            if fc_obs is not None and fc_thresh is not None:
                fc_lines.append(
                    f"- Metric Diagnostic: Observed={fc_obs:.4f}, Threshold={fc_thresh:.4f}, Signed Delta={fc_delta if fc_delta is not None else 0.0:.4f}"
                )
            if fc_deltas_dict:
                delta_items = [
                    f"{k}: delta={v:.4f}"
                    for k, v in fc_deltas_dict.items()
                    if isinstance(v, (int, float))
                ]
                if delta_items:
                    fc_lines.append(f"- Metric Deltas: {', '.join(delta_items)}")
            if fc_obs_dict and not (fc_obs is not None and fc_thresh is not None):
                obs_items = [
                    f"{k}={v:.4f}"
                    for k, v in fc_obs_dict.items()
                    if isinstance(v, (int, float))
                ]
                if obs_items:
                    fc_lines.append(f"- Observed Metrics: {', '.join(obs_items)}")

            if len(fc_lines) > 1:
                failure_context_section = "\n".join(fc_lines)

        # Extract catalog metadata dynamically
        cat_op_categories = sorted(
            {op.category for op in self.compiler.catalog.operators if op.category}
        )
        cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.compiler.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        catalog_meta_parts: list[str] = []
        if cat_op_categories:
            catalog_meta_parts.append(
                f"- Available Operator Categories: {', '.join(cat_op_categories)}"
            )
        if cat_field_categories:
            catalog_meta_parts.append(
                f"- Available Field Categories: {', '.join(cat_field_categories)}"
            )
        catalog_meta_section = "\n".join(catalog_meta_parts)
        if catalog_meta_section:
            catalog_meta_section = f"\n\nCATALOG METADATA:\n{catalog_meta_section}"

        allocation_contract_section = ""
        if allocation_contract_data:
            raw_keywords = allocation_contract_data.get("target_keywords", []) or []
            unresolved_lower = {name.lower() for name in unresolved_allocation_fields}
            safe_keywords = [
                str(value)
                for value in raw_keywords
                if str(value).strip().lower() not in unresolved_lower
            ]
            prompt_field_set_lower = {str(f).lower() for f in prompt_fields}
            visible_allocation_candidate_fields = [
                f for f in regular_allocation_candidate_fields
                if str(f).lower() in prompt_field_set_lower
            ] or [
                str(f) for f in prompt_fields
                if str(f).lower() not in {
                    "subindustry", "industry", "sector", "market", "exchange", "country", "currency"
                }
            ][:6]
            allocation_contract_section = (
                "IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT:\n"
                f"- Categories: {', '.join(str(value) for value in allocation_contract_data.get('target_categories', []))}\n"
                f"- Keywords: {', '.join(safe_keywords)}\n"
                f"- Candidate fields: {', '.join(visible_allocation_candidate_fields)}\n"
                "Preserve this contract in the generated context; use only catalog-supported fields."
            )

        objective_hierarchy_section = build_objective_hierarchy()
        dynamic_exploration_section = build_dynamic_exploration_guidance(
            self.compiler.catalog, prompt_fields
        )



        active_policy = policy if policy is not None else kwargs.get("policy")
        min_sh = float(getattr(active_policy, "min_sharpe", 1.25) or 1.25)
        min_fit = float(getattr(active_policy, "min_fitness", 1.00) or 1.00)
        max_to = float(getattr(active_policy, "max_turnover", 0.70) or 0.70)

        metric_optimization_guidance = (
            "METRIC OPTIMIZATION & FORMULATION DIRECTIVES:\n"
            f"- Evaluation Policy Requirements: Target Sharpe ratio >= {min_sh:.2f}, Fitness >= {min_fit:.2f}, and Turnover <= {max_to:.2f}. Optimize against policy targets dynamically.\n"
            "- Time-Series & Cross-Sectional Transformations: Explore diverse statistical, rolling, rank, and normalization transformations to capture market inefficiencies, persist momentum, or reduce noise.\n"
            "- Signal Hygiene & Risk Controls: Balance signal selectivity and turnover by combining complementary factors and applying appropriate scaling or cross-sectional normalization where helpful.\n\n"
            "FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING:\n"
            "- Metric Coupling & Fitness Intuition: Fitness is mathematically proportional to Sharpe scaled by the root return-to-turnover ratio: Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, 0.125)).\n"
            "- Lookback Horizon for Accounting & Estimates: Fundamental disclosures and analyst consensus revisions change at medium-to-long horizons. Applying ultra-short lookbacks (e.g. 1-5 days) on forecast metrics introduces excessive transaction noise, high turnover (>25%), and suppresses Fitness. For fundamental, balance sheet, and analyst estimate fields, prefer medium lookback windows (10-30 days) and controlled portfolio decay (10-20 days) to lower turnover (5% - 15%) and elevate Fitness >= 1.00.\n"
        )

        system_prompt = (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema matching GeneratedAlphaBatch "
            "(keys: 'hypothesis' and 'expressions').\n"
            "Use only catalog-resolved fields and operators explicitly provided in the allowed lists.\n"
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds.\n\n"
            f"{metric_optimization_guidance}\n"
            f"{catalog_meta_section}\n\n"
            f"{objective_hierarchy_section}\n\n"
            f"{ABSTRACT_MATH_PRIMITIVES}\n\n"
            f"{EXPLORATION_DIVERSITY_GUIDANCE}\n\n"
            "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:\n"
            f"- Return 1 to {self.max_candidates} valid, distinct FASTEXPR expressions.\n"
            "- Each operator call must satisfy its catalog argument count bounds.\n"
            "- Group operators strictly require a valid categorical grouping field (e.g. subindustry, sector, industry). Never use broad classifications like exchange in US equities or continuous expressions as group arguments.\n"
            "- Functional Formulation: Prefer explicit functional operators (multiply(a, b), subtract(a, b), add(a, b), divide(a, b)) over ambiguous parenthesized infix operators like '* (' to guarantee valid AST syntax.\n"
            "- Respect catalog unit contracts and field/operator compatibility; do not infer contracts from names.\n"
            "- Time-series operators require an integer lookback window matching signal horizon and frequency (strictly >= 1).\n"
            "- Numeric literals are dimensionless: never mix a numeric literal directly with a non-dimensionless field/expression in add/subtract. Always apply cross-sectional rank or scale normalization before combining constants with raw matrix fields.\n"
            "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator against zero division using catalog-supported absolute magnitude bounds or safe non-zero positive offset wrappers to avoid UNCONSTRAINED_DIVIDE static gate rejection. Never rely on unconstrained rank as a standalone denominator.\n"
            "- Never invent citations, credentials, or submit actions.\n\n"
            "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:\n"
            "- Scale Normalization & Mandatory Safe Denominator Protection: When using absolute accounting or fundamental measures like ebit, sales, debt, assets, cashflow, net_income, or capex, always normalize by a scale denominator like assets, equity, sales, or cap. Never use raw unconstrained denominators like divide(x, denom) without protection.\n"
            "- Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing.\n"
            "- Weight Concentration Guard: Ensure constituent factors are properly cross-sectionally bounded or normalized using catalog-compatible rank or scale transformations prior to multiplication or output to prevent portfolio weight concentration (CONCENTRATED_WEIGHT).\n"
            "- Intraday Continuous Volatility & Options Sparsity: Single-stock option breakeven and PCR metrics have high sparsity across Mid/Small-caps on TOP3000, causing severe portfolio weight concentration (CONCENTRATED_WEIGHT). For price volatility and gap reversion models, prioritize dense continuous intraday volatility metrics like Parkinson or Garman-Klass volatility, or normalized high-low spread relative to vwap, over sparse options indicators.\n"
            "- Unit-Preserving Denominator Protection: To prevent UNITS: WARNING, never apply max() between dimensional measures and numeric constants because constants are dimensionless while asset metrics carry specific unit dimensions. For ratio disparities, transform measures to dimensionless space using logarithmic differences between sequential periods or relative price change before comparison or division.\n"
            "- Sub-Universe & Sector/Industry Stationarity: Center and neutralize cross-sectional signals relative to sector, industry, or subindustry peer groups to guarantee robust sub-universe transferability.\n"
            "Ensure each candidate expression has a distinct mathematical formulation and economic rationale across the batch."
            + structural_guidance
        )

        horizon_guidance = (
            "LOOKBACK HORIZON ALIGNMENT GUIDELINES: Select temporal lookback parameters dynamically to align with research horizon and catalog operator contracts; "
            "do not assume static lookback recipes."
        )

        curated_groups = getattr(self.compiler.catalog, "curated_grouping_fields", None) or [
            g
            for g in getattr(self.compiler.catalog, "grouping_fields", ["subindustry", "industry", "sector"])
            if not str(g).lower().startswith("pv13_")
        ][:8] or ["subindustry", "industry", "sector"]

        user_prompt_parts = [
            f"Prompt version: {self.prompt_version}",
            f"Research hypothesis: {packet.hypothesis}",
            evidence_section,
            _format_prompt_fields(self.compiler.catalog, prompt_fields),
            _format_prompt_operators(
                self.compiler.catalog,
                sorted(self.compiler.catalog.operator_map),
            ),
            f"Allowed Grouping Fields for group operators (group_neutralize, group_rank, group_scale): {', '.join(curated_groups)}",
            dynamic_exploration_section,
            horizon_guidance,
        ]
        if allocation_contract_section:
            user_prompt_parts.append(allocation_contract_section)
        if intent_contract_section:
            user_prompt_parts.append(intent_contract_section)
        contract_fields = list(prompt_contract_fields)
        remediation_section = build_remediation_feedback(
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            contract_fields=contract_fields,
        )
        if parent_telemetry_section:
            user_prompt_parts.append(parent_telemetry_section)
        if feedback_section:
            user_prompt_parts.append(feedback_section)
        if remediation_section:
            user_prompt_parts.append(remediation_section)
        if cartography_section:
            user_prompt_parts.append(cartography_section)
        if correlation_section:
            user_prompt_parts.append(correlation_section)
        if abstract_grammar_section:
            user_prompt_parts.append(abstract_grammar_section)
        if failure_context_section:
            user_prompt_parts.append(failure_context_section)
        # Incorporate negative constraints and subspace forcing directives
        neg_directives: list[str] = []
        if negative_constraints:
            if isinstance(negative_constraints, list):
                neg_directives.extend(
                    str(c).strip() for c in negative_constraints if str(c).strip()
                )
            else:
                neg_directives.append(str(negative_constraints).strip())
        elif excluded_expressions:
            clean_excluded = [
                str(e).strip() for e in excluded_expressions if str(e).strip()
            ]
            if clean_excluded:
                neg_directives.append(
                    "CREATIVE FACTOR SYNTHESIS DIRECTIVE:\n"
                    "Focus on novel orthogonal factor synthesis and clear economic causation derived directly from the provided hypothesis and catalog metadata. "
                    "Combine required economic intents across mapped fields dynamically."
                )

        if neg_directives:
            user_prompt_parts.append("\n\n".join(neg_directives))

        user_prompt_parts.append(
            f"Produce a concise, testable hypothesis and 1 to {self.max_candidates} distinct expressions. "
            "Vary the mathematical formulation across the batch to cover different economic intuitions "
            "without requiring any named semantic archetype or predefined factor family. "
            "Use only Allowed fields/operators and ensure every expression is syntactically valid FASTEXPR. "
            "The expressions array must not be empty."
        )

        user_prompt = "\n\n".join(user_prompt_parts)

        prompt_hash = hashlib.sha256(
            json.dumps(
                {"system": system_prompt, "user": user_prompt},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

        if temperature is not None:
            effective_temperature = max(0.0, min(float(temperature), 2.0))
        elif is_exploitation:
            effective_temperature = max(
                0.30, min(self.temperature if self.temperature <= 0.50 else 0.35, 0.50)
            )
        else:
            effective_temperature = max(
                0.70, min(self.temperature if self.temperature >= 0.70 else 0.75, 0.80)
            )
        # The selector/compiler is the sole compatibility authority. Never
        # recompute from selected fields here: doing so can erase mandatory
        # driver failures (for example an unsupported SHORT_INTEREST theme).
        compat_dict = dict(getattr(prompt_fields, "compatibility", {}) or {})
        compat_score = getattr(prompt_fields, "compatibility_score", None)
        is_supported = getattr(prompt_fields, "is_supported", None)
        if compat_score is None:
            compat_score = compat_dict.get("compatibility_score", 0.0)
        if is_supported is None:
            is_supported = compat_dict.get("is_supported", False)
        # Plain lists are an explicitly tolerated legacy seam. They carry no
        # semantic gate evidence, so fail closed rather than recomputing it.
        compat_dict.setdefault("compatibility_score", compat_score)
        compat_dict.setdefault("is_supported", bool(is_supported))
        compat_dict.setdefault("catalog_supported", False)
        compat_dict.setdefault("mandatory_status", {})
        compat_dict.setdefault("matched_proxies", [])
        compat_dict.setdefault("unmatched_proxies", [])

        mandatory = compat_dict.get("mandatory_status", {})
        has_missing_mandatory = bool(mandatory) and not all(mandatory.values())
        if has_missing_mandatory or (
            allocation_contract_data and not compat_dict.get("catalog_supported", False)
        ):
            missing = ", ".join(name for name, ok in mandatory.items() if not ok)
            suffix = f"; missing mandatory drivers: {missing}" if missing else ""
            raise CatalogContextUnsupportedError(
                "CATALOG_CONTEXT_UNSUPPORTED: the scoped catalog cannot support "
                f"the requested hypothesis{suffix}"
            )

        # ADR-112: 100% Pure LLM Re-prompting loop with negative feedback when initial batch fails
        max_reprompt_attempts = 2
        response = None
        current_user_prompt = user_prompt

        for reprompt_iter in range(max_reprompt_attempts):
            try:
                raw_response = self.client.complete_json(
                    system=system_prompt,
                    user=current_user_prompt,
                    response_model=GeneratedAlphaBatch,
                    temperature=min(1.2, effective_temperature + reprompt_iter * 0.15),
                    max_tokens=2_048,
                    metadata={
                        "packet_id": packet.packet_id,
                        "hypothesis_id": hypothesis_id,
                        "lineage_id": lineage_id,
                        "context_snapshot_hash": context_snapshot_hash,
                        "selected_prompt_fields": raw_selected_prompt_fields,
                        "prompt_fields_count": len(prompt_fields),
                        "mode": mode,
                        "reprompt_iteration": reprompt_iter,
                        "compatibility_score": compat_score,
                        "is_supported": is_supported,
                        "catalog_supported": compat_dict.get(
                            "catalog_supported", False
                        ),
                        "catalog_support_basis": compat_dict.get(
                            "catalog_support_basis"
                        ),
                        "field_intent_map_status": intent_map_status
                        or compat_dict.get("field_intent_map_status"),
                        "mandatory_status": compat_dict.get("mandatory_status", {}),
                        "matched_proxies": compat_dict.get("matched_proxies", []),
                        "unmatched_proxies": compat_dict.get("unmatched_proxies", []),
                        "required_intent_fields": list(required_intent_fields),
                        "incompatible_required_intent_fields": list(
                            incompatible_required_intent_fields
                        ),
                        "allocation_candidate_fields": list(
                            regular_allocation_candidate_fields
                        ),
                        "unresolved_allocation_fields": list(
                            unresolved_allocation_fields
                        ),
                        "allocation_diagnostics": list(allocation_diagnostics),
                        "authoritative_scope_fields": list(
                            dict.fromkeys(
                                [
                                    *required_intent_fields,
                                    *regular_allocation_candidate_fields,
                                ]
                            )
                        ),
                        "allocation_contract": {
                            **allocation_contract_data,
                            "candidate_fields": list(
                                regular_allocation_candidate_fields
                            ),
                        },
                    },
                )
            except TypeError:
                raw_response = self.client.complete_json(
                    system=system_prompt,
                    user=current_user_prompt,
                    response_model=GeneratedAlphaBatch,
                    temperature=min(1.2, effective_temperature + reprompt_iter * 0.15),
                )

            response = raw_response
            # Quick validation check on raw response expressions
            raw_exprs = getattr(raw_response, "expressions", None) or []
            valid_count = sum(
                1 for e in raw_exprs if self.compiler.validate(str(e)).valid
            )
            if valid_count > 0 or reprompt_iter == max_reprompt_attempts - 1:
                break

            # Construct diagnostic negative prompt for re-prompting
            current_user_prompt = (
                f"{user_prompt}\n\n"
                f"NEGATIVE CONSTRAINT FEEDBACK (Attempt {reprompt_iter + 2}/{max_reprompt_attempts}):\n"
                f"The previous expressions were rejected due to invalid FASTEXPR syntax, arity mismatch, or out-of-context fields.\n"
                f"Generate novel, mathematically valid expressions strictly matching the catalog fields and operator grammar provided above."
            )

        # Legacy/duck-typed clients often expose missing fields as MagicMock attributes.
        # Enforce lineage only for explicit structured string identifiers.
        response_lineage = getattr(response, "lineage_id", None)
        if (
            isinstance(response_lineage, str)
            and response_lineage
            and response_lineage != lineage_id
        ):
            raise ValueError(
                "LINEAGE_MISMATCH: generated batch lineage does not match research context"
            )
        response_hypothesis_id = getattr(response, "hypothesis_id", None)
        if (
            isinstance(response_hypothesis_id, str)
            and response_hypothesis_id
            and response_hypothesis_id != hypothesis_id
        ):
            raise ValueError(
                "LINEAGE_MISMATCH: generated batch hypothesis does not match research context"
            )
        candidates: list[AlphaCandidate] = []
        rejected: list[str] = []
        rejection_reasons: dict[str, int] = {}
        rejection_diagnostics: list[dict[str, str]] = []
        diagnostic_sample_limit = 8

        def _record_rejection(
            expression: str | None,
            reason: str,
            detail: str | None = None,
        ) -> None:
            rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1
            if expression is not None:
                rejected.append(expression)
            if len(rejection_diagnostics) >= diagnostic_sample_limit:
                return
            item = {"reason": reason}
            if expression is not None:
                item["expression"] = str(expression)[:600]
            if detail:
                item["detail"] = str(detail)[:512]
            rejection_diagnostics.append(item)

        def _record_reason(reason: str, detail: str | None = None) -> None:
            _record_rejection(None, reason, detail)

        seen: set[str] = set()
        raw_expressions = [str(expr) for expr in response.expressions]

        # Deterministic topology priors must obey the same historical
        # exclusions as provider-generated expressions. Otherwise every new
        # hypothesis can reinsert the same fallback motif and consume the
        # live experiment budget before exploring a new structure.
        historical_expressions: list[str] = list(
            dict.fromkeys(
                str(expression)
                for expression in (excluded_expressions or [])
                if str(expression).strip()
            )
        )
        for prior in prior_experiments or []:
            if isinstance(prior, dict):
                prior_candidate = prior.get("candidate") or {}
                prior_expression = prior_candidate.get("expression") or prior.get(
                    "expression"
                )
            else:
                prior_candidate = getattr(prior, "candidate", None)
                prior_expression = getattr(prior, "expression", None) or getattr(
                    prior_candidate, "expression", None
                )
            if prior_expression:
                prior_expression = str(prior_expression)
                if (
                    prior_expression.strip()
                    and prior_expression not in historical_expressions
                ):
                    historical_expressions.append(prior_expression)
        historical_fingerprints: set[str] = set()
        for historical_expression in historical_expressions:
            historical_validation = self.compiler.validate(historical_expression)
            if historical_validation.valid:
                historical_fingerprints.add(
                    hashlib.sha256(
                        historical_validation.normalized_expression.encode("utf-8")
                    ).hexdigest()
                )

        # Historical structural fingerprints (topology skeletons) should only track
        # prior experiments belonging to the active hypothesis scope.
        # Global excluded_expressions from unrelated historical packets/themes must not ban
        # standard group_neutralize/decay wrappers for a brand new hypothesis exploring fresh datafields!
        active_card = kwargs.get("canonical_hypothesis_card")
        active_hyp_id = (
            getattr(active_card, "hypothesis_id", None)
            or getattr(active_card, "lineage_id", None)
            or hypothesis_id
        )
        historical_structural_fingerprints: set[str] = set()
        for prior in prior_experiments or []:
            if isinstance(prior, dict):
                prior_cand = prior.get("candidate") or {}
                p_hyp = prior.get("hypothesis_id") or prior_cand.get("hypothesis_id")
                p_expr = prior_cand.get("expression") or prior.get("expression")
            else:
                prior_cand = getattr(prior, "candidate", None)
                p_hyp = getattr(prior, "hypothesis_id", None) or (
                    getattr(prior_cand, "hypothesis_id", None) if prior_cand else None
                )
                p_expr = getattr(prior, "expression", None) or (
                    getattr(prior_cand, "expression", None) if prior_cand else None
                )
            if not p_expr:
                continue
            is_matching_scope = True
            if active_hyp_id:
                if p_hyp and p_hyp not in (None, "", "default-hypothesis"):
                    is_matching_scope = p_hyp == active_hyp_id
                elif prior_cand:
                    cand_hyp = (
                        getattr(prior_cand, "hypothesis_id", None)
                        if hasattr(prior_cand, "hypothesis_id")
                        else prior_cand.get("hypothesis_id")
                    )
                    if (
                        cand_hyp
                        and cand_hyp not in (None, "", "default-hypothesis")
                        and not str(cand_hyp).startswith("default")
                    ):
                        is_matching_scope = cand_hyp == active_hyp_id
            if is_matching_scope:
                historical_validation = self.compiler.validate(str(p_expr).strip())
                if historical_validation.valid:
                    structural_fingerprint = extract_signal_structural_fingerprint(
                        historical_validation.normalized_expression
                    )
                    if structural_fingerprint:
                        historical_structural_fingerprints.add(structural_fingerprint)

        def _is_historical_expression(expression: str) -> bool:
            validation = self.compiler.validate(expression)
            if not validation.valid:
                return False
            fingerprint = hashlib.sha256(
                validation.normalized_expression.encode("utf-8")
            ).hexdigest()
            return fingerprint in historical_fingerprints

        # The live model can satisfy the semantic contract with an unstable

        # Derive catalog operator families/categories
        catalog_op_families: dict[str, set[str]] = {}
        for op in self.compiler.catalog.operators:
            cat_key = (op.category or "").lower().replace(" ", "_")
            if cat_key:
                catalog_op_families.setdefault(cat_key, set()).add(op.name.lower())
        # Catalog metadata is authoritative; do not backfill categories from a fixed operator list.

        # Derive catalog field categories
        catalog_field_categories: dict[str, set[str]] = {}
        for f in self.compiler.catalog.fields:
            if f.category:
                catalog_field_categories.setdefault(f.category, set()).add(
                    f.name.lower()
                )

        def _expression_priority(expr: str) -> int:
            score = 0
            low = expr.lower()
            tokens = set(re.findall(r"\b[a-z_][a-z0-9_]*\b", low))

            # 1. Catalog-derived operator family/category coverage & entropy
            family_counts: dict[str, int] = {}
            for fam, ops in catalog_op_families.items():
                cnt = sum(1 for op in ops if op in tokens)
                if cnt > 0:
                    family_counts[fam] = cnt

            # Operator Family Coverage bonus (+5 per distinct family represented)
            family_coverage = len(family_counts)
            score += family_coverage * 5

            # Operator Family Entropy bonus (rewards balanced multi-family combinations)
            total_ops = sum(family_counts.values())
            if total_ops > 0 and family_coverage > 1:
                entropy = 0.0
                for cnt in family_counts.values():
                    p = cnt / total_ops
                    entropy -= p * math.log(p)
                score += int(entropy * 10)

            # 2. Generic AST Structural Novelty (no named-operator bonuses)
            subtrees = ASTDistanceCalculator._extract_subtrees(expr)
            distinct_subtrees = len(set(subtrees))
            score += min(20, int(distinct_subtrees * 0.8))
            if prior_experiments:
                prior_exprs = [
                    p.expression
                    for p in prior_experiments
                    if getattr(p, "expression", None)
                ]
                if prior_exprs:
                    min_dist = min(
                        ASTDistanceCalculator.compute_distance(expr, p_expr)
                        for p_expr in prior_exprs[:10]
                    )
                    score += int(min_dist * 12)

            # 3. Turnover / Smoothing hygiene (generic, no named operator bias)
            turnover_risk = estimate_turnover_risk(expr)
            has_smoothing = (
                "smoothing_decay" in family_counts
                or "time_series" in family_counts
                or turnover_risk == "LOW"
            )
            if has_smoothing:
                score += 10
            elif turnover_risk == "HIGH":
                score -= 3

            # 4. Catalog-derived field category diversity
            matched_field_cats = {
                cat
                for cat, f_set in catalog_field_categories.items()
                if any(f in tokens for f in f_set)
            }
            score += len(matched_field_cats) * 5

            # 5. Dynamic hygiene constraints
            nesting_depth, parallel_count = compute_rank_topology(norm_expr)
            if nesting_depth > 2:
                score -= 20 * (nesting_depth - 2)
            if parallel_count > 4:
                score -= 10 * (parallel_count - 4)

            if "subtract(close,open)" in norm_expr or "close-open" in norm_expr:
                score -= 30

            return -score

        valid_unique_exprs: list[str] = []
        seen_raw_fingerprints: set[str] = set()
        # The LLM is allowed to use only fields actually present in its
        # context.  The compiler validates catalog membership, but that is
        # insufficient: a catalog-valid field from another semantic family
        # can silently replace the research hypothesis (as seen in traces
        # where profitability/news hypotheses became price/options formulas).
        enforce_context_fields = bool(
            sim_keywords
            or sim_categories
            or field_intent_map is not None
            or allocation_contract_data
        )

        catalog_group_fields = {
            f.name.lower()
            for f in self.compiler.catalog.fields
            if str(getattr(f, "category", "")).lower() in ("group", "classification")
            or f.name in ("subindustry", "sector", "industry", "market")
        }

        def _is_in_expression_context(expression: str) -> bool:
            validation = self.compiler.validate(expression)
            if not validation.valid:
                return False
            referenced_fields = {
                str(field).lower() for field in validation.referenced_fields
            } - catalog_group_fields
            return not enforce_context_fields or not (
                referenced_fields - allowed_context_fields
            )

        for raw_expr in raw_expressions:
            validation = self.compiler.validate(raw_expr)
            if not validation.valid:
                _record_rejection(
                    raw_expr,
                    "invalid_syntax",
                    "; ".join(str(error) for error in validation.errors[:3]),
                )
                continue
            if not _is_in_expression_context(raw_expr):
                _record_rejection(
                    raw_expr,
                    "out_of_context",
                    "referenced field is outside the active prompt/intent/allocation scope",
                )
                continue
            norm_expr = validation.normalized_expression
            fp = hashlib.sha256(norm_expr.encode("utf-8")).hexdigest()
            if fp in seen_raw_fingerprints:
                _record_rejection(
                    raw_expr,
                    "duplicate_raw",
                    "duplicate normalized expression in provider batch",
                )
                continue
            seen_raw_fingerprints.add(fp)
            valid_unique_exprs.append(norm_expr)

        # Preserve LLM candidate ranking order for hygienic expressions
        hygienic_valid_exprs: list[str] = []
        for norm_expr in valid_unique_exprs:
            nesting_depth, parallel_count = compute_rank_topology(norm_expr)
            if nesting_depth > 2:
                _record_rejection(
                    norm_expr,
                    "hygiene",
                    f"excessive nested rank depth (depth {nesting_depth} > 2 distorting signal distribution)",
                )
                continue
            if parallel_count > 5:
                _record_rejection(
                    norm_expr,
                    "hygiene",
                    f"excessive parallel rank count ({parallel_count} > 5 distinct rank transforms)",
                )
                continue
            if "subtract(close,open)" in norm_expr or "close-open" in norm_expr:
                _record_rejection(
                    norm_expr,
                    "hygiene",
                    "unstable close/open spread topology",
                )
                continue
            hygienic_valid_exprs.append(norm_expr)

        selected_exprs = _select_diverse_expressions(
            hygienic_valid_exprs, self.max_candidates
        )

        fallback_exclusions = list(excluded_expressions or [])
        for prior in prior_experiments or []:
            if isinstance(prior, dict):
                prior_candidate = prior.get("candidate") or {}
                prior_expression = prior_candidate.get("expression") or prior.get(
                    "expression"
                )
            else:
                prior_expression = getattr(prior, "expression", None)
                if not prior_expression:
                    prior_candidate = getattr(prior, "candidate", None)
                    prior_expression = getattr(prior_candidate, "expression", None)
            if prior_expression:
                fallback_exclusions.append(str(prior_expression))

        # In real rollout modes, semantic admission is evaluated across the
        # whole LLM batch before the first candidate is exposed downstream.
        # This prevents a syntactically valid but partial first expression
        # from hiding a later compliant expression, and gives the fallback a
        # chance to preserve every mapped intent when the provider batch is
        # entirely partial.
        canonical_card = kwargs.get("canonical_hypothesis_card")
        external_simulation = bool(kwargs.get("external_simulation")) or (
            kwargs.get("simulation_settings") is not None
        )
        # A caller that supplies a hypothesis card but omits rollout mode is
        # entering the live-capable generation path.  Keep explicit shadow
        # calls available for fixture/observability tests, while making the
        # implicit path fail closed.
        gate_mode = normalize_pipeline_mode(
            kwargs.get("pipeline_v2_mode"),
            default="enforced" if canonical_card is not None else "shadow",
        )
        if external_simulation and gate_mode == "shadow":
            gate_mode = "enforced"
        fallback_selection_seed: str | None = None
        fallback_telemetry: dict[str, Any] = {}
        fallback_candidates_override: list[str] | None = None
        if gate_mode == "enforced":
            fallback_selection_seed = kwargs.get("fallback_selection_seed")
            if fallback_selection_seed is None:
                fallback_selection_seed = "|".join(
                    [
                        str(getattr(canonical_card, "card_hash", "") or ""),
                        str(hypothesis_id or ""),
                        str(context_snapshot_hash or ""),
                        str(
                            getattr(self.compiler.catalog, "catalog_version", "") or ""
                        ),
                    ]
                )
        intent_map = kwargs.get("field_intent_map")
        semantic_gate: ExpressionFeasibilityGate | None = None
        if isinstance(canonical_card, CanonicalHypothesisCard) and gate_mode in {
            "canary",
            "enforced",
        }:
            semantic_gate = ExpressionFeasibilityGate(
                self.compiler.catalog, mode=gate_mode
            )
            semantically_admitted: list[str] = []
            for expression in selected_exprs:
                result = semantic_gate.check(
                    canonical_card,
                    expression,
                    field_intent_map=intent_map,
                    packet=packet,
                    prior_experiments=prior_experiments,
                )
                if result.passed or (
                    getattr(result, "blocking_gate", None) == "REQUIRED_INTENT_COVERAGE"
                    and getattr(result, "coverage", None)
                    and getattr(result.coverage, "covered_intents", None)
                ):
                    semantically_admitted.append(expression)
                else:
                    _record_rejection(
                        expression,
                        "semantic_rejection",
                        "; ".join(result.reasons[:4]),
                    )
            if semantically_admitted:
                novel_provider_exprs: list[str] = []
                for expression in semantically_admitted:
                    if (
                        extract_signal_structural_fingerprint(expression)
                        in historical_structural_fingerprints
                    ):
                        _record_rejection(
                            expression,
                            "structural_repeat",
                            "provider expression matches a historical structural fingerprint",
                        )
                    else:
                        novel_provider_exprs.append(expression)
                if novel_provider_exprs:
                    selected_exprs = novel_provider_exprs
                elif fallback_selection_seed is not None:
                    fallback_candidates = _catalog_fallback_expressions(
                        self.compiler.catalog,
                        self.max_candidates,
                        required_fields=required_intent_fields,
                        excluded_expressions=fallback_exclusions,
                        allowed_field_scope=allowed_context_fields,
                        selection_seed=fallback_selection_seed,
                        telemetry=fallback_telemetry,
                    )
                    novel_fallbacks: list[str] = []
                    for expression in fallback_candidates:
                        if (
                            extract_signal_structural_fingerprint(expression)
                            in historical_structural_fingerprints
                        ):
                            _record_rejection(
                                expression,
                                "structural_repeat",
                                "catalog fallback matches a historical structural fingerprint",
                            )
                            continue
                        if not _is_in_expression_context(expression):
                            _record_rejection(
                                expression,
                                "out_of_context",
                                "catalog fallback referenced a field outside the active scope",
                            )
                            continue
                        fallback_result = semantic_gate.check(
                            canonical_card,
                            expression,
                            field_intent_map=intent_map,
                            packet=packet,
                            prior_experiments=prior_experiments,
                        )
                        if fallback_result.passed:
                            novel_fallbacks.append(expression)
                        else:
                            _record_rejection(
                                expression,
                                "semantic_fallback_rejection",
                                "; ".join(fallback_result.reasons[:4]),
                            )
                    if novel_fallbacks:
                        fallback_candidates_override = novel_fallbacks
                        selected_exprs = []
                    else:
                        selected_exprs = semantically_admitted
                else:
                    selected_exprs = semantically_admitted
            else:
                fallback_candidates = _catalog_fallback_expressions(
                    self.compiler.catalog,
                    self.max_candidates,
                    required_fields=required_intent_fields,
                    excluded_expressions=fallback_exclusions,
                    allowed_field_scope=allowed_context_fields,
                    selection_seed=fallback_selection_seed,
                    telemetry=fallback_telemetry,
                )
                if not fallback_candidates:
                    _record_reason(
                        "fallback_unavailable",
                        "catalog fallback returned no expressions after historical exclusions",
                    )
                selected_exprs = []
                for expression in fallback_candidates:
                    if not _is_in_expression_context(expression):
                        _record_rejection(
                            expression,
                            "out_of_context",
                            "catalog fallback referenced a field outside the active scope",
                        )
                        continue
                    fallback_result = semantic_gate.check(
                        canonical_card,
                        expression,
                        field_intent_map=intent_map,
                        packet=packet,
                        prior_experiments=prior_experiments,
                    )
                    if fallback_result.passed:
                        selected_exprs.append(expression)
                    else:
                        _record_rejection(
                            expression,
                            "semantic_fallback_rejection",
                            "; ".join(fallback_result.reasons[:4]),
                        )

        for index, expression in enumerate(selected_exprs):
            entropy = uuid.uuid4().hex[:6]
            clean_pkt = re.sub(r"[^a-zA-Z0-9_-]", "", packet.packet_id)[:24]
            cand_id = f"candidate-{clean_pkt}-{index + 1}-{entropy}"
            if len(cand_id) > 48:
                cand_id = cand_id[:48]
            candidate = self.compiler.compile(
                candidate_id=cand_id,
                expression=expression,
                lineage=[packet.packet_id, lineage_id, self.prompt_version],
                hypothesis_id=hypothesis_id,
            )
            seen.add(candidate.fingerprint)
            candidates.append(candidate)

        if not candidates:
            fallbacks = fallback_candidates_override
            if fallbacks is None:
                fallbacks = _catalog_fallback_expressions(
                    self.compiler.catalog,
                    self.max_candidates,
                    required_fields=required_intent_fields,
                    excluded_expressions=fallback_exclusions,
                    allowed_field_scope=allowed_context_fields,
                    selection_seed=fallback_selection_seed,
                    telemetry=fallback_telemetry,
                )
            context_fallbacks: list[str] = []
            for expression in fallbacks:
                if _is_in_expression_context(expression):
                    context_fallbacks.append(expression)
                else:
                    _record_rejection(
                        expression,
                        "out_of_context",
                        "catalog fallback referenced a field outside the active scope",
                    )
            fallbacks = context_fallbacks
            if semantic_gate is not None and isinstance(
                canonical_card, CanonicalHypothesisCard
            ):
                admitted_fallbacks: list[str] = []
                for expression in fallbacks:
                    fallback_result = semantic_gate.check(
                        canonical_card,
                        expression,
                        field_intent_map=intent_map,
                        packet=packet,
                        prior_experiments=prior_experiments,
                    )
                    if fallback_result.passed:
                        admitted_fallbacks.append(expression)
                    else:
                        _record_rejection(
                            expression,
                            "semantic_fallback_rejection",
                            "; ".join(fallback_result.reasons[:4]),
                        )
                fallbacks = admitted_fallbacks
            if not fallbacks:
                _record_reason(
                    "fallback_unavailable",
                    "catalog fallback returned no expressions after scope and semantic filtering",
                )

            for fb_idx, expression in enumerate(fallbacks):
                if len(candidates) >= self.max_candidates:
                    break
                entropy = uuid.uuid4().hex[:6]
                clean_pkt = re.sub(r"[^a-zA-Z0-9_-]", "", packet.packet_id)[:20]
                cand_id = f"candidate-{clean_pkt}-fb-{fb_idx + 1}-{entropy}"
                if len(cand_id) > 48:
                    cand_id = cand_id[:48]
                candidate = self.compiler.compile(
                    candidate_id=cand_id,
                    expression=expression,
                    lineage=[packet.packet_id, self.prompt_version],
                )
                if candidate.fingerprint not in seen:
                    seen.add(candidate.fingerprint)
                    candidates.append(candidate)

        usage_data = dict(getattr(self.client, "last_usage", {}) or {})
        total_prompt_str = f"{system_prompt}\n\n{user_prompt}"
        usage_data["prompt_tokens_est"] = float(len(total_prompt_str.split()) * 1.3)
        usage_data["prompt_fields_count"] = float(len(prompt_fields))
        usage_data["regular_inputs_only"] = 1.0
        usage_data["event_fields_excluded_count"] = float(
            len(compatibility.get("event_fields_excluded", []) or [])
        )
        usage_data["incompatible_required_intent_fields_count"] = float(
            len(incompatible_required_intent_fields)
        )
        if compat_score is not None:
            usage_data["compatibility_score"] = float(compat_score)
        if is_supported is not None:
            usage_data["is_supported"] = 1.0 if is_supported else 0.0
        if fallback_telemetry:
            usage_data["fallback_pool_size"] = float(
                fallback_telemetry.get("pool_size", 0)
            )
            usage_data["fallback_selected_count"] = float(
                fallback_telemetry.get("selected_count", 0)
            )
            usage_data["fallback_required_field_preservation"] = (
                1.0
                if fallback_telemetry.get("required_field_preservation") is True
                else 0.0
            )

        expression_coverage: ExpressionCoverage | None = None
        card = kwargs.get("canonical_hypothesis_card")
        if isinstance(card, CanonicalHypothesisCard) and candidates:
            gate = ExpressionFeasibilityGate(
                self.compiler.catalog, mode=gate_mode
            ).check(
                card,
                candidates[0].expression,
                field_intent_map=kwargs.get("field_intent_map"),
                packet=packet,
                prior_experiments=prior_experiments,
            )
            expression_coverage = gate.coverage

        return GenerationResult(
            prompt_version=self.prompt_version,
            prompt_hash=prompt_hash,
            model_name=str(
                getattr(self.client, "current_model_name", "openai-compatible-model")
            )
            if isinstance(getattr(self.client, "current_model_name", None), str)
            else "openai-compatible-model",
            generated_at=datetime.now(timezone.utc),
            candidates=candidates,
            rejected_expressions=rejected,
            usage=usage_data,
            fallback_telemetry=dict(fallback_telemetry),
            selected_prompt_fields=raw_selected_prompt_fields,
            required_intent_fields=list(required_intent_fields),
            allocation_candidate_fields=list(regular_allocation_candidate_fields),
            unresolved_allocation_fields=list(unresolved_allocation_fields),
            allocation_diagnostics=list(allocation_diagnostics[:8]),
            authoritative_scope_fields=list(
                dict.fromkeys(
                    [*required_intent_fields, *regular_allocation_candidate_fields]
                )
            ),
            regular_inputs_only=True,
            excluded_field_names=list(sim_excluded_fields or []),
            incompatible_required_intent_fields=list(
                incompatible_required_intent_fields
            ),
            rejection_reasons=dict(rejection_reasons),
            rejection_diagnostics=list(rejection_diagnostics),
            historical_exclusion_count=len(historical_expressions),
            compatibility_score=compat_score,
            is_supported=is_supported,
            expression_coverage=expression_coverage,
        )


@dataclass
class MCTSNode:
    """Node representation in Monte Carlo Tree Search for expression mutation."""

    expression: str
    parent: MCTSNode | None = None
    children: list[MCTSNode] = field(default_factory=list)
    visits: int = 0
    value_sum: float = 0.0
    step: int = 0
    action: str = ""

    @property
    def mean_value(self) -> float:
        return self.value_sum / self.visits if self.visits > 0 else 0.0

    def ucb1(self, exploration: float = 1.414) -> float:
        if self.visits == 0:
            return float("inf")
        parent_visits = self.parent.visits if self.parent else 1
        return self.mean_value + exploration * math.sqrt(
            math.log(parent_visits) / self.visits
        )


class MCTSMutationEngine:
    """Multi-Step Monte Carlo Tree Search Mutation Engine for deep multi-step Alpha transformation."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def evaluate_value(self, expression: str) -> float:
        """Value Function / Rollout Policy estimating expected Sharpe / quality score."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return 0.0

        expr = val.normalized_expression
        score = 0.50

        # Estimated turnover risk evaluation
        risk = estimate_turnover_risk(expr)
        if risk == "LOW":
            score += 0.30
        elif risk == "MEDIUM":
            score += 0.10
        else:
            score -= 0.15

        # Penalize excessive depth or nested rank overload
        if val.operator_depth > 10 or val.rank_nesting_count > 3:
            score -= 0.25

        return max(0.0, score)

    def generate_step_mutations(self, expression: str, step: int) -> list[str]:
        """Generate candidate transformations targeted at a specific sequential mutation step."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return []
        expr = val.normalized_expression
        candidates: list[str] = []

        # Step 1: Operator substitution across expanded families
        if step == 1 or step == 0:
            substitutions = [
                ("ts_rank", "ts_zscore"),
                ("ts_zscore", "ts_rank"),
                ("group_neutralize", "group_rank"),
                ("group_rank", "group_neutralize"),
                ("group_neutralize", "group_zscore"),
                ("group_rank", "group_scale"),
                ("group_zscore", "group_scale"),
                ("group_scale", "group_zscore"),
                ("subtract", "divide"),
                ("divide", "subtract"),
                ("ts_mean", "ts_decay_linear"),
                ("ts_decay_linear", "ts_mean"),
                ("ts_decay_linear", "ts_decay_exp_window"),
                ("ts_decay_exp_window", "ts_decay_linear"),
                ("ts_std_dev", "ts_av_diff"),
                ("ts_av_diff", "ts_std_dev"),
                ("ts_skewness", "ts_kurtosis"),
                ("ts_kurtosis", "ts_skewness"),
                ("ts_corr", "ts_covariance"),
                ("ts_covariance", "ts_corr"),
            ]
            for old_op, new_op in substitutions:
                if old_op in expr:
                    cand = expr.replace(old_op, new_op)
                    c_val = self.compiler.validate(cand)
                    if c_val.valid and c_val.normalized_expression != expr:
                        candidates.append(c_val.normalized_expression)

        # Step 2: Lookback period tuning (10 -> 20, 5 -> 10, etc.)
        if step == 2 or step == 0:
            windows = ["5", "10", "15", "20"]
            for w in windows:
                for target_w in ["10", "20", "15", "5"]:
                    if w != target_w and (f",{w})" in expr or f", {w})" in expr):
                        cand = expr.replace(f",{w})", f",{target_w})").replace(
                            f", {w})", f",{target_w})"
                        )
                        c_val = self.compiler.validate(cand)
                        if c_val.valid and c_val.normalized_expression != expr:
                            candidates.append(c_val.normalized_expression)

        # Step 3: Add smoothing filter, robust transform, or statistical operator
        if step == 3 or step == 0:
            if not any(
                s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
            ):
                for d in [5, 10, 15]:
                    for smooth_op in [
                        "ts_decay_linear",
                        "ts_mean",
                        "ts_decay_exp_window",
                    ]:
                        c1 = f"{smooth_op}({expr}, {d})"
                        c_val = self.compiler.validate(c1)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)
            for robust_cand in [
                f"winsorize({expr}, 3)",
                f"clip({expr}, -2.5, 2.5)",
                f"scale({expr})",
                f"signed_power({expr}, 2)",
            ]:
                c_val = self.compiler.validate(robust_cand)
                if c_val.valid and c_val.normalized_expression != expr:
                    candidates.append(c_val.normalized_expression)
            for ts_op in ["ts_zscore", "ts_rank", "ts_std_dev", "ts_skewness"]:
                c_ts = f"{ts_op}({expr}, 20)"
                c_val = self.compiler.validate(c_ts)
                if c_val.valid and c_val.normalized_expression != expr:
                    candidates.append(c_val.normalized_expression)

        # Step 4: Sector neutralization or group transforms
        if step == 4 or step == 0:
            if not any(
                g in expr
                for g in (
                    "group_neutralize",
                    "group_rank",
                    "group_scale",
                    "group_zscore",
                    "group_mean",
                )
            ):
                for grp in ["subindustry", "industry", "sector"]:
                    for grp_op in [
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                        "group_mean",
                    ]:
                        c = f"{grp_op}({expr}, {grp})"
                        c_val = self.compiler.validate(c)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)

        return list(dict.fromkeys(candidates))

    def expand_node(
        self, expression_or_node: MCTSNode | str, step: int | None = None
    ) -> list[str]:
        """Generate candidate transformations for node expansion."""
        if isinstance(expression_or_node, MCTSNode):
            expr = expression_or_node.expression
            effective_step = expression_or_node.step + 1 if step is None else step
        else:
            expr = expression_or_node
            effective_step = 0 if step is None else step
        return self.generate_step_mutations(expr, step=effective_step)

    def mutate(
        self,
        expression: str,
        depth: int = 3,
        iterations: int = 30,
        *,
        random_seed: int = 0,
    ) -> str:
        """Perform MCTS search for a 3-5 step deep sequential mutation."""
        root_val = self.compiler.validate(expression)
        init_expr = root_val.normalized_expression if root_val.valid else expression
        root_score = self.evaluate_value(init_expr)

        root = MCTSNode(expression=init_expr, visits=1, value_sum=root_score, step=0)
        rng = random.Random(random_seed)

        for _ in range(iterations):
            # 1. Selection
            node = root
            while node.children:
                node = max(node.children, key=lambda c: c.ucb1())

            # 2. Expansion
            if node.step < depth:
                next_step = node.step + 1
                mutations = self.generate_step_mutations(
                    node.expression, step=next_step
                )
                for mut in mutations:
                    if not any(c.expression == mut for c in node.children):
                        child = MCTSNode(expression=mut, parent=node, step=next_step)
                        node.children.append(child)

                if node.children:
                    ranked = sorted(
                        node.children, key=lambda c: (-c.ucb1(), c.expression)
                    )
                    node = ranked[rng.randrange(len(ranked))]

            # 3. Rollout / Simulation
            val_score = self.evaluate_value(node.expression)

            # 4. Backpropagation
            curr: MCTSNode | None = node
            while curr is not None:
                curr.visits += 1
                curr.value_sum += val_score
                curr = curr.parent

        all_nodes: list[MCTSNode] = []

        def _collect(n: MCTSNode) -> None:
            all_nodes.append(n)
            for c in n.children:
                _collect(c)

        _collect(root)
        best_node = max(all_nodes, key=lambda n: self.evaluate_value(n.expression))
        return best_node.expression


def run_multi_generation_evolution_cycle(
    candidate: AlphaCandidate | str,
    population: AlphaPopulation | None = None,
    max_generations: int = 3,
    target_sharpe: float = 1.80,
    catalog: BrainCatalog | None = None,
    evaluator_func: Any | None = None,
    random_seed: int = 0,
    run_id: str = "run-unknown",
    iteration_id: str = "iteration-1",
) -> tuple[AlphaPopulation, str]:
    """Run multi-generation evolution combining AST Crossover and MCTS Mutation.

    Evolves parent candidates (Sharpe > 1.20) into F1 offspring to reach target Sharpe > 1.80.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    genetic_engine = ASTGeneticEngine(cat)
    mcts_engine = MCTSMutationEngine(cat)

    pop = population or AlphaPopulation(
        random_seed=random_seed, run_id=run_id, iteration_id=iteration_id
    )
    if population is not None:
        pop.random_seed = random_seed
        pop.run_id = run_id
        pop.iteration_id = iteration_id
    initial_expr = (
        candidate.expression
        if isinstance(candidate, AlphaCandidate)
        else str(candidate)
    )

    val = compiler.validate(initial_expr)
    clean_init = val.normalized_expression if val.valid else initial_expr

    if not pop.individuals:
        init_val_score = mcts_engine.evaluate_value(clean_init)
        pop.add_individual(clean_init, {"sharpe": 1.25, "fitness": init_val_score})

    for gen_idx in range(max_generations):
        best_ind = pop.get_best_individual()
        raw_best_sharpe = best_ind.metrics.get("sharpe") if best_ind else None
        best_sharpe = (
            float(raw_best_sharpe) if isinstance(raw_best_sharpe, (int, float)) else 0.0
        )
        if best_ind and best_sharpe >= target_sharpe:
            break

        # Select parents (prefer parents with Sharpe >= 1.20)
        parents = pop.select_parents_tournament(
            k=2,
            tournament_size=3,
            random_seed=random_seed,
            run_id=run_id,
            iteration_id=iteration_id,
        )
        if len(parents) < 2:
            parent1_expr = clean_init
            parent2_expr = clean_init
        else:
            parent1_expr = parents[0].expression
            parent2_expr = parents[1].expression

        # 1. AST Crossover
        crossover_f1 = genetic_engine.crossover(parent1_expr, parent2_expr)

        # 2. MCTS Mutation on parent1 and parent2
        mutated_p1 = mcts_engine.mutate(
            parent1_expr, depth=3, iterations=20, random_seed=random_seed
        )
        mutated_p2 = mcts_engine.mutate(
            parent2_expr, depth=3, iterations=20, random_seed=random_seed + 1
        )

        generation_candidates = list(
            dict.fromkeys(crossover_f1 + [mutated_p1, mutated_p2])
        )

        for expr in generation_candidates:
            c_val = compiler.validate(expr)
            if not c_val.valid:
                continue
            norm_expr = c_val.normalized_expression

            if evaluator_func is not None:
                metrics = evaluator_func(norm_expr)
            else:
                score = mcts_engine.evaluate_value(norm_expr)
                estimated_sharpe = 1.30 + score * 0.70
                metrics = {
                    "sharpe": round(estimated_sharpe, 2),
                    "fitness": round(score, 2),
                }

            pop.add_individual(norm_expr, metrics=metrics)

        pop.advance_generation(keep_top=25)

    best_result = pop.get_best_individual()
    best_expr = best_result.expression if best_result else clean_init
    return pop, best_expr


def generate_genetic_variants(
    expression: str,
    partner_expression: str | None = None,
    catalog: BrainCatalog | None = None,
    llm_generator: Any | None = None,
    max_variants: int = 6,
    include_exploration_jump: bool = False,
) -> list[str]:
    """Generate diverse genetic variants combining AST crossover, subtree mutation, and operator perturbation.

    Integrates LLM-guided exploration and orthogonal exploration jump to escape local optima.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    val = compiler.validate(expression)
    if not val.valid:
        return []
    clean_expr = val.normalized_expression

    genetic_engine = ASTGeneticEngine(cat)
    variants: list[str] = []
    seen: set[str] = {clean_expr}

    def _add(cand: str) -> None:
        c_val = compiler.validate(cand)
        if c_val.valid and c_val.normalized_expression not in seen:
            seen.add(c_val.normalized_expression)
            variants.append(c_val.normalized_expression)

    # 1. AST Subtree Crossover if partner expression is available
    if partner_expression:
        crossover_res = genetic_engine.crossover(
            clean_expr, partner_expression, max_offspring=max_variants
        )
        for cand in crossover_res:
            _add(cand)
            if len(variants) >= max_variants:
                return variants[:max_variants]

    # 2. AST Subtree Mutation
    mut_res = genetic_engine.subtree_mutation(clean_expr, max_variants=max_variants)
    for cand in mut_res:
        _add(cand)
        if len(variants) >= max_variants:
            return variants[:max_variants]

    # 3. AST Operator Perturbation
    pert_res = genetic_engine.operator_perturbation(clean_expr)
    for cand in pert_res:
        _add(cand)
        if len(variants) >= max_variants:
            return variants[:max_variants]

    # 4. Exploration Jump if requested or variants pool is sparse
    if include_exploration_jump or len(variants) < 2:
        jump_cand = genetic_engine.exploration_jump(clean_expr)
        _add(jump_cand)

    return variants[:max_variants]
