"""Shared helpers for the alpha split modules."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models_core import StrictModel
from brain_research.llm_contracts.refinement import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)

logger = logging.getLogger(__name__)


# Time-series operators that require matrix (not event) inputs
TS_OPERATORS: frozenset[str] = frozenset(
    {
        "ts_delay",
        "ts_rank",
        "ts_decay_linear",
        "ts_mean",
        "ts_delta",
        "ts_std_dev",
        "ts_sum",
        "ts_min",
        "ts_max",
        "ts_zscore",
        "ts_regression",
        "ts_corr",
        "ts_covariance",
        "ts_skewness",
        "ts_kurtosis",
        "ts_arg_max",
        "ts_arg_min",
        "ts_product",
        "ts_moment",
        "ts_count_nans",
        "ts_entropy",
        "ts_ir",
        "ts_returns",
        "ts_av_diff",
        "ts_hump",
        "ts_percentile",
        "ts_quantile_indicator",
        "ts_steps",
    }
)


# Operators that can convert event-type series into continuous matrix series
EVENT_CONVERTER_OPERATORS: frozenset[str] = frozenset(
    {
        "ts_backfill",
        "days_from_last_change",
        "group_backfill",
    }
)


# Allowlist of canonical group/classification fields in FASTEXPR
GROUP_FIELDS_ALLOWLIST: frozenset[str] = frozenset(GROUP_FIELDS)


# Cross-sectional group operators requiring a valid group classification field
GROUP_OPERATORS: frozenset[str] = frozenset(
    {
        "group_rank",
        "group_zscore",
        "group_neutralize",
        "group_mean",
        "group_sum",
        "group_scale",
        "group_std_dev",
        "group_max",
        "group_min",
        "group_median",
        "group_count",
        "group_percentage",
        "group_backfill",
        "group_vector_neutralize",
    }
)


# Live WQ field metadata identifies classifications with ``data_type=group``
# but often omits a unit string.  Keep the positional contract explicit so a
# Group field cannot leak into numeric or logical inputs.
GROUP_ARGUMENT_POSITIONS: dict[str, frozenset[int]] = {
    **{operator: frozenset({1}) for operator in GROUP_OPERATORS},
    "group_mean": frozenset({2}),
    "densify": frozenset({0}),
}


class ExpressionValidationError(StrictModel):
    """Structured, actionable reason for rejecting an expression."""

    field: str | None = None
    operator: str | None = None
    rule_code: str
    message: str
    remediation: str


class _SemanticValidationError(ValueError):
    def __init__(self, detail: ExpressionValidationError) -> None:
        super().__init__(detail.message)
        self.detail = detail


def _numeric_literal(value: str) -> float | None:
    """Return a numeric value without raising for non-string parser operands."""
    if not isinstance(value, str):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _single_field(value: str) -> str | None:
    """Return a bare field token, or None for composed/non-string values."""
    if not isinstance(value, str):
        return None
    return value if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", value) else None


def _semantic_failure(
    *,
    rule_code: str,
    message: str,
    remediation: str,
    field: str | None = None,
    operator: str | None = None,
) -> _SemanticValidationError:
    return _SemanticValidationError(
        ExpressionValidationError(
            field=field,
            operator=operator,
            rule_code=rule_code,
            message=message,
            remediation=remediation,
        )
    )


@dataclass(frozen=True)
class _Parsed:
    text: str
    unit: str | None
    is_event: bool = False


UNIT_DIMENSIONLESS = "dimensionless"
