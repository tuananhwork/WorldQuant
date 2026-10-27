"""Fundamental fields helpers split from context_compiler_support."""

from __future__ import annotations

import logging

from brain_research.domain.transformations import (
    parse_fast_expr as parse_fast_expr,
)

logger = logging.getLogger(__name__)


CANONICAL_FUNDAMENTAL_FIELDS: frozenset[str] = frozenset(
    {
        "sales",
        "revenue",
        "sales_growth",
        "sales_ps",
        "equity",
        "assets",
        "assets_curr",
        "liabilities",
        "liabilities_curr",
        "capex",
        "cash",
        "cash_st",
        "cashflow",
        "cashflow_op",
        "cash_flow_from_operations",
        "cashflow_fin",
        "cashflow_invst",
        "cashflow_dividends",
        "operating_income",
        "operating_expense",
        "ebit",
        "ebitda",
        "depre_amort",
        "net_income",
        "income",
        "income_beforeextra",
        "income_tax",
        "pretax_income",
        "debt",
        "debt_st",
        "debt_lt",
        "interest_expense",
        "enterprise_value",
        "invested_capital",
        "retained_earnings",
        "receivable",
        "inventory",
        "inventory_turnover",
        "ppent",
        "goodwill",
        "cogs",
        "pb",
        "pe",
        "roic",
        "roe",
        "return_assets",
        "return_equity",
        "current_ratio",
        "bookvalue_ps",
        "eps",
        "fnd_pb",
        "fnd_pe",
        "working_capital",
        "gross_margin",
        "net_margin",
        "gross_profit",
        "asset_turnover",
        "fnd_roe",
        "fnd_roa",
    }
)
