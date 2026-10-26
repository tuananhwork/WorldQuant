"""Catalog-bound alpha expression contracts and deterministic compilation."""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import Field

from brain_research.domain.alpha_checks import _ExpressionValidatorChecks
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogOperator,
    _default_catalog_base,
)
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
    NUMERIC_LITERAL_BOUND,
)
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models import (
    SyntaxRepairResponse as SyntaxRepairResponse,
)
from brain_research.domain.models_core import CandidateStatus, StrictModel

logger = logging.getLogger(__name__)


class OperatorsSnapshot(StrictModel):
    """Local snapshot container for WorldQuant BRAIN operators catalog."""

    source: str = "worldquant_brain_api"
    endpoint: str = "/operators"
    fetched_at: str
    record_count: int = Field(ge=0)
    sha256: str
    operators: list[CatalogOperator]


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
