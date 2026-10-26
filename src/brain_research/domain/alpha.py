"""Catalog-bound alpha expression contracts and deterministic compilation."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import Field, model_validator
from typing_extensions import Self

from brain_research.domain.expression_limits import (
    FITNESS_TURNOVER_FLOOR,
    NUMERIC_LITERAL_BOUND,
)
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    StrictModel,
)
from brain_research.domain.models import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)

logger = logging.getLogger(__name__)


class CatalogField(StrictModel):
    """A field exposed by the account's current BRAIN data catalog."""

    name: str = Field(min_length=1, max_length=128)
    category: str = Field(min_length=1, max_length=128)
    description: str = ""
    data_type: str = "unknown"
    recommended_operators: list[str] = Field(default_factory=list)
    # Optional rich metadata supplied by live catalogs. Legacy/custom catalogs may omit it.
    field_role: str | None = None
    nature: str | None = None
    update_frequency: str | None = None
    handling_hint: str | None = None
    supported_horizons: list[int] = Field(default_factory=list)
    horizons: list[int] = Field(default_factory=list)
    min_delay: int | None = Field(default=None, ge=0)
    max_delay: int | None = Field(default=None, ge=0)
    is_event: bool | None = None
    event_status: str | None = None
    denominator_safe: bool | None = None
    field_name: str | None = None
    unit: str | None = None
    # Hierarchical scope and dataset attributes (Decision 36)
    dataset_id: str | None = None
    subcategory: str | None = None
    region: str | None = None
    universe: str | None = None
    delay: int | None = Field(default=None, ge=0)
    coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    date_coverage: float | None = Field(default=None, ge=0.0, le=1.0)
    scope: list[str] = Field(default_factory=list)
    metadata_status: str = "unknown"
    is_licensed: bool = True

    @model_validator(mode="after")
    def _sync_field_name(self) -> Self:
        if not self.field_name:
            self.field_name = self.name
        if not self.supported_horizons and self.horizons:
            self.supported_horizons = list(self.horizons)
        if self.is_event is None and self.event_status is not None:
            self.is_event = str(self.event_status).lower() in {
                "event",
                "event_type",
                "event-type",
                "true",
            }
        return self

    @model_validator(mode="before")
    @classmethod
    def _normalize_scope(cls, data: Any) -> Any:
        if isinstance(data, dict) and isinstance(data.get("scope"), str):
            data = dict(data)
            data["scope"] = [
                item.strip() for item in data["scope"].split(",") if item.strip()
            ]
        return data


