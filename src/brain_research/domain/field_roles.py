"""Canonical name sets for structural catalog fields (grouping and price/volume bases).

These names classify a field's *role* in an expression. They carry no trading
semantics and never appear in LLM prompts as suggestions; they only let gates and
validators tell structural inputs apart from data signals.
"""

from __future__ import annotations

GROUP_FIELDS: frozenset[str] = frozenset(
    {"country", "exchange", "industry", "market", "sector", "subindustry"}
)
"""Classification fields usable as the group argument of group_* operators."""

GROUP_FIELDS_WITH_CURRENCY: frozenset[str] = GROUP_FIELDS | {"currency"}

PRICE_VOLUME_BASE_FIELDS: frozenset[str] = frozenset(
    {
        "adv20",
        "cap",
        "close",
        "high",
        "low",
        "open",
        "returns",
        "sharesout",
        "volume",
        "vwap",
    }
)
"""Raw price/volume inputs that are valid without cross-sectional normalization."""

PROTECTED_STRUCTURAL_FIELDS: frozenset[str] = (
    PRICE_VOLUME_BASE_FIELDS | GROUP_FIELDS_WITH_CURRENCY
)
"""Fields that must never be quarantined or excluded as an offending signal."""

UNNORMALIZED_ACCOUNTING_FIELDS: frozenset[str] = frozenset(
    {
        "assets",
        "book_value",
        "capex",
        "cashflow",
        "cashflow_op",
        "debt",
        "ebit",
        "ebitda",
        "enterprise_value",
        "fcf",
        "free_cash_flow",
        "gross_profit",
        "inventory",
        "liabilities",
        "market_cap",
        "net_income",
        "operating_income",
        "retained_earnings",
        "revenue",
        "sales",
        "total_debt",
        "working_capital",
    }
)
"""Scale-dependent accounting names that offend when used without normalization."""
