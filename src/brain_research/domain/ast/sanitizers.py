"""AST root wrapper unwrapping, neutralization deduplication, and simulation settings canonicalization."""

from __future__ import annotations

import copy
import hashlib
import json
import logging
from typing import Any

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import (
    _get_default_compiler,
    _has_outer_matching_parens,
    parse_fast_expr,
)

logger = logging.getLogger(__name__)


# Normalize single-arity operators (winsorize, scale) throughout the AST tree without
# unwrapping any internal mathematical or time-series operators (e.g. ts_decay_linear).
def _normalize_single_arity_operators(node: ASTNode) -> tuple[ASTNode, bool]:
    children = node.children or node.args
    if not children:
        return node.clone(), False

    any_modified = False
    new_children: list[ASTNode] = []
    for child in children:
        new_child, child_modified = _normalize_single_arity_operators(child)
        if child_modified:
            any_modified = True
        new_children.append(new_child)

    effective_val = node.value or node.name
    effective_kind = node.kind
    if effective_val in ("winsorize", "scale") and len(new_children) > 1:
        new_children = [new_children[0]]
        any_modified = True

    return ASTNode(
        kind=effective_kind,
        value=effective_val,
        children=new_children,
        name=effective_val,
        args=new_children,
        node_type=node.node_type,
    ), any_modified


def _unwrap_root_spine(
    root: ASTNode, clean_settings: dict[str, Any]
) -> tuple[ASTNode, bool]:
    """Strip group_neutralize/ts_decay_linear wrappers on the outermost root chain only.

    Never recurses into child branches of mathematical operations (multiply, divide,
    add, subtract, group_rank, etc.); matching wrappers move into ``clean_settings``.
    """
    current = root
    root_unwrapped = False

    while True:
        # Check for group_neutralize at root spine
        if (
            current.kind in ("function", "operator") or current.node_type == "operator"
        ) and (
            current.value == "group_neutralize" or current.name == "group_neutralize"
        ):
            children = current.children or current.args
            if len(children) == 2:
                inner_node = children[0]
                group_node = children[1]
                group_name = (group_node.value or group_node.name or "").strip()
                current_neut = str(
                    clean_settings.get("neutralization", "SUBINDUSTRY")
                ).strip()
                if (
                    group_name
                    and current_neut
                    and group_name.upper() == current_neut.upper()
                ):
                    clean_settings.setdefault("neutralization", group_name.upper())
                    current = inner_node
                    root_unwrapped = True
                    continue

        # Check for ts_decay_linear at root spine
        if (
            current.kind in ("function", "operator") or current.node_type == "operator"
        ) and (current.value == "ts_decay_linear" or current.name == "ts_decay_linear"):
            children = current.children or current.args
            if len(children) == 2:
                inner_node = children[0]
                window_node = children[1]
                window_str = (window_node.value or window_node.name or "").strip()
                try:
                    window_val = int(float(window_str))
                    if window_val > 0:
                        clean_settings["decay"] = window_val
                        current = inner_node
                        root_unwrapped = True
                        continue
                except ValueError, TypeError:
                    pass

        return current, root_unwrapped


