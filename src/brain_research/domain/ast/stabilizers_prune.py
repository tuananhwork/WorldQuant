"""Stabilizers prune: compute_ast_depth, _node_label, _is_call, _rebuilt and related definitions."""

from __future__ import annotations

from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import parse_fast_expr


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


def _node_label(node: ASTNode) -> str:
    return (getattr(node, "value", "") or getattr(node, "name", "") or "").lower()


def _is_call(node: ASTNode) -> bool:
    return node.kind in ("function", "operator") or node.node_type == "operator"


def _rebuilt(node: ASTNode, new_children: list[ASTNode]) -> ASTNode:
    return ASTNode(
        kind=node.kind,
        value=node.value,
        name=node.name,
        node_type=node.node_type,
        children=new_children,
        args=new_children,
    )


def _prune_double_decay(node: ASTNode, parent_is_decay: bool = False) -> ASTNode:
    """Collapse an inner ts_decay_linear nested directly under another one."""
    children = node.children or node.args
    is_decay = _node_label(node) == "ts_decay_linear" and _is_call(node)
    if is_decay and parent_is_decay and children:
        return _prune_double_decay(children[0], parent_is_decay=True)
    return _rebuilt(
        node, [_prune_double_decay(c, is_decay or parent_is_decay) for c in children]
    )


def _prune_nested_ranks(node: ASTNode) -> ASTNode:
    """Collapse rank/group_rank directly wrapping another rank/group_rank."""
    val = _node_label(node)
    new_children = [_prune_nested_ranks(c) for c in (node.children or node.args)]
    if val in ("rank", "group_rank") and _is_call(node) and new_children:
        inner = new_children[0]
        inner_children = inner.children or inner.args
        if _node_label(inner) in ("rank", "group_rank") and inner_children:
            if val == "group_rank" and len(new_children) >= 2:
                return ASTNode(
                    kind="function",
                    value="group_rank",
                    children=[inner_children[0], new_children[1]],
                )
            return ASTNode(kind="function", value="rank", children=[inner_children[0]])
    return _rebuilt(node, new_children)


def _unwrap_decay_under_neutralize(ast: ASTNode) -> ASTNode:
    root_children = ast.children or ast.args
    if _node_label(ast) == "group_neutralize" and root_children:
        inner = root_children[0]
        inner_children = inner.children or inner.args
        if _node_label(inner) == "ts_decay_linear" and inner_children:
            return ASTNode(
                kind="function",
                value="group_neutralize",
                children=[inner_children[0], *root_children[1:]],
            )
    return ast


_UNWRAPPABLE_ROOTS = (
    "group_neutralize",
    "ts_decay_linear",
    "rank",
    "group_scale",
    "scale",
)


def _unwrap_root(ast: ASTNode, max_depth: int) -> ASTNode:
    while compute_ast_depth(ast) > max_depth and (ast.children or ast.args):
        if _node_label(ast) not in _UNWRAPPABLE_ROOTS:
            break
        ast = ast.children[0]
    return ast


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
    if compute_ast_depth(ast) <= max_depth:
        return expression
    for step in (
        _prune_double_decay,
        _prune_nested_ranks,
        _unwrap_decay_under_neutralize,
    ):
        ast = step(ast)
        if compute_ast_depth(ast) <= max_depth:
            return ast.to_expr()
    return _unwrap_root(ast, max_depth).to_expr()
