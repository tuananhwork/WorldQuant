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
GROUP_FIELDS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "subindustry",
        "industry",
        "sector",
        "exchange",
        "market",
        "country",
    }
)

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
    normalized = " ".join(expression.strip().split())
    canonical: _Parsed = _Parsed(normalized, None)
    errors: list[str] = []
    error_details: list[ExpressionValidationError] = []
    fields: list[str] = []
    operators: list[str] = []
    metadata = {item[0]: item[1:] for item in field_metadata}
    max_observed_depth = 0
    rank_nesting_count = 0
    operator_map = {
        op_name: (min_a, max_a, input_units, output_unit)
        for op_name, min_a, max_a, input_units, output_unit in operators_frozen
    }
    try:
        tokens = ExpressionCompiler._tokenize(normalized)
        position = 0

        def parse_primary(depth: int = 0, inside_ts: bool = False) -> _Parsed:
            nonlocal position, max_observed_depth, rank_nesting_count
            if position >= len(tokens):
                raise ValueError("expected expression value")
            token = tokens[position]
            position += 1
            if token.value in {"+", "-"}:
                child = parse_primary(depth, inside_ts)
                return _Parsed(
                    token.value + child.text, child.unit, is_event=child.is_event
                )
            if token.kind == "string":
                return _Parsed(token.value, UNIT_DIMENSIONLESS, is_event=False)
            if token.kind == "bool":
                return _Parsed(token.value.lower(), UNIT_DIMENSIONLESS, is_event=False)
            if token.kind == "number":
                value = float(token.value)
                if not 0 <= value <= NUMERIC_LITERAL_BOUND:
                    raise ValueError("numeric literal is outside the safe bound")
                return _Parsed(
                    format(value, ".15g"), UNIT_DIMENSIONLESS, is_event=False
                )
            if token.kind != "name":
                raise ValueError(f"unexpected token {token.value!r}")
            if position < len(tokens) and tokens[position].value == "(":
                position += 1
                op_bounds = operator_map.get(token.value)
                if op_bounds is None:
                    raise ValueError(f"operator is not in catalog: {token.value}")
                min_args, max_args, input_units, output_unit = op_bounds
                operators.append(token.value)
                new_depth = depth + 1
                if new_depth > max_observed_depth:
                    max_observed_depth = new_depth
                if new_depth > max_depth:
                    raise ValueError(
                        f"expression depth {new_depth} exceeds limit {max_depth}"
                    )
                is_ts_op = token.value in TS_OPERATORS
                child_inside_ts = inside_ts or is_ts_op
                if token.value == "rank":
                    rank_nesting_count += 1
                    if rank_nesting_count > max_rank_nesting:
                        raise ValueError(
                            f"rank nesting count {rank_nesting_count} "
                            f"exceeds limit {max_rank_nesting}; "
                            f"deep rank stacking dilutes signal"
                        )
                count = 0
                arguments: list[_Parsed] = []
                if position < len(tokens) and tokens[position].value == ")":
                    position += 1
                else:
                    while True:
                        # Group classifiers are not time-series signal inputs;
                        # keep their second argument outside the TS boundary.
                        argument_inside_ts = child_inside_ts and not (
                            token.value.startswith("group_") and count == 1
                        )
                        arguments.append(parse_value(new_depth, argument_inside_ts))
                        count += 1
                        if position >= len(tokens):
                            raise ValueError("unclosed operator call")
                        if tokens[position].value == ")":
                            position += 1
                            break
                        if tokens[position].value != ",":
                            raise ValueError(
                                "operator arguments must be comma separated"
                            )
                        position += 1
                if not min_args <= count <= max_args:
                    remediation = (
                        f"Rewrite '{token.value}' with exactly {min_args} positional argument: {token.value}(x). "
                        "For custom clipping bounds, use 'clip(x, low, high)'."
                        if token.value == "winsorize"
                        else f"Operator '{token.value}' on WorldQuant Brain Direct API strictly expects {min_args} argument(s), but received {count}. Provide exactly {min_args} argument(s) for '{token.value}'."
                        if min_args == max_args
                        else f"Check operator signature for '{token.value}' and provide between {min_args} and {max_args} arguments."
                    )
                    raise _semantic_failure(
                        operator=token.value,
                        rule_code="ARITY_MISMATCH",
                        message=f"ARITY_MISMATCH: Operator '{token.value}' on WorldQuant Brain Direct API strictly expects {min_args} argument(s), but received {count}."
                        if min_args == max_args
                        else f"ARITY_MISMATCH: Operator '{token.value}' expects {min_args}..{max_args} arguments, but received {count}.",
                        remediation=remediation,
                    )

                group_positions = {
                    index
                    for index, argument in enumerate(arguments)
                    if argument.unit == "Group"
                }
                is_catalog_group_op = (
                    token.value in GROUP_OPERATORS
                    or token.value.startswith("group_")
                    or token.value.startswith("custom_group")
                    or "neutralize" in token.value
                )
                allowed_g_positions = GROUP_ARGUMENT_POSITIONS.get(
                    token.value, frozenset({1}) if is_catalog_group_op else frozenset()
                )
                invalid_group_positions = group_positions - allowed_g_positions
                if invalid_group_positions:
                    position_label = ", ".join(
                        str(index + 1) for index in sorted(invalid_group_positions)
                    )
                    raise _semantic_failure(
                        operator=token.value,
                        rule_code="SEMANTIC_GROUP_UNIT_INCOMPATIBLE",
                        message=(
                            f"Operator '{token.value}' cannot use a Group input "
                            f"at argument position {position_label}; Group fields "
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
                if token.value in {"max", "min"} and len(arguments) == 2:
                    numeric_args = [
                        (idx, _numeric_literal(arg.text))
                        for idx, arg in enumerate(arguments)
                    ]
                    literal_args = [
                        (idx, value) for idx, value in numeric_args if value is not None
                    ]
                    if len(literal_args) == 1:
                        literal_idx, literal_value = literal_args[0]
                        signal_text = arguments[1 - literal_idx].text
                        signal_ops = set(
                            re.findall(r"[A-Za-z_][A-Za-z0-9_]*", signal_text)
                        )
                        normalized_ops = {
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
                            literal_value is not None
                            and (
                                (token.value == "max" and literal_value >= 3)
                                or (token.value == "min" and literal_value <= -3)
                            )
                            and signal_ops & normalized_ops
                        ):
                            raise _semantic_failure(
                                operator=token.value,
                                rule_code="SEMANTIC_SCALAR_CLAMP_NORMALIZED_SIGNAL",
                                message=(
                                    f"Operator '{token.value}' applies scalar {literal_value:g} "
                                    "to a normalized signal and can collapse cross-sectional variance."
                                ),
                                remediation=(
                                    "Use a catalog-supported time-series operator such as ts_max, "
                                    "ts_mean, or a decay operator with a positive lookback instead "
                                    "of a scalar clamp."
                                ),
                            )

                is_event_converter = token.value in EVENT_CONVERTER_OPERATORS
                if not is_event_converter:
                    for arg in arguments:
                        if arg.is_event:
                            raise _semantic_failure(
                                field=_single_field(arg.text),
                                operator=token.value,
                                rule_code="SEMANTIC_EVENT_TYPE_INCOMPATIBLE",
                                message=(
                                    f"Operator '{token.value}' does not support event inputs. "
                                    f"Input '{arg.text}' resolves to EVENT data type."
                                ),
                                remediation=(
                                    "Use 'ts_backfill(event_field, lookback)' or "
                                    "'days_from_last_change(event_field)' to convert event data "
                                    "to a regular matrix series before passing to this operator."
                                ),
                            )

                if token.value in {"add", "subtract"} and len(arguments) == 2:
                    arg1, arg2 = arguments[0], arguments[1]
                    u1, u2 = arg1.unit, arg2.unit
                    is_lit1 = (
                        _numeric_literal(arg1.text) is not None
                        or arg1.unit == UNIT_DIMENSIONLESS
                    )
                    is_lit2 = (
                        _numeric_literal(arg2.text) is not None
                        or arg2.unit == UNIT_DIMENSIONLESS
                    )

                    if is_lit1 ^ is_lit2:
                        # Combining matrix with numeric scalar preserves matrix unit
                        pass
                    # When both operands have explicit non-literal units, they must match
                    elif (
                        not is_lit1
                        and not is_lit2
                        and u1 is not None
                        and u2 is not None
                    ):
                        if u1 != u2:
                            raise _semantic_failure(
                                operator=token.value,
                                rule_code="UNIT_INCOMPATIBLE",
                                message=f"operator '{token.value}' cannot combine conflicting operand units: {u1!r} and {u2!r}",
                                remediation="Use operands with compatible authoritative units.",
                            )

                if token.value == "divide" and len(arguments) == 2:
                    denom_val = _numeric_literal(arguments[1].text)
                    if denom_val == 0.0:
                        raise _semantic_failure(
                            operator="divide",
                            rule_code="STATIC_DIVISION_BY_ZERO",
                            message="Static division by zero detected in 'divide' operator: denominator is literal 0.",
                            remediation="Ensure denominator is a non-zero quantity or add a positive guard.",
                        )

                if token.value == "densify":
                    if len(arguments) != 1:
                        raise _semantic_failure(
                            operator="densify",
                            rule_code="ARITY_MISMATCH",
                            message="operator 'densify' requires exactly 1 group operand",
                            remediation="Use densify(group) where group is a categorical classification field.",
                        )
                    arg = arguments[0]
                    arg_field = _single_field(arg.text)
                    if arg_field is not None:
                        field_meta = metadata.get(
                            arg_field, ("unknown", (), None, None, None, None, None)
                        )
                        field_type = str(field_meta[0] or "").strip().lower()
                        field_unit = str(field_meta[6] or "").strip().lower()
                        is_group_field = (
                            field_type in {"group", "classification"}
                            or "group" in field_unit
                            or arg_field
                            in {
                                "subindustry",
                                "sector",
                                "industry",
                                "exchange",
                                "country",
                                "market",
                            }
                        )
                        if not is_group_field:
                            raise _semantic_failure(
                                field=arg_field,
                                operator="densify",
                                rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                                message=(
                                    f"SEMANTIC_DENSIFY_UNIT_MISMATCH: operator 'densify' requires a Group unit (e.g. subindustry, sector, exchange), "
                                    f"but found continuous/matrix input '{arg_field}' (type={field_type}, unit={field_unit})"
                                ),
                                remediation=(
                                    f"Use 'ts_backfill({arg_field}, 250)' or 'group_backfill({arg_field}, subindustry)' "
                                    f"for matrix backfilling, or pass a group field like 'densify(subindustry)'."
                                ),
                            )
                    else:
                        arg_unit = str(arg.unit or "").strip().lower()
                        if "group" not in arg_unit:
                            raise _semantic_failure(
                                operator="densify",
                                rule_code="SEMANTIC_DENSIFY_UNIT_MISMATCH",
                                message=(
                                    f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit (e.g. subindustry, sector, exchange), "
                                    f"but found continuous/matrix input '{arg.text}'"
                                ),
                                remediation="Use 'ts_backfill(x, lookback)' or 'group_backfill(x, group)' for matrix backfilling, or pass a group field like 'densify(subindustry)'.",
                            )

                result_unit = output_unit
                if token.value == "bucket":
                    result_unit = "Group"
                elif result_unit == "propagate" and arguments:
                    result_unit = arguments[0].unit

                # Multiplicative and ratio unit inference for dimensionless quantities
                if token.value in {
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
                    if arguments and arguments[0].unit == UNIT_DIMENSIONLESS:
                        result_unit = UNIT_DIMENSIONLESS
                elif token.value == "divide" and len(arguments) == 2:
                    if (
                        arguments[0].unit is not None
                        and arguments[0].unit == arguments[1].unit
                    ):
                        result_unit = UNIT_DIMENSIONLESS
                elif token.value == "multiply" and len(arguments) == 2:
                    if (
                        arguments[0].unit == UNIT_DIMENSIONLESS
                        and arguments[1].unit == UNIT_DIMENSIONLESS
                    ):
                        result_unit = UNIT_DIMENSIONLESS

                if token.value in {"add", "subtract"} and len(arguments) == 2:
                    is_lit1 = (
                        _numeric_literal(arguments[0].text) is not None
                        or arguments[0].unit == UNIT_DIMENSIONLESS
                    )
                    is_lit2 = (
                        _numeric_literal(arguments[1].text) is not None
                        or arguments[1].unit == UNIT_DIMENSIONLESS
                    )
                    if is_lit1 and not is_lit2:
                        result_unit = arguments[1].unit
                    elif is_lit2 and not is_lit1:
                        result_unit = arguments[0].unit
                    elif arguments[0].unit:
                        result_unit = arguments[0].unit
                    elif arguments[1].unit:
                        result_unit = arguments[1].unit
                parsed_result = _Parsed(
                    f"{token.value}({','.join(argument.text for argument in arguments)})",
                    result_unit,
                    is_event=False,
                )

                # Strict bucket signature validation:
                # bucket converts a continuous variable into discrete buckets: bucket(x, buckets=5), bucket(x, "0, 1, 0.1"),
                # or bucket(x, buckets, is_closed, is_right) where 3rd and 4th args are booleans.
                if token.value == "bucket":
                    if len(arguments) > 4:
                        raise _semantic_failure(
                            operator="bucket",
                            rule_code="SEMANTIC_BUCKET_SIGNATURE_MISMATCH",
                            message=(
                                f"Operator 'bucket' converts a continuous variable into discrete buckets "
                                f"(e.g. bucket(rank(x), 5) or bucket(rank(x), range='0,1,0.1')); "
                                f"received {len(arguments)} arguments. For conditional branching, use "
                                f"if_else(condition, true_val, false_val)."
                            ),
                            remediation="Use bucket(rank(x), 5) or replace with if_else(condition, true_val, false_val).",
                        )
                    if len(arguments) == 2:
                        arg1_text = arguments[1].text.strip()
                        is_num = _numeric_literal(arg1_text) is not None
                        is_str = arg1_text.startswith('"') and arg1_text.endswith('"')
                        if not is_num and not is_str:
                            raise _semantic_failure(
                                operator="bucket",
                                rule_code="SEMANTIC_BUCKET_BOUNDARY_TYPE",
                                message=(
                                    "Operator 'bucket' requires a numeric bucket count or range string "
                                    f"as its second argument, but received '{arguments[1].text}'."
                                ),
                                remediation=(
                                    'Use a numeric literal such as bucket(rank(x), 5), a range string such as bucket(rank(x), "0, 1, 0.1"), '
                                    "or use if_else for conditional branching."
                                ),
                            )
                    elif len(arguments) in (3, 4):
                        arg1_text = arguments[1].text.strip()
                        is_num = _numeric_literal(arg1_text) is not None
                        is_str = arg1_text.startswith('"') and arg1_text.endswith('"')
                        arg2_bool = arguments[2].text.strip().lower() in {
                            "true",
                            "false",
                        }
                        arg3_bool = len(arguments) == 3 or arguments[
                            3
                        ].text.strip().lower() in {"true", "false"}
                        if not (is_num or is_str) or not arg2_bool or not arg3_bool:
                            raise _semantic_failure(
                                operator="bucket",
                                rule_code="SEMANTIC_BUCKET_SIGNATURE_MISMATCH",
                                message=(
                                    f"Operator 'bucket' converts a continuous variable into discrete buckets "
                                    f"(e.g. bucket(rank(x), 5) or bucket(rank(x), range='0,1,0.1')); "
                                    f"received {len(arguments)} arguments. For conditional branching, use "
                                    f"if_else(condition, true_val, false_val)."
                                ),
                                remediation="Use bucket(rank(x), 5) or replace with if_else(condition, true_val, false_val).",
                            )

                # Strict grouping field validation:
                # group_* operators require a valid group classification field (subindustry, sector, industry, etc.)
                if token.value in GROUP_OPERATORS:
                    grp_idx = 2 if token.value == "group_mean" else 1
                    if grp_idx < len(arguments):
                        grp_arg = arguments[grp_idx]
                        grp_field = _single_field(grp_arg.text)
                        if grp_field is not None:
                            field_meta = metadata.get(
                                grp_field, ("unknown", (), None, None, None, None, None)
                            )
                            field_type = str(field_meta[0] or "").strip().lower()
                            field_unit = str(field_meta[6] or "").strip().lower()
                            is_group = (
                                field_type in {"group", "classification"}
                                or "group" in field_unit
                                or grp_field in GROUP_FIELDS_ALLOWLIST
                            )
                            if not is_group:
                                raise _semantic_failure(
                                    field=grp_field,
                                    operator=token.value,
                                    rule_code="SEMANTIC_INVALID_GROUPING_FIELD",
                                    message=(
                                        f"Operator '{token.value}' expects a valid group classification field "
                                        f"(subindustry, industry, sector, market, exchange, country), "
                                        f"but received continuous/matrix field '{grp_field}'."
                                    ),
                                    remediation=f"Change group parameter in {token.value}(x, group) to a valid classification field (e.g. subindustry, sector, industry).",
                                )

                # Strict ts_regression parameter validation:
                if token.value == "ts_regression" and len(arguments) >= 5:
                    num_rettype = _numeric_literal(arguments[4].text)
                    if num_rettype is not None and int(num_rettype) not in {0, 1, 2}:
                        raise _semantic_failure(
                            operator="ts_regression",
                            rule_code="SEMANTIC_TS_REGRESSION_INVALID_RETTYPE",
                            message=f"ts_regression rettype parameter must be 0 (residual), 1 (beta), or 2 (alpha); got {arguments[4].text}.",
                            remediation="Set rettype to 0 for residual, 1 for beta, or 2 for alpha.",
                        )

                # Lookback / window / lag parameter validation:
                # Rolling windows and horizons must be strictly positive integers (> 0).
                if token.value == "ts_regression" and len(arguments) >= 4:
                    lag_num = _numeric_literal(arguments[3].text)
                    if lag_num is not None and lag_num < 0:
                        raise _semantic_failure(
                            operator="ts_regression",
                            rule_code="SEMANTIC_TS_REGRESSION_INVALID_LAG",
                            message=f"ts_regression lag parameter must be a non-negative integer (>= 0); got {arguments[3].text}.",
                            remediation="Set ts_regression lag parameter to a non-negative integer (e.g. 0, 1, or 5), or omit lag to use default.",
                        )
                lookback_arg_indices: list[int] = []
                if token.value in {"ts_regression", "ts_corr", "ts_covariance"}:
                    lookback_arg_indices = [2]
                elif token.value in {
                    "ts_backfill",
                    "delay",
                    "delta",
                    "decay_linear",
                    "jump_decay",
                    "last_diff_value",
                    "hump",
                }:
                    lookback_arg_indices = [1]
                elif token.value == "group_backfill":
                    lookback_arg_indices = [2]
                elif token.value in TS_OPERATORS:
                    lookback_arg_indices = [1]

                for lb_idx in lookback_arg_indices:
                    if lb_idx < len(arguments):
                        num_val = _numeric_literal(arguments[lb_idx].text)
                        if num_val is None:
                            raise _semantic_failure(
                                operator=token.value,
                                rule_code="LOOKBACK_MUST_BE_CONSTANT_SCALAR",
                                message=(
                                    f"Operator '{token.value}' requires a constant scalar integer/numeric argument "
                                    f"for lookback/threshold at argument {lb_idx + 1}, but received non-constant expression '{arguments[lb_idx].text}'."
                                ),
                                remediation=(
                                    f"Pass a constant numeric literal (e.g. 10, 20, 60) as argument {lb_idx + 1} to '{token.value}'."
                                ),
                            )
                        if num_val <= 0:
                            val_display = (
                                int(num_val) if num_val.is_integer() else num_val
                            )
                            raise _semantic_failure(
                                operator=token.value,
                                rule_code="SEMANTIC_LOOKBACK_POSITIVE_REQUIRED",
                                message=(
                                    f"Operator '{token.value}' requires a positive integer (> 0) "
                                    f"for lookback/window/lag parameter, but got {val_display}."
                                ),
                                remediation=(
                                    "Ensure all rolling window, lookback, and lag parameters "
                                    "are strictly positive integers (>= 1)."
                                ),
                            )

                # trade_when validation: argument 3 is an exit condition, NOT lookback.
                # In FASTEXPR, a positive constant evaluates to true (causing immediate NaN liquidation).
                if token.value == "trade_when" and len(arguments) >= 3:
                    exit_num = _numeric_literal(arguments[2].text)
                    if exit_num is not None and exit_num > 0:
                        val_display = (
                            int(exit_num) if exit_num.is_integer() else exit_num
                        )
                        raise _semantic_failure(
                            operator="trade_when",
                            rule_code="SEMANTIC_TRADE_WHEN_INVALID_EXIT",
                            message=(
                                f"trade_when exit condition received positive numeric constant {val_display}. "
                                "In FASTEXPR, a positive constant evaluates to true (causing immediate NaN liquidation); "
                                "use -1 for indefinite hold or provide a boolean exit condition."
                            ),
                            remediation="Use -1 for indefinite hold or provide a boolean exit condition (e.g. less(close, open)).",
                        )

                # Rich catalogs may describe horizon/delay and denominator contracts.
                # Missing metadata remains permissive for backward-compatible custom catalogs.
                if token.value in TS_OPERATORS and len(arguments) >= 2:
                    h_idx = (
                        2
                        if token.value in {"ts_corr", "ts_covariance", "ts_regression"}
                        else 1
                    )
                    if h_idx < len(arguments):
                        window = _numeric_literal(arguments[h_idx].text)
                        if window is not None and window > 0:
                            source_field = _single_field(arguments[0].text)
                            if source_field is not None:
                                source_meta = metadata.get(
                                    source_field,
                                    ("unknown", (), None, None, None, None, None),
                                )
                                horizons = source_meta[1]
                                if horizons and int(window) not in set(horizons):
                                    raise _semantic_failure(
                                        field=source_field,
                                        operator=token.value,
                                        rule_code="SEMANTIC_HORIZON_UNSUPPORTED",
                                        message=f"field '{source_field}' does not support horizon {int(window)}",
                                        remediation=f"Use one of the catalog horizons: {', '.join(str(x) for x in horizons)}.",
                                    )
                if token.value == "ts_delay" and len(arguments) >= 2:
                    delay = _numeric_literal(arguments[1].text)
                    source_field = _single_field(arguments[0].text)
                    if delay is not None and source_field is not None:
                        source_meta = metadata.get(
                            source_field, ("unknown", (), None, None, None, None, None)
                        )
                        min_delay, max_delay = source_meta[2], source_meta[3]
                        if (
                            min_delay is not None
                            and delay < min_delay
                            or max_delay is not None
                            and delay > max_delay
                        ):
                            raise _semantic_failure(
                                field=source_field,
                                operator=token.value,
                                rule_code="SEMANTIC_DELAY_UNSUPPORTED",
                                message=f"field '{source_field}' does not support delay {int(delay)}",
                                remediation="Use a delay within the field's catalog min_delay/max_delay range.",
                            )
                if token.value == "divide" and len(arguments) >= 2:
                    denominator = _single_field(arguments[1].text)
                    if denominator is not None:
                        denominator_meta = metadata.get(
                            denominator, ("unknown", (), None, None, None, None, None)
                        )
                        if denominator_meta[5] is False:
                            raise _semantic_failure(
                                field=denominator,
                                operator=token.value,
                                rule_code="SEMANTIC_DENOMINATOR_UNSAFE",
                                message=f"field '{denominator}' is not approved as a denominator",
                                remediation="Use a catalog field marked denominator_safe or add a bounded epsilon guard.",
                            )
                return parsed_result
            if token.value not in field_names_frozen:
                raise ValueError(f"field is not in catalog: {token.value}")
            field_meta = metadata.get(
                token.value, ("unknown", (), None, None, None, None, None)
            )
            field_type = str(field_meta[0] or "unknown").strip().lower()
            is_event = (
                field_meta[4] is True
                or field_type in {"event", "event_type", "event-type"}
                or token.value in EVENT_TYPE_FIELDS
            )
            if inside_ts and field_type == "scalar":
                raise _semantic_failure(
                    field=token.value,
                    operator="time_series",
                    rule_code="SEMANTIC_TS_INPUT_TYPE",
                    message=(
                        f"field '{token.value}' has data_type={field_type!r} "
                        "and cannot be used inside a time-series operator"
                    ),
                    remediation="Use a catalog field confirmed as data_type=matrix for this time-series input.",
                )
            fields.append(token.value)
            resolved_field_unit: str | None = field_meta[6] or (
                "Group"
                if field_type in {"group", "classification"}
                or token.value in GROUP_FIELDS_ALLOWLIST
                else None
            )
            return _Parsed(token.value, resolved_field_unit, is_event=is_event)

        def parse_value(depth: int = 0, inside_ts: bool = False) -> _Parsed:
            nonlocal position
            first = parse_primary(depth, inside_ts)
            parts = [first.text]
            unit = first.unit
            has_event = first.is_event
            while position < len(tokens) and tokens[position].value in {
                "+",
                "-",
                "*",
                "/",
            }:
                operator = tokens[position].value
                position += 1
                parts.append(operator)
                rhs = parse_primary(depth, inside_ts)
                has_event = has_event or rhs.is_event
                if operator in {"+", "-"}:
                    is_lit1 = _numeric_literal(first.text) is not None
                    is_lit2 = _numeric_literal(rhs.text) is not None
                    if is_lit1 and is_lit2:
                        unit = UNIT_DIMENSIONLESS
                    elif is_lit1 or is_lit2:
                        non_lit_unit = rhs.unit if is_lit1 else unit
                        unit = non_lit_unit
                    elif unit is not None and rhs.unit is not None and unit != rhs.unit:
                        raise _semantic_failure(
                            rule_code="UNIT_INCOMPATIBLE",
                            operator=operator,
                            message=f"arithmetic expression cannot combine conflicting operand units: {unit!r}, {rhs.unit!r}",
                            remediation="Use operands with compatible authoritative units.",
                        )
                    else:
                        unit = unit or rhs.unit or None
                elif operator == "*":
                    unit = (
                        unit
                        if rhs.unit == UNIT_DIMENSIONLESS
                        else rhs.unit
                        if unit == UNIT_DIMENSIONLESS
                        else None
                    )
                elif operator == "/":
                    unit = (
                        UNIT_DIMENSIONLESS
                        if unit == rhs.unit
                        else unit
                        if rhs.unit == UNIT_DIMENSIONLESS
                        else None
                    )
                    if _numeric_literal(rhs.text) == 0.0:
                        raise _semantic_failure(
                            operator="/",
                            rule_code="STATIC_DIVISION_BY_ZERO",
                            message="Static division by zero detected in '/' operator: denominator is literal 0.",
                            remediation="Ensure denominator is a non-zero quantity or add a positive guard.",
                        )
                parts.append(rhs.text)
            return _Parsed("".join(parts), unit, is_event=has_event)

        canonical = parse_value()
        if position != len(tokens):
            raise ValueError(f"unexpected token {tokens[position].value!r}")
        if not fields and not operators:
            raise ValueError("expression must reference a catalog field or operator")
    except _SemanticValidationError as exc:
        errors.append(str(exc))
        error_details.append(exc.detail)
    except ValueError as exc:
        errors.append(str(exc))
        error_details.append(
            ExpressionValidationError(
                rule_code="SYNTAX_OR_CATALOG",
                message=str(exc),
                remediation="Use only catalog field/operator tokens and a valid FASTEXPR shape.",
            )
        )
    return ExpressionValidation(
        valid=not errors,
        normalized_expression=canonical.text if not errors else normalized,
        unit=canonical.unit if not errors else None,
        errors=errors,
        error_details=error_details,
        referenced_fields=sorted(set(fields)),
        referenced_operators=sorted(set(operators)),
        operator_depth=max_observed_depth,
        rank_nesting_count=rank_nesting_count,
    )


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
                or f["name"]
                in {
                    "subindustry",
                    "sector",
                    "industry",
                    "exchange",
                    "country",
                    "market",
                }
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
