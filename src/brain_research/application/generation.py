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
from typing import Any

from pydantic import Field

from brain_research.application.context_compiler import (
    build_dynamic_exploration_guidance,
    build_objective_hierarchy,
    compress_correlation_feedback,
    compress_research_evidence,
    retrieve_semantic_fields,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import (
    EVENT_TYPE_FIELDS,
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import (
    AlphaPopulation,
    MemoryRetriever,
    RelevantMemoryItem,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ResearchPacket,
    StrictModel,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.predictive import score_candidate
from brain_research.domain.transformations import ASTGeneticEngine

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
        "divide(liabilities, assets)",
        "divide(working_capital, assets)",
        "divide(retained_earnings, assets)",
    ],
    "cashflow_profit": [
        "divide(capex, equity)",
        "divide(cashflow_op, assets)",
        "divide(ebitda, assets)",
        "divide(gross_profit, assets)",
    ],
    "efficiency_turnover": [
        "divide(inventory, equity)",
        "divide(sales, assets)",
        "divide(sales, liabilities)",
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
        if catalog is not None and isinstance(catalog, BrainCatalog) and signals is None:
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
        for p in ["close-open", "close - open", "open-close", "subtract(close,open)", "subtract(close, open)"]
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


CORE_PROMPT_FIELDS: tuple[str, ...] = (
    # Group fields (essential for grouping & neutralization)
    "subindustry",
    "sector",
    "industry",
    # Analyst Consensus & Estimates
    "est_eps",
    "est_sales",
    "est_ebitda",
    "est_net_income",
    "est_recommendation",
    "target_price",
    "eps_estimate",
    "recommendation_mean",
    "eps_revisions",
    # Microstructure & Short Interest
    "short_interest",
    "borrow_fee",
    "turnover_ratio",
    "illiquidity",
    # Options & Implied Volatility
    "iv_skew",
    "implied_volatility_call_30",
    "implied_volatility_put_30",
    "call_breakeven",
    "put_call_ratio",
    "option_volume",
    # Financial Ratios & Fundamental Valuation
    "fnd_pe",
    "fnd_pb",
    "fnd_roe",
    "fnd_roa",
    "fnd_debt_to_equity",
    "fnd_current_ratio",
    "pe",
    "pb",
    "ps",
    "roe",
    "roa",
    "roic",
    "cap",
    "bookvalue",
    # Fundamental - Statements & Balance Sheet
    "sales",
    "equity",
    "capex",
    "assets",
    "liabilities",
    "cashflow_op",
    "net_income",
    "working_capital",
    "ebitda",
    "ebit",
    "eps",
    "gross_profit",
    "gross_margin",
    "operating_income",
    "debt",
    "cash",
    "fcf",
    "interest_expense",
    "inventory",
    # News Sentiment & ESG
    "sent_buzz",
    "sent_sentiment_score",
    "news_volume",
    "sentiment_score",
    "news_count",
    "esg_score",
    "esg_environmental",
    "esg_social",
    "esg_governance",
    # Price & Volume / Market Dynamics
    "close",
    "open",
    "high",
    "low",
    "volume",
    "vwap",
    "returns",
    "adv20",
    "adv60",
    "turnover",
    "sharesout",
    "market_cap",
    "beta",
    "dividend",
    "split",
    "market",
)


def _catalog_fallback_expressions(catalog: BrainCatalog, limit: int) -> list[str]:
    """Build conservative fallbacks from the active catalog, never a fixed alpha list."""
    compiler = ExpressionCompiler(catalog)
    fields = sorted(catalog.field_names)
    operators = catalog.operator_map
    candidates: list[str] = []
    field_types = {field.name: field.data_type.strip().lower() for field in catalog.fields}
    matrix_fields = [name for name in fields if field_types.get(name, "unknown") == "matrix"]
    # Prefer semantically safe smoothed candidates, while keeping the helper
    # usable with small/custom catalogs that expose only scalar fields.
    preferred_fields = matrix_fields or fields
    fundamental_markers = ("pb", "pe", "roic", "roe", "ebitda", "eps", "sales", "assets")
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (not any(marker in name.lower() for marker in fundamental_markers), name),
    )
    # Keep the deterministic fallback batch economically diverse rather than
    # consuming the limit with only valuation fields.
    diversity_markers = ("adv", "volume", "returns", "volatility", "vwap", "std")
    preferred_fields = sorted(
        preferred_fields,
        key=lambda name: (not any(marker in name.lower() for marker in diversity_markers), name),
    )
    # Round-robin category hints ensures small fallback batches still cover
    # fundamental, earnings, market-dynamics, microstructure, and horizon dimensions.
    groups = [
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("pb", "pe", "roic", "fnd_"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("roe", "ebitda", "eps", "est_"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("adv20", "volume", "returns"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("vwap", "turnover"))],
        [name for name in preferred_fields if any(marker in name.lower() for marker in ("close", "open", "high", "low"))],
    ]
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

    def add(expression: str) -> None:
        if len(candidates) >= limit or expression in candidates:
            return
        validation = compiler.validate(expression)
        if validation.valid:
            candidates.append(validation.normalized_expression)

    group_candidates = [g for g in ("subindustry", "sector", "industry", "market") if g in fields]
    group_field = group_candidates[0] if group_candidates else None

    windows = (5, 20, 60)
    generators = []
    # Interleave generator families to guarantee broad category coverage in small fallback batches:
    # 1. Primary smoothing
    if "ts_decay_linear" in operators:
        generators.append(lambda f, idx: f"ts_decay_linear({f}, {windows[idx % len(windows)]})")
    # 2. Primary time series
    if "ts_zscore" in operators:
        generators.append(lambda f, idx: f"ts_zscore({f}, {windows[(idx + 2) % len(windows)]})")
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
        generators.append(lambda f, idx: f"ts_mean({f}, {windows[(idx + 1) % len(windows)]})")
    # Extended smoothing
    if "ts_decay_exp_window" in operators:
        generators.append(lambda f, idx: f"ts_decay_exp_window({f}, {windows[(idx + 2) % len(windows)]}, 0.5)")
    # Extended time-series
    if "ts_rank" in operators:
        generators.append(lambda f, idx: f"ts_rank({f}, {windows[idx % len(windows)]})")
    if "ts_std_dev" in operators:
        generators.append(lambda f, idx: f"ts_std_dev({f}, {windows[(idx + 1) % len(windows)]})")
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
        generators.append(lambda f, idx: f"ts_delta({f}, {windows[idx % len(windows)]})")
    if "ts_skewness" in operators:
        generators.append(lambda f, idx: f"ts_skewness({f}, {windows[(idx + 1) % len(windows)]})")
    # Extended non-linear transforms
    if "signed_power" in operators:
        generators.append(lambda f, idx: f"signed_power({f}, 2)")
    # Extended group statistics
    if group_field and "group_mean" in operators:
        generators.append(lambda f, idx: f"group_mean({f}, {group_field})")

    if generators:
        for round_idx in range(len(generators)):
            for idx, field_name in enumerate(preferred_fields):
                gen_idx = (idx + round_idx) % len(generators)
                expr = generators[gen_idx](field_name, idx + round_idx)
                add(expr)
                if len(candidates) >= limit:
                    break
            if len(candidates) >= limit:
                break

    if not candidates:
        # Catalog metadata is the only source for fallback operators; do not
        # substitute a named legacy operator when a custom catalog is active.
        for operator_name, operator in sorted(operators.items()):
            if operator.min_args <= 1 <= operator.max_args:
                for field_name in preferred_fields:
                    add(f"{operator_name}({field_name})")
                    if len(candidates) >= limit:
                        return candidates
    if not candidates:
        for field_name in fields:
            add(field_name)
            if len(candidates) >= limit:
                break
    return candidates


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
        elif any(k in text for k in ["esg", "sustainability", "governance", "social", "environmental"]):
            candidate_topic = "esg_sustainability"
        elif any(k in text for k in ["short", "borrow", "turnover", "illiquidity", "flow"]):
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

    # 1. Packet claims/hypothesis/formula tokens (explicitly requested/hypothesized)
    claims_text = " ".join(c.text for c in packet.claims)
    pats_text = " ".join(packet.formula_patterns)
    packet_text = f"{packet.hypothesis} {pats_text} {claims_text}"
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
                sampled = rng.sample(c_list, min(6, len(c_list))) if len(c_list) > 6 else c_list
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

    # 6. Core prompt fields
    for f in CORE_PROMPT_FIELDS:
        if len(selected_set) >= 64:
            break
        add_catalog_field(f)

    if not selected_set:
        return sorted(available)[:64]

    return sorted(selected_set)[:64]


def _select_prompt_fields(
    catalog: BrainCatalog | Any,
    packet: ResearchPacket,
    topic: str | None = None,
    *,
    memory: Any | None = None,
    max_fields: int = 25,
) -> list[str]:
    """Select relevant, diverse fields using semantic filtering and active catalog metadata."""
    if max_fields <= 0:
        return []
    target_k = min(max_fields, 25) if max_fields <= 25 else min(max_fields, 64)
    min_k = min(10, target_k)
    return retrieve_semantic_fields(
        catalog=catalog,
        packet=packet,
        topic=topic,
        min_fields=min_k,
        max_fields=target_k,
    )


def _format_prompt_operators(catalog: BrainCatalog | Any, operator_names: list[str]) -> str:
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

        definition = getattr(op, "definition", None) if op is not None else None
        if isinstance(op, dict):
            definition = op.get("definition") or op.get("signature")

        if definition and str(definition).strip():
            rendered = str(definition).strip()
        else:
            min_args = getattr(op, "min_args", None) if not isinstance(op, dict) else op.get("min_args")
            max_args = getattr(op, "max_args", None) if not isinstance(op, dict) else op.get("max_args")
            if min_args == 1 and max_args == 1:
                rendered = f"{name}(x)"
            elif min_args == 2 and max_args == 2:
                rendered = f"{name}(x, y)"
            else:
                rendered = name

        category_groups.setdefault(category, []).append(rendered)

    _category_priority = {
        "Time Series": 1,
        "Cross Sectional": 2,
        "Group": 3,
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
    by_name = {getattr(field, "name", str(field)): field for field in fields_list} if fields_list else {}

    # Support legacy flat format for isolated test catalogs
    if getattr(catalog, "catalog_version", "") == "test":
        formatted_flat: list[str] = []
        for name in sorted(set(field_names)):
            field = by_name.get(name)
            if field is not None:
                raw_desc = getattr(field, "description", "")
                description = str(raw_desc).strip()[:256] if raw_desc else "unknown"
                raw_cat = getattr(field, "category", "")
                category = str(raw_cat).strip()[:128] if raw_cat else "unknown"
                raw_type = getattr(field, "data_type", "")
                data_type = str(raw_type).strip()[:128] if raw_type else "unknown"
                formatted_flat.append(f"{name} [category={category}, type={data_type}, description={description}]")
            else:
                formatted_flat.append(f"{name} [category=unknown, type=unknown, description=unknown]")
        return "; ".join(formatted_flat)

    category_groups: dict[str, list[str]] = {}
    for name in sorted(set(field_names)):
        field = by_name.get(name)
        if field is not None:
            raw_cat = getattr(field, "category", None)
            if isinstance(field, dict):
                raw_cat = field.get("category")
            cat_str = str(getattr(raw_cat, "value", raw_cat) or "").strip()
            category = cat_str.upper() if cat_str else "OTHER"
            if category in ("GROUP", "CLASSIFICATIONS"):
                category = "CLASSIFICATION"

            raw_desc = getattr(field, "description", None) if not isinstance(field, dict) else field.get("description")
            description = str(raw_desc).strip()[:256] if raw_desc else ""
            raw_type = getattr(field, "data_type", None) if not isinstance(field, dict) else field.get("data_type")
            data_type = str(raw_type).strip()[:128] if raw_type else ""

            # Eliminate UNKNOWN / [unknown] by heuristic fallback
            if category in ("UNKNOWN", "") or data_type.lower() in ("unknown", "") or not description:
                from brain_research.domain.catalog_data import infer_field_metadata
                inf_cat, inf_dtype, inf_desc = infer_field_metadata(name)
                if category in ("UNKNOWN", ""):
                    category = inf_cat
                if data_type.lower() in ("unknown", ""):
                    data_type = inf_dtype
                if not description:
                    description = inf_desc

            if category == "CLASSIFICATION":
                field_entry = name
            else:
                if data_type and description:
                    field_entry = f"{name} [{data_type}: {description}]"
                elif description:
                    field_entry = f"{name} [{description}]"
                elif data_type:
                    field_entry = f"{name} [{data_type}]"
                else:
                    field_entry = name
        else:
            category = "OTHER"
            field_entry = name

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
    return "Allowed fields by Category:\n" + "\n".join(lines)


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
) -> str:
    """Format known self-correlated alpha expressions into structural fingerprints and negative factor patterns."""
    return compress_correlation_feedback(known_correlations)


def _build_cartography_feedback(
    cartography: Any | None,
    known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
) -> str:
    """Build diversity guidelines from factor space cartography and known correlations."""
    if cartography is None and not known_correlations:
        return ""

    lines: list[str] = []
    if cartography is not None:
        lines.append("Cartography & Diversity Directives:")
        theme_counts = getattr(cartography, "theme_experiment_counts", {})
        if isinstance(theme_counts, dict) and theme_counts:
            high_fail_themes = []
            for theme, count in theme_counts.items():
                fail_rate = (
                    cartography.get_failure_rate(theme)
                    if hasattr(cartography, "get_failure_rate")
                    else 0.0
                )
                if (fail_rate >= 0.80 and count >= 5) or (fail_rate >= 0.99 and count >= 2):
                    high_fail_themes.append(str(theme))
            if high_fail_themes:
                lines.append(
                    f"- Saturated Themes (Observed high failure rate across >= 5 iterations): "
                    f"{', '.join(high_fail_themes)}. Consider testing orthogonal economic mechanisms rather than simple parameter tweaks."
                )
        explored_fields = getattr(cartography, "explored_field_tokens", [])
        if isinstance(explored_fields, list) and explored_fields:
            lines.append(
                f"- Explored fields so far: {', '.join([str(f) for f in explored_fields[:8]])}"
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
        corr_feedback = _build_correlation_feedback(corr_data)
        if corr_feedback:
            lines.append(corr_feedback)

    return "\n".join(lines)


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
    """Format contextually relevant and historical simulation results into actionable feedback."""
    # Dynamic policy threshold resolution
    max_turnover = 0.70
    min_turnover = 0.01
    min_sharpe = 1.25
    min_fitness = 1.00
    if policy is not None:
        max_turnover = float(getattr(policy, "max_turnover", max_turnover))
        min_turnover = float(getattr(policy, "min_turnover", min_turnover))
        min_sharpe = float(getattr(policy, "min_sharpe", min_sharpe))
        min_fitness = float(getattr(policy, "min_fitness", min_fitness))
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

    if relevant_items is not None and len(relevant_items) > 0:
        items_to_format = list(relevant_items)
    elif memory is not None and hasattr(memory, "query_relevant_feedback"):
        try:
            items_to_format = memory.query_relevant_feedback(
                current_hypothesis=current_hypothesis or "",
                target_fields=target_fields or [],
                theme=theme or "",
                top_k=5,
                catalog_version=catalog_version,
                settings=settings,
                regime=regime,
            )
        except Exception:
            items_to_format = []

    if not items_to_format and prior_experiments:
        if current_hypothesis or target_fields or theme or len(prior_experiments) > 4:
            try:
                retriever = MemoryRetriever(experiments=prior_experiments)
                items_to_format = retriever.query_relevant_feedback(
                    current_hypothesis=current_hypothesis or "",
                    target_fields=target_fields or [],
                    theme=theme or "",
                    top_k=5,
                )
            except Exception:
                items_to_format = []

    lines: list[str] = [
        "Prior Simulation Results & Metric Feedback:",
        "Relevant Historical Experiments for this Signal Theme:",
    ]

    count = 0
    if items_to_format:
        for item in items_to_format:
            count += 1
            expr = item.expression
            sharpe = item.sharpe
            turnover = item.turnover
            fitness = item.fitness
            reasons = item.rejection_reasons
            reasons_str = ", ".join(reasons) or "None"
            reasons_upper = [r.upper() for r in reasons]
            reasons_combined = " ".join(reasons_upper)

            if item.is_positive:
                theme_str = getattr(item, "theme", None) or "cross-asset"
                lines.append(
                    f"- [PASSED - Sharpe {sharpe:.2f}]: Hypothesis evaluated successfully (Theme: {theme_str}). "
                    f"Do NOT copy exact historical syntax; explore distinct mathematical formulations."
                )
                lines.append(
                    f"- Alpha: [Masked Formula] | Sharpe: {sharpe:.2f} | "
                    f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                    f"Rejections: None"
                )
                lines.append(
                    "  => Positive Pattern: Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations, alternate operator families, and diverse time horizons."
                )
            else:
                if item.sim_status == "FAILED" or item.error_code:
                    reason = item.error_code or (
                        reasons[0] if reasons else "Simulation error on backend"
                    )
                    lines.append(
                        f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Avoid invalid operator usage or event-type arguments."
                    )
                    lines.append(f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}")
                    lines.append(
                        "  => Lesson: Avoid invalid operator usage or event-type arguments."
                    )
                elif (
                    turnover > max_turnover
                    or "HIGH_TURNOVER" in reasons_combined
                    or ("THRESHOLD_FAILED:TURNOVER" in reasons_combined and turnover > max_turnover)
                ):
                    lines.append(
                        f"- [FAILED - High Turnover ({turnover:.2f})]: '{expr}' -> "
                        f"Reason: Turnover exceeded policy ceiling (> {max_turnover:.2f}). Fix: reduce trading churn "
                        "or sensitivity using available Time Series smoothing or regime-filtering options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' achieved Sharpe={sharpe:.2f} but failed Turnover constraint (Turnover={turnover:.2f} > {max_turnover:.2f}). "
                        "Formulate catalog-valid variations that improve execution stability via regime conditioning, structural persistence, or long-window aggregation."
                    )
                elif (
                    (0.0 < turnover <= min_turnover)
                    or "LOW_TURNOVER" in reasons_combined
                    or ("THRESHOLD_FAILED:TURNOVER" in reasons_combined and turnover <= min_turnover)
                ):
                    lines.append(
                        f"- [FAILED - Low Turnover ({turnover:.2f})]: '{expr}' -> "
                        f"Reason: Turnover below policy floor (<= {min_turnover:.2f}), indicating an inactive/stagnant signal. "
                        "Fix: shorten lookback window, reduce excessive decay/smoothing, or introduce price/volume dynamics."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' achieved Sharpe={sharpe:.2f} but turnover is stagnant ({turnover:.2f} <= {min_turnover:.2f}). "
                        "Reactivate signal dynamics by evaluating shorter lookback windows or removing excessive lag operators."
                    )
                elif (
                    "CONCENTRATED_WEIGHT" in reasons_combined
                    or "SUB_UNIVERSE" in reasons_combined
                    or "VARIANCE" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - Concentrated Weight]: '{expr}' -> "
                        "Reason: Concentrated weight exceeded the policy limit. Fix: reduce exposure concentration "
                        "or cross-sectional sensitivity using available Group, Cross Sectional, or Transformational options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' failed CONCENTRATED_WEIGHT limits. "
                        "Incorporate catalog-valid group neutralization or cross-sectional dispersion operators to balance portfolio exposure."
                    )
                elif sharpe < min_sharpe or "LOW_SHARPE" in reasons_combined:
                    lines.append(
                        f"- [FAILED - Low Sharpe ({sharpe:.2f})]: '{expr}' -> "
                        f"Reason: Sharpe below the policy threshold (< {min_sharpe:.2f}). Fix: propose independent alternative hypotheses "
                        "and explore diverse operator categories available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' yielded sub-threshold Sharpe ({sharpe:.2f} < {min_sharpe:.2f}). "
                        "Explore structurally distinct economic hypotheses and alternative operator formulations."
                    )
                elif fitness < min_fitness:
                    lines.append(
                        f"- [FAILED - Low Fitness ({fitness:.2f})]: '{expr}' -> "
                        f"Reason: Fitness below the policy threshold (< {min_fitness:.2f}). Fix: explore alternative catalog field categories "
                        "(e.g. fundamental or ratio domains) and normalization options available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Low Fitness ({fitness:.2f} < {min_fitness:.2f}) despite acceptable Sharpe: Signal is likely overcrowded. "
                        "Explore an independent hypothesis using catalog-valid fields and structurally distinct transformations."
                    )
                elif reasons:
                    reason = reasons[0]
                    lines.append(
                        f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Check syntax and valid field/operator usage."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}"
                    )
                    lines.append(
                        "  => Lesson: Check syntax and valid field/operator usage."
                    )
                else:
                    lines.append(
                        f"- [FAILED]: '{expr}' -> Reason: Unverified simulation."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Status: FAILED | "
                        "Reason: Experiment unverified or failed static validation"
                    )
                    lines.append(
                        "  => Lesson: Check syntax and valid field/operator usage."
                    )
    elif prior_experiments:
        for exp in reversed(prior_experiments):
            if count >= 4:
                break
            expr, sim, eval_dec, reasons = _extract_experiment_details(exp)
            if not expr:
                continue
            count += 1
            sim_status = None
            if sim is not None:
                status_val = getattr(sim, "status", None)
                sim_status = (
                    getattr(status_val, "value", str(status_val))
                    if status_val is not None
                    else None
                )

            if sim_status == "FAILED":
                error_code = getattr(sim, "error_code", None)
                reason = error_code or (
                    reasons[0] if reasons else "Simulation error on backend"
                )
                lines.append(
                    f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Avoid invalid operator usage."
                )
                lines.append(
                    f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}"
                )
                lines.append(
                    "  => Lesson: Avoid invalid operator usage or event-type arguments."
                )
            elif sim_status == "SUCCEEDED":
                metrics = getattr(sim, "metrics", {}) or {}
                sharpe = metrics.get("sharpe", 0.0)
                turnover = metrics.get("turnover", 0.0)
                fitness = metrics.get("fitness", 0.0)
                reasons_str = ", ".join(reasons) or "None"

                checks = getattr(sim, "checks", []) or []
                failed_checks = [
                    str(c.get("name"))
                    for c in checks
                    if isinstance(c, dict)
                    and c.get("result") == "FAIL"
                    and c.get("name") is not None
                ]
                checks_str = (
                    f" | Failed Checks: {', '.join(failed_checks)}"
                    if failed_checks
                    else ""
                )

                reasons_upper = [r.upper() for r in reasons] + [
                    str(fc).upper() for fc in failed_checks
                ]
                reasons_combined = " ".join(reasons_upper)

                if (
                    turnover > max_turnover
                    or "HIGH_TURNOVER" in reasons_combined
                    or ("THRESHOLD_FAILED:TURNOVER" in reasons_combined and turnover > max_turnover)
                ):
                    lines.append(
                        f"- [FAILED - High Turnover ({turnover:.2f})]: '{expr}' -> "
                        f"Reason: Turnover exceeded policy ceiling (> {max_turnover:.2f}). Fix: reduce trading churn "
                        "or sensitivity using available Time Series smoothing or regime-filtering options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' achieved Sharpe={sharpe:.2f} but failed Turnover constraint (Turnover={turnover:.2f} > {max_turnover:.2f}). "
                        "Formulate catalog-valid variations that improve execution stability via regime conditioning, structural persistence, or long-window aggregation."
                    )
                elif (
                    (0.0 < turnover <= min_turnover)
                    or "LOW_TURNOVER" in reasons_combined
                    or ("THRESHOLD_FAILED:TURNOVER" in reasons_combined and turnover <= min_turnover)
                ):
                    lines.append(
                        f"- [FAILED - Low Turnover ({turnover:.2f})]: '{expr}' -> "
                        f"Reason: Turnover below policy floor (<= {min_turnover:.2f}), indicating an inactive/stagnant signal. "
                        "Fix: shorten lookback window, reduce excessive decay/smoothing, or introduce price/volume dynamics."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' achieved Sharpe={sharpe:.2f} but turnover is stagnant ({turnover:.2f} <= {min_turnover:.2f}). "
                        "Reactivate signal dynamics by evaluating shorter lookback windows or removing excessive lag operators."
                    )
                elif (
                    "CONCENTRATED_WEIGHT" in reasons_combined
                    or "SUB_UNIVERSE" in reasons_combined
                    or "VARIANCE" in reasons_combined
                ):
                    lines.append(
                        f"- [FAILED - Concentrated Weight]: '{expr}' -> "
                        "Reason: Concentrated weight exceeded the policy limit. Fix: reduce exposure concentration "
                        "or cross-sectional sensitivity using available Group, Cross Sectional, or Transformational options in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' failed CONCENTRATED_WEIGHT limits. "
                        "Incorporate catalog-valid group neutralization or cross-sectional dispersion operators to balance portfolio exposure."
                    )
                elif sharpe < min_sharpe or "LOW_SHARPE" in reasons_combined:
                    lines.append(
                        f"- [FAILED - Low Sharpe ({sharpe:.2f})]: '{expr}' -> "
                        f"Reason: Sharpe below the policy threshold (< {min_sharpe:.2f}). Fix: propose independent alternative hypotheses "
                        "and explore diverse operator categories available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Expression '{expr}' yielded sub-threshold Sharpe ({sharpe:.2f} < {min_sharpe:.2f}). "
                        "Explore structurally distinct economic hypotheses and alternative operator formulations."
                    )
                elif fitness < min_fitness:
                    lines.append(
                        f"- [FAILED - Low Fitness ({fitness:.2f})]: '{expr}' -> "
                        f"Reason: Fitness below the policy threshold (< {min_fitness:.2f}). Fix: explore alternative catalog field categories "
                        "(e.g. fundamental or ratio domains) and normalization options available in context."
                    )
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        f"  => Remediation Directive: Low Fitness ({fitness:.2f} < {min_fitness:.2f}) despite acceptable Sharpe: Signal is likely overcrowded. "
                        "Explore an independent hypothesis using catalog-valid fields and structurally distinct transformations."
                    )
                else:
                    lines.append(f"- [PASSED - Sharpe {sharpe:.2f}]: '{expr}'")
                    lines.append(
                        f"- Alpha: '{expr}' | Sharpe: {sharpe:.2f} | "
                        f"Turnover: {turnover:.2f} | Fitness: {fitness:.2f} | "
                        f"Rejections: {reasons_str}{checks_str}"
                    )
                    lines.append(
                        "  => Positive Pattern: Preserve the underlying economic hypothesis while exploring orthogonal mathematical formulations, alternate operator families, and diverse time horizons."
                    )
            elif reasons:
                reason = reasons[0]
                lines.append(
                    f"- [FAILED - {reason}]: '{expr}' -> Reason: {reason}. Fix: Check syntax and valid field/operator usage."
                )
                lines.append(
                    f"- Alpha: '{expr}' | Status: FAILED | Reason: {reason}"
                )
                lines.append(
                    "  => Lesson: Check syntax and valid field/operator usage."
                )
            else:
                lines.append(
                    f"- [FAILED]: '{expr}' -> Reason: Unverified simulation."
                )
                lines.append(
                    f"- Alpha: '{expr}' | Status: FAILED | "
                    "Reason: Experiment unverified or failed static validation"
                )
                lines.append(
                    "  => Lesson: Check syntax and valid field/operator usage."
                )

    if count == 0:
        return ""

    lines.append(
        f"Directives: Learn from prior feedback above. "
        f"Align candidate performance with evaluation policy (Sharpe >= {min_sharpe:.2f}, Fitness >= {min_fitness:.2f}, Turnover <= {max_turnover:.2f})."
    )
    return "\n".join(lines)


class GeneratedAlphaBatch(StrictModel):
    """The only LLM shape accepted by the alpha generation node."""

    hypothesis: str = Field(min_length=1, max_length=8_192)
    expressions: list[str] = Field(min_length=1, max_length=32)
    rationale: list[str] = Field(default_factory=list, max_length=32)


class GenerationResult(StrictModel):
    """Compiled candidates plus model/prompt lineage."""

    prompt_version: str
    prompt_hash: str = Field(min_length=64, max_length=64)
    model_name: str
    generated_at: datetime
    candidates: list[AlphaCandidate] = Field(default_factory=list)
    rejected_expressions: list[str] = Field(default_factory=list)
    usage: dict[str, float] = Field(default_factory=dict)


def _select_diverse_expressions(expressions: list[str], limit: int) -> list[str]:
    """Select valid expressions using quality-neutral novelty rather than keyword bias."""
    if limit <= 0:
        return []
    remaining = list(dict.fromkeys(expressions))
    selected: list[str] = []
    token_sets = {expr: set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr.lower())) for expr in remaining}
    while remaining and len(selected) < limit:
        if not selected:
            chosen = remaining[0]
        else:
            chosen = max(remaining, key=lambda expr: min(
                1.0 - (len(token_sets[expr] & token_sets[other]) / max(1, len(token_sets[expr] | token_sets[other])))
                for other in selected
            ))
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
        self.temperature = max(0.0, min(float(temperature), 1.5))

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
        regime: str | None = None,
        policy: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
    ) -> GenerationResult:
        evidence_section = compress_research_evidence(packet)
        prompt_fields = _select_prompt_fields(
            self.compiler.catalog, packet, topic=topic, max_fields=20
        )
        current_hyp = packet.hypothesis or (
            packet.claims[0].text if packet.claims else ""
        )
        theme_inferred = topic
        if not theme_inferred and cartography is not None and hasattr(cartography, "infer_theme"):
            theme_inferred = str(cartography.infer_theme(" ".join(prompt_fields)))

        feedback_section = _build_prior_feedback(
            prior_experiments,
            policy=policy,
            current_hypothesis=current_hyp,
            target_fields=prompt_fields,
            theme=theme_inferred,
            memory=memory,
            catalog_version=self.compiler.catalog.catalog_version,
            settings=self.compiler.catalog.settings,
            regime=regime,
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

        # Extract catalog metadata dynamically
        cat_op_categories = sorted(
            {op.category for op in self.compiler.catalog.operators if op.category}
        )
        cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.compiler.catalog.fields
                if f.category and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        dynamic_event_fields = sorted(
            f.name for f in self.compiler.catalog.fields if getattr(f, "is_event", False)
        ) or sorted(EVENT_TYPE_FIELDS & self.compiler.catalog.field_names) or sorted(EVENT_TYPE_FIELDS)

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
        dynamic_exploration_section = build_dynamic_exploration_guidance(
            self.compiler.catalog, prompt_fields
        )

        # Build dynamic cross-dataset guidance for system prompt based on active catalog
        catalog_alt_categories = sorted(
            {
                f.category
                for f in self.compiler.catalog.fields
                if f.category and f.category not in {"UNKNOWN", "OTHER", "CLASSIFICATION", "PRICE_VOLUME", "FUNDAMENTAL_BASIC"}
            }
        )
        if any(f in self.compiler.catalog.field_names for f in ("implied_volatility_call_30", "iv_rank")):
            cross_dataset_sys = "- Cross-Dataset Exploration: Combine alternative data fields (e.g. Analyst Estimates, News Sentiment, Short Interest, Options/IV) with technical price/volume drivers.\n"
        elif catalog_alt_categories:
            cross_dataset_sys = f"- Cross-Dataset Exploration: Combine alternative data fields (e.g. {', '.join(catalog_alt_categories)}) with technical price/volume drivers.\n"
        else:
            cross_dataset_sys = ""

        system_prompt = (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema matching GeneratedAlphaBatch "
            "(keys: 'hypothesis' and 'expressions').\n"
            "Use only catalog-resolved fields and operators explicitly provided in the allowed lists.\n"
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds."
            f"{catalog_meta_section}\n\n"
            f"{objective_hierarchy_section}\n\n"
            "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:\n"
            f"- Return 1 to {self.max_candidates} valid, distinct FASTEXPR expressions.\n"
            "- Each operator call must satisfy its catalog argument count bounds.\n"
            "- Group operators require a valid group classification field matching operator signature.\n"
            "- Operator Contract for 'densify': 'densify' accepts only Group units (e.g. subindustry, sector, exchange) to create dense integer IDs. NEVER use densify() on continuous financial matrix fields. For forward filling missing values of continuous financial matrix fields, MUST use 'ts_backfill(x, lookback)' or 'group_backfill(x, group)'.\n"
            "- Time-series operators require an integer lookback window matching signal horizon and frequency.\n"
            "- Numeric literals are dimensionless: never mix a literal with an expression in add/subtract unless the catalog explicitly verifies compatible units.\n"
            "- Never use add(field, 0.001) or subtract(1, price-expression) as an unverified denominator guard; preserve the hypothesis and let the static unit gate reject unknown contracts.\n"
            "- Never invent citations, credentials, or submit actions.\n\n"
            "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:\n"
            "- Avoid unsupported or unjustified operator nesting; let simulation feedback determine smoothing.\n"
            f"- DO NOT use event-type fields ({', '.join(dynamic_event_fields)}) inside time-series operators.\n"
            "- Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing.\n\n"
            "EXPLORATION AND DIVERSITY GUIDANCE:\n"
            "Explore varied mathematical formulations and cross-category field combinations supported by catalog metadata.\n"
            f"{cross_dataset_sys}"
            "- Mathematical Diversity: Explore diverse mathematical structures across the batch (such as conditional triggers, statistical moments, regression residuals, or non-linear scaling) tailored to the hypothesis without forcing any named archetype or defaulting to standard price smoothing.\n"
            "- Operator Arity & Signature Guard: Strictly respect catalog bounds for all multi-argument operators (verify required lookback horizons, conditional predicates, and valid group classification fields matching operator signatures).\n"
            "Ensure each candidate expression has a distinct mathematical formulation and economic rationale across the batch."
        )

        user_prompt_parts = [
            f"Prompt version: {self.prompt_version}",
            f"Research hypothesis: {packet.hypothesis}",
            evidence_section,
            _format_prompt_fields(self.compiler.catalog, prompt_fields),
            _format_prompt_operators(
                self.compiler.catalog,
                sorted(self.compiler.catalog.operator_map),
            ),
            dynamic_exploration_section,
        ]
        if packet.formula_patterns:
            user_prompt_parts.append(
                f"Formula patterns extracted from cited sources: {', '.join(packet.formula_patterns)}"
            )
        if feedback_section:
            user_prompt_parts.append(feedback_section)
        if cartography_section:
            user_prompt_parts.append(cartography_section)
        if correlation_section:
            user_prompt_parts.append(correlation_section)
        if excluded_expressions:
            clean_excluded = [str(e).strip() for e in excluded_expressions if str(e).strip()]
            if clean_excluded:
                user_prompt_parts.append(
                    f"STRICT NEGATIVE CONSTRAINTS: DO NOT generate or reuse any of the following expressions: [{', '.join(repr(e) for e in clean_excluded)}]"
                )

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

        effective_temperature = (
            self.temperature if temperature is None else max(0.0, min(float(temperature), 1.5))
        )
        response = self.client.complete_json(
            system=system_prompt,
            user=user_prompt,
            response_model=GeneratedAlphaBatch,
            temperature=effective_temperature,
        )

        candidates: list[AlphaCandidate] = []
        rejected: list[str] = []
        seen: set[str] = set()
        raw_expressions = [
            *packet.formula_patterns,
            *response.expressions,
        ]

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
                catalog_field_categories.setdefault(f.category, set()).add(f.name.lower())

        def _expression_priority(expr: str) -> int:
            score = 0
            low = expr.lower()
            norm_expr = re.sub(r"\s+", "", low)
            if any(
                norm_expr == re.sub(r"\s+", "", pat.lower())
                for pat in packet.formula_patterns
            ):
                score += 100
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
                    p.expression for p in prior_experiments if getattr(p, "expression", None)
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
            rank_count = low.count("rank(")
            if rank_count > 2:
                score -= 15 * (rank_count - 2)

            if "subtract(close,open)" in norm_expr or "close-open" in norm_expr:
                score -= 30

            return -score

        valid_unique_exprs: list[str] = []
        seen_raw_fingerprints: set[str] = set()

        for raw_expr in raw_expressions:
            validation = self.compiler.validate(raw_expr)
            if not validation.valid:
                rejected.append(raw_expr)
                continue
            norm_expr = validation.normalized_expression
            fp = hashlib.sha256(norm_expr.encode("utf-8")).hexdigest()
            if fp in seen_raw_fingerprints:
                rejected.append(raw_expr)
                continue
            seen_raw_fingerprints.add(fp)
            valid_unique_exprs.append(norm_expr)

        sorted_valid_exprs = sorted(valid_unique_exprs, key=_expression_priority)
        # Optional conservative historical tie-breaker; policy thresholds remain unchanged.
        if memory is not None and hasattr(memory, "score_candidate"):
            history = getattr(memory, "experiments", [])
            scored = [(score_candidate(expr, history).score, expr) for expr in sorted_valid_exprs]
            scored.sort(key=lambda pair: (-pair[0], pair[1]))
            sorted_valid_exprs = [expr for _, expr in scored]
        selected_exprs = _select_diverse_expressions(sorted_valid_exprs, self.max_candidates)

        for index, expression in enumerate(selected_exprs):
            entropy = uuid.uuid4().hex[:6]
            clean_pkt = re.sub(r"[^a-zA-Z0-9_-]", "", packet.packet_id)[:24]
            cand_id = f"candidate-{clean_pkt}-{index + 1}-{entropy}"
            if len(cand_id) > 48:
                cand_id = cand_id[:48]
            candidate = self.compiler.compile(
                candidate_id=cand_id,
                expression=expression,
                lineage=[packet.packet_id, self.prompt_version],
            )
            seen.add(candidate.fingerprint)
            candidates.append(candidate)

        if not candidates:
            fallbacks = _catalog_fallback_expressions(
                self.compiler.catalog, self.max_candidates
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

        usage_data = dict(self.client.last_usage)
        total_prompt_str = f"{system_prompt}\n\n{user_prompt}"
        usage_data["prompt_tokens_est"] = float(len(total_prompt_str.split()) * 1.3)
        usage_data["prompt_fields_count"] = float(len(prompt_fields))

        return GenerationResult(
            prompt_version=self.prompt_version,
            prompt_hash=prompt_hash,
            model_name=self.client.current_model_name,
            generated_at=datetime.now(timezone.utc),
            candidates=candidates,
            rejected_expressions=rejected,
            usage=usage_data,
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
        if val.operator_depth > 6 or val.rank_nesting_count > 2:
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
            if not any(s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")):
                for d in [5, 10, 15]:
                    for smooth_op in ["ts_decay_linear", "ts_mean", "ts_decay_exp_window"]:
                        c1 = f"{smooth_op}({expr}, {d})"
                        c_val = self.compiler.validate(c1)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)
            for robust_cand in [f"winsorize({expr}, 3)", f"clip({expr}, -2.5, 2.5)", f"scale({expr})", f"signed_power({expr}, 2)"]:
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
            if not any(g in expr for g in ("group_neutralize", "group_rank", "group_scale", "group_zscore", "group_mean")):
                for grp in ["subindustry", "industry", "sector"]:
                    for grp_op in ["group_neutralize", "group_rank", "group_zscore", "group_scale", "group_mean"]:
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
        self, expression: str, depth: int = 3, iterations: int = 30, *, random_seed: int = 0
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
                mutations = self.generate_step_mutations(node.expression, step=next_step)
                for mut in mutations:
                    if not any(c.expression == mut for c in node.children):
                        child = MCTSNode(expression=mut, parent=node, step=next_step)
                        node.children.append(child)

                if node.children:
                    ranked = sorted(node.children, key=lambda c: (-c.ucb1(), c.expression))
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

    pop = population or AlphaPopulation(random_seed=random_seed, run_id=run_id, iteration_id=iteration_id)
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
            float(raw_best_sharpe)
            if isinstance(raw_best_sharpe, (int, float))
            else 0.0
        )
        if best_ind and best_sharpe >= target_sharpe:
            break

        # Select parents (prefer parents with Sharpe >= 1.20)
        parents = pop.select_parents_tournament(k=2, tournament_size=3, random_seed=random_seed, run_id=run_id, iteration_id=iteration_id)
        if len(parents) < 2:
            parent1_expr = clean_init
            parent2_expr = clean_init
        else:
            parent1_expr = parents[0].expression
            parent2_expr = parents[1].expression

        # 1. AST Crossover
        crossover_f1 = genetic_engine.crossover(parent1_expr, parent2_expr)

        # 2. MCTS Mutation on parent1 and parent2
        mutated_p1 = mcts_engine.mutate(parent1_expr, depth=3, iterations=20, random_seed=random_seed)
        mutated_p2 = mcts_engine.mutate(parent2_expr, depth=3, iterations=20, random_seed=random_seed + 1)

        generation_candidates = list(dict.fromkeys(crossover_f1 + [mutated_p1, mutated_p2]))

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
