"""AST Node representation, operator precedence, and AST tree predicates."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Literal


def _get_node_precedence(node: ASTNode) -> int:
    """Get the operator precedence level of an ASTNode for parenthesis formatting."""
    val = node.value or node.name
    kind = node.kind
    children = node.children or node.args
    if kind == "binary_op" or (len(children) == 2 and val in ("+", "-", "*", "/")):
        if val in ("*", "/"):
            return 2
        return 1
    if kind == "unary_op" or (len(children) == 1 and val in ("+", "-")):
        return 3
    return 4


@dataclass
class ASTNode:
    """Syntax tree node representation for FASTEXPR AST expressions."""

    kind: Literal[
        "function", "binary_op", "unary_op", "field", "number", "operator", "constant"
    ] = "field"
    value: str = ""
    children: list[ASTNode] = field(default_factory=list)
    name: str = ""
    args: list[ASTNode] = field(default_factory=list)
    node_type: Literal["operator", "field", "constant", ""] = ""

    def __post_init__(self) -> None:
        if self.name and not self.value:
            self.value = self.name
        elif self.value and not self.name:
            self.name = self.value

        if self.args and not self.children:
            self.children = self.args
        elif self.children and not self.args:
            self.args = self.children

        if self.node_type and (not self.kind or self.kind == "field"):
            if self.node_type == "operator":
                self.kind = "function"
            elif self.node_type == "constant":
                self.kind = "number"
            elif self.node_type == "field":
                self.kind = "field"

        if not self.node_type:
            if self.kind in ("function", "binary_op", "unary_op", "operator"):
                self.node_type = "operator"
            elif self.kind in ("number", "constant"):
                self.node_type = "constant"
            else:
                self.node_type = "field"

    def to_expr(self) -> str:
        """Convert ASTNode subtree back into a valid FASTEXPR string with precedence preservation."""
        effective_kind = self.kind
        effective_val = self.value or self.name
        effective_children = self.children or self.args

        if effective_kind in ("number", "constant"):
            return effective_val
        elif effective_kind == "field" or (
            self.node_type == "field" and not effective_children
        ):
            return effective_val
        elif effective_kind == "binary_op" or (
            len(effective_children) == 2 and effective_val in ("+", "-", "*", "/")
        ):
            left_node = effective_children[0]
            right_node = effective_children[1]
            my_prec = 2 if effective_val in ("*", "/") else 1

            left_str = left_node.to_expr()
            left_prec = _get_node_precedence(left_node)
            if left_prec < my_prec:
                left_str = f"({left_str})"

            right_str = right_node.to_expr()
            right_prec = _get_node_precedence(right_node)
            if right_prec < my_prec or (
                right_prec == my_prec and effective_val in ("-", "/")
            ):
                right_str = f"({right_str})"

            return f"{left_str} {effective_val} {right_str}"
        elif effective_kind == "unary_op" or (
            len(effective_children) == 1 and effective_val in ("+", "-")
        ):
            operand_node = effective_children[0]
            operand_str = operand_node.to_expr()
            if _get_node_precedence(operand_node) <= 2:
                operand_str = f"({operand_str})"
            return f"{effective_val}{operand_str}"
        elif effective_kind in ("function", "operator") or effective_children:
            child_exprs = [c.to_expr() for c in effective_children]
            return f"{effective_val}({', '.join(child_exprs)})"
        return effective_val

    def clone(self) -> ASTNode:
        """Return a deep copy of this ASTNode subtree."""
        return copy.deepcopy(self)




def is_complex_subtree(node: ASTNode) -> bool:
    """Check if AST node contains mathematical operators or binary operations forming a complex subterm."""
    val = getattr(node, "value", None) or getattr(node, "name", None)
    kind = getattr(node, "kind", None)
    if kind == "binary_op" or val in (
        "subtract",
        "add",
        "multiply",
        "divide",
        "+",
        "-",
        "*",
        "/",
    ):
        return True
    children = getattr(node, "children", []) or getattr(node, "args", [])
    return any(is_complex_subtree(c) for c in children)

