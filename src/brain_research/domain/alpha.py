"""Catalog-bound alpha expression contracts and deterministic compilation."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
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


class ExpressionValidation(StrictModel):
    """Static validation report that can be safely persisted in audit state."""

    valid: bool
    normalized_expression: str
    errors: list[str] = Field(default_factory=list)
    referenced_fields: list[str] = Field(default_factory=list)
    referenced_operators: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str


class ExpressionCompiler:
    """Parse a bounded FASTEXPR subset and compile stable candidate identity."""

    _token = re.compile(
        r"\s*(?:(?P<name>[A-Za-z_][A-Za-z0-9_.]*)|"
        r"(?P<number>(?:\d+(?:\.\d*)?|\.\d+))|"
        r"(?P<punct>[(),+\-*/]))"
    )

    def __init__(self, catalog: BrainCatalog) -> None:
        self.catalog = catalog

    def validate(self, expression: str) -> ExpressionValidation:
        normalized = " ".join(expression.strip().split())
        canonical = normalized
        errors: list[str] = []
        fields: list[str] = []
        operators: list[str] = []
        try:
            tokens = self._tokenize(normalized)
            position = 0

            def parse_primary() -> str:
                nonlocal position
                if position >= len(tokens):
                    raise ValueError("expected expression value")
                token = tokens[position]
                position += 1
                if token.value in {"+", "-"}:
                    return token.value + parse_primary()
                if token.kind == "number":
                    value = float(token.value)
                    if not 0 <= value <= 100_000:
                        raise ValueError("numeric literal is outside the safe bound")
                    return format(value, ".15g")
                if token.kind != "name":
                    raise ValueError(f"unexpected token {token.value!r}")
                if position < len(tokens) and tokens[position].value == "(":
                    position += 1
                    operator = self.catalog.operator_map.get(token.value)
                    if operator is None:
                        raise ValueError(f"operator is not in catalog: {token.value}")
                    operators.append(token.value)
                    count = 0
                    arguments: list[str] = []
                    if position < len(tokens) and tokens[position].value == ")":
                        position += 1
                    else:
                        while True:
                            arguments.append(parse_value())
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
                    if not operator.min_args <= count <= operator.max_args:
                        raise ValueError(
                            f"operator {token.value} expects "
                            f"{operator.min_args}..{operator.max_args} args, "
                            f"got {count}"
                        )
                    return f"{token.value}({','.join(arguments)})"
                if token.value not in self.catalog.field_names:
                    raise ValueError(f"field is not in catalog: {token.value}")
                fields.append(token.value)
                return token.value

            def parse_value() -> str:
                nonlocal position
                parts = [parse_primary()]
                while position < len(tokens) and tokens[position].value in {
                    "+",
                    "-",
                    "*",
                    "/",
                }:
                    operator = tokens[position].value
                    position += 1
                    parts.append(operator)
                    rhs = parse_primary()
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
                raise ValueError(
                    "expression must reference a catalog field or operator"
                )
        except ValueError as exc:
            errors.append(str(exc))
        return ExpressionValidation(
            valid=not errors,
            normalized_expression=canonical if not errors else normalized,
            errors=errors,
            referenced_fields=sorted(set(fields)),
            referenced_operators=sorted(set(operators)),
        )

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

    def _tokenize(self, expression: str) -> list[_Token]:
        if not expression or len(expression) > 16_384:
            raise ValueError("expression must be non-empty and bounded")
        tokens: list[_Token] = []
        position = 0
        while position < len(expression):
            match = self._token.match(expression, position)
            if match is None:
                raise ValueError(f"unsupported character near offset {position}")
            kind = "name" if match.group("name") else "number"
            if match.group("punct"):
                kind = "punct"
            tokens.append(_Token(kind=kind, value=match.group(0).strip()))
            position = match.end()
        return tokens


def default_catalog() -> BrainCatalog:
    """Conservative local catalog used before the live catalog is observed."""

    return BrainCatalog(
        catalog_version="local-baseline-v1",
        fields=[
            CatalogField(
                name=name, category="price", description="BRAIN baseline field"
            )
            for name in (
                "close",
                "open",
                "high",
                "low",
                "volume",
                "returns",
                "vwap",
                "subindustry",
                "pe",
                "pb",
                "ebitda",
                "roe",
                "roic",
                "gross_margin",
                "adv20",
                "turnover",
            )
        ],
        operators=[
            CatalogOperator(name="add", min_args=2, max_args=2),
            CatalogOperator(name="abs", min_args=1, max_args=1),
            CatalogOperator(name="divide", min_args=2, max_args=2),
            CatalogOperator(name="group_neutralize", min_args=2, max_args=2),
            CatalogOperator(name="group_rank", min_args=2, max_args=2),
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
            CatalogOperator(name="zscore", min_args=1, max_args=1),
        ],
        settings={"language": "FASTEXPR"},
    )
