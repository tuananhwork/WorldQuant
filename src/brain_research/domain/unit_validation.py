"""Fail-closed FASTEXPR validation at external simulation boundaries."""

from __future__ import annotations

from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import BrainCatalog


def expression_validation_errors(expression: str, catalog: BrainCatalog) -> list[str]:
    """Return compiler diagnostics, or an empty list for a valid expression."""
    validation = ExpressionCompiler(catalog).validate(expression)
    if validation.valid:
        return []
    return [detail.message for detail in validation.error_details] or list(
        validation.errors
    )


def candidate_validation_errors(
    expression: str, catalog: BrainCatalog | None
) -> list[str]:
    """Validate using the supplied catalog; absent metadata fails closed."""
    if catalog is None:
        return ["unit/catalog metadata unavailable before external simulation"]
    return expression_validation_errors(expression, catalog)
