"""Catalog-bound alpha expression contracts and deterministic compilation."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from pydantic import Field

from brain_research.domain.models import AlphaCandidate, CandidateStatus, StrictModel


class CatalogField(StrictModel):
    """A field exposed by the account's current BRAIN data catalog."""

    name: str = Field(min_length=1, max_length=128)
    category: str = Field(min_length=1, max_length=128)
    description: str = ""


class CatalogOperator(StrictModel):
    """An operator and its supported positional argument count."""

    name: str = Field(min_length=1, max_length=128)
    min_args: int = Field(ge=0, le=16)
    max_args: int = Field(ge=0, le=16)


class BrainCatalog(StrictModel):
    """Versioned allowlist used by the static expression validator."""

    catalog_version: str = Field(min_length=1, max_length=128)
    fields: list[CatalogField] = Field(min_length=1)
    operators: list[CatalogOperator] = Field(min_length=1)
    settings: dict[str, str] = Field(default_factory=dict)

    @property
    def field_names(self) -> set[str]:
        return {field.name for field in self.fields}

    @property
    def operator_map(self) -> dict[str, CatalogOperator]:
        return {operator.name: operator for operator in self.operators}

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


class ExpressionValidation(StrictModel):
    """Static validation report that can be safely persisted in audit state."""

    valid: bool
    normalized_expression: str
    errors: list[str] = Field(default_factory=list)
    referenced_fields: list[str] = Field(default_factory=list)
    referenced_operators: list[str] = Field(default_factory=list)
    operator_depth: int = 0
    rank_nesting_count: int = 0


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str


@lru_cache(maxsize=4096)
def _validate_cached(
    catalog_version: str,
    field_names_frozen: frozenset[str],
    operators_frozen: tuple[tuple[str, int, int], ...],
    expression: str,
    max_depth: int = 8,
    max_rank_nesting: int = 3,
) -> ExpressionValidation:
    normalized = " ".join(expression.strip().split())
    canonical = normalized
    errors: list[str] = []
    fields: list[str] = []
    operators: list[str] = []
    max_observed_depth = 0
    rank_nesting_count = 0
    operator_map = {
        op_name: (min_a, max_a) for op_name, min_a, max_a in operators_frozen
    }
    try:
        tokens = ExpressionCompiler._tokenize(normalized)
        position = 0

        def parse_primary(depth: int = 0, inside_ts: bool = False) -> str:
            nonlocal position, max_observed_depth, rank_nesting_count
            if position >= len(tokens):
                raise ValueError("expected expression value")
            token = tokens[position]
            position += 1
            if token.value in {"+", "-"}:
                return token.value + parse_primary(depth, inside_ts)
            if token.kind == "number":
                value = float(token.value)
                if not 0 <= value <= 100_000:
                    raise ValueError("numeric literal is outside the safe bound")
                return format(value, ".15g")
            if token.kind != "name":
                raise ValueError(f"unexpected token {token.value!r}")
            if position < len(tokens) and tokens[position].value == "(":
                position += 1
                op_bounds = operator_map.get(token.value)
                if op_bounds is None:
                    raise ValueError(f"operator is not in catalog: {token.value}")
                min_args, max_args = op_bounds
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
                arguments: list[str] = []
                if position < len(tokens) and tokens[position].value == ")":
                    position += 1
                else:
                    while True:
                        arguments.append(parse_value(new_depth, child_inside_ts))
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
                    raise ValueError(
                        f"operator {token.value} expects "
                        f"{min_args}..{max_args} args, "
                        f"got {count}"
                    )
                return f"{token.value}({','.join(arguments)})"
            if token.value not in field_names_frozen:
                raise ValueError(f"field is not in catalog: {token.value}")
            # Validate event-type fields are not inside time-series operators
            if inside_ts and token.value in EVENT_TYPE_FIELDS:
                raise ValueError(
                    f"event-type field '{token.value}' cannot be used "
                    f"inside a time-series operator"
                )
            fields.append(token.value)
            return token.value

        def parse_value(depth: int = 0, inside_ts: bool = False) -> str:
            nonlocal position
            parts = [parse_primary(depth, inside_ts)]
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
                if operator == "/":
                    try:
                        if float(rhs) == 0.0:
                            raise ValueError("static division by zero detected")
                    except ValueError as exc:
                        if str(exc) == "static division by zero detected":
                            raise
                parts.append(rhs)
            return "".join(parts)

        canonical = parse_value()
        if position != len(tokens):
            raise ValueError(f"unexpected token {tokens[position].value!r}")
        if not fields and not operators:
            raise ValueError("expression must reference a catalog field or operator")
    except ValueError as exc:
        errors.append(str(exc))
    return ExpressionValidation(
        valid=not errors,
        normalized_expression=canonical if not errors else normalized,
        errors=errors,
        referenced_fields=sorted(set(fields)),
        referenced_operators=sorted(set(operators)),
        operator_depth=max_observed_depth,
        rank_nesting_count=rank_nesting_count,
    )


