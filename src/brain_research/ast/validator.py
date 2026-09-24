"""AST Validator module re-exporting AST preflight and semantic verification functions."""

from __future__ import annotations

from brain_research.application.ast_validator import (
    ExpressionCompiler,
    ExpressionValidation,
    ExpressionValidationError,
    StrictAstPreflightValidator,
    candidate_validation_errors,
    check_add_accumulation,
    check_derivative_zscore_safety,
    check_group_logical_operators,
    check_group_operator_unit_and_arity,
    check_normalize_arity,
    check_rank_hygiene,
    compute_rank_topology,
    expression_validation_errors,
    is_event_field,
    validate_ast_expression,
    validate_densify_units,
    validate_event_compatibility,
)

__all__ = [
    "ExpressionCompiler",
    "ExpressionValidation",
    "ExpressionValidationError",
    "StrictAstPreflightValidator",
    "candidate_validation_errors",
    "check_add_accumulation",
    "check_derivative_zscore_safety",
    "check_group_logical_operators",
    "check_group_operator_unit_and_arity",
    "check_normalize_arity",
    "check_rank_hygiene",
    "compute_rank_topology",
    "expression_validation_errors",
    "is_event_field",
    "validate_ast_expression",
    "validate_densify_units",
    "validate_event_compatibility",
]
