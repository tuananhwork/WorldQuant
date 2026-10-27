"""Common quarantine: is_quarantine_trigger_failure, extract_quarantine_culprits."""

from __future__ import annotations

import logging
import re

from brain_research.domain.alpha_default_catalog import BrainCatalog

logger = logging.getLogger(__name__)


_KNOWN_NON_DATA_IDENTIFIERS: frozenset[str] = frozenset(
    {
        # Price, volume, fundamental basics & grouping identifiers
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "cap",
        "sharesout",
        "subindustry",
        "industry",
        "sector",
        "exchange",
        "market",
        "country",
        "sub_universe",
        # Basic math and transformation operators
        "abs",
        "add",
        "subtract",
        "multiply",
        "divide",
        "log",
        "sign",
        "signed_power",
        "sqrt",
        "power",
        "max",
        "min",
        "densify",
        "pasteurize",
        "purify",
        "truncate",
        "winsorize",
        "quantile",
        "bucket",
        "trade_when",
        "scale",
        "normalize",
        "rank",
        "zscore",
        # Logical & comparison operators
        "if_else",
        "and",
        "or",
        "not",
        "equal",
        "not_equal",
        "greater",
        "less",
        "greater_equal",
        "less_equal",
        "true",
        "false",
        "nan",
        # Time-series operators
        "ts_rank",
        "ts_zscore",
        "ts_mean",
        "ts_std_dev",
        "ts_sum",
        "ts_decay_linear",
        "ts_decay_exp_window",
        "ts_delta",
        "ts_delay",
        "ts_min",
        "ts_max",
        "ts_median",
        "ts_quantile",
        "ts_backfill",
        "ts_regression",
        "ts_corr",
        "ts_cov",
        "ts_covariance",
        "ts_correlation",
        "ts_av_diff",
        "ts_product",
        "ts_skewness",
        "ts_kurtosis",
        "ts_moment",
        "ts_scale",
        "ts_arg_min",
        "ts_arg_max",
        # Group operators
        "group_neutralize",
        "group_rank",
        "group_zscore",
        "group_scale",
        "group_sum",
        "group_mean",
        "group_median",
        "group_std_dev",
        "group_backfill",
        "group_max",
        "group_min",
        "group_count",
    }
)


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
    catalog_non_data = set(_KNOWN_NON_DATA_IDENTIFIERS)
    if catalog is not None and hasattr(catalog, "operators"):
        for op in catalog.operators or []:
            if hasattr(op, "name") and op.name:
                catalog_non_data.add(str(op.name).strip().lower())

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

        # Suspect fields: _derivative, _diff, _change, revision_rank, sparse
        suspects = [
            t
            for t in field_tokens
            if any(
                pat in t.lower()
                for pat in (
                    "_derivative",
                    "_diff",
                    "_change",
                    "revision_rank",
                    "sparse",
                )
            )
        ]
        if suspects:
            for s in suspects:
                if s not in culprits:
                    culprits.append(s)
        else:
            for f in field_tokens:
                if f not in culprits:
                    culprits.append(f)

    return culprits
