"""Catalog inference: infer_field_frequency, infer_field_nature, infer_field_characteristics, infer_field_metadata."""

from __future__ import annotations

import re

from brain_research.domain.field_roles import GROUP_FIELDS_WITH_CURRENCY


def infer_field_frequency(name: str) -> str:
    """Heuristically infer data update frequency and noise profile from bare field name tokens."""
    low = name.lower().strip()
    words = set(re.split(r"[^a-zA-Z0-9]+", low))

    quarterly_keywords = {
        "cogs",
        "receivable",
        "receivables",
        "payable",
        "payables",
        "apq",
        "arq",
        "quarterly",
        "eps",
        "fnd6",
        "fnd",
        "saleq",
        "balance",
        "cashflow",
        "asset",
        "income",
        "debt",
        "inventory",
        "accrual",
        "roe",
        "roa",
        "margin",
        "equity",
        "liability",
        "operating_cash",
        "cptmfmq",
        "working_capital",
        "capital",
    }
    if quarterly_keywords.intersection(words) or any(
        k in low
        for k in (
            "quarterly",
            "saleq",
            "eps_value",
            "cptmfmq",
            "working_capital",
            "capital",
        )
    ):
        return "quarterly"

    sentiment_keywords = {
        "snt",
        "social",
        "news",
        "sentiment",
        "buzz",
        "tweet",
        "media",
    }
    if sentiment_keywords.intersection(words) or any(
        k in low for k in ("snt_", "social_value")
    ):
        return "daily_high_noise"

    price_volume_keywords = {
        "returns",
        "close",
        "volume",
        "adv",
        "open",
        "high",
        "low",
        "vwap",
        "price",
        "trades",
    }
    if price_volume_keywords.intersection(words) or any(
        k in low for k in ("adv20", "adv10", "adv30", "adv60")
    ):
        return "daily_market"

    return "daily_matrix"


_INFER_FIELD_NATURE_FLOW_KEYWORDS = frozenset(
    {
        "cogs",
        "sales",
        "revenue",
        "income",
        "profit",
        "ebit",
        "ebitda",
        "cashflow",
        "operating_cash",
        "capex",
        "expenditure",
        "earnings",
        "eps",
        "cptmfmq",
        "quarterly",
        "saleq",
        "fnd6",
        "net_income",
        "gross_profit",
        "interest_expense",
        "dividend_paid",
        "free_cash_flow",
    }
)


_INFER_FIELD_NATURE_STOCK_KEYWORDS = frozenset(
    {
        "assets",
        "asset",
        "equity",
        "debt",
        "liabilities",
        "liability",
        "working_capital",
        "capital",
        "inventory",
        "cash",
        "shares",
        "shares_out",
        "retained_earnings",
        "book_value",
        "invested_capital",
    }
)


_ANALYST_WORDS = (
    "estimate",
    "recommendation",
    "target",
    "analyst",
    "revisions",
    "consensus",
    "target_price",
)


_RECEIVABLE_PAYABLE_WORDS = frozenset(
    {
        "receivable",
        "receivables",
        "payable",
        "payables",
        "apq",
        "arq",
        "inventory",
        "invtq",
    }
)


_CASHFLOW_MARKERS = (
    "sales",
    "revenue",
    "operating_cash",
    "net_income",
    "capex",
    "earnings",
    "eps_value",
)


_MARKET_DAILY_WORDS = (
    "price",
    "volume",
    "high",
    "low",
    "open",
    "close",
    "vwap",
    "adv",
    "returns",
    "turnover",
    "trades",
)


def infer_field_nature(name: str, category: str = "", data_type: str = "") -> str:
    """Heuristically infer economic data nature (flow vs stock, market daily, options, etc.)."""
    low = name.lower().strip()
    cat_upper = str(getattr(category, "value", category) or "").upper()
    data_type_clean = str(data_type or "").strip().lower()
    words = set(re.split(r"[^a-zA-Z0-9]+", low))

    # 0. Vector Fields
    if data_type_clean == "vector":
        return "VECTOR_AGGREGATE"

    # 1. Group / Classification
    if (
        cat_upper in {"CLASSIFICATION", "GROUP"}
        or data_type_clean in {"group", "classification"}
        or low in GROUP_FIELDS_WITH_CURRENCY
    ):
        return "GROUP_CLASSIFICATION"

    # 2. Options & Volatility
    if cat_upper == "OPTIONS" or any(
        k in words
        for k in ("iv", "call", "put", "skew", "volatility", "smile", "implied")
    ):
        return "OPTIONS_IMPLIED_VOLATILITY"

    # 3. News & Sentiment
    if (
        cat_upper == "NEWS_SENTIMENT"
        or any(
            k in words
            for k in ("snt", "social", "news", "sentiment", "buzz", "tweet", "media")
        )
        or any(k in low for k in ("snt_", "social_value"))
    ):
        return "DAILY_HIGH_NOISE"

    # 4. Analyst Estimates
    if cat_upper == "ANALYST_ESTIMATES" or any(k in words for k in _ANALYST_WORDS):
        return "POINT_IN_TIME_ESTIMATE"

    # 5. Financial Ratios
    if cat_upper == "FINANCIAL_RATIOS" or any(
        k in words
        for k in ("fscore", "ratio", "margin", "roe", "roa", "roic", "spread")
    ):
        return "FINANCIAL_RATIO"

    # Balance-sheet identity takes precedence over dataset/cadence tokens such as fnd6.
    if words & _RECEIVABLE_PAYABLE_WORDS:
        return "POINT_IN_TIME_STOCK"

    # 6. Fundamental Flows (Income Statement / Cash Flow Statement)
    if (
        "operating_cash" in low
        or "cashflow" in low
        or "free_cash" in low
        or _INFER_FIELD_NATURE_FLOW_KEYWORDS.intersection(words)
        or any(k in low for k in _CASHFLOW_MARKERS)
    ):
        return "FLOW_QUARTERLY"

    # Fundamental Stocks (Balance Sheet Point-in-Time)
    if _INFER_FIELD_NATURE_STOCK_KEYWORDS.intersection(words) or any(
        k in low for k in ("working_capital", "assets", "equity", "debt", "inventory")
    ):
        return "POINT_IN_TIME_STOCK"

    # 7. Price & Volume
    if cat_upper == "PRICE_VOLUME" or any(k in words for k in _MARKET_DAILY_WORDS):
        return "MARKET_DAILY"

    if cat_upper == "FUNDAMENTAL_BASIC":
        return "FLOW_QUARTERLY"

    return "MARKET_DAILY"


