"""Common quarantine: is_quarantine_trigger_failure, extract_quarantine_culprits."""

from __future__ import annotations

import logging
import re

from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.field_roles import GROUP_FIELDS

logger = logging.getLogger(__name__)


def _non_data_identifiers(catalog: BrainCatalog | None) -> set[str]:
    """Identifiers that can never be quarantined: operators, group keys, core price fields."""
    active = catalog or default_catalog()
    names = {str(op.name).strip().lower() for op in active.operators if op.name}
    names |= {name.lower() for name in GROUP_FIELDS}
    names |= {
        field.name.lower()
        for field in active.fields
        if re.sub(r"[\s-]+", "_", str(field.category or "").strip().lower())
        == "price_volume"
    }
    return names | {"true", "false", "nan"}


def is_quarantine_trigger_failure(
    reasons: list[str] | None,
    failed_checks: list[str] | None = None,
    *,
    pnl: float | None = None,
    sharpe: float | None = None,
) -> bool:
    """Check if rejection reasons or failed simulation checks trigger field quarantine."""
    all_items = [
        str(r).upper() for r in (list(reasons or []) + list(failed_checks or []))
    ]

    # Selective quarantine policy (ADR 65 / Spec 65):
    # If candidate is ELITE or PROMISING (PnL >= $500k or Sharpe >= 1.00),
    # do NOT trigger quarantine if the failures are technical concentration / sub-universe issues.
    cand_pnl = float(pnl or 0.0) if pnl is not None else 0.0
    cand_sharpe = float(sharpe or 0.0) if sharpe is not None else 0.0
    is_elite_or_promising = (cand_pnl >= 500000.0) or (cand_sharpe >= 1.00)

    if is_elite_or_promising:
        fatal_terms = (
            "ZERO_DIVISION",
            "DIV_BY_ZERO",
            "DIVISION_BY_ZERO",
            "DIVIDE_BY_ZERO",
            "NAN",
            "NAN_VALUES",
            "NAN_HANDLING",
            "MATH_ERROR",
        )
        has_fatal_math_error = any(
            term in item for item in all_items for term in fatal_terms
        )
        if not has_fatal_math_error:
            # Technical concentration / sub-universe issues only -> exempt from quarantine
            return False
        return True

    trigger_terms = (
        "CONCENTRATED_WEIGHT",
        "WEIGHT_CONCENTRATION",
        "ZERO_DIVISION",
        "DIV_BY_ZERO",
        "DIVISION_BY_ZERO",
        "DIVIDE_BY_ZERO",
        "NAN",
        "NAN_VALUES",
        "NAN_HANDLING",
        "MATH_ERROR",
    )
    return any(term in item for item in all_items for term in trigger_terms)


def extract_quarantine_culprits(
    expression: str | None = None,
    fault_culprit: str | None = None,
    reasons: list[str] | None = None,
    failed_checks: list[str] | None = None,
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Extract culprit dataset field names to quarantine upon concentration or sparsity failure."""
    culprits: list[str] = []
    catalog_non_data = _non_data_identifiers(catalog)

    # 1. Direct fault_culprit from diagnostic report
    if fault_culprit:
        clean_c = str(fault_culprit).strip()
        tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", clean_c)
        for t in tokens:
            if t.lower() not in catalog_non_data and not t.isdigit():
                if t not in culprits:
                    culprits.append(t)

    # 2. From candidate expression
    if expression:
        tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", expression)
        field_tokens = [
            t for t in tokens if t.lower() not in catalog_non_data and not t.isdigit()
        ]

        for f in field_tokens:
            if f not in culprits:
                culprits.append(f)

    return culprits
