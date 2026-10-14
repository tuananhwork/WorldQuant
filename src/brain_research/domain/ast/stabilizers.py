"""AST Invariant Validation & Stabilization Module Flow Map:
  [Raw LLM FASTEXPR Expression]
                │
                ▼
  ExpressionStabilizer.validate_and_diagnose() ──(Pure LLM Mode: NO Mutation)
                │
     ┌──────────┴──────────┐
     ▼                     ▼
  [VALID]             [DIAGNOSTICS]
  • Syntax OK         • INVALID_SYNTAX
  • Safe Denom        • OUT_OF_CONTEXT_FIELD
  • Group Depth <= 2  • UNCONSTRAINED_DIVIDE
  • AST Depth <= 8    • EXCESSIVE_GROUP_NESTING
     │                     │
     ▼                     ▼
  (Simulate)        (LLM Reprompt Loop)
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import parse_fast_expr

KNOWN_GROUP_FIELDS: set[str] = {
    "subindustry",
    "sector",
    "industry",
    "market",
    "group",
    "subindustry_id",
    "sector_id",
}


def _is_rank_wrapped(node: ASTNode) -> bool:
    """Check if node or its outer function wrapper is group_rank or rank."""
    curr = node
    while curr.kind == "function":
        if curr.value in ("group_rank", "rank"):
            return True
        if curr.children and len(curr.children) > 0:
            curr = curr.children[0]
        else:
            break
    return False

def _has_division_node(node: ASTNode) -> bool:
    """Recursively search AST for division function or binary operator '/'."""
    if node.kind == "function" and node.value == "divide":
        return True
    if node.kind == "binary_op" and node.value == "/":
        return True
    children = node.children or node.args
    return any(_has_division_node(child) for child in children)


def has_division_operator(expression: str) -> bool:
    """Check if expression contains division operations either as function or operator."""
    clean = expression.strip()
    if "divide(" in clean or " / " in clean or "/" in clean:
        try:
            ast = parse_fast_expr(clean)
            return _has_division_node(ast)
        except Exception:
            # Fallback to lexical verification if AST fails
            return "divide(" in clean or "/" in clean
    return False


def extract_denominator_components(expression: str) -> list[str]:
    """Extract sub-expressions that act strictly as denominators in division operations."""
    clean = expression.strip()
    if not has_division_operator(clean):
        return []
    try:
        ast = parse_fast_expr(clean)
    except Exception:
        return []

    denominators: list[str] = []

    def _walk(node: ASTNode) -> None:
        children = node.children or node.args
        if node.kind == "function" and node.value == "divide" and len(children) >= 2:
            # The second child is the denominator: divide(numerator, denominator)
            denominators.append(children[1].to_expr().strip())
        elif node.kind == "binary_op" and node.value == "/" and len(children) >= 2:
            # The right child is the denominator: left / right
            denominators.append(children[1].to_expr().strip())
        for child in children:
            _walk(child)

    _walk(ast)
    return denominators


def classify_component_role(component: str, *, is_denominator: bool = False) -> str:
    """Classify the quantitative role of a signal component into one of three domain categories:

    - Core Alpha Driver: Carries primary cross-sectional / time-series predictive information.
    - Normalizer / Filter: Smooths noise or neutralizes sector/industry exposure.
    - Noise / Toxic Denominator: Generates volatility or division instabilities (e.g. cap, near-zero).
    """
    norm = component.strip()

    # 1. Noise / Toxic Denominator
    if is_denominator:
        return "Noise / Toxic Denominator"
    if (
        norm in {"cap", "market_cap", "sharesout"}
        or norm.endswith("/ cap")
        or norm.endswith(", cap)")
    ):
        return "Noise / Toxic Denominator"
    if norm.startswith("divide(") and any(
        x in norm for x in (", cap)", ", 0)", ", volume)")
    ):
        return "Noise / Toxic Denominator"
    if any(x in norm for x in ("/ cap", "/ 0", "/ volume")):
        return "Noise / Toxic Denominator"

    # 2. Normalizer / Filter
    if any(
        norm.startswith(p)
        for p in (
            "group_rank(",
            "group_neutralize(",
            "group_scale(",
            "group_zscore(",
            "ts_decay_linear(",
            "ts_zscore(",
            "scale(",
        )
    ):
        return "Normalizer / Filter"

    # 3. Core Alpha Driver
    return "Core Alpha Driver"




def is_constant_number(s: str) -> bool:
    s_clean = s.strip()
    try:
        float(s_clean)
        return True
    except ValueError:
        return False


def _is_already_stabilized_denom(denom_expr: str) -> bool:
    return is_denominator_stabilized(denom_expr)


def is_denominator_stabilized(denom_expr: str) -> bool:
    """Check whether a denominator sub-expression is protected against near-zero division.

    Protected patterns include:
    - Bounded addition/max with positive constant epsilon: add(abs(x), eps), max(abs(x), eps), add(x, eps) where eps >= 1e-6
    - Normalized bounds: rank(x), group_rank(x, g), ts_rank(x, d)
    - Standardized bounds: ts_zscore, group_zscore, zscore (when properly bounded)
    - Non-zero numeric constants: e.g. '10', '100.0'
    """
    s = denom_expr.strip()
    if not s:
        return False
    if is_constant_number(s):
        try:
            return float(s) != 0.0
        except ValueError:
            return False

    normalized_prefixes = (
        "rank(",
        "group_rank(",
        "ts_rank(",
        "ts_zscore(",
        "group_zscore(",
        "zscore(",
        "group_neutralize(",
    )
    if any(s.startswith(op) for op in normalized_prefixes):
        return True

    if s.startswith(("add(", "max(")):
        try:
            node = parse_fast_expr(s)
            if (
                node.kind in ("function", "operator") or node.node_type == "operator"
            ) and node.value in ("add", "max"):
                for child in node.children or node.args or []:
                    if child.kind == "number":
                        try:
                            if float(child.value) >= 1e-6:
                                return True
                        except ValueError:
                            pass
        except Exception:
            m = re.search(r",\s*([0-9]+(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?)\s*\)", s)
            if m:
                try:
                    if float(m.group(1)) >= 1e-6:
                        return True
                except ValueError:
                    pass
    return False


def find_unconstrained_denominators(
    expression: str, catalog: BrainCatalog | None = None
) -> list[str]:
    """Parse expression AST and return a list of raw denominator sub-expressions
    lacking zero-division or extreme-leverage protection.
    """
    if not expression or ("divide" not in expression and "/" not in expression):
        return []
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return []

    unconstrained: list[str] = []

    def _walk(node: ASTNode) -> None:
        children = node.children or node.args
        val = node.value or node.name
        if (
            (node.kind in ("function", "operator") or node.node_type == "operator")
            and val == "divide"
            and len(children) >= 2
        ):
            denom_str = children[1].to_expr().strip()
            if not is_denominator_stabilized(denom_str):
                unconstrained.append(denom_str)
        elif node.kind == "binary_op" and val == "/" and len(children) >= 2:
            denom_str = children[1].to_expr().strip()
            if not is_denominator_stabilized(denom_str):
                unconstrained.append(denom_str)
        for child in children:
            _walk(child)

    _walk(ast)
    return unconstrained


def has_unconstrained_divide(expression: str) -> bool:
    """Check if expression contains division operations with raw/unconstrained denominators."""
    return bool(find_unconstrained_denominators(expression))


def auto_patch_safe_denominators(expression: str) -> str:
    """ADR-196: Deterministically wrap unconstrained denominators with safe non-zero offsets.

    Converts raw divide(num, denom) into divide(num, add(abs(denom), 0.001)) or
    divide(num, add(denom, 1000)) for volume/adv fields, eliminating the need
    for LLM syntax repair calls.
    """
    if not expression or ("divide" not in expression and "/" not in expression):
        return expression
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return expression

    def _patch(node: ASTNode) -> ASTNode:
        children = node.children or node.args
        val = node.value or node.name
        new_children = [_patch(c) for c in children]

        if (
            (node.kind in ("function", "operator") or node.node_type == "operator")
            and val == "divide"
            and len(new_children) >= 2
        ):
            num_node = new_children[0]
            denom_node = new_children[1]
            denom_str = denom_node.to_expr().strip()

            if not is_denominator_stabilized(denom_str):
                lower_denom = denom_str.lower()
                is_vol = any(
                    k in lower_denom
                    for k in ("volume", "adv", "sharesout", "shares", "cap", "pv13")
                )
                if is_vol:
                    safe_denom = ASTNode(
                        kind="function",
                        value="add",
                        children=[denom_node, ASTNode(kind="number", value="1000")],
                    )
                else:
                    safe_denom = ASTNode(
                        kind="function",
                        value="add",
                        children=[
                            ASTNode(
                                kind="function",
                                value="abs",
                                children=[denom_node],
                            ),
                            ASTNode(kind="number", value="0.001"),
                        ],
                    )
                new_children = [num_node, safe_denom] + new_children[2:]

        new_node = node.clone()
        new_node.children = new_children
        new_node.args = new_children
        return new_node

    patched_ast = _patch(ast)
    return patched_ast.to_expr()


def stabilize_unstable_denominators(
    expression: str, catalog: BrainCatalog | None = None
) -> str:
    """Pure LLM formula sovereignty (ADR-150 / ADR-161 / ADR-176): passthrough without mutating expressions.

    All mathematical formulation decisions belong 100% to the LLM via Diagnostic Feedback.
    """
    return expression


def smooth_inner_ast_fields(
    node: ASTNode,
    window: int = 10,
    parent_op: str = "",
    convert_mult_to_add: bool = False,
    smooth_op: str = "ts_decay_linear",
) -> ASTNode:
    """Recursively smooth inner AST field nodes with smooth_op(field, window)."""
    if node.kind == "field":
        if node.value.lower() in KNOWN_GROUP_FIELDS or parent_op in (
            "group_rank",
            "group_neutralize",
            "group_zscore",
            "group_scale",
        ):
            return node
        if parent_op not in (
            "ts_decay_linear",
            "ts_mean",
            "ts_decay_exp_window",
            "ts_zscore",
            "ts_std_dev",
            "ts_min",
            "ts_max",
            "ts_delta",
        ):
            return ASTNode(
                kind="function",
                value=smooth_op,
                children=[node, ASTNode(kind="number", value=str(window))],
            )
        return node

    new_children: list[ASTNode] = []
    current_op = node.value if node.kind == "function" else parent_op
    for child in getattr(node, "children", []):
        new_children.append(
            smooth_inner_ast_fields(
                child, window, current_op, convert_mult_to_add, smooth_op=smooth_op
            )
        )

    op_val = node.value
    if convert_mult_to_add and node.kind == "binary_op" and node.value == "*":
        op_val = "+"

    return ASTNode(kind=node.kind, value=op_val, children=new_children)

def auto_flatten_nested_group_ranks(expression: str, max_depth: int = 2) -> str:
    """ADR-203: Flatten nested group operators when depth exceeds max_depth.

    Converts inner group_rank(expr, group) to rank(expr) to eliminate
    EXCESSIVE_GROUP_OPERATOR_NESTING validation errors without requiring costly LLM repairs.
    """
    from brain_research.application.ast_validator import compute_group_operator_depth

    depth = compute_group_operator_depth(expression)
    if depth <= max_depth:
        return expression
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return expression

    group_ops = {"group_neutralize", "group_rank", "group_zscore", "group_scale"}

    def _transform(node: ASTNode, current_group_depth: int) -> ASTNode:
        val = (getattr(node, "value", "") or "").lower()
        is_group = val in group_ops and node.kind in ("function", "operator")
        next_depth = (current_group_depth + 1) if is_group else current_group_depth

        new_children = []
        for c in (node.children or node.args or []):
            new_children.append(_transform(c, next_depth))

        if is_group and val == "group_rank" and current_group_depth >= max_depth:
            first_child = new_children[0] if new_children else node
            return ASTNode(kind="function", value="rank", children=[first_child])

        return ASTNode(kind=node.kind, value=node.value, children=new_children)

    new_ast = _transform(ast, 0)
    return new_ast.to_expr()


def compute_ast_depth(node: ASTNode) -> int:
    """Compute the nesting depth of function/operator calls in an ASTNode subtree."""
    children = node.children or node.args
    val = (getattr(node, "value", None) or getattr(node, "name", "") or "").strip()
    is_func = (
        (node.kind in ("function", "operator") or node.node_type == "operator")
        and bool(val)
        and val != "("
    )
    if not children:
        return 1 if is_func else 0
    child_depths = [compute_ast_depth(c) for c in children]
    return (1 if is_func else 0) + (max(child_depths) if child_depths else 0)


def auto_prune_ast_depth(expression: str, max_depth: int = 9) -> str:
    """ADR-204: Prune redundant nested wrappers when AST depth exceeds max_depth.

    Eliminates depth-11 compiler validation errors and syntax repair loops by
    simplifying stacked time-series, redundant ranks, or duplicate root decay/neutralization.
    """
    if not expression or "(" not in expression:
        return expression
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return expression

    initial_depth = compute_ast_depth(ast)
    if initial_depth <= max_depth:
        return expression

    # Step 1: Simplify double decay (inner ts_decay_linear inside outer ts_decay_linear)
    def _prune_double_decay(node: ASTNode, parent_is_decay: bool = False) -> ASTNode:
        val = (getattr(node, "value", "") or getattr(node, "name", "") or "").lower()
        children = node.children or node.args
        is_decay = val == "ts_decay_linear" and (
            node.kind in ("function", "operator") or node.node_type == "operator"
        )

        if is_decay and parent_is_decay and children:
            return _prune_double_decay(children[0], parent_is_decay=True)

        new_children = [
            _prune_double_decay(c, is_decay or parent_is_decay) for c in children
        ]
        return ASTNode(
            kind=node.kind,
            value=node.value,
            name=node.name,
            node_type=node.node_type,
            children=new_children,
            args=new_children,
        )

    ast = _prune_double_decay(ast)
    if compute_ast_depth(ast) <= max_depth:
        return ast.to_expr()

    # Step 2: Simplify nested rank/group_rank
    def _prune_nested_ranks(node: ASTNode) -> ASTNode:
        val = (getattr(node, "value", "") or getattr(node, "name", "") or "").lower()
        children = node.children or node.args
        new_children = [_prune_nested_ranks(c) for c in children]

        if (
            val in ("rank", "group_rank")
            and (node.kind in ("function", "operator") or node.node_type == "operator")
            and new_children
        ):
            inner = new_children[0]
            inner_val = (
                getattr(inner, "value", "") or getattr(inner, "name", "") or ""
            ).lower()
            inner_children = inner.children or inner.args
            if inner_val in ("rank", "group_rank") and inner_children:
                if val == "group_rank" and len(new_children) >= 2:
                    return ASTNode(
                        kind="function",
                        value="group_rank",
                        children=[inner_children[0], new_children[1]],
                    )
                return ASTNode(
                    kind="function", value="rank", children=[inner_children[0]]
                )

        return ASTNode(
            kind=node.kind,
            value=node.value,
            name=node.name,
            node_type=node.node_type,
            children=new_children,
            args=new_children,
        )

    ast = _prune_nested_ranks(ast)
    if compute_ast_depth(ast) <= max_depth:
        return ast.to_expr()

    # Step 3: If root has outer ts_decay_linear inside group_neutralize, unwrap ts_decay_linear
    root_val = (getattr(ast, "value", "") or getattr(ast, "name", "") or "").lower()
    root_children = ast.children or ast.args
    if root_val == "group_neutralize" and root_children:
        inner = root_children[0]
        inner_val = (
            getattr(inner, "value", "") or getattr(inner, "name", "") or ""
        ).lower()
        inner_children = inner.children or inner.args
        if inner_val == "ts_decay_linear" and inner_children:
            ast = ASTNode(
                kind="function",
                value="group_neutralize",
                children=[inner_children[0], *root_children[1:]],
            )
            if compute_ast_depth(ast) <= max_depth:
                return ast.to_expr()

    # Step 4: If still exceeds max_depth, unwrap outer root wrapper
    while compute_ast_depth(ast) > max_depth and (ast.children or ast.args):
        r_val = (getattr(ast, "value", "") or getattr(ast, "name", "") or "").lower()
        if r_val in (
            "group_neutralize",
            "ts_decay_linear",
            "rank",
            "group_scale",
            "scale",
        ):
            ast = ast.children[0]
        else:
            break

    return ast.to_expr()


def auto_align_heterogeneous_quantiles(expression: str) -> str:
    """ADR-204: Automatically align unranked continuous terms into quantile space

    when combined with rank/quantile terms via add/subtract, eliminating
    HETEROGENEOUS_QUANTILE_ALIGNMENT compiler validation errors without LLM repair calls.
    """
    if not expression or not any(op in expression.lower() for op in ("subtract", "add")):
        return expression
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return expression

    from brain_research.application.ast_validator import _get_node_metric_space

    def _align(node: ASTNode) -> ASTNode:
        children = node.children or node.args
        val = str(getattr(node, "value", None) or getattr(node, "name", "")).lower().strip()
        new_children = [_align(c) for c in children]

        if val in ("add", "subtract") and len(new_children) >= 2:
            left_space = _get_node_metric_space(new_children[0])
            right_space = _get_node_metric_space(new_children[1])

            is_left_quantile = left_space == "QUANTILE"
            is_right_quantile = right_space == "QUANTILE"
            is_left_raw = left_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT")
            is_right_raw = right_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT")

            if is_left_quantile and is_right_raw:
                group_field = "subindustry"
                left_node = new_children[0]
                left_val = str(left_node.value or left_node.name).lower()
                left_c = left_node.children or left_node.args
                if left_val == "group_rank" and len(left_c) >= 2:
                    group_field = left_c[1].value or left_c[1].name or "subindustry"
                    new_right = ASTNode(
                        kind="function",
                        value="group_rank",
                        children=[new_children[1], ASTNode(kind="field", value=group_field)],
                    )
                else:
                    new_right = ASTNode(
                        kind="function",
                        value="rank",
                        children=[new_children[1]],
                    )
                new_children = [new_children[0], new_right, *new_children[2:]]

            elif is_right_quantile and is_left_raw:
                group_field = "subindustry"
                right_node = new_children[1]
                right_val = str(right_node.value or right_node.name).lower()
                right_c = right_node.children or right_node.args
                if right_val == "group_rank" and len(right_c) >= 2:
                    group_field = right_c[1].value or right_c[1].name or "subindustry"
                    new_left = ASTNode(
                        kind="function",
                        value="group_rank",
                        children=[new_children[0], ASTNode(kind="field", value=group_field)],
                    )
                else:
                    new_left = ASTNode(
                        kind="function",
                        value="rank",
                        children=[new_children[0]],
                    )
                new_children = [new_left, new_children[1], *new_children[2:]]

        return ASTNode(
            kind=node.kind,
            value=node.value,
            name=node.name,
            node_type=node.node_type,
            children=new_children,
            args=new_children,
        )

    aligned_root = _align(ast)
    return aligned_root.to_expr()


def ensure_anti_concentration_bounds(expression: str) -> str:
    """ADR-204: Protect against CONCENTRATED_WEIGHT violations by ensuring

    continuous quotients (divide) or unranked zscores under group_neutralize
    are rank-normalized across the cross-section.
    """
    if not expression or ("divide" not in expression and "zscore" not in expression):
        return expression
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return expression

    from brain_research.application.ast_validator import _get_node_metric_space

    def _protect(node: ASTNode) -> ASTNode:
        val = str(getattr(node, "value", None) or getattr(node, "name", "")).lower().strip()
        children = node.children or node.args
        new_children = [_protect(c) for c in children]

        if val == "group_neutralize" and len(new_children) >= 1:
            signal_node = new_children[0]
            s_val = str(getattr(signal_node, "value", None) or getattr(signal_node, "name", "")).lower().strip()
            s_children = signal_node.children or signal_node.args

            if s_val == "ts_decay_linear" and s_children:
                inner_node = s_children[0]
                inner_space = _get_node_metric_space(inner_node)
                if inner_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT", "ZSCORE"):
                    ranked_inner = ASTNode(kind="function", value="rank", children=[inner_node])
                    new_s = ASTNode(
                        kind=signal_node.kind,
                        value=signal_node.value,
                        name=signal_node.name,
                        children=[ranked_inner, *s_children[1:]],
                    )
                    return ASTNode(
                        kind=node.kind,
                        value=node.value,
                        name=node.name,
                        children=[new_s, *new_children[1:]],
                    )
            else:
                signal_space = _get_node_metric_space(signal_node)
                if signal_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT", "ZSCORE"):
                    ranked_signal = ASTNode(kind="function", value="rank", children=[signal_node])
                    return ASTNode(
                        kind=node.kind,
                        value=node.value,
                        name=node.name,
                        children=[ranked_signal, *new_children[1:]],
                    )

        return ASTNode(
            kind=node.kind,
            value=node.value,
            name=node.name,
            node_type=node.node_type,
            children=new_children,
            args=new_children,
        )

    protected_ast = _protect(ast)
    return protected_ast.to_expr()


@dataclass(frozen=True)
class StabilizationResult:
    """Encapsulates the immutable result of expression stabilization (ADR-210)."""

    expression: str
    was_modified: bool
    modifications: tuple[str, ...]
    depth: int = 1
    is_valid: bool = True


class ExpressionStabilizer:
    """Deep module facade encapsulating all domain AST stabilization, sanitization,
    depth pruning, and anti-concentration protections (ADR-210, codebase-design)."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        from brain_research.domain.alpha import default_catalog

        self.catalog = catalog or default_catalog()

    def stabilize(self, expression: str) -> StabilizationResult:
        """Run comprehensive stabilization pipeline on expression, protecting invariants."""
        if not expression or not expression.strip():
            return StabilizationResult(
                expression=expression,
                was_modified=False,
                modifications=(),
                depth=0,
                is_valid=False,
            )

        current = expression.strip()
        original = current
        modifications: list[str] = []

        # 1. Unconstrained denominators (ADR-196)
        if has_unconstrained_divide(current):
            patched = auto_patch_safe_denominators(current)
            if patched != current:
                modifications.append("safe_denominators")
                current = patched

        # 2. Flatten excessive nested group operators (ADR-203 max depth <= 2)
        flattened = auto_flatten_nested_group_ranks(current, max_depth=2)
        if flattened != current:
            modifications.append("group_operator_depth_pruning")
            current = flattened

        # 3. Overall AST depth pruning (ADR-204)
        pruned = auto_prune_ast_depth(current)
        if pruned != current:
            modifications.append("ast_depth_pruning")
            current = pruned

        # 4. Quantile alignment across metric spaces
        aligned = auto_align_heterogeneous_quantiles(current)
        if aligned != current:
            modifications.append("quantile_alignment")
            current = aligned

        # 5. Anti-concentration bounds (ADR-204)
        bounded = ensure_anti_concentration_bounds(current)
        if bounded != current:
            modifications.append("anti_concentration_bounds")
            current = bounded

        # 6. Sanitize duplicate outer wrappers (ADR-201/ADR-204)
        from brain_research.domain.ast.sanitizers import sanitize_ast_root_wrappers

        sanitized, _ = sanitize_ast_root_wrappers(current)
        if sanitized != current:
            modifications.append("root_wrapper_sanitization")
            current = sanitized

        # Compute final depth & validity
        from brain_research.domain.ast.parser import get_ast_depth

        final_depth = get_ast_depth(current)

        return StabilizationResult(
            expression=current,
            was_modified=bool(current != original or modifications),
            modifications=tuple(modifications),
            depth=final_depth,
            is_valid=True,
        )

    def validate_and_diagnose(
        self,
        expression: str,
        *,
        allowed_fields: set[str] | list[str] | tuple[str, ...] | None = None,
        max_depth: int = 8,
    ) -> StabilizationResult:
        """Inspect expression invariants without mutating the LLM formula (ADR-176, ADR-212).

        # [GUARD:PURE_LLM] Preserves 100% of LLM formula sovereignty (was_modified=False).
        # [GUARD:DENOMINATOR] Detects unconstrained denominators for diagnostic reprompting.
        # [GUARD:AST_DEPTH] Detects group operator nesting > 2 and AST depth > max_depth.
        """
        if not expression or not expression.strip():
            return StabilizationResult(
                expression=expression,
                was_modified=False,
                modifications=("EMPTY_EXPRESSION: Expression string is empty",),
                depth=0,
                is_valid=False,
            )

        clean = expression.strip()
        diagnostics: list[str] = []

        from brain_research.domain.alpha import ExpressionCompiler
        from brain_research.domain.ast.parser import get_ast_depth

        compiler = ExpressionCompiler(self.catalog)
        validation = compiler.validate(clean)
        if not validation.valid:
            err_msg = "; ".join(str(e) for e in validation.errors[:3])
            diagnostics.append(f"INVALID_SYNTAX: {err_msg}")
            return StabilizationResult(
                expression=clean,
                was_modified=False,
                modifications=tuple(diagnostics),
                depth=0,
                is_valid=False,
            )

        # Check allowed context fields if specified
        if allowed_fields is not None:
            allowed_lower = {str(f).lower() for f in allowed_fields} | KNOWN_GROUP_FIELDS
            out_fields = sorted(
                {
                    str(f)
                    for f in validation.referenced_fields
                    if str(f).lower() not in allowed_lower
                }
            )
            if out_fields:
                diagnostics.append(
                    f"OUT_OF_CONTEXT_FIELD: Referenced field(s) {', '.join(out_fields)} are outside the allowed catalog context"
                )

        # [GUARD:DENOMINATOR] Check for unconstrained division denominators
        compact_clean = clean.replace(" ", "")
        is_outer_rank_shielded = (
            "group_rank(divide(" in compact_clean or "rank(divide(" in compact_clean
        )
        unconstrained = (
            []
            if is_outer_rank_shielded
            else find_unconstrained_denominators(clean, self.catalog)
        )
        if unconstrained:
            diagnostics.append(
                f"UNCONSTRAINED_DIVIDE: Division denominator(s) {unconstrained} must be bounded away from zero or cross-sectionally normalized (e.g. rank, zscore, or positive floor)"
            )

        # [GUARD:AST_DEPTH] Check for excessive group operator nesting (> 2)
        flattened = auto_flatten_nested_group_ranks(clean, max_depth=2)
        if flattened != clean:
            diagnostics.append(
                "EXCESSIVE_GROUP_NESTING: Group operator nesting exceeds maximum depth of 2"
            )

        # [GUARD:AST_DEPTH] Check overall AST depth
        depth = get_ast_depth(clean)
        if depth > max_depth:
            diagnostics.append(
                f"EXCESSIVE_AST_DEPTH: AST depth {depth} exceeds maximum limit of {max_depth}"
            )

        return StabilizationResult(
            expression=clean,
            was_modified=False,
            modifications=tuple(diagnostics),
            depth=depth,
            is_valid=len(diagnostics) == 0,
        )




