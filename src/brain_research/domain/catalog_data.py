"""Comprehensive WorldQuant BRAIN Operator & Field Catalog definitions."""

from __future__ import annotations

import re
from typing import Any

CATEGORY_ALIASES: dict[str, str] = {
    "analyst": "Analyst",
    "analyst_estimates": "Analyst",
    "analyst_consensus": "Analyst",
    "news": "News",
    "news_sentiment": "News",
    "sentiment": "News",
    "social_media": "News",
    "price_volume": "Price Volume",
    "price": "Price Volume",
    "volume": "Price Volume",
    "technical": "Price Volume",
    "microstructure": "Microstructure",
    "liquidity": "Liquidity",
    "fundamental": "Fundamental",
    "balance_sheet": "Fundamental",
    "cash_flow": "Fundamental",
    "financial_ratios": "Fundamental",
    "valuation": "Fundamental",
    "option": "Option",
    "options": "Option",
    "volatility": "Volatility",
    "model": "Model",
}


def normalize_category_alias(
    raw_category: str, valid_categories: list[str] | None = None
) -> str:
    """Normalize abstract category terms to physical catalog category names."""
    if not raw_category or not str(raw_category).strip():
        return str(raw_category or "")
    raw_str = str(raw_category).strip()
    key = re.sub(r"[^a-z0-9]+", "_", raw_str.lower()).strip("_")

    if valid_categories:
        valid_by_key = {
            re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_"): c
            for c in valid_categories
            if str(c).strip()
        }
        if key in valid_by_key:
            return valid_by_key[key]

    if key in CATEGORY_ALIASES:
        aliased = CATEGORY_ALIASES[key]
        if valid_categories:
            aliased_key = re.sub(r"[^a-z0-9]+", "_", aliased.lower()).strip("_")
            valid_by_key = {
                re.sub(r"[^a-z0-9]+", "_", c.lower()).strip("_"): c
                for c in valid_categories
                if str(c).strip()
            }
            if aliased_key in valid_by_key:
                return valid_by_key[aliased_key]
        return aliased

    return raw_str


def normalize_category_list(
    categories: list[str] | None, valid_categories: list[str] | None = None
) -> list[str]:
    """Normalize a list of categories to unique physical category names."""
    if not categories:
        return []
    result: list[str] = []
    for cat in categories:
        norm = normalize_category_alias(cat, valid_categories)
        if norm and norm not in result:
            result.append(norm)
    return result


def is_valid_alpha_matrix_field(
    field_meta: Any,
    min_coverage: float = 0.65,
    max_delay: int | None = None,
) -> bool:
    """Universal Schema-Driven Field Validator (ADR-182).

    Evaluates fields cleanly based on catalog schema attributes (data_type, is_event,
    coverage, delay) instead of fragile string prefixes/regexes.
    """
    if field_meta is None:
        return False

    # 1. Reject event-type fields
    if getattr(field_meta, "is_event", False) is True:
        return False
    data_type = str(getattr(field_meta, "data_type", "") or "").lower().strip()
    if data_type in (
        "event",
        "event_type",
        "event-type",
        "vector",
        "group",
        "classification",
    ):
        return False

    # 2. Check cross-sectional coverage
    cov = getattr(field_meta, "coverage", None)
    if cov is not None:
        try:
            f_name = str(getattr(field_meta, "name", "") or "").lower().strip()
            from brain_research.application.context_compiler_support import (
                CANONICAL_FUNDAMENTAL_FIELDS,
            )

            eff_cov = (
                0.90
                if f_name in CANONICAL_FUNDAMENTAL_FIELDS and float(cov) >= 0.50
                else float(cov)
            )
            if eff_cov < min_coverage:
                return False
        except ValueError, TypeError:
            pass

    # 3. Check delay if max_delay specified
    if max_delay is not None:
        del_val = getattr(field_meta, "delay", None)
        if del_val is not None:
            try:
                if int(del_val) > max_delay:
                    return False
            except ValueError, TypeError:
                pass

    return True
