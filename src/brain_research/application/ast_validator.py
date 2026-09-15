"""AST Validation and Semantic Unit Verification Module for FASTEXPR."""

from __future__ import annotations

from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    ExpressionCompiler,
    ExpressionValidation,
    ExpressionValidationError,
    default_catalog,
)
from brain_research.domain.transformations import has_unconstrained_divide
from brain_research.domain.unit_validation import (
    candidate_validation_errors,
    expression_validation_errors,
)

__all__ = [
    "StrictAstPreflightValidator",
    "validate_ast_expression",
    "validate_densify_units",
    "validate_event_compatibility",
    "is_event_field",
    "candidate_validation_errors",
    "expression_validation_errors",
    "ExpressionCompiler",
    "ExpressionValidation",
    "ExpressionValidationError",
]

GROUP_FIELDS_ALLOWLIST: frozenset[str] = frozenset({
    "subindustry",
    "industry",
    "sector",
    "exchange",
    "market",
    "country",
})


def validate_ast_expression(
    expression: str,
    catalog: BrainCatalog | None = None,
) -> ExpressionValidation:
    """Validate a FASTEXPR expression against the catalog AST and semantic unit rules."""
    active_catalog = catalog if catalog is not None else default_catalog()
    return ExpressionCompiler(active_catalog).validate(expression)


def validate_densify_units(
    arg: str,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str | None]:
    """Verify that an operand passed to 'densify' represents a valid Group unit.

    Returns:
        (True, None) if operand is a valid Group unit.
        (False, error_message) if operand is a continuous/matrix or invalid input.
    """
    clean_arg = arg.strip()
    active_catalog = catalog if catalog is not None else default_catalog()

    # Direct check against allowlist
    if clean_arg in GROUP_FIELDS_ALLOWLIST:
        return True, None

    # Check catalog metadata if available
    field_meta = active_catalog.field_map.get(clean_arg) if hasattr(active_catalog, "field_map") else None
    if field_meta is None:
        # Search fields in catalog
        matched = [f for f in active_catalog.fields if f.name == clean_arg or f.field_name == clean_arg]
        if matched:
            field_meta = matched[0]

    if field_meta is not None:
        data_type = str(field_meta.data_type or "").lower()
        category = str(field_meta.category or "").lower()
        unit = str(field_meta.unit or "").lower()
        if (
            data_type in {"group", "classification"}
            or category in {"classification", "group"}
            or "group" in unit
            or clean_arg in GROUP_FIELDS_ALLOWLIST
        ):
            return True, None

        return (
            False,
            f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit "
            f"(e.g. subindustry, sector, exchange), but found continuous/matrix input '{clean_arg}' "
            f"(type={data_type}, unit={unit}).",
        )

    # If it's a known non-group field or unknown matrix expression
    return (
        False,
        f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit "
        f"(e.g. subindustry, sector, exchange), but found continuous/matrix input '{clean_arg}'.",
    )


def is_event_field(field: CatalogField) -> bool:
    """Determine whether a catalog field represents an event data type."""
    if field.is_event is True:
        return True
    data_type = str(field.data_type or "").strip().lower()
    return data_type in {"event", "event_type", "event-type"}


def validate_event_compatibility(
    expression: str,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str | None]:
    """Verify that an expression does not use raw event fields in operators that do not support events.

    Returns:
        (True, None) if expression is event-compatible.
        (False, error_message) if expression has incompatible event usage.
    """
    active_catalog = catalog if catalog is not None else default_catalog()
    validation = ExpressionCompiler(active_catalog).validate(expression)
    for err in validation.error_details:
        if err.rule_code == "SEMANTIC_EVENT_TYPE_INCOMPATIBLE":
            return False, err.message
    return True, None


class StrictAstPreflightValidator:
    """Preflight AST & semantic validator enforcing operator signatures, arity, and grouping fields."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog if catalog is not None else default_catalog()

    def validate_expression(self, expression: str) -> tuple[bool, list[str]]:
        """Validate syntax, operator arity, parameter types, and grouping fields locally.

        Returns:
            (is_valid, list_of_error_messages)
        """
        if has_unconstrained_divide(expression):
            return False, ["UNCONSTRAINED_DIVIDE: division operation requires denominator protection (e.g. add(abs(denom), 0.0001) or rank/zscore scaling)"]
        validation = ExpressionCompiler(self.catalog).validate(expression)
        if not validation.valid:
            errors = [err.message for err in validation.error_details]
            if not errors and validation.errors:
                errors = list(validation.errors)
            return False, errors
        return True, []
