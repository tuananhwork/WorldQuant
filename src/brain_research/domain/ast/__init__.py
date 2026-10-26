"""Domain AST package: Node tree, parser, root sanitizers, denominator stabilizers, and remediation."""

from __future__ import annotations

from brain_research.domain.ast.node import (
    ASTNode,
    _get_node_precedence,
    is_complex_subtree,
)
from brain_research.domain.ast.parser import (
    _detect_group_call,
    _find_smoothing_call,
    contains_operator_family,
    decompose_signal_components,
    extract_expression_root_signature,
    extract_expression_skeleton,
    filter_batch_canonical_trap,
    get_ast_depth,
    is_canonical_trap_skeleton,
    parse_fast_expr,
)
from brain_research.domain.ast.remediation import (
    SubUniverseStabilizer,
    estimate_turnover_risk,
    generate_near_miss_parameter_variants,
    smooth_returns_in_ast,
)
from brain_research.domain.ast.sanitizers import (
    _canonical_expression_structure,
    _canonical_setting_value,
    _canonical_settings_structure,
    canonical_simulation_request_identity,
    is_noop_simulation_request,
    remove_duplicate_outer_neutralization,
    sanitize_ast_root_wrappers,
    unwrap_outer_groups,
)
from brain_research.domain.ast.stabilizers import (
    ExpressionStabilizer,
    StabilizationResult,
    _is_already_stabilized_denom,
    auto_patch_safe_denominators,
    classify_component_role,
    extract_denominator_components,
    find_unconstrained_denominators,
    has_division_operator,
    has_unconstrained_divide,
    is_constant_number,
    is_denominator_stabilized,
    smooth_inner_ast_fields,
    stabilize_unstable_denominators,
)
from brain_research.domain.ast.stabilizers_prune import auto_prune_ast_depth
from brain_research.domain.ast.stabilizers_quantiles import (
    auto_align_heterogeneous_quantiles,
    ensure_anti_concentration_bounds,
)

__all__ = [
    "ASTNode",
    "ExpressionStabilizer",
    "StabilizationResult",
    "SubUniverseStabilizer",
    "_canonical_expression_structure",
    "_canonical_setting_value",
    "_canonical_settings_structure",
    "_detect_group_call",
    "_find_smoothing_call",
    "_get_node_precedence",
    "_is_already_stabilized_denom",
    "auto_align_heterogeneous_quantiles",
    "auto_patch_safe_denominators",
    "auto_prune_ast_depth",
    "canonical_simulation_request_identity",
    "classify_component_role",
    "contains_operator_family",
    "decompose_signal_components",
    "ensure_anti_concentration_bounds",
    "estimate_turnover_risk",
    "extract_denominator_components",
    "extract_expression_root_signature",
    "extract_expression_skeleton",
    "filter_batch_canonical_trap",
    "find_unconstrained_denominators",
    "generate_near_miss_parameter_variants",
    "get_ast_depth",
    "has_division_operator",
    "has_unconstrained_divide",
    "is_canonical_trap_skeleton",
    "is_complex_subtree",
    "is_constant_number",
    "is_denominator_stabilized",
    "is_noop_simulation_request",
    "parse_fast_expr",
    "remove_duplicate_outer_neutralization",
    "sanitize_ast_root_wrappers",
    "smooth_inner_ast_fields",
    "smooth_returns_in_ast",
    "stabilize_unstable_denominators",
    "unwrap_outer_groups",
]