_FIELD_CHARACTERISTICS: dict[str, str] = {
    "VECTOR_AGGREGATE": "Vector-valued field; the platform requires a vec_* aggregation operator (vec_avg, vec_sum) to produce a matrix series before any other use",
    "FLOW_QUARTERLY": "Sparse quarterly reporting flow; values are missing between report dates and scale with company size",
    "POINT_IN_TIME_STOCK": "Point-in-time balance-sheet quantity; sparse between reports and dimensional in scale",
    "OPTIONS_IMPLIED_VOLATILITY": "Daily implied-volatility surface; noisy at daily frequency",
    "OPTIONS_MARKET": "Daily options-market quantity; noisy at daily frequency",
    "DAILY_HIGH_NOISE": "High day-to-day noise at daily frequency",
    "POINT_IN_TIME_ESTIMATE": "Analyst estimate series; revisions arrive at irregular dates and scale with company size",
    "GROUP_CLASSIFICATION": "Classification identifier; valid as the grouping argument of group operators",
    "FINANCIAL_RATIO": "Pre-computed ratio",
    "MARKET_DAILY": "Daily market series with day-to-day noise",
}


def infer_field_characteristics(
    name: str, category: str = "", nature: str = "", data_type: str = ""
) -> str:
    """Describe observable data characteristics (frequency, sparsity, scale); never an operator choice."""
    if not nature:
        nature = infer_field_nature(name, category, data_type)
    return _FIELD_CHARACTERISTICS.get(
        nature, "Scale-dependent field; units are not specified"
    )


_GROUP_NAME_WORDS = (
    "country",
    "exchange",
    "sector",
    "industry",
    "subindustry",
    "market",
    "currency",
)


_ANALYST_NAME_WORDS = (
    "estimate",
    "recommendation",
    "target",
    "analyst",
    "revisions",
    "consensus",
)


_FINANCIAL_RATIO_WORDS = (
    "fscore",
    "ratio",
    "margin",
    "roe",
    "roa",
    "roic",
    "derivative",
    "spread",
    "yield",
)


_PRICE_VOLUME_NAME_WORDS = (
    "price",
    "volume",
    "high",
    "low",
    "open",
    "close",
    "vwap",
    "adv",
    "returns",
    "turnover",
    "split",
    "dividend",
)


_FUNDAMENTAL_LEVEL_WORDS = (
    "capex",
    "capital",
    "expenditure",
    "working",
    "debt",
    "equity",
    "assets",
    "liabilities",
    "cash",
    "cashflow",
    "earnings",
    "ebitda",
    "ebit",
    "sales",
    "revenue",
    "income",
    "profit",
    "inventory",
    "retained",
    "interest",
)


def infer_field_metadata(name: str) -> tuple[str, str, str]:
    """Heuristically infer (category, data_type, description) from bare field name tokens.

    Ensures zero 'unknown' fields reach LLM prompts and eliminates hallucinations.
    """
    low = name.lower().strip()
    words = [w for w in re.split(r"[^a-zA-Z0-9]+", low) if w]

    # 1. Classifications & Groups
    if any(k in words or low == k for k in _GROUP_NAME_WORDS):
        readable = " ".join(words).capitalize()
        return "CLASSIFICATION", "group", f"{readable} grouping code"

    # 2. Options & Volatility
    if any(
        k in words
        for k in ("iv", "call", "put", "skew", "volatility", "smile", "implied")
    ):
        readable = " ".join(words).replace("iv", "implied volatility").capitalize()
        return "OPTIONS", "matrix", readable

    # 3. Analyst Estimates & Recommendations
    if any(k in words for k in _ANALYST_NAME_WORDS):
        readable = " ".join(words).capitalize()
        return "ANALYST_ESTIMATES", "matrix", readable

    # 4. Financial Ratios & Derived Performance
    if any(k in words for k in _FINANCIAL_RATIO_WORDS):
        readable = " ".join(words).capitalize()
        return "FINANCIAL_RATIOS", "matrix", readable

    # 5. Price & Volume
    if any(k in words for k in _PRICE_VOLUME_NAME_WORDS):
        readable = " ".join(words).capitalize()
        return "PRICE_VOLUME", "matrix", readable

    # 6. Fundamental Basic
    if any(k in words for k in _FUNDAMENTAL_LEVEL_WORDS):
        readable = " ".join(words).capitalize()
        return "FUNDAMENTAL_BASIC", "matrix", readable

    # Fallback to FUNDAMENTAL_BASIC for financial fields, or OTHER
    readable = " ".join(words).capitalize()
    return "FUNDAMENTAL_BASIC", "matrix", f"{readable} financial indicator"