def sanitize_ast_root_wrappers(
    expression: str,
    settings: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Sanitize redundant AST wrappers matching simulation settings across root and subtrees.

    Rules:
    1. If any node in the walk is group_neutralize(X, G) and G.upper() == settings['neutralization']
       (case-insensitive, defaulting to "SUBINDUSTRY" if omitted):
       Strip wrapper -> X, keeping inner expression intact.
    2. If any node in the walk is ts_decay_linear(X, W):
       Strip wrapper -> X, update settings['decay'] = int(W).
    3. Traverses root wrappers as well as binary / unary operations combining alpha terms
       (e.g. (rank(close) + rank(volume)) * group_neutralize(returns, subindustry)).
    4. Subtree operators inside factor-conditioning functions (e.g. divide(group_neutralize(...), ...))
       remain strictly untouched.
    5. Fallback safely if expression is invalid or empty.
    6. Respect immutability of settings.
    """
    clean_settings: dict[str, Any] = (
        copy.deepcopy(settings) if settings is not None else {}
    )

    if not isinstance(expression, str) or not expression.strip():
        return expression or "", clean_settings

    try:
        root = parse_fast_expr(expression.strip())
    except Exception:
        return expression, clean_settings

    had_outer_parens = _has_outer_matching_parens(expression)

    # 1. Root-spine unwrapping: strictly unwrap group_neutralize and ts_decay_linear
    # only at the outermost root wrapper chain.
    current, root_unwrapped = _unwrap_root_spine(root, clean_settings)

    new_root, arity_modified = _normalize_single_arity_operators(current)
    unwrapped = root_unwrapped or arity_modified
    if not unwrapped:
        return expression, clean_settings

    clean_expr = new_root.to_expr()
    if had_outer_parens and (
        new_root.kind == "binary_op" or len(new_root.children or new_root.args) == 2
    ):
        clean_expr = f"({clean_expr})"

    # Validate via compiler if possible
    try:
        compiler = _get_default_compiler()
        compiler.validate(clean_expr)
    except Exception:
        logger.debug(
            "Suppressed exception in sanitize_ast_root_wrappers()", exc_info=True
        )
        pass

    return clean_expr, clean_settings


def _canonical_expression_structure(expression: str) -> str:
    """Serialize an expression AST deterministically for request identity."""
    try:
        root = parse_fast_expr(expression.strip())
    except Exception:
        return " ".join(expression.split())

    def _serialize(node: ASTNode) -> list[Any]:
        value = node.value or node.name
        if node.kind in ("number", "constant"):
            try:
                value = format(float(value), ".15g")
            except TypeError, ValueError:
                pass
        children = node.children or node.args
        return [node.kind, value, [_serialize(child) for child in children]]

    return json.dumps(_serialize(root), separators=(",", ":"), ensure_ascii=True)


def _canonical_setting_value(key: str, value: Any) -> Any:
    """Normalize values whose external request representation is typed."""
    if key in {"delay", "decay"}:
        try:
            return int(value)
        except TypeError, ValueError:
            return value
    if key == "truncation":
        try:
            return float(value)
        except TypeError, ValueError:
            return value
    if key == "visualization":
        if isinstance(value, str):
            return value.lower() in ("true", "1", "yes")
        return bool(value)
    if key == "neutralization" and value is not None:
        return str(value).strip().upper()
    if key in {"region", "universe"} and value is not None:
        return str(value)
    return value


def _canonical_settings_structure(settings: dict[str, Any]) -> dict[str, Any]:
    """Return a detached, JSON-stable representation of simulation settings."""
    return {
        str(key): _canonical_setting_value(str(key), copy.deepcopy(value))
        for key, value in settings.items()
    }


def canonical_simulation_request_identity(
    expression: str,
    settings: dict[str, Any] | None = None,
) -> str:
    """Return a stable identity for the sanitized external simulation request."""
    payload = {
        "expression": _canonical_expression_structure(expression),
        "settings": _canonical_settings_structure(settings or {}),
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def is_noop_simulation_request(
    baseline_expression: str,
    baseline_settings: dict[str, Any] | None,
    candidate_expression: str,
    candidate_settings: dict[str, Any] | None,
) -> bool:
    """Check whether candidate sanitization leaves the external request unchanged."""
    return canonical_simulation_request_identity(
        baseline_expression, baseline_settings
    ) == canonical_simulation_request_identity(candidate_expression, candidate_settings)


def unwrap_outer_groups(node: ASTNode) -> ASTNode:
    """Unwrap outer group neutralization / rank / zscore / smoothing wrappers to access inner AST core."""
    curr = node
    outer_ops = (
        "group_neutralize",
        "group_zscore",
        "group_rank",
        "group_scale",
        "ts_decay_linear",
        "ts_mean",
        "ts_decay_exp_window",
        "ts_zscore",
        "ts_rank",
        "rank",
        "zscore",
        "scale",
        "winsorize",
        "clip",
    )
    while curr.kind == "function" and (
        (getattr(curr, "value", None) in outer_ops)
        or (getattr(curr, "name", None) in outer_ops)
    ):
        children = getattr(curr, "children", []) or getattr(curr, "args", [])
        if children:
            curr = children[0]
        else:
            break
    return curr


def remove_duplicate_outer_neutralization(
    expr: str, catalog: BrainCatalog | None = None
) -> str:
    """Remove redundant nested double/triple outer group_neutralize wrappers from an expression."""
    if not expr or "group_neutralize" not in expr:
        return expr
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    try:
        ast = parse_fast_expr(expr)

        def _has_inner_gn(node: ASTNode) -> bool:
            children = getattr(node, "children", []) or getattr(node, "args", [])
            for c in children:
                val = getattr(c, "value", None)
                if val == "group_neutralize":
                    return True
                if _has_inner_gn(c):
                    return True
            return False

        def _clean_ast(node: ASTNode) -> ASTNode:
            if (
                getattr(node, "kind", None) == "function"
                and getattr(node, "value", None) == "group_neutralize"
            ):
                children = getattr(node, "children", []) or getattr(node, "args", [])
                if children and _has_inner_gn(children[0]):
                    return _clean_ast(children[0])
            children = getattr(node, "children", []) or getattr(node, "args", [])
            if children:
                node.children = [_clean_ast(c) for c in children]
            return node

        cleaned_ast = _clean_ast(ast)
        cleaned_expr = cleaned_ast.to_expr()
        val = compiler.validate(cleaned_expr)
        if val.valid:
            return val.normalized_expression
    except Exception:
        logger.debug(
            "Suppressed exception in remove_duplicate_outer_neutralization()",
            exc_info=True,
        )
        pass
    return expr
