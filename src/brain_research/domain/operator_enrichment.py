"""Operator enrichment helpers split from catalog."""

from __future__ import annotations

import logging
from typing import Any

from brain_research.domain.alpha_default_catalog import (
    CatalogOperator,
)
from brain_research.domain.catalog_operators import BRAIN_OPERATORS_CATALOG

logger = logging.getLogger(__name__)


_KNOWN_OPERATORS_MAP: dict[str, dict[str, Any]] = {
    str(op["name"]).strip().lower(): op
    for op in BRAIN_OPERATORS_CATALOG
    if isinstance(op, dict) and "name" in op
}


_OUTPUT_UNIT_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Group", ("bucket", "densify")),
    (
        "dimensionless",
        (
            "rank",
            "group_rank",
            "group_zscore",
            "group_scale",
            "ts_rank",
            "ts_zscore",
            "ts_skewness",
            "ts_kurtosis",
            "ts_corr",
            "quantile",
            "ts_quantile",
            "scale",
            "normalize",
            "winsorize",
            "and",
            "or",
            "not",
            "equal",
            "not_equal",
            "greater",
            "greater_equal",
            "less",
            "less_equal",
            "is_nan",
        ),
    ),
    (
        "propagate",
        (
            "group_neutralize",
            "group_backfill",
            "group_mean",
            "ts_mean",
            "ts_std_dev",
            "ts_delta",
            "ts_delay",
            "ts_decay_linear",
            "ts_decay_exp_window",
            "ts_min",
            "ts_max",
            "ts_backfill",
            "ts_av_diff",
            "ts_sum",
            "ts_product",
            "abs",
            "sign",
            "max",
            "min",
        ),
    ),
)


# Unit semantics for operators whose catalog entry carries no ``output_unit``.
_OUTPUT_UNIT_BY_OPERATOR: dict[str, str] = {
    name: unit for unit, names in reversed(_OUTPUT_UNIT_GROUPS) for name in names
}


def enrich_catalog_operator(op: CatalogOperator) -> CatalogOperator:
    """Enrich CatalogOperator with canonical BRAIN_OPERATORS_CATALOG metadata if incomplete."""
    known = _KNOWN_OPERATORS_MAP.get(op.name.lower())
    if not known:
        if op.name.lower() in ("winsorize", "scale"):
            op_lower = op.name.lower()
            return op.model_copy(
                update={
                    "min_args": 1,
                    "max_args": 1,
                    "signature": f"{op_lower}(x)",
                    "definition": f"{op_lower}(x)",
                }
            )
        return op
    is_default_arity = op.min_args == 0 and op.max_args == 16
    min_args = (
        known["min_args"] if is_default_arity and "min_args" in known else op.min_args
    )
    max_args = (
        known.get("max_args", min_args)
        if is_default_arity and "max_args" in known
        else op.max_args
    )
    if op.name.lower() in ("winsorize", "scale"):
        min_args = 1
        max_args = 1
    category = (
        op.category
        if (op.category and op.category.strip() and op.category != "unknown")
        else known.get("category", op.category)
    )
    description = (
        op.description
        if (op.description and op.description.strip())
        else known.get("description", op.description)
    )
    signature = (
        op.signature
        if (op.signature and op.signature.strip())
        else known.get("signature", op.signature)
    )
    definition = (
        op.definition
        if (op.definition and op.definition.strip())
        else (known.get("definition") or known.get("signature") or op.definition)
    )
    if op.name.lower() in ("winsorize", "scale"):
        op_lower = op.name.lower()
        signature = f"{op_lower}(x)"
        definition = f"{op_lower}(x)"
    example = (
        op.example
        if (op.example and op.example.strip())
        else known.get("example", op.example)
    )
    output_unit = (
        op.output_unit
        or known.get("output_unit")
        or _OUTPUT_UNIT_BY_OPERATOR.get(op.name.lower())
    )
    return op.model_copy(
        update={
            "min_args": min_args,
            "max_args": max_args,
            "category": category,
            "description": description,
            "signature": signature,
            "definition": definition,
            "example": example,
            "output_unit": output_unit,
        }
    )
