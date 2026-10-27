"""Ast metric space: _is_denominator_offset_guard, _count_accumulative_adds, check_add_accumulation, compute_group_operator_depth and related definitions."""

from __future__ import annotations

import re

from brain_research.domain.expression_limits import (
    MAX_RAW_ADD_OPERATORS,
)
from brain_research.domain.transformations import (
    ASTNode,
    parse_fast_expr,
)


def _is_denominator_offset_guard(node: ASTNode) -> bool:
    """Check if an add node represents safe denominator protection (e.g. add(abs(x), 0.001) or add(abs(x), 1))."""
    children = node.children or node.args or []
    if len(children) != 2:
        return False
    number_children = []
    for c in children:
        c_kind = getattr(c, "kind", "") or ""
        c_val = getattr(c, "value", "") or getattr(c, "name", "") or ""
        if c_kind in ("number", "constant"):
            try:
                val_f = float(c_val)
                if val_f > 0:
                    number_children.append(val_f)
            except ValueError:
                pass
    return len(number_children) == 1


def _count_accumulative_adds(node: ASTNode, in_denominator: bool = False) -> int:
    """Recursively count raw accumulative additions, excluding denominator offset guards."""
    children = node.children or node.args or []
    val = (node.value or node.name or "").lower()
    kind = getattr(node, "kind", "")
    node_type = getattr(node, "node_type", "")

    is_add = (
        kind in ("function", "operator") or node_type == "operator"
    ) and val == "add"
    is_divide = (
        kind in ("function", "operator") or node_type == "operator"
    ) and val == "divide"
    is_div_slash = kind == "binary_op" and val == "/"

    current_count = 0
    if is_add:
        if in_denominator and _is_denominator_offset_guard(node):
            pass
        else:
            current_count = 1

    if is_divide or is_div_slash:
        for idx, child in enumerate(children):
            child_in_denom = in_denominator or (idx >= 1)
            current_count += _count_accumulative_adds(
                child, in_denominator=child_in_denom
            )
    else:
        for child in children:
            current_count += _count_accumulative_adds(
                child, in_denominator=in_denominator
            )

    return current_count


def check_add_accumulation(expression: str) -> tuple[bool, str | None]:
    """Reject expressions with 3 or more nested raw 'add' operators.

    Excludes 'add' operators with a positive constant in division denominators (offset guards)
    to prevent SyntaxRepair ping-pong loops when protecting against zero division.
    """
    if not expression or "add" not in expression.lower():
        return False, None

    try:
        ast = parse_fast_expr(expression)
        accumulative_count = _count_accumulative_adds(ast)
        if accumulative_count > MAX_RAW_ADD_OPERATORS:
            return True, (
                f"ADDITIVE_ACCUMULATION_TRAP: expression contains {accumulative_count} 'add' operators "
                "(limit is < 3 raw accumulated additions)"
            )
        return False, None
    except Exception:
        cleaned = re.sub(
            r"\bdivide\s*\([^,]+,\s*add\s*\([^,]+,\s*[0-9]+(?:\.[0-9]+)?\s*\)\s*\)",
            "",
            expression,
            flags=re.IGNORECASE,
        )
        add_matches = re.findall(r"\badd\s*\(", cleaned, flags=re.IGNORECASE)
        if len(add_matches) > MAX_RAW_ADD_OPERATORS:
            return True, (
                f"ADDITIVE_ACCUMULATION_TRAP: expression contains {len(add_matches)} 'add' operators "
                "(limit is < 3 raw accumulated additions)"
            )
        return False, None


def compute_group_operator_depth(expression: str) -> int:
    """Compute the maximum nesting depth of group operators along any AST branch."""
    if not expression or "group_" not in expression.lower():
        return 0
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return 0

    group_ops = {"group_neutralize", "group_rank", "group_zscore", "group_scale"}

    def _walk(node: ASTNode) -> int:
        val = (getattr(node, "value", "") or getattr(node, "name", "") or "").lower()
        is_group = val in group_ops and (
            getattr(node, "kind", "") in ("function", "operator")
            or getattr(node, "node_type", "") == "operator"
        )
        children = node.children or node.args or []
        child_depths = [_walk(c) for c in children]
        max_child_depth = max(child_depths) if child_depths else 0
        return (1 + max_child_depth) if is_group else max_child_depth

    return _walk(ast)


def _is_node_scalar_constant(node: ASTNode) -> bool:
    val = str(getattr(node, "value", None) or getattr(node, "name", "")).strip()
    try:
        float(val)
        return True
    except ValueError:
        return False


def _get_node_metric_space(node: ASTNode) -> str:
    if _is_node_scalar_constant(node):
        return "SCALAR"
    val = str(getattr(node, "value", None) or getattr(node, "name", "")).lower().strip()
    children = getattr(node, "children", None) or getattr(node, "args", []) or []

    # 1. Quantile space operators
    if val in ("rank", "group_rank", "ts_rank", "quantile"):
        return "QUANTILE"
    if "rank" in val or val.endswith("_derivative"):
        return "QUANTILE"

    # 2. Standardized Z-Score space
    if val in ("zscore", "group_zscore", "ts_zscore"):
        return "ZSCORE"

    # 3. Scale operators
    if val in ("group_scale", "scale", "ts_scale"):
        return "SCALED"

    # Neutral and shape-preserving wrappers inherit metric space of principal child
    if (
        val
        in (
            "ts_decay_linear",
            "ts_backfill",
            "reverse",
            "abs",
            "signed_power",
            "group_neutralize",
        )
        and children
    ):
        return _get_node_metric_space(children[0])

    # Arithmetic additions/subtractions propagate dominant space
    if val in ("add", "subtract") and len(children) >= 2:
        s1 = _get_node_metric_space(children[0])
        s2 = _get_node_metric_space(children[1])
        if s1 == s2 and s1 != "SCALAR":
            return s1
        if s1 == "SCALAR":
            return s2
        if s2 == "SCALAR":
            return s1
        return "MIXED"

    if val == "multiply" and len(children) >= 2:
        return "CONTINUOUS_PRODUCT"

    return "CONTINUOUS_RAW"
