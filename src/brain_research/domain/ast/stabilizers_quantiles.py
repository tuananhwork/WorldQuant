"""Stabilizers quantiles: auto_align_heterogeneous_quantiles, ensure_anti_concentration_bounds."""

from __future__ import annotations

from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import parse_fast_expr


def auto_align_heterogeneous_quantiles(expression: str) -> str:
    """ADR-204: Automatically align unranked continuous terms into quantile space

    when combined with rank/quantile terms via add/subtract, eliminating
    HETEROGENEOUS_QUANTILE_ALIGNMENT compiler validation errors without LLM repair calls.
    """
    if not expression or not any(
        op in expression.lower() for op in ("subtract", "add")
    ):
        return expression
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return expression

    from brain_research.domain.ast.ast_metric_space import _get_node_metric_space

    def _align(node: ASTNode) -> ASTNode:
        children = node.children or node.args
        val = (
            str(getattr(node, "value", None) or getattr(node, "name", ""))
            .lower()
            .strip()
        )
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
                        children=[
                            new_children[1],
                            ASTNode(kind="field", value=group_field),
                        ],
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
                        children=[
                            new_children[0],
                            ASTNode(kind="field", value=group_field),
                        ],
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

    from brain_research.domain.ast.ast_metric_space import _get_node_metric_space

    def _protect(node: ASTNode) -> ASTNode:
        val = (
            str(getattr(node, "value", None) or getattr(node, "name", ""))
            .lower()
            .strip()
        )
        children = node.children or node.args
        new_children = [_protect(c) for c in children]

        if val == "group_neutralize" and len(new_children) >= 1:
            signal_node = new_children[0]
            s_val = (
                str(
                    getattr(signal_node, "value", None)
                    or getattr(signal_node, "name", "")
                )
                .lower()
                .strip()
            )
            s_children = signal_node.children or signal_node.args

            if s_val == "ts_decay_linear" and s_children:
                inner_node = s_children[0]
                inner_space = _get_node_metric_space(inner_node)
                if inner_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT", "ZSCORE"):
                    ranked_inner = ASTNode(
                        kind="function", value="rank", children=[inner_node]
                    )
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
                    ranked_signal = ASTNode(
                        kind="function", value="rank", children=[signal_node]
                    )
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