class CatalogOperator(StrictModel):
    """An operator and its supported positional argument count and rich metadata."""

    name: str = Field(min_length=1, max_length=128)
    min_args: int = Field(default=0, ge=0, le=16)
    max_args: int = Field(default=16, ge=0, le=16)
    # Rich metadata from WorldQuant BRAIN /operators API
    category: str | None = None
    scope: list[str] = Field(default_factory=list)
    definition: str | None = None
    description: str | None = None
    documentation: str | None = None
    level: str | None = None
    input_units: list[str] = Field(default_factory=list)
    output_unit: str | None = None
    signature: str | None = None
    example: str | None = None
    supports_event_inputs: bool | None = None
    supports_events: bool | None = None
    supported_horizons: list[int] = Field(default_factory=list)
    lookback_min: int | None = Field(default=None, ge=1)
    lookback_max: int | None = Field(default=None, ge=1)
    metadata_status: str = "authoritative"

    @model_validator(mode="before")
    @classmethod
    def _normalize_operator_payload(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Normalize scope: e.g. "REGULAR" -> ["REGULAR"]
            scope = data.get("scope")
            if isinstance(scope, str):
                data["scope"] = [scope.strip()]
            elif isinstance(scope, list):
                data["scope"] = [str(s).strip() for s in scope if str(s).strip()]

            # Normalize documentation: if dict or list, serialize to str
            doc = data.get("documentation")
            if doc is not None and not isinstance(doc, str):
                try:
                    data["documentation"] = json.dumps(doc)
                except Exception:
                    data["documentation"] = str(doc)

            # Sync signature and definition
            sig = data.get("signature")
            defn = data.get("definition")
            if sig and not defn:
                data["definition"] = sig
            elif defn and not sig:
                data["signature"] = defn
            if (
                data.get("supports_event_inputs") is None
                and data.get("supports_events") is not None
            ):
                data["supports_event_inputs"] = data["supports_events"]
        return data


class OperatorsSnapshot(StrictModel):
    """Local snapshot container for WorldQuant BRAIN operators catalog."""

    source: str = "worldquant_brain_api"
    endpoint: str = "/operators"
    fetched_at: str
    record_count: int = Field(ge=0)
    sha256: str
    operators: list[CatalogOperator]


class BrainCatalog(StrictModel):
    """Versioned allowlist used by the static expression validator."""

    catalog_version: str = Field(min_length=1, max_length=128)
    fields: list[CatalogField] = Field(min_length=1)
    operators: list[CatalogOperator] = Field(min_length=1)
    settings: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def _enrich_snapshot_operators(cls, data: Any) -> Any:
        if isinstance(data, dict):
            raw_ops = data.get("operators")
            if isinstance(raw_ops, list):
                from brain_research.adapters.direct_api import enrich_catalog_operator

                enriched: list[Any] = []
                for op in raw_ops:
                    if isinstance(op, dict):
                        op_obj = CatalogOperator.model_validate(op)
                        if op_obj.min_args == 0 and op_obj.max_args == 16:
                            enriched.append(enrich_catalog_operator(op_obj))
                        else:
                            enriched.append(op_obj)
                    elif isinstance(op, CatalogOperator):
                        if op.min_args == 0 and op.max_args == 16:
                            enriched.append(enrich_catalog_operator(op))
                        else:
                            enriched.append(op)
                    else:
                        enriched.append(op)
                data["operators"] = enriched
        return data

    @property
    def field_names(self) -> set[str]:
        return {field.name for field in self.fields}

    @property
    def operator_map(self) -> dict[str, CatalogOperator]:
        return {operator.name: operator for operator in self.operators}

    @property
    def field_map(self) -> dict[str, CatalogField]:
        return {field.name: field for field in self.fields}

    @property
    def grouping_fields(self) -> list[str]:
        """Return names of valid categorical or group fields in the catalog."""
        canonical_order = [
            "subindustry",
            "industry",
            "sector",
            "market",
            "exchange",
            "country",
            "currency",
        ]
        discovered: list[str] = []
        for field in self.fields:
            name_low = field.name.lower()
            cat = str(getattr(field, "category", "") or "").upper()
            dtype = str(getattr(field, "data_type", "") or "").lower()
            role = str(getattr(field, "field_role", "") or "").lower()
            if (
                dtype in {"group", "classification"}
                or cat in {"CLASSIFICATION", "GROUP"}
                or role in {"group", "classification"}
                or name_low in canonical_order
            ):
                if field.name not in discovered:
                    discovered.append(field.name)

        def _sort_key(name: str) -> tuple[int, str]:
            n_low = name.lower()
            if n_low in canonical_order:
                return (canonical_order.index(n_low), name)
            return (10, name)

        return sorted(discovered, key=_sort_key)

    @property
    def curated_grouping_fields(self) -> list[str]:
        """Return clean canonical grouping fields for LLM prompts without pv13_* bloat."""
        curated = [
            name
            for name in self.grouping_fields
            if not name.lower().startswith("pv13_")
        ]
        return curated[:8] or ["subindustry", "industry", "sector"]

    def get_subset(self, topic: str | None = None, limit: int = 50) -> list[str]:
        """Return subset of available field names matching topic cluster up to limit."""
        from brain_research.domain.catalog_data import get_catalog_subset

        subset = get_catalog_subset(topic=topic, limit=limit)
        available = self.field_names
        return [f for f in subset if f in available]


# Fields that are event-type and cannot be used inside time-series operators
EVENT_TYPE_FIELDS: frozenset[str] = frozenset(
    {
        "previous_close_price",
        "current_to_average_volume_ratio",
        "pre_market_price",
        "post_market_price",
        "auction_imbalance",
        "auction_volume",
        "bid_ask_spread",
    }
)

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


def _is_numeric_expression(value: str) -> bool:
    """Return whether a parsed operand is composed only of numeric arithmetic."""
    if not value:
        return False
    compact = value.replace(" ", "")
    return bool(
        re.fullmatch(
            r"[+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[+\-*/][+\-]?(?:\d+(?:\.\d*)?|\.\d+))*",
            compact,
        )
    )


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


class ExpressionValidation(StrictModel):
    """Static validation report that can be safely persisted in audit state."""

    valid: bool
    normalized_expression: str
    errors: list[str] = Field(default_factory=list)
    error_details: list[ExpressionValidationError] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    referenced_fields: list[str] = Field(default_factory=list)
    referenced_operators: list[str] = Field(default_factory=list)
    operator_depth: int = 0
    rank_nesting_count: int = 0
    unit: str | None = None

    @property
    def depth(self) -> int:
        return self.operator_depth


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str


@dataclass(frozen=True)
class _Parsed:
    text: str
    unit: str | None
    is_event: bool = False


UNIT_DIMENSIONLESS = "dimensionless"


class _ExpressionValidator:
    """Method-object form of `_validate_cached`: locals become attributes, phases become methods."""

    def __init__(
        self,
        catalog_version: str,
        field_names_frozen: frozenset[str],
        field_metadata: tuple[tuple[Any, ...], ...],
        operators_frozen: tuple[tuple[str, int, int, tuple[str, ...], str | None], ...],
        expression: str,
        max_depth: int,
        max_rank_nesting: int,
    ) -> None:
        self.catalog_version = catalog_version
        self.field_names_frozen = field_names_frozen
        self.field_metadata = field_metadata
        self.operators_frozen = operators_frozen
        self.expression = expression
        self.max_depth = max_depth
        self.max_rank_nesting = max_rank_nesting

    def run(self) -> ExpressionValidation:
        self.normalized = " ".join(self.expression.strip().split())
        self.canonical: _Parsed = _Parsed(self.normalized, None)
        self.errors: list[str] = []
        self.error_details: list[ExpressionValidationError] = []
        self.fields: list[str] = []
        self.operators: list[str] = []
        self.metadata = {item[0]: item[1:] for item in self.field_metadata}
        self.max_observed_depth = 0
        self.rank_nesting_count = 0
        self.operator_map = {
            op_name: (min_a, max_a, input_units, output_unit)
            for op_name, min_a, max_a, input_units, output_unit in self.operators_frozen
        }
        try:
            self.tokens = ExpressionCompiler._tokenize(self.normalized)
            self.position = 0

            self.canonical = self.parse_value()
            if self.position != len(self.tokens):
                raise ValueError(
                    f"unexpected token {self.tokens[self.position].value!r}"
                )
            if not self.fields and not self.operators:
                raise ValueError(
                    "expression must reference a catalog field or operator"
                )
        except _SemanticValidationError as exc:
            self.errors.append(str(exc))
            self.error_details.append(exc.detail)
        except ValueError as exc:
            self.errors.append(str(exc))
            self.error_details.append(
                ExpressionValidationError(
                    rule_code="SYNTAX_OR_CATALOG",
                    message=str(exc),
                    remediation="Use only catalog field/operator tokens and a valid FASTEXPR shape.",
                )
            )
        return ExpressionValidation(
            valid=not self.errors,
            normalized_expression=self.canonical.text
            if not self.errors
            else self.normalized,
            unit=self.canonical.unit if not self.errors else None,
            errors=self.errors,
            error_details=self.error_details,
            referenced_fields=sorted(set(self.fields)),
            referenced_operators=sorted(set(self.operators)),
            operator_depth=self.max_observed_depth,
            rank_nesting_count=self.rank_nesting_count,
        )

    def parse_primary(self, depth: int = 0, inside_ts: bool = False) -> _Parsed:
        if self.position >= len(self.tokens):
            raise ValueError("expected expression value")
        self.token = self.tokens[self.position]
        self.position += 1
        if self.token.value in {"+", "-"}:
            self.child = self.parse_primary(depth, inside_ts)
            return _Parsed(
                self.token.value + self.child.text,
                self.child.unit,
                is_event=self.child.is_event,
            )
        if self.token.kind == "string":
            return _Parsed(self.token.value, UNIT_DIMENSIONLESS, is_event=False)
        if self.token.kind == "bool":
            return _Parsed(self.token.value.lower(), UNIT_DIMENSIONLESS, is_event=False)
        if self.token.kind == "number":
            value = float(self.token.value)
            if not 0 <= value <= NUMERIC_LITERAL_BOUND:
                raise ValueError("numeric literal is outside the safe bound")
            return _Parsed(format(value, ".15g"), UNIT_DIMENSIONLESS, is_event=False)
        if self.token.kind != "name":
            raise ValueError(f"unexpected token {self.token.value!r}")
        if self.position < len(self.tokens) and self.tokens[self.position].value == "(":
            self.position += 1
            self.op_bounds = self.operator_map.get(self.token.value)
            if self.op_bounds is None:
                raise ValueError(f"operator is not in catalog: {self.token.value}")
            self.min_args, self.max_args, input_units, output_unit = self.op_bounds
            self.operators.append(self.token.value)
            self.new_depth = depth + 1
            if self.new_depth > self.max_observed_depth:
                self.max_observed_depth = self.new_depth
            if self.new_depth > self.max_depth:
                raise ValueError(
                    f"expression depth {self.new_depth} exceeds limit {self.max_depth}"
                )
            self.is_ts_op = self.token.value in TS_OPERATORS
            self.child_inside_ts = inside_ts or self.is_ts_op
            if self.token.value == "rank":
                self.rank_nesting_count += 1
                if self.rank_nesting_count > self.max_rank_nesting:
                    raise ValueError(
                        f"rank nesting count {self.rank_nesting_count} "
                        f"exceeds limit {self.max_rank_nesting}; "
                        f"deep rank stacking dilutes signal"
                    )
            self.count = 0
            self.arguments: list[_Parsed] = []
            if (
                self.position < len(self.tokens)
                and self.tokens[self.position].value == ")"
            ):
                self.position += 1
            else:
                while True:
                    # Group classifiers are not time-series signal inputs;
                    # keep their second argument outside the TS boundary.
                    self.argument_inside_ts = self.child_inside_ts and not (
                        self.token.value.startswith("group_") and self.count == 1
                    )
                    self.arguments.append(
                        self.parse_value(self.new_depth, self.argument_inside_ts)
                    )
                    self.count += 1
                    if self.position >= len(self.tokens):
                        raise ValueError("unclosed operator call")
                    if self.tokens[self.position].value == ")":
                        self.position += 1
                        break
                    if self.tokens[self.position].value != ",":
                        raise ValueError("operator arguments must be comma separated")
                    self.position += 1
            if not self.min_args <= self.count <= self.max_args:
                self.remediation = (
                    f"Rewrite '{self.token.value}' with exactly {self.min_args} positional argument: {self.token.value}(x). "
                    "For custom clipping bounds, use 'clip(x, low, high)'."
                    if self.token.value == "winsorize"
                    else f"Operator '{self.token.value}' on WorldQuant Brain Direct API strictly expects {self.min_args} argument(s), but received {self.count}. Provide exactly {self.min_args} argument(s) for '{self.token.value}'."
                    if self.min_args == self.max_args
                    else f"Check operator signature for '{self.token.value}' and provide between {self.min_args} and {self.max_args} arguments."
                )
                raise _semantic_failure(
                    operator=self.token.value,
                    rule_code="ARITY_MISMATCH",
                    message=f"ARITY_MISMATCH: Operator '{self.token.value}' on WorldQuant Brain Direct API strictly expects {self.min_args} argument(s), but received {self.count}."
                    if self.min_args == self.max_args
                    else f"ARITY_MISMATCH: Operator '{self.token.value}' expects {self.min_args}..{self.max_args} arguments, but received {self.count}.",
                    remediation=self.remediation,
                )

            self.group_positions = {
                index
                for index, argument in enumerate(self.arguments)
                if argument.unit == "Group"
            }
            self.is_catalog_group_op = (
                self.token.value in GROUP_OPERATORS
                or self.token.value.startswith("group_")
                or self.token.value.startswith("custom_group")
                or "neutralize" in self.token.value
            )
            self.allowed_g_positions = GROUP_ARGUMENT_POSITIONS.get(
                self.token.value,
                frozenset({1}) if self.is_catalog_group_op else frozenset(),
            )
            self.invalid_group_positions = (
                self.group_positions - self.allowed_g_positions
            )
            if self.invalid_group_positions:
                self.position_label = ", ".join(
                    str(index + 1) for index in sorted(self.invalid_group_positions)
                )
                raise _semantic_failure(
                    operator=self.token.value,
                    rule_code="SEMANTIC_GROUP_UNIT_INCOMPATIBLE",
                    message=(
                        f"Operator '{self.token.value}' cannot use a Group input "
                        f"at argument position {self.position_label}; Group fields "
                        "are only valid in an operator's grouping slot."
                    ),
                    remediation=(
                        "Use a matrix field for numeric/logical inputs, or pass "
                        "the Group field only as the grouping argument of a "
                        "group operator."
                    ),
                )

            # A scalar floor/ceiling applied to a normalized signal is
            # syntactically valid but economically degenerate.  In live
            # traces this pattern appeared as max(signal, 20), pinning
            # z-scores to a constant and producing zero turnover,
            # concentrated weights, and missing metrics.  Reject the
            # topology before it consumes a remote simulation budget.
            if self.token.value in {"max", "min"} and len(self.arguments) == 2:
                self.numeric_args = [
                    (idx, _numeric_literal(arg.text))
                    for idx, arg in enumerate(self.arguments)
                ]
                self.literal_args = [
                    (idx, value)
                    for idx, value in self.numeric_args
                    if value is not None
                ]
                if len(self.literal_args) == 1:
                    self.literal_idx, self.literal_value = self.literal_args[0]
                    self.signal_text = self.arguments[1 - self.literal_idx].text
                    self.signal_ops = set(
                        re.findall(r"[A-Za-z_][A-Za-z0-9_]*", self.signal_text)
                    )
                    self.normalized_ops = {
                        "rank",
                        "group_rank",
                        "zscore",
                        "group_zscore",
                        "ts_rank",
                        "ts_zscore",
                        "quantile",
                        "ts_quantile",
                        "normalize",
                    }
                    if (
                        self.literal_value is not None
                        and (
                            (self.token.value == "max" and self.literal_value >= 3)
                            or (self.token.value == "min" and self.literal_value <= -3)
                        )
                        and self.signal_ops & self.normalized_ops
                    ):
                        raise _semantic_failure(
                            operator=self.token.value,
                            rule_code="SEMANTIC_SCALAR_CLAMP_NORMALIZED_SIGNAL",
                            message=(
                                f"Operator '{self.token.value}' applies scalar {self.literal_value:g} "
                                "to a normalized signal and can collapse cross-sectional variance."
                            ),
                            remediation=(
                                "Use a catalog-supported time-series operator such as ts_max, "
                                "ts_mean, or a decay operator with a positive lookback instead "
                                "of a scalar clamp."
                            ),
                        )

            self.is_event_converter = self.token.value in EVENT_CONVERTER_OPERATORS
            if not self.is_event_converter:
                for arg in self.arguments:
                    if arg.is_event:
                        raise _semantic_failure(
                            field=_single_field(arg.text),
                            operator=self.token.value,
                            rule_code="SEMANTIC_EVENT_TYPE_INCOMPATIBLE",
                            message=(
                                f"Operator '{self.token.value}' does not support event inputs. "
                                f"Input '{arg.text}' resolves to EVENT data type."
                            ),
                            remediation=(
                                "Use 'ts_backfill(event_field, lookback)' or "
                                "'days_from_last_change(event_field)' to convert event data "
                                "to a regular matrix series before passing to this operator."
                            ),
                        )

            if self.token.value in {"add", "subtract"} and len(self.arguments) == 2:
                self.arg1, self.arg2 = self.arguments[0], self.arguments[1]
                self.u1, self.u2 = self.arg1.unit, self.arg2.unit
                self.is_lit1 = (
                    _numeric_literal(self.arg1.text) is not None
                    or self.arg1.unit == UNIT_DIMENSIONLESS
                )
                self.is_lit2 = (
                    _numeric_literal(self.arg2.text) is not None
                    or self.arg2.unit == UNIT_DIMENSIONLESS
                )

                if self.is_lit1 ^ self.is_lit2:
                    # Combining matrix with numeric scalar preserves matrix unit
                    pass
                # When both operands have explicit non-literal units, they must match
                elif (
                    not self.is_lit1
                    and not self.is_lit2
                    and self.u1 is not None
                    and self.u2 is not None
                ):
                    if self.u1 != self.u2:
                        raise _semantic_failure(
                            operator=self.token.value,
                            rule_code="UNIT_INCOMPATIBLE",
                            message=f"operator '{self.token.value}' cannot combine conflicting operand units: {self.u1!r} and {self.u2!r}",
                            remediation="Use operands with compatible authoritative units.",
                        )

            if self.token.value == "divide" and len(self.arguments) == 2:
                self.denom_val = _numeric_literal(self.arguments[1].text)
                if self.denom_val == 0.0:
                    raise _semantic_failure(
                        operator="divide",
                        rule_code="STATIC_DIVISION_BY_ZERO",
                        message="Static division by zero detected in 'divide' operator: denominator is literal 0.",
                        remediation="Ensure denominator is a non-zero quantity or add a positive guard.",
                    )

            if self.token.value == "densify":
                if len(self.arguments) != 1:
                    raise _semantic_failure(
                        operator="densify",
                        rule_code="ARITY_MISMATCH",
                        message="operator 'densify' requires exactly 1 group operand",
                        remediation="Use densify(group) where group is a categorical classification field.",
                    )
                arg = self.arguments[0]
                self.arg_field = _single_field(arg.text)
                if self.arg_field is not None:
                    self.field_meta = self.metadata.get(
                        self.arg_field,
                        ("unknown", (), None, None, None, None, None),
                    )
                    self.field_type = str(self.field_meta[0] or "").strip().lower()
                    self.field_unit = str(self.field_meta[6] or "").strip().lower()
                    self.is_group_field = (
                        self.field_type in {"group", "classification"}
                        or "group" in self.field_unit
                        or self.arg_field in GROUP_FIELDS
                    )
                    if not self.is_group_field:
                        raise _semantic_failure(
                            field=self.arg_field,
                            operator="densify",
                            rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                            message=(
                                f"SEMANTIC_DENSIFY_UNIT_MISMATCH: operator 'densify' requires a Group unit (e.g. subindustry, sector, exchange), "
                                f"but found continuous/matrix input '{self.arg_field}' (type={self.field_type}, unit={self.field_unit})"
                            ),
                            remediation=(
                                f"Use 'ts_backfill({self.arg_field}, 250)' or 'group_backfill({self.arg_field}, subindustry)' "
                                f"for matrix backfilling, or pass a group field like 'densify(subindustry)'."
                            ),
                        )
                else:
                    self.arg_unit = str(arg.unit or "").strip().lower()
                    if "group" not in self.arg_unit:
                        raise _semantic_failure(
                            operator="densify",
                            rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                            message=(
                                f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit (e.g. subindustry, sector, exchange), "
                                f"but found continuous/matrix input '{arg.text}'"
                            ),
                            remediation="Use 'ts_backfill(x, lookback)' or 'group_backfill(x, group)' for matrix backfilling, or pass a group field like 'densify(subindustry)'.",
                        )

            self.result_unit = output_unit
            if self.token.value == "bucket":
                self.result_unit = "Group"
            elif self.result_unit == "propagate" and self.arguments:
                self.result_unit = self.arguments[0].unit

            # Multiplicative and ratio unit inference for dimensionless quantities
            if self.token.value in {
                "rank",
                "group_rank",
                "zscore",
                "group_zscore",
                "ts_rank",
                "ts_zscore",
                "quantile",
                "normalize",
                "winsorize",
            }:
                if self.arguments and self.arguments[0].unit == UNIT_DIMENSIONLESS:
                    self.result_unit = UNIT_DIMENSIONLESS
            elif self.token.value == "divide" and len(self.arguments) == 2:
                if (
                    self.arguments[0].unit is not None
                    and self.arguments[0].unit == self.arguments[1].unit
                ):
                    self.result_unit = UNIT_DIMENSIONLESS
            elif self.token.value == "multiply" and len(self.arguments) == 2:
                if (
                    self.arguments[0].unit == UNIT_DIMENSIONLESS
                    and self.arguments[1].unit == UNIT_DIMENSIONLESS
                ):
                    self.result_unit = UNIT_DIMENSIONLESS

            if self.token.value in {"add", "subtract"} and len(self.arguments) == 2:
                self.is_lit1 = (
                    _numeric_literal(self.arguments[0].text) is not None
                    or self.arguments[0].unit == UNIT_DIMENSIONLESS
                )
                self.is_lit2 = (
                    _numeric_literal(self.arguments[1].text) is not None
                    or self.arguments[1].unit == UNIT_DIMENSIONLESS
                )
                if self.is_lit1 and not self.is_lit2:
                    self.result_unit = self.arguments[1].unit
                elif self.is_lit2 and not self.is_lit1:
                    self.result_unit = self.arguments[0].unit
                elif self.arguments[0].unit:
                    self.result_unit = self.arguments[0].unit
                elif self.arguments[1].unit:
                    self.result_unit = self.arguments[1].unit
            self.parsed_result = _Parsed(
                f"{self.token.value}({','.join(argument.text for argument in self.arguments)})",
                self.result_unit,
                is_event=False,
            )

            # Strict bucket signature validation:
            # bucket converts a continuous variable into discrete buckets: bucket(x, buckets=5), bucket(x, "0, 1, 0.1"),
            # or bucket(x, buckets, is_closed, is_right) where 3rd and 4th args are booleans.
            if self.token.value == "bucket":
                if len(self.arguments) > 4:
                    raise _semantic_failure(
                        operator="bucket",
                        rule_code="SEMANTIC_BUCKET_SIGNATURE_MISMATCH",
                        message=(
                            f"Operator 'bucket' converts a continuous variable into discrete buckets "
                            f"(e.g. bucket(rank(x), 5) or bucket(rank(x), range='0,1,0.1')); "
                            f"received {len(self.arguments)} arguments. For conditional branching, use "
                            f"if_else(condition, true_val, false_val)."
                        ),
                        remediation="Use bucket(rank(x), 5) or replace with if_else(condition, true_val, false_val).",
                    )
                if len(self.arguments) == 2:
                    self.arg1_text = self.arguments[1].text.strip()
                    self.is_num = _numeric_literal(self.arg1_text) is not None
                    self.is_str = self.arg1_text.startswith(
                        '"'
                    ) and self.arg1_text.endswith('"')
                    if not self.is_num and not self.is_str:
                        raise _semantic_failure(
                            operator="bucket",
                            rule_code="SEMANTIC_BUCKET_BOUNDARY_TYPE",
                            message=(
                                "Operator 'bucket' requires a numeric bucket count or range string "
                                f"as its second argument, but received '{self.arguments[1].text}'."
                            ),
                            remediation=(
                                'Use a numeric literal such as bucket(rank(x), 5), a range string such as bucket(rank(x), "0, 1, 0.1"), '
                                "or use if_else for conditional branching."
                            ),
                        )
                elif len(self.arguments) in (3, 4):
                    self.arg1_text = self.arguments[1].text.strip()
                    self.is_num = _numeric_literal(self.arg1_text) is not None
                    self.is_str = self.arg1_text.startswith(
                        '"'
                    ) and self.arg1_text.endswith('"')
                    self.arg2_bool = self.arguments[2].text.strip().lower() in {
                        "true",
                        "false",
                    }
                    self.arg3_bool = len(self.arguments) == 3 or self.arguments[
                        3
                    ].text.strip().lower() in {"true", "false"}
                    if (
                        not (self.is_num or self.is_str)
                        or not self.arg2_bool
                        or not self.arg3_bool
                    ):
                        raise _semantic_failure(
                            operator="bucket",
                            rule_code="SEMANTIC_BUCKET_SIGNATURE_MISMATCH",
                            message=(
                                f"Operator 'bucket' converts a continuous variable into discrete buckets "
                                f"(e.g. bucket(rank(x), 5) or bucket(rank(x), range='0,1,0.1')); "
                                f"received {len(self.arguments)} arguments. For conditional branching, use "
                                f"if_else(condition, true_val, false_val)."
                            ),
                            remediation="Use bucket(rank(x), 5) or replace with if_else(condition, true_val, false_val).",
                        )

            # Strict grouping field validation:
            # group_* operators require a valid group classification field (subindustry, sector, industry, etc.)
            if self.token.value in GROUP_OPERATORS:
                self.grp_idx = 2 if self.token.value == "group_mean" else 1
                if self.grp_idx < len(self.arguments):
                    self.grp_arg = self.arguments[self.grp_idx]
                    self.grp_field = _single_field(self.grp_arg.text)
                    if self.grp_field is not None:
                        self.field_meta = self.metadata.get(
                            self.grp_field,
                            ("unknown", (), None, None, None, None, None),
                        )
                        self.field_type = str(self.field_meta[0] or "").strip().lower()
                        self.field_unit = str(self.field_meta[6] or "").strip().lower()
                        self.is_group = (
                            self.field_type in {"group", "classification"}
                            or "group" in self.field_unit
                            or self.grp_field in GROUP_FIELDS_ALLOWLIST
                        )
                        if not self.is_group:
                            raise _semantic_failure(
                                field=self.grp_field,
                                operator=self.token.value,
                                rule_code="SEMANTIC_INVALID_GROUPING_FIELD",
                                message=(
                                    f"Operator '{self.token.value}' expects a valid group classification field "
                                    f"(subindustry, industry, sector, market, exchange, country), "
                                    f"but received continuous/matrix field '{self.grp_field}'."
                                ),
                                remediation=f"Change group parameter in {self.token.value}(x, group) to a valid classification field (e.g. subindustry, sector, industry).",
                            )

            # Strict ts_regression parameter validation:
            if self.token.value == "ts_regression" and len(self.arguments) >= 5:
                self.num_rettype = _numeric_literal(self.arguments[4].text)
                if self.num_rettype is not None and int(self.num_rettype) not in {
                    0,
                    1,
                    2,
                }:
                    raise _semantic_failure(
                        operator="ts_regression",
                        rule_code="SEMANTIC_TS_REGRESSION_INVALID_RETTYPE",
                        message=f"ts_regression rettype parameter must be 0 (residual), 1 (beta), or 2 (alpha); got {self.arguments[4].text}.",
                        remediation="Set rettype to 0 for residual, 1 for beta, or 2 for alpha.",
                    )

            # Lookback / window / lag parameter validation:
            # Rolling windows and horizons must be strictly positive integers (> 0).
            if self.token.value == "ts_regression" and len(self.arguments) >= 4:
                self.lag_num = _numeric_literal(self.arguments[3].text)
                if self.lag_num is not None and self.lag_num < 0:
                    raise _semantic_failure(
                        operator="ts_regression",
                        rule_code="SEMANTIC_TS_REGRESSION_INVALID_LAG",
                        message=f"ts_regression lag parameter must be a non-negative integer (>= 0); got {self.arguments[3].text}.",
                        remediation="Set ts_regression lag parameter to a non-negative integer (e.g. 0, 1, or 5), or omit lag to use default.",
                    )
            self.lookback_arg_indices: list[int] = []
            if self.token.value in {
                "ts_regression",
                "ts_corr",
                "ts_covariance",
            }:
                self.lookback_arg_indices = [2]
            elif self.token.value in {
                "ts_backfill",
                "delay",
                "delta",
                "decay_linear",
                "jump_decay",
                "last_diff_value",
                "hump",
            }:
                self.lookback_arg_indices = [1]
            elif self.token.value == "group_backfill":
                self.lookback_arg_indices = [2]
            elif self.token.value in TS_OPERATORS:
                self.lookback_arg_indices = [1]

            for self.lb_idx in self.lookback_arg_indices:
                if self.lb_idx < len(self.arguments):
                    self.num_val = _numeric_literal(self.arguments[self.lb_idx].text)
                    if self.num_val is None:
                        raise _semantic_failure(
                            operator=self.token.value,
                            rule_code="LOOKBACK_MUST_BE_CONSTANT_SCALAR",
                            message=(
                                f"Operator '{self.token.value}' requires a constant scalar integer/numeric argument "
                                f"for lookback/threshold at argument {self.lb_idx + 1}, but received non-constant expression '{self.arguments[self.lb_idx].text}'."
                            ),
                            remediation=(
                                f"Pass a constant numeric literal (e.g. 10, 20, 60) as argument {self.lb_idx + 1} to '{self.token.value}'."
                            ),
                        )
                    if self.num_val <= 0:
                        self.val_display = (
                            int(self.num_val)
                            if self.num_val.is_integer()
                            else self.num_val
                        )
                        raise _semantic_failure(
                            operator=self.token.value,
                            rule_code="SEMANTIC_LOOKBACK_POSITIVE_REQUIRED",
                            message=(
                                f"Operator '{self.token.value}' requires a positive integer (> 0) "
                                f"for lookback/window/lag parameter, but got {self.val_display}."
                            ),
                            remediation=(
                                "Ensure all rolling window, lookback, and lag parameters "
                                "are strictly positive integers (>= 1)."
                            ),
                        )

            # trade_when validation: argument 3 is an exit condition, NOT lookback.
            # In FASTEXPR, a positive constant evaluates to true (causing immediate NaN liquidation).
            if self.token.value == "trade_when" and len(self.arguments) >= 3:
                self.exit_num = _numeric_literal(self.arguments[2].text)
                if self.exit_num is not None and self.exit_num > 0:
                    self.val_display = (
                        int(self.exit_num)
                        if self.exit_num.is_integer()
                        else self.exit_num
                    )
                    raise _semantic_failure(
                        operator="trade_when",
                        rule_code="SEMANTIC_TRADE_WHEN_INVALID_EXIT",
                        message=(
                            f"trade_when exit condition received positive numeric constant {self.val_display}. "
                            "In FASTEXPR, a positive constant evaluates to true (causing immediate NaN liquidation); "
                            "use -1 for indefinite hold or provide a boolean exit condition."
                        ),
                        remediation="Use -1 for indefinite hold or provide a boolean exit condition (e.g. less(close, open)).",
                    )

            # Rich catalogs may describe horizon/delay and denominator contracts.
            # Missing metadata remains permissive for backward-compatible custom catalogs.
            if self.token.value in TS_OPERATORS and len(self.arguments) >= 2:
                self.h_idx = (
                    2
                    if self.token.value in {"ts_corr", "ts_covariance", "ts_regression"}
                    else 1
                )
                if self.h_idx < len(self.arguments):
                    self.window = _numeric_literal(self.arguments[self.h_idx].text)
                    if self.window is not None and self.window > 0:
                        self.source_field = _single_field(self.arguments[0].text)
                        if self.source_field is not None:
                            self.source_meta = self.metadata.get(
                                self.source_field,
                                ("unknown", (), None, None, None, None, None),
                            )
                            self.horizons = self.source_meta[1]
                            if self.horizons and int(self.window) not in set(
                                self.horizons
                            ):
                                raise _semantic_failure(
                                    field=self.source_field,
                                    operator=self.token.value,
                                    rule_code="SEMANTIC_HORIZON_UNSUPPORTED",
                                    message=f"field '{self.source_field}' does not support horizon {int(self.window)}",
                                    remediation=f"Use one of the catalog horizons: {', '.join(str(x) for x in self.horizons)}.",
                                )
            if self.token.value == "ts_delay" and len(self.arguments) >= 2:
                self.delay = _numeric_literal(self.arguments[1].text)
                self.source_field = _single_field(self.arguments[0].text)
                if self.delay is not None and self.source_field is not None:
                    self.source_meta = self.metadata.get(
                        self.source_field,
                        ("unknown", (), None, None, None, None, None),
                    )
                    self.min_delay, self.max_delay = (
                        self.source_meta[2],
                        self.source_meta[3],
                    )
                    if (
                        self.min_delay is not None
                        and self.delay < self.min_delay
                        or self.max_delay is not None
                        and self.delay > self.max_delay
                    ):
                        raise _semantic_failure(
                            field=self.source_field,
                            operator=self.token.value,
                            rule_code="SEMANTIC_DELAY_UNSUPPORTED",
                            message=f"field '{self.source_field}' does not support delay {int(self.delay)}",
                            remediation="Use a delay within the field's catalog min_delay/max_delay range.",
                        )
            if self.token.value == "divide" and len(self.arguments) >= 2:
                self.denominator = _single_field(self.arguments[1].text)
                if self.denominator is not None:
                    self.denominator_meta = self.metadata.get(
                        self.denominator,
                        ("unknown", (), None, None, None, None, None),
                    )
                    if self.denominator_meta[5] is False:
                        raise _semantic_failure(
                            field=self.denominator,
                            operator=self.token.value,
                            rule_code="SEMANTIC_DENOMINATOR_UNSAFE",
                            message=f"field '{self.denominator}' is not approved as a denominator",
                            remediation="Use a catalog field marked denominator_safe or add a bounded epsilon guard.",
                        )
            return self.parsed_result
        if self.token.value not in self.field_names_frozen:
            raise ValueError(f"field is not in catalog: {self.token.value}")
        self.field_meta = self.metadata.get(
            self.token.value, ("unknown", (), None, None, None, None, None)
        )
        self.field_type = str(self.field_meta[0] or "unknown").strip().lower()
        self.is_event = (
            self.field_meta[4] is True
            or self.field_type in {"event", "event_type", "event-type"}
            or self.token.value in EVENT_TYPE_FIELDS
        )
        if inside_ts and self.field_type == "scalar":
            raise _semantic_failure(
                field=self.token.value,
                operator="time_series",
                rule_code="SEMANTIC_TS_INPUT_TYPE",
                message=(
                    f"field '{self.token.value}' has data_type={self.field_type!r} "
                    "and cannot be used inside a time-series operator"
                ),
                remediation="Use a catalog field confirmed as data_type=matrix for this time-series input.",
            )
        self.fields.append(self.token.value)
        self.resolved_field_unit: str | None = self.field_meta[6] or (
            "Group"
            if self.field_type in {"group", "classification"}
            or self.token.value in GROUP_FIELDS_ALLOWLIST
            else None
        )
        return _Parsed(
            self.token.value, self.resolved_field_unit, is_event=self.is_event
        )

    def parse_value(self, depth: int = 0, inside_ts: bool = False) -> _Parsed:
        self.first = self.parse_primary(depth, inside_ts)
        self.parts = [self.first.text]
        self.unit = self.first.unit
        self.has_event = self.first.is_event
        while self.position < len(self.tokens) and self.tokens[self.position].value in {
            "+",
            "-",
            "*",
            "/",
        }:
            self.operator = self.tokens[self.position].value
            self.position += 1
            self.parts.append(self.operator)
            self.rhs = self.parse_primary(depth, inside_ts)
            self.has_event = self.has_event or self.rhs.is_event
            if self.operator in {"+", "-"}:
                self.is_lit1 = _numeric_literal(self.first.text) is not None
                self.is_lit2 = _numeric_literal(self.rhs.text) is not None
                if self.is_lit1 and self.is_lit2:
                    self.unit = UNIT_DIMENSIONLESS
                elif self.is_lit1 or self.is_lit2:
                    self.non_lit_unit = self.rhs.unit if self.is_lit1 else self.unit
                    self.unit = self.non_lit_unit
                elif (
                    self.unit is not None
                    and self.rhs.unit is not None
                    and self.unit != self.rhs.unit
                ):
                    raise _semantic_failure(
                        rule_code="UNIT_INCOMPATIBLE",
                        operator=self.operator,
                        message=f"arithmetic expression cannot combine conflicting operand units: {self.unit!r}, {self.rhs.unit!r}",
                        remediation="Use operands with compatible authoritative units.",
                    )
                else:
                    self.unit = self.unit or self.rhs.unit or None
            elif self.operator == "*":
                self.unit = (
                    self.unit
                    if self.rhs.unit == UNIT_DIMENSIONLESS
                    else self.rhs.unit
                    if self.unit == UNIT_DIMENSIONLESS
                    else None
                )
            elif self.operator == "/":
                self.unit = (
                    UNIT_DIMENSIONLESS
                    if self.unit == self.rhs.unit
                    else self.unit
                    if self.rhs.unit == UNIT_DIMENSIONLESS
                    else None
                )
                if _numeric_literal(self.rhs.text) == 0.0:
                    raise _semantic_failure(
                        operator="/",
                        rule_code="STATIC_DIVISION_BY_ZERO",
                        message="Static division by zero detected in '/' operator: denominator is literal 0.",
                        remediation="Ensure denominator is a non-zero quantity or add a positive guard.",
                    )
            self.parts.append(self.rhs.text)
        return _Parsed("".join(self.parts), self.unit, is_event=self.has_event)


@lru_cache(maxsize=4096)
def _validate_cached(
    catalog_version: str,
    field_names_frozen: frozenset[str],
    field_metadata: tuple[tuple[Any, ...], ...],
    operators_frozen: tuple[tuple[str, int, int, tuple[str, ...], str | None], ...],
    expression: str,
    max_depth: int = 10,
    max_rank_nesting: int = 5,
) -> ExpressionValidation:
    return _ExpressionValidator(
        catalog_version=catalog_version,
        field_names_frozen=field_names_frozen,
        field_metadata=field_metadata,
        operators_frozen=operators_frozen,
        expression=expression,
        max_depth=max_depth,
        max_rank_nesting=max_rank_nesting,
    ).run()


class ExpressionCompiler:
    """Parse a bounded FASTEXPR subset and compile stable candidate identity."""

    _token = re.compile(
        r'\s*(?:(?P<string>"[^"]*")|'
        r"(?P<bool>true|false|True|False)\b|"
        r"(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|"
        r"(?P<number>(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?)|"
        r"(?P<punct>[(),+\-*/]))"
    )

    def __init__(self, catalog: BrainCatalog) -> None:
        self.catalog = catalog

    def validate(
        self,
        expression: str,
        *,
        max_depth: int = 10,
        max_rank_nesting: int = 5,
    ) -> ExpressionValidation:
        field_names_frozen = frozenset(self.catalog.field_names)
        field_metadata = tuple(
            sorted(
                (
                    field.name,
                    field.data_type,
                    tuple(field.supported_horizons),
                    field.min_delay,
                    field.max_delay,
                    field.is_event,
                    field.denominator_safe,
                    field.unit,
                )
                for field in self.catalog.fields
            )
        )
        operators_frozen = tuple(
            sorted(
                (
                    op.name,
                    op.min_args,
                    op.max_args,
                    tuple(op.input_units),
                    op.output_unit,
                )
                for op in self.catalog.operators
            )
        )
        result = _validate_cached(
            self.catalog.catalog_version,
            field_names_frozen,
            field_metadata,
            operators_frozen,
            expression,
            max_depth,
            max_rank_nesting,
        )
        return result.model_copy(deep=True)

    def compile(
        self,
        *,
        candidate_id: str,
        expression: str,
        lineage: list[str] | None = None,
        hypothesis_id: str | None = None,
        version: int = 1,
    ) -> AlphaCandidate:
        validation = self.validate(expression)
        if not validation.valid:
            raise ValueError("invalid FASTEXPR: " + "; ".join(validation.errors))
        fingerprint = self.fingerprint(
            expression=validation.normalized_expression,
            catalog_version=self.catalog.catalog_version,
        )
        return AlphaCandidate(
            candidate_id=candidate_id,
            expression=validation.normalized_expression,
            fingerprint=fingerprint,
            status=CandidateStatus.STATIC_VALID,
            lineage=lineage or [],
            hypothesis_id=hypothesis_id,
            version=version,
        )

    @staticmethod
    def fingerprint(*, expression: str, catalog_version: str) -> str:
        payload: dict[str, Any] = {
            "catalog_version": catalog_version,
            "expression": expression,
        }
        encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    @staticmethod
    @lru_cache(maxsize=4096)
    def _tokenize(expression: str) -> tuple[_Token, ...]:
        if not expression or len(expression) > 16_384:
            raise ValueError("expression must be non-empty and bounded")
        tokens: list[_Token] = []
        position = 0
        while position < len(expression):
            match = ExpressionCompiler._token.match(expression, position)
            if match is None:
                raise ValueError(f"unsupported character near offset {position}")
            if match.group("string"):
                kind = "string"
            elif match.group("bool"):
                kind = "bool"
            elif match.group("name"):
                kind = "name"
            elif match.group("number"):
                kind = "number"
            else:
                kind = "punct"
            tokens.append(_Token(kind=kind, value=match.group(0).strip()))
            position = match.end()
        return tuple(tokens)

    @classmethod
    def clear_cache(cls) -> None:
        cls._tokenize.cache_clear()
        _validate_cached.cache_clear()


@lru_cache(maxsize=1)
def _default_catalog_base() -> BrainCatalog:
    from brain_research.domain.catalog_data import (
        BRAIN_FIELDS_CATALOG,
        BRAIN_OPERATORS_CATALOG,
    )

    all_fields = [
        CatalogField(
            name=f["name"],
            category=str(f["category"]),
            description=f.get("description", ""),
            data_type=f.get("data_type", "matrix"),
            recommended_operators=f.get("recommended_operators", []),
            field_name=f.get("field_name", f["name"]),
            unit=f.get("unit")
            or (
                "price"
                if f["name"] in {"close", "open", "high", "low", "vwap"}
                else "volume"
                if f["name"] in {"volume", "adv20", "adv60", "sharesout"}
                else "Group"
                if f.get("data_type") in {"group", "classification"}
                or str(f.get("category")).upper() in {"CLASSIFICATION", "GROUP"}
                or f["name"] in GROUP_FIELDS
                else "dimensionless"
                if str(f.get("category"))
                in {
                    "FINANCIAL_RATIOS",
                    "ESG_SUSTAINABILITY",
                    "NEWS_SENTIMENT",
                    "MICROSTRUCTURE_SHORT",
                }
                or f["name"] in {"returns"}
                else None
            ),
        )
        for f in BRAIN_FIELDS_CATALOG
    ]

    all_operators = [
        CatalogOperator(
            name=op["name"],
            min_args=op["min_args"],
            max_args=op["max_args"],
            category=op.get("category"),
            definition=op.get("signature") or op.get("definition"),
            description=op.get("description"),
            # Do not impose a fixed price-only contract on add/subtract: their
            # operands must simply have the same known unit (including dimensionless).
            input_units=op.get("input_units", []),
            output_unit=op.get(
                "output_unit",
                "dimensionless"
                if op["name"]
                in {
                    "rank",
                    "group_rank",
                    "group_zscore",
                    "group_scale",
                    "ts_rank",
                    "ts_zscore",
                    "ts_skewness",
                    "ts_kurtosis",
                }
                else "propagate"
                if op["name"]
                in {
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
                    "group_mean",
                    "group_neutralize",
                }
                else None,
            ),
        )
        for op in BRAIN_OPERATORS_CATALOG
    ]

    return BrainCatalog(
        catalog_version="local-baseline-v2",
        fields=all_fields,
        operators=all_operators,
        settings={"language": "FASTEXPR"},
    )


_ACTIVE_CATALOG_CACHE: BrainCatalog | None = None


def resolve_active_catalog(catalog: BrainCatalog | None = None) -> BrainCatalog:
    """Resolve active catalog prioritizing full catalog snapshot (4367 fields) over 94 seed fields."""
    if catalog is not None:
        return catalog
    global _ACTIVE_CATALOG_CACHE
    if _ACTIVE_CATALOG_CACHE is not None:
        return _ACTIVE_CATALOG_CACHE.model_copy(deep=True)

    from pathlib import Path

    snapshot_path = Path("data/catalog_snapshot.json")
    if not snapshot_path.exists():
        snapshot_path = Path("data/fields/catalog_snapshot.json")
    if not snapshot_path.exists():
        snapshot_path = Path(".local/artifacts/catalog_snapshot.json")
    if snapshot_path.exists():
        try:
            from brain_research.adapters.direct_api import BrainDirectApiAdapter
            from brain_research.config import Settings

            adapter = BrainDirectApiAdapter(Settings())
            cat = adapter.read_catalog()
            if hasattr(cat, "fields") and len(cat.fields) > 100:
                _ACTIVE_CATALOG_CACHE = cat
                return cat.model_copy(deep=True)
        except Exception:
            logger.debug(
                "Suppressed exception in resolve_active_catalog()", exc_info=True
            )
            pass
    return default_catalog()


def default_catalog() -> BrainCatalog:
    """Conservative local catalog used before the live catalog is observed."""
    return _default_catalog_base().model_copy(deep=True)


def normalize_failure_check_key(raw_name: str) -> str:
    name = str(raw_name).strip().upper()
    for prefix in ("THRESHOLD_FAILED:", "WQ_CHECK_FAILED:", "CHECK_FAILED:"):
        if name.startswith(prefix):
            name = name[len(prefix) :]
    if name.startswith("LOW_"):
        name = name[4:]
    elif name.startswith("HIGH_"):
        name = name[5:]
    return name


def _extract_failed_checks_and_cues(
    scorecard: dict[str, Any] | None = None,
    rejection_reasons: list[str] | None = None,
    failed_checks_raw: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Deduplicate check failures and map to observed metrics without tautological text."""
    scorecard = scorecard or {}
    rejection_reasons = rejection_reasons or []
    failed_checks_raw = failed_checks_raw or []

    from brain_research.domain.policy_thresholds import resolve_policy_thresholds

    thresholds = resolve_policy_thresholds()
    metric_lookup = {
        "SHARPE": ("is_sharpe", thresholds.min_sharpe),
        "FITNESS": ("is_fitness", thresholds.min_fitness),
        "TURNOVER": ("is_turnover", thresholds.max_turnover),
        "DRAWDOWN": ("is_drawdown", 0.25),
        "MARGIN": ("is_margin", 0.0005),
        "CONCENTRATED_WEIGHT": ("max_weight", 0.10),
        "SUB_UNIVERSE_SHARPE": ("sub_universe_sharpe", 1.0),
        "UNITS": ("units_warning", "NO_WARNINGS"),
    }

    formatted_cues: list[dict[str, Any]] = []
    seen_normalized_keys: set[str] = set()

    for chk in failed_checks_raw:
        if not isinstance(chk, dict):
            continue
        raw_name = str(chk.get("name", "")).upper()
        norm_key = normalize_failure_check_key(raw_name)
        if not norm_key or norm_key in seen_normalized_keys:
            continue
        seen_normalized_keys.add(norm_key)

        val = chk.get("value")
        limit = (
            chk.get("limit") or chk.get("threshold") or chk.get("required_threshold")
        )
        if val is None and norm_key in metric_lookup:
            field_name, default_limit = metric_lookup[norm_key]
            val = (
                scorecard.get(field_name)
                if scorecard.get(field_name) is not None
                else scorecard.get(norm_key.lower())
            )
            if limit is None:
                limit = default_limit

        diag = chk.get("diagnostic") or chk.get("message")
        if norm_key == "CONCENTRATED_WEIGHT":
            obs_str = f"{val:.4f}" if isinstance(val, (int, float)) else str(val)
            lim_str = f"{limit:.2f}" if isinstance(limit, (int, float)) else str(limit)
            diag = (
                f"Weight Concentration: Observed max weight ({obs_str}) failed required threshold ({lim_str}). "
                "The check does not establish a cause. Measure joint coverage, transformed NaNs, "
                "and weight tails before choosing a remedy; compare changes using controlled ablation "
                "with fixed simulation settings."
            )
        elif norm_key == "SUB_UNIVERSE_SHARPE":
            obs_str = f"{val:.2f}" if isinstance(val, (int, float)) else str(val)
            lim_str = f"{limit:.2f}" if isinstance(limit, (int, float)) else str(limit)
            diag = (
                f"Sub-Universe Robustness Bottleneck: Observed Sub-Universe Sharpe ({obs_str}) failed required threshold ({lim_str}). "
                "This is not a concentration failure and does not establish a coverage or sparsity cause. "
                "Measure joint coverage and transformed NaNs in the tested sub-universe, then use "
                "controlled ablation with fixed simulation settings to distinguish possible causes."
            )
        elif norm_key == "UNITS":
            diag = (
                "Dimensional Consistency Violation (Units Warning): Expression combines dimensionally mismatched fields "
                "or adds unscaled constants to dimensional variables (e.g. adding raw values to dollar volume or share counts). "
                "Formulate dimensionless variables using cross-sectional rank, zscore, or homogeneous ratios before combining."
            )
        elif norm_key == "FITNESS":
            obs_str = f"{val:.2f}" if isinstance(val, (int, float)) else str(val)
            lim_str = f"{limit:.2f}" if isinstance(limit, (int, float)) else str(limit)
            obs_sh = (
                scorecard.get("is_sharpe")
                if scorecard.get("is_sharpe") is not None
                else scorecard.get("sharpe")
            )
            obs_ret = (
                scorecard.get("is_returns")
                if scorecard.get("is_returns") is not None
                else scorecard.get("returns")
            )
            obs_to = (
                scorecard.get("is_turnover")
                if scorecard.get("is_turnover") is not None
                else scorecard.get("turnover")
            )
            to_info = (
                f" (observed Turnover: {obs_to:.1%})"
                if isinstance(obs_to, (int, float))
                else ""
            )
            diag_parts = [
                f"Fitness Mechanism Trade-Off: Observed Fitness ({obs_str}) failed required threshold ({lim_str}).",
                f"WorldQuant Brain computes Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, {FITNESS_TURNOVER_FLOOR:g})).",
            ]
            if isinstance(obs_sh, (int, float)) and obs_sh <= 0.0:
                diag_parts.append(
                    f"Observed Sharpe ({obs_sh:.2f}) is non-positive{to_info}; Fitness cannot be positive when Sharpe is negative or zero."
                )
                if (
                    isinstance(obs_to, (int, float))
                    and obs_to <= FITNESS_TURNOVER_FLOOR
                ):
                    diag_parts.append(
                        f"Moreover, observed Turnover is already below the {FITNESS_TURNOVER_FLOOR:.1%} ({FITNESS_TURNOVER_FLOOR:g}) denominator floor, so further turnover reduction yields zero marginal Fitness benefit. Reassess the signal direction implied by the hypothesis and the directional return conviction."
                    )
                else:
                    diag_parts.append(
                        "Directional signal conviction and return polarity are the binding constraints, ahead of turnover."
                    )
            elif isinstance(obs_to, (int, float)) and obs_to <= FITNESS_TURNOVER_FLOOR:
                diag_parts.append(
                    f"Observed Turnover{to_info} is already at or below the {FITNESS_TURNOVER_FLOOR:.1%} ({FITNESS_TURNOVER_FLOOR:g}) formula denominator floor, so further turnover reduction yields no marginal Fitness gain. Elevate Fitness by strengthening Sharpe and annualized return magnitude."
                )
            else:
                diag_parts.append(
                    f"When Sharpe and return magnitude are strong, high position churn{to_info} acts as a mathematical penalty on the Fitness denominator."
                )
                if (
                    isinstance(obs_sh, (int, float))
                    and obs_sh >= thresholds.min_sharpe
                    and isinstance(obs_ret, (int, float))
                    and obs_ret > 0.0
                    and isinstance(obs_to, (int, float))
                    and obs_to > 0.0
                ):
                    req_fit = (
                        float(limit)
                        if isinstance(limit, (int, float)) and limit > 0
                        else 1.0
                    )
                    max_allowed_to = obs_ret * ((obs_sh / req_fit) ** 2)
                    to_deficit = max(0.0, obs_to - max_allowed_to)
                    diag_parts.append(
                        f"INVERSE SENSITIVITY TARGET: Target Turnover Ceiling for Fitness >= {req_fit:.2f} is {max_allowed_to:.1%} "
                        f"(current: {obs_to:.1%}, reduction needed: {to_deficit:.1%}). Focus purely on trimming this marginal churn."
                    )
                else:
                    diag_parts.append(
                        "Calibrating temporal smoothing lookback horizons or filtering high-frequency noise "
                        "will compress turnover toward optimal holding bounds without degrading return conviction, directly elevating Fitness above threshold."
                    )
            diag = " ".join(diag_parts)
        elif not diag or "failed validation" in str(diag).lower():
            diag = f"Metric {norm_key} breached policy bounds (observed: {val}, required: {limit})."

        formatted_cues.append(
            {
                "check_name": raw_name,
                "observed_value": val if val is not None else "N/A",
                "required_threshold": limit if limit is not None else "N/A",
                "severity": "CRITICAL",
                "economic_diagnostic": str(diag),
            }
        )

    for r in rejection_reasons:
        raw_name = str(r).strip()
        norm_key = normalize_failure_check_key(raw_name)
        if not norm_key or norm_key in seen_normalized_keys:
            continue
        seen_normalized_keys.add(norm_key)

        val = None
        limit = "N/A"
        if norm_key in metric_lookup:
            field_name, default_limit = metric_lookup[norm_key]
            val = (
                scorecard.get(field_name)
                if scorecard.get(field_name) is not None
                else scorecard.get(norm_key.lower())
            )
            limit = default_limit

        if norm_key == "CONCENTRATED_WEIGHT":
            obs_str = f"{val:.4f}" if isinstance(val, (int, float)) else str(val)
            lim_str = f"{limit:.2f}" if isinstance(limit, (int, float)) else str(limit)
            diag = (
                f"Statistical Trade-Off (Weight Concentration): Multiplicative or multi-term factor interaction "
                f"creates heavy distribution tails where outlier stocks absorb excessive capital (observed max weight: {obs_str}, "
                f"required threshold: {lim_str}). Apply cross-sectional uniformization or range-dampening (such as rank, "
                f"quantile, group_rank, or group_scale) on composite signals prior to neutralization to restore uniform allocations."
            )
        elif norm_key == "SUB_UNIVERSE_SHARPE":
            obs_str = f"{val:.2f}" if isinstance(val, (int, float)) else str(val)
            lim_str = f"{limit:.2f}" if isinstance(limit, (int, float)) else str(limit)
            diag = (
                f"Sub-Universe Robustness Bottleneck: Observed Sub-Universe Sharpe ({obs_str}) failed required threshold ({lim_str}). "
                f"Underlying signal fields suffer severe data sparsity or poor coverage across the broader TOP3000 universe (outside large-caps). "
                f"Substitute sparse metrics with high-coverage dense variables (e.g. trading volume, price momentum, volatility) or apply "
                f"liquidity conditioning (such as trade_when or liquidity weighting) to avoid noise in thin sub-universes."
            )
        elif norm_key == "UNITS":
            diag = (
                "Dimensional Consistency Violation (Units Warning): Expression combines dimensionally mismatched fields "
                "or adds unscaled constants to dimensional variables (e.g. adding raw values to dollar volume or share counts). "
                "Formulate dimensionless variables using cross-sectional rank, zscore, or homogeneous ratios before combining."
            )
        elif norm_key == "FITNESS":
            obs_str = f"{val:.2f}" if isinstance(val, (int, float)) else str(val)
            lim_str = f"{limit:.2f}" if isinstance(limit, (int, float)) else str(limit)
            obs_sh = (
                scorecard.get("is_sharpe")
                if scorecard.get("is_sharpe") is not None
                else scorecard.get("sharpe")
            )
            obs_ret = (
                scorecard.get("is_returns")
                if scorecard.get("is_returns") is not None
                else scorecard.get("returns")
            )
            obs_to = (
                scorecard.get("is_turnover")
                if scorecard.get("is_turnover") is not None
                else scorecard.get("turnover")
            )
            to_info = (
                f" (observed Turnover: {obs_to:.1%})"
                if isinstance(obs_to, (int, float))
                else ""
            )
            diag_parts = [
                f"Fitness Mechanism Trade-Off: Observed Fitness ({obs_str}) failed required threshold ({lim_str}).",
                f"WorldQuant Brain computes Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, {FITNESS_TURNOVER_FLOOR:g})).",
            ]
            if isinstance(obs_sh, (int, float)) and obs_sh <= 0.0:
                diag_parts.append(
                    f"Observed Sharpe ({obs_sh:.2f}) is non-positive{to_info}; Fitness cannot be positive when Sharpe is negative or zero."
                )
                if (
                    isinstance(obs_to, (int, float))
                    and obs_to <= FITNESS_TURNOVER_FLOOR
                ):
                    diag_parts.append(
                        f"Moreover, observed Turnover is already below the {FITNESS_TURNOVER_FLOOR:.1%} ({FITNESS_TURNOVER_FLOOR:g}) denominator floor, so further turnover reduction yields zero marginal Fitness benefit. Reassess the signal direction implied by the hypothesis and the directional return conviction."
                    )
                else:
                    diag_parts.append(
                        "Directional signal conviction and return polarity are the binding constraints, ahead of turnover."
                    )
            elif isinstance(obs_to, (int, float)) and obs_to <= FITNESS_TURNOVER_FLOOR:
                diag_parts.append(
                    f"Observed Turnover{to_info} is already at or below the {FITNESS_TURNOVER_FLOOR:.1%} ({FITNESS_TURNOVER_FLOOR:g}) formula denominator floor, so further turnover reduction yields no marginal Fitness gain. Elevate Fitness by strengthening Sharpe and annualized return magnitude."
                )
            else:
                diag_parts.append(
                    f"When Sharpe and return magnitude are strong, high position churn{to_info} acts as a mathematical penalty on the Fitness denominator."
                )
                if (
                    isinstance(obs_sh, (int, float))
                    and obs_sh >= thresholds.min_sharpe
                    and isinstance(obs_ret, (int, float))
                    and obs_ret > 0.0
                    and isinstance(obs_to, (int, float))
                    and obs_to > 0.0
                ):
                    req_fit = (
                        float(limit)
                        if isinstance(limit, (int, float)) and limit > 0
                        else 1.0
                    )
                    max_allowed_to = obs_ret * ((obs_sh / req_fit) ** 2)
                    to_deficit = max(0.0, obs_to - max_allowed_to)
                    diag_parts.append(
                        f"INVERSE SENSITIVITY TARGET: Target Turnover Ceiling for Fitness >= {req_fit:.2f} is {max_allowed_to:.1%} "
                        f"(current: {obs_to:.1%}, reduction needed: {to_deficit:.1%}). Focus purely on trimming this marginal churn."
                    )
                else:
                    diag_parts.append(
                        "Calibrating temporal smoothing lookback horizons or filtering high-frequency noise "
                        "will compress turnover toward optimal holding bounds without degrading return conviction, directly elevating Fitness above threshold."
                    )
            diag = " ".join(diag_parts)
        elif val is not None:
            diag = f"Metric {norm_key} breached policy bounds (observed: {val}, required: {limit})."
        else:
            diag = f"Metric {norm_key} failed evaluation policy bounds."

        formatted_cues.append(
            {
                "check_name": raw_name,
                "observed_value": val if val is not None else "NON_COMPLIANT",
                "required_threshold": limit,
                "severity": "CRITICAL",
                "economic_diagnostic": diag,
            }
        )

    return formatted_cues