class ExpressionCompiler:
    """Parse a bounded FASTEXPR subset and compile stable candidate identity."""

    _token = re.compile(
        r"\s*(?:(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|"
        r"(?P<number>(?:\d+(?:\.\d*)?|\.\d+))|"
        r"(?P<punct>[(),+\-*/]))"
    )

    def __init__(self, catalog: BrainCatalog) -> None:
        self.catalog = catalog

    def validate(
        self,
        expression: str,
        *,
        max_depth: int = 8,
        max_rank_nesting: int = 3,
    ) -> ExpressionValidation:
        field_names_frozen = frozenset(self.catalog.field_names)
        operators_frozen = tuple(
            sorted((op.name, op.min_args, op.max_args) for op in self.catalog.operators)
        )
        result = _validate_cached(
            self.catalog.catalog_version,
            field_names_frozen,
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
            kind = "name" if match.group("name") else "number"
            if match.group("punct"):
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

    price_fields = [
        "close",
        "open",
        "high",
        "low",
        "volume",
        "returns",
        "vwap",
        "adv20",
        "turnover",
    ]
    group_fields = [
        "subindustry",
        "sector",
        "industry",
        "market",
    ]
    fundamental_fields = [
        "pe",
        "pb",
        "ps",
        "ebitda",
        "roe",
        "roic",
        "roa",
        "eps",
        "gross_margin",
        "gross_profit",
        "operating_income",
        "net_income",
        "ebit",
        "sales",
        "assets",
        "liabilities",
        "equity",
        "debt",
        "cash",
        "free_cash_flow",
        "fcf",
        "bookvalue",
        "book_value",
        "cap",
        "sharesout",
        "interest_expense",
        "inventory",
        "dividend",
        "split",
    ]
    analyst_fields = [
        "target_price",
        "eps_estimate",
        "recommendation_mean",
        "eps_revisions",
    ]
    macro_fields = [
        "market_cap",
        "beta",
    ]
    all_fields = (
        [
            CatalogField(name=name, category="price", description="BRAIN price field")
            for name in price_fields
        ]
        + [
            CatalogField(name=name, category="group", description="BRAIN group field")
            for name in group_fields
        ]
        + [
            CatalogField(
                name=name,
                category="fundamental",
                description="BRAIN fundamental field",
            )
            for name in fundamental_fields
        ]
        + [
            CatalogField(
                name=name,
                category="analyst",
                description="BRAIN analyst field",
            )
            for name in analyst_fields
        ]
        + [
            CatalogField(
                name=name,
                category="macro",
                description="BRAIN macro field",
            )
            for name in macro_fields
        ]
    )

    return BrainCatalog(
        catalog_version="local-baseline-v2",
        fields=all_fields,
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="abs", min_args=1, max_args=1),
            CatalogOperator(name="divide", min_args=2, max_args=2),
            CatalogOperator(name="group_neutralize", min_args=2, max_args=2),
            CatalogOperator(name="group_rank", min_args=2, max_args=2),
            CatalogOperator(name="group_zscore", min_args=2, max_args=2),
            CatalogOperator(name="log", min_args=1, max_args=1),
            CatalogOperator(name="max", min_args=2, max_args=2),
            CatalogOperator(name="min", min_args=2, max_args=2),
            CatalogOperator(name="multiply", min_args=2, max_args=2),
            CatalogOperator(name="rank", min_args=1, max_args=1),
            CatalogOperator(name="scale", min_args=1, max_args=1),
            CatalogOperator(name="subtract", min_args=2, max_args=2),
            CatalogOperator(name="signed_power", min_args=2, max_args=2),
            CatalogOperator(name="stddev", min_args=2, max_args=2),
            CatalogOperator(name="ts_decay_linear", min_args=2, max_args=2),
            CatalogOperator(name="ts_delta", min_args=2, max_args=2),
            CatalogOperator(name="ts_mean", min_args=2, max_args=2),
            CatalogOperator(name="ts_rank", min_args=2, max_args=2),
            CatalogOperator(name="ts_std_dev", min_args=2, max_args=2),
            CatalogOperator(name="ts_zscore", min_args=2, max_args=2),
            CatalogOperator(name="ts_sum", min_args=2, max_args=2),
            CatalogOperator(name="ts_corr", min_args=3, max_args=3),
            CatalogOperator(name="ts_covariance", min_args=3, max_args=3),
            CatalogOperator(name="ts_ir", min_args=2, max_args=2),
            CatalogOperator(name="zscore", min_args=1, max_args=1),
        ],
        settings={"language": "FASTEXPR"},
    )


def default_catalog() -> BrainCatalog:
    """Conservative local catalog used before the live catalog is observed."""
    return _default_catalog_base().model_copy(deep=True)
