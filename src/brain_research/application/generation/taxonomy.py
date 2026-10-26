"""Financial taxonomies, mathematical primitives, turnover heuristics, and cross-dataset pairing."""

from __future__ import annotations

import re as _re
from typing import Any

from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.llm_contracts.constraints import (
    GENERATION_DIVERSITY,
    SEMANTIC_PRINCIPLES,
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


# Single sources live in llm_contracts.constraints; names kept for the public generation API.
ABSTRACT_MATH_PRIMITIVES: str = SEMANTIC_PRINCIPLES

EXPLORATION_DIVERSITY_GUIDANCE: str = GENERATION_DIVERSITY
