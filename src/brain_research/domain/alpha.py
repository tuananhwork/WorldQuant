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

from brain_research.domain.alpha_checks import _ExpressionValidatorChecks
from brain_research.domain.alpha_support import (
    GROUP_FIELDS_ALLOWLIST,
    UNIT_DIMENSIONLESS,
    ExpressionValidationError,
    _numeric_literal,
    _Parsed,
    _semantic_failure,
    _SemanticValidationError,
)
from brain_research.domain.expression_limits import (
    FITNESS_TURNOVER_FLOOR,
    NUMERIC_LITERAL_BOUND,
)
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)
from brain_research.domain.models_core import CandidateStatus, StrictModel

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


class _ExpressionValidator(_ExpressionValidatorChecks):
    """Method-object form of `_validate_cached`: locals become attributes, phases become methods."""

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

    def _parse_call_arguments(
        self, child_inside_ts: Any, new_depth: Any, token: Any
    ) -> tuple[Any, Any]:
        """Parse the comma-separated call arguments up to the closing parenthesis."""
        count = 0
        arguments: list[_Parsed] = []
        if self.position < len(self.tokens) and self.tokens[self.position].value == ")":
            self.position += 1
        else:
            while True:
                # Group classifiers are not time-series signal inputs;
                # keep their second argument outside the TS boundary.
                argument_inside_ts = child_inside_ts and not (
                    token.value.startswith("group_") and count == 1
                )
                arguments.append(self.parse_value(new_depth, argument_inside_ts))
                count += 1
                if self.position >= len(self.tokens):
                    raise ValueError("unclosed operator call")
                if self.tokens[self.position].value == ")":
                    self.position += 1
                    break
                if self.tokens[self.position].value != ",":
                    raise ValueError("operator arguments must be comma separated")
                self.position += 1
        return arguments, count

    def parse_primary(self, depth: int = 0, inside_ts: bool = False) -> _Parsed:
        if self.position >= len(self.tokens):
            raise ValueError("expected expression value")
        token = self.tokens[self.position]
        self.position += 1
        if token.value in {"+", "-"}:
            child = self.parse_primary(depth, inside_ts)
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
            return _Parsed(format(value, ".15g"), UNIT_DIMENSIONLESS, is_event=False)
        if token.kind != "name":
            raise ValueError(f"unexpected token {token.value!r}")
        if self.position < len(self.tokens) and self.tokens[self.position].value == "(":
            self.position += 1
            child_inside_ts, max_args, min_args, new_depth, output_unit = (
                self._open_operator_call(depth, inside_ts, token)
            )
            arguments, count = self._parse_call_arguments(
                child_inside_ts, new_depth, token
            )
            self._check_arity(count, max_args, min_args, token)

            self._check_group_argument_positions(arguments, token)

            # A scalar floor/ceiling applied to a normalized signal is
            # syntactically valid but economically degenerate.  In live
            # traces this pattern appeared as max(signal, 20), pinning
            # z-scores to a constant and producing zero turnover,
            # concentrated weights, and missing metrics.  Reject the
            # topology before it consumes a remote simulation budget.
            self._check_scalar_clamp_on_normalized_signal(arguments, token)

            self._check_event_inputs(arguments, token)

            self._check_additive_and_divide_units(arguments, token)

            self._check_densify(arguments, token)

            parsed_result = self._resolve_result_unit(arguments, output_unit, token)

            # Strict bucket signature validation:
            # bucket converts a continuous variable into discrete buckets: bucket(x, buckets=5), bucket(x, "0, 1, 0.1"),
            # or bucket(x, buckets, is_closed, is_right) where 3rd and 4th args are booleans.
            self._check_bucket(arguments, token)

            # Strict grouping field validation:
            # group_* operators require a valid group classification field (subindustry, sector, industry, etc.)
            self._check_group_and_regression_arguments(arguments, token)
            self._check_lookback_arguments(arguments, token)

            # trade_when validation: argument 3 is an exit condition, NOT lookback.
            # In FASTEXPR, a positive constant evaluates to true (causing immediate NaN liquidation).
            self._check_conditional_and_delay_operators(arguments, token)
            return parsed_result
        if token.value not in self.field_names_frozen:
            raise ValueError(f"field is not in catalog: {token.value}")
        field_meta = self.metadata.get(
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
        self.fields.append(token.value)
        resolved_field_unit: str | None = field_meta[6] or (
            "Group"
            if field_type in {"group", "classification"}
            or token.value in GROUP_FIELDS_ALLOWLIST
            else None
        )
        return _Parsed(token.value, resolved_field_unit, is_event=is_event)

    def parse_value(self, depth: int = 0, inside_ts: bool = False) -> _Parsed:
        first = self.parse_primary(depth, inside_ts)
        parts = [first.text]
        unit = first.unit
        has_event = first.is_event
        while self.position < len(self.tokens) and self.tokens[self.position].value in {
            "+",
            "-",
            "*",
            "/",
        }:
            operator = self.tokens[self.position].value
            self.position += 1
            parts.append(operator)
            rhs = self.parse_primary(depth, inside_ts)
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
    from brain_research.domain.catalog_field_table import BRAIN_FIELDS_CATALOG
    from brain_research.domain.catalog_operators import BRAIN_OPERATORS_CATALOG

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


def _check_metric_lookup() -> dict[str, tuple[str, Any]]:
    """Scorecard field and policy limit per failed-check key (limits come from Settings)."""
    from brain_research.config import load_settings
    from brain_research.domain.policy_thresholds import resolve_policy_thresholds

    thresholds = resolve_policy_thresholds()
    settings = load_settings()
    return {
        "SHARPE": ("is_sharpe", thresholds.min_sharpe),
        "FITNESS": ("is_fitness", thresholds.min_fitness),
        "TURNOVER": ("is_turnover", thresholds.max_turnover),
        "DRAWDOWN": ("is_drawdown", settings.evaluation_max_drawdown),
        "MARGIN": ("is_margin", settings.evaluation_min_margin),
        "CONCENTRATED_WEIGHT": ("max_weight", settings.evaluation_max_concentration),
        "SUB_UNIVERSE_SHARPE": (
            "sub_universe_sharpe",
            settings.evaluation_min_sub_universe_sharpe,
        ),
        "UNITS": ("units_warning", "NO_WARNINGS"),
    }


def _scorecard_value(scorecard: dict[str, Any], *keys: str) -> Any:
    """First non-None scorecard entry among ``keys``."""
    for key in keys:
        if scorecard.get(key) is not None:
            return scorecard[key]
    return None


def _format_number(value: Any, spec: str) -> str:
    return format(value, spec) if isinstance(value, (int, float)) else str(value)


def _fitness_diagnostic(
    scorecard: dict[str, Any], observed: Any, limit: Any, min_sharpe: float
) -> str:
    """Observed Fitness against its formula inputs, without prescribing a remedy."""
    obs_sh = _scorecard_value(scorecard, "is_sharpe", "sharpe")
    obs_ret = _scorecard_value(scorecard, "is_returns", "returns")
    obs_to = _scorecard_value(scorecard, "is_turnover", "turnover")
    to_info = (
        f" (observed Turnover: {obs_to:.1%})"
        if isinstance(obs_to, (int, float))
        else ""
    )
    parts = [
        f"Fitness: observed {_format_number(observed, '.2f')} failed required threshold {_format_number(limit, '.2f')}.",
        f"WorldQuant Brain computes Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, {FITNESS_TURNOVER_FLOOR:g})).",
    ]
    at_floor = isinstance(obs_to, (int, float)) and obs_to <= FITNESS_TURNOVER_FLOOR
    if isinstance(obs_sh, (int, float)) and obs_sh <= 0.0:
        parts.append(
            f"Observed Sharpe ({obs_sh:.2f}) is non-positive{to_info}; Fitness cannot be positive when Sharpe is negative or zero."
        )
        if at_floor:
            parts.append(
                f"Observed Turnover is already below the {FITNESS_TURNOVER_FLOOR:.1%} denominator floor."
            )
    elif at_floor:
        parts.append(
            f"Observed Turnover{to_info} is at or below the {FITNESS_TURNOVER_FLOOR:.1%} denominator floor, so the Fitness denominator no longer changes with Turnover."
        )
    else:
        parts.append(
            f"Position churn{to_info} enters the Fitness denominator as Turnover."
        )
        if (
            isinstance(obs_sh, (int, float))
            and obs_sh >= min_sharpe
            and isinstance(obs_ret, (int, float))
            and obs_ret > 0.0
            and isinstance(obs_to, (int, float))
            and obs_to > 0.0
        ):
            req_fit = (
                float(limit) if isinstance(limit, (int, float)) and limit > 0 else 1.0
            )
            max_allowed_to = obs_ret * ((obs_sh / req_fit) ** 2)
            excess = max(0.0, obs_to - max_allowed_to)
            parts.append(
                f"Turnover ceiling implied by Fitness >= {req_fit:.2f} at the observed Sharpe and returns: "
                f"{max_allowed_to:.1%} (current: {obs_to:.1%}, excess over ceiling: {excess:.1%})."
            )
    return " ".join(parts)


def _check_diagnostic(
    norm_key: str,
    observed: Any,
    limit: Any,
    scorecard: dict[str, Any],
    min_sharpe: float,
    provided: Any = None,
) -> str:
    """Observation-only diagnostic for one failed check (no operators or remedies)."""
    if norm_key == "CONCENTRATED_WEIGHT":
        return (
            f"Weight Concentration: observed max weight ({_format_number(observed, '.4f')}) failed "
            f"required threshold ({_format_number(limit, '.2f')}). The check does not establish a cause."
        )
    if norm_key == "SUB_UNIVERSE_SHARPE":
        return (
            f"Sub-Universe Robustness: observed Sub-Universe Sharpe ({_format_number(observed, '.2f')}) failed "
            f"required threshold ({_format_number(limit, '.2f')}). This is not a concentration failure and "
            "does not establish a coverage or sparsity cause."
        )
    if norm_key == "UNITS":
        return (
            "Units Warning: the expression combines dimensionally mismatched fields or adds "
            "unscaled constants to dimensional variables."
        )
    if norm_key == "FITNESS":
        return _fitness_diagnostic(scorecard, observed, limit, min_sharpe)
    if provided and "failed validation" not in str(provided).lower():
        return str(provided)
    if observed is not None:
        return f"Metric {norm_key} breached policy bounds (observed: {observed}, required: {limit})."
    return f"Metric {norm_key} failed evaluation policy bounds."


def _extract_failed_checks_and_cues(
    scorecard: dict[str, Any] | None = None,
    rejection_reasons: list[str] | None = None,
    failed_checks_raw: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Deduplicate check failures and map to observed metrics without tautological text."""
    scorecard = scorecard or {}
    metric_lookup = _check_metric_lookup()
    min_sharpe = metric_lookup["SHARPE"][1]
    formatted_cues: list[dict[str, Any]] = []
    seen_normalized_keys: set[str] = set()

    for chk in failed_checks_raw or []:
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
            val = _scorecard_value(scorecard, field_name, norm_key.lower())
            if limit is None:
                limit = default_limit
        diag = _check_diagnostic(
            norm_key,
            val,
            limit,
            scorecard,
            min_sharpe,
            provided=chk.get("diagnostic") or chk.get("message"),
        )
        formatted_cues.append(
            {
                "check_name": raw_name,
                "observed_value": val if val is not None else "N/A",
                "required_threshold": limit if limit is not None else "N/A",
                "severity": "CRITICAL",
                "economic_diagnostic": diag,
            }
        )

    for reason in rejection_reasons or []:
        raw_name = str(reason).strip()
        norm_key = normalize_failure_check_key(raw_name)
        if not norm_key or norm_key in seen_normalized_keys:
            continue
        seen_normalized_keys.add(norm_key)
        val = None
        limit = "N/A"
        if norm_key in metric_lookup:
            field_name, limit = metric_lookup[norm_key]
            val = _scorecard_value(scorecard, field_name, norm_key.lower())
        formatted_cues.append(
            {
                "check_name": raw_name,
                "observed_value": val if val is not None else "NON_COMPLIANT",
                "required_threshold": limit,
                "severity": "CRITICAL",
                "economic_diagnostic": _check_diagnostic(
                    norm_key, val, limit, scorecard, min_sharpe
                ),
            }
        )

    return formatted_cues
