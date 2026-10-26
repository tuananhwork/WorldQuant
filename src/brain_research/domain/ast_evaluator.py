"""AST Evaluation, Field Coverage Gate, and Safe Division Linting Module.

Provides pre-simulation guardrails to prevent concentrated weight failures
and mathematical singularity outliers on WorldQuant BRAIN.
"""

from __future__ import annotations

import ast
from typing import Any

from brain_research.domain.alpha import EVENT_TYPE_FIELDS
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogField
from brain_research.domain.models import (
    CoverageGateAction,
    CoverageGateResult,
    SafeDivisionLintResult,
)

__all__ = [
    "Node",
    "FieldNode",
    "OperatorNode",
    "ConstantNode",
    "from_python_ast",
    "parse_ast",
    "extract_field_nodes",
    "check_field_coverage",
    "lint_safe_division",
    "auto_shield_division_expression",
    "evaluate_pre_simulation_coverage",
]


class Node:
    """AST Node representing a node in an alpha expression tree."""

    def __init__(
        self,
        name: str | None = None,
        node_type: str = "field",
        children: list[Node] | None = None,
        value: Any = None,
        **kwargs: Any,
    ) -> None:
        self.name = name
        self.node_type = node_type
        self.children = list(children) if children is not None else []
        self.value = value
        for k, v in kwargs.items():
            setattr(self, k, v)

    def __repr__(self) -> str:
        return f"Node(name={self.name!r}, node_type={self.node_type!r}, children={self.children!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Node):
            return False
        return (
            self.name == other.name
            and self.node_type == other.node_type
            and self.children == other.children
            and self.value == other.value
        )


class FieldNode(Node):
    """AST Node representing a dataset Field operand."""

    def __init__(self, name: str, **kwargs: Any) -> None:
        super().__init__(name=name, node_type="field", **kwargs)


class OperatorNode(Node):
    """AST Node representing an operator call."""

    def __init__(
        self,
        name: str,
        children: list[Node] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(name=name, node_type="operator", children=children, **kwargs)


class ConstantNode(Node):
    """AST Node representing a scalar numeric constant."""

    def __init__(self, value: Any, **kwargs: Any) -> None:
        super().__init__(name=str(value), node_type="constant", value=value, **kwargs)


def from_python_ast(py_node: ast.AST) -> Node:
    """Convert a Python stdlib ast.AST node into a Node tree."""
    if isinstance(py_node, ast.Expression):
        return from_python_ast(py_node.body)
    elif isinstance(py_node, ast.Call):
        func_name = (
            py_node.func.id if isinstance(py_node.func, ast.Name) else str(py_node.func)
        )
        children = [from_python_ast(arg) for arg in py_node.args]
        return OperatorNode(name=func_name, children=children)
    elif isinstance(py_node, ast.BinOp):
        op_name = py_node.op.__class__.__name__.lower()
        left = from_python_ast(py_node.left)
        right = from_python_ast(py_node.right)
        return OperatorNode(name=op_name, children=[left, right])
    elif isinstance(py_node, ast.UnaryOp):
        op_name = py_node.op.__class__.__name__.lower()
        operand = from_python_ast(py_node.operand)
        return OperatorNode(name=op_name, children=[operand])
    elif isinstance(py_node, ast.Name):
        return FieldNode(name=py_node.id)
    elif isinstance(py_node, ast.Constant):
        return ConstantNode(value=py_node.value)
    return Node(name=str(py_node), node_type="unknown")


def parse_ast(expression: str) -> Node:
    """Parse a FASTEXPR formula string into a Node tree."""
    py_tree = ast.parse(expression.strip(), mode="eval")
    return from_python_ast(py_tree)


def extract_field_nodes(root: Node) -> list[Node]:
    """Recursively extract all Field nodes from the Node tree."""
    fields: list[Node] = []

    def _walk(n: Node) -> None:
        if n.node_type == "field" and n.name:
            fields.append(n)
        for child in n.children:
            _walk(child)

    _walk(root)
    return fields


def _is_event_field(field_meta: CatalogField) -> bool:
    """Check whether a catalog field represents an event/sparse announcement dataset."""
    if field_meta.is_event is True:
        return True
    category = str(field_meta.category or "").strip().upper()
    if category in {"EVENT", "EVENTS"}:
        return True
    if field_meta.name in EVENT_TYPE_FIELDS:
        return True
    return False


def check_field_coverage(
    ast_input: Node | ast.AST | str,
    catalog: BrainCatalog,
    min_coverage: float = 0.35,
) -> CoverageGateResult:
    """Check field coverage across candidate AST against catalog metadata.

    Args:
        ast_input: AST root Node, Python ast.AST, or expression string.
        catalog: BrainCatalog containing field metadata.
        min_coverage: Minimum acceptable coverage ratio (default: 0.35).

    Returns:
        CoverageGateResult with passed status, action (ALLOW or BLOCK), and violating details.
    """
    if isinstance(ast_input, str):
        root_node = parse_ast(ast_input)
    elif isinstance(ast_input, ast.AST):
        root_node = from_python_ast(ast_input)
    elif isinstance(ast_input, Node):
        root_node = ast_input
    else:
        raise TypeError(
            f"Expected Node, ast.AST, or str, got {type(ast_input).__name__}"
        )

    field_nodes = extract_field_nodes(root_node)

    # Build field map
    catalog_field_map: dict[str, CatalogField] = {}
    for f in catalog.fields:
        catalog_field_map[f.name] = f
        if f.field_name and f.field_name not in catalog_field_map:
            catalog_field_map[f.field_name] = f

    violating_fields: list[dict[str, Any]] = []
    checked_names: set[str] = set()

    for fn in field_nodes:
        name = fn.name
        if not name or name in checked_names:
            continue
        checked_names.add(name)

        field_meta = catalog_field_map.get(name)
        if field_meta is None:
            continue

        # Skip classification/group unit identifiers
        field_type = str(field_meta.data_type or "").strip().lower()
        field_cat = str(field_meta.category or "").strip().upper()
        if field_type in {"group", "classification"} or field_cat in {
            "GROUP",
            "CLASSIFICATION",
        }:
            continue

        # Event fields are exempt from standard coverage threshold
        if _is_event_field(field_meta):
            continue

        # Check coverage if metadata is available
        if field_meta.coverage is not None and field_meta.coverage < min_coverage:
            violating_fields.append(
                {
                    "field_name": field_meta.name,
                    "coverage": field_meta.coverage,
                    "date_coverage": field_meta.date_coverage,
                    "is_event": False,
                    "category": field_meta.category,
                    "reason": (
                        f"Sparse Field Violation: Field '{field_meta.name}' has coverage "
                        f"{field_meta.coverage:.4f} (< {min_coverage:.2f} threshold)."
                    ),
                }
            )

    if violating_fields:
        violating_names = [v["field_name"] for v in violating_fields]
        return CoverageGateResult(
            passed=False,
            action=CoverageGateAction.BLOCK,
            min_coverage=min_coverage,
            violating_fields=violating_fields,
            message=(
                f"Sparse field coverage violation: {len(violating_fields)} field(s) "
                f"({', '.join(violating_names)}) have coverage below {min_coverage:.2f} threshold. "
                f"High probability of micro-portfolio and CONCENTRATED_WEIGHT (>10%)."
            ),
        )

    return CoverageGateResult(
        passed=True,
        action=CoverageGateAction.ALLOW,
        min_coverage=min_coverage,
        violating_fields=[],
        message="All candidate fields satisfy pre-simulation coverage threshold.",
    )


def evaluate_pre_simulation_coverage(
    expression: str,
    catalog: BrainCatalog,
    min_coverage: float = 0.35,
) -> CoverageGateResult:
    """Convenience wrapper to evaluate expression coverage directly from formula string."""
    return check_field_coverage(expression, catalog, min_coverage=min_coverage)


def _is_positive_constant(node: ast.AST) -> bool:
    """Check if an AST node is a strictly positive constant number."""
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and node.value > 0
    ):
        return True
    return False


def _is_denominator_protected(
    node: ast.AST,
    parent_if_else: bool = False,
    catalog_field_map: dict[str, CatalogField] | None = None,
) -> bool:
    """Check whether denominator expression is protected against division by zero."""
    if parent_if_else:
        return True

    if _is_positive_constant(node):
        return True

    if isinstance(node, ast.Name) and catalog_field_map is not None:
        meta = catalog_field_map.get(node.id)
        if meta is not None and meta.denominator_safe is True:
            return True

    # Check function call: add(..., offset) or max(..., offset)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in {"add", "max"}:
            if any(_is_positive_constant(arg) for arg in node.args):
                return True

    # Check binary addition: expr + offset or offset + expr
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        if _is_positive_constant(node.left) or _is_positive_constant(node.right):
            return True

    return False


class _DivisionShieldTransformer(ast.NodeTransformer):
    """AST visitor that identifies unprotected divisions and shields denominators."""

    def __init__(
        self,
        epsilon: float = 0.001,
        catalog_field_map: dict[str, CatalogField] | None = None,
    ) -> None:
        self.epsilon = epsilon
        self.catalog_field_map = catalog_field_map
        self.unprotected_count = 0
        self.warnings: list[str] = []
        self._if_else_stack: list[ast.Call] = []

    def visit_Call(self, node: ast.Call) -> ast.AST:
        is_if_else = isinstance(node.func, ast.Name) and node.func.id == "if_else"
        if is_if_else:
            self._if_else_stack.append(node)

        self.generic_visit(node)

        if is_if_else:
            self._if_else_stack.pop()

        if (
            isinstance(node.func, ast.Name)
            and node.func.id == "divide"
            and len(node.args) >= 2
        ):
            denom = node.args[1]
            parent_if_else = len(self._if_else_stack) > 0
            if not _is_denominator_protected(
                denom,
                parent_if_else=parent_if_else,
                catalog_field_map=self.catalog_field_map,
            ):
                self.unprotected_count += 1
                denom_repr = ast.unparse(denom)
                call_repr = ast.unparse(node)
                self.warnings.append(
                    f"Unprotected division in '{call_repr}': denominator '{denom_repr}' "
                    f"is not protected with a positive offset. Potential zero-division anomaly."
                )

                # Shield denominator: add(abs(denom), epsilon)
                shield_call = ast.parse(
                    f"add(abs(dummy), {self.epsilon})", mode="eval"
                ).body
                assert isinstance(shield_call, ast.Call)
                inner_abs = shield_call.args[0]
                assert isinstance(inner_abs, ast.Call)

                # If denom is already abs(x), avoid double abs: add(abs(x), eps)
                if (
                    isinstance(denom, ast.Call)
                    and isinstance(denom.func, ast.Name)
                    and denom.func.id == "abs"
                ):
                    inner_abs.args[0] = denom.args[0]
                else:
                    inner_abs.args[0] = denom

                node.args[1] = shield_call

        return node

    def visit_BinOp(self, node: ast.BinOp) -> ast.AST:
        self.generic_visit(node)
        if isinstance(node.op, ast.Div):
            denom = node.right
            parent_if_else = len(self._if_else_stack) > 0
            if not _is_denominator_protected(
                denom,
                parent_if_else=parent_if_else,
                catalog_field_map=self.catalog_field_map,
            ):
                self.unprotected_count += 1
                denom_repr = ast.unparse(denom)
                div_repr = ast.unparse(node)
                self.warnings.append(
                    f"Unprotected division in '{div_repr}': denominator '{denom_repr}' "
                    f"is not protected with a positive offset. Potential zero-division anomaly."
                )

                shield_call = ast.parse(
                    f"add(abs(dummy), {self.epsilon})", mode="eval"
                ).body
                assert isinstance(shield_call, ast.Call)
                inner_abs = shield_call.args[0]
                assert isinstance(inner_abs, ast.Call)

                if (
                    isinstance(denom, ast.Call)
                    and isinstance(denom.func, ast.Name)
                    and denom.func.id == "abs"
                ):
                    inner_abs.args[0] = denom.args[0]
                else:
                    inner_abs.args[0] = denom

                # Transform to canonical FASTEXPR divide(left, add(abs(right), epsilon))
                return ast.Call(
                    func=ast.Name(id="divide", ctx=ast.Load()),
                    args=[node.left, shield_call],
                    keywords=[],
                )

        return node


def lint_safe_division(
    expression: str,
    catalog: BrainCatalog | None = None,
    epsilon: float = 0.001,
) -> SafeDivisionLintResult:
    """Analyze expression to detect unprotected divisions and provide safe shielding.

    Args:
        expression: FASTEXPR expression string.
        catalog: Optional BrainCatalog to check denominator_safe flags.
        epsilon: Positive constant offset used to shield zero denominators (default: 0.001).

    Returns:
        SafeDivisionLintResult with is_safe, unprotected_div_count, warnings, and shielded_expression.
    """
    try:
        tree = ast.parse(expression.strip(), mode="eval")
    except SyntaxError as exc:
        return SafeDivisionLintResult(
            is_safe=False,
            unprotected_div_count=1,
            warnings=[f"Syntax error parsing expression '{expression}': {exc}"],
            shielded_expression=None,
        )

    catalog_field_map: dict[str, CatalogField] | None = None
    if catalog is not None:
        catalog_field_map = {f.name: f for f in catalog.fields}
        for f in catalog.fields:
            if f.field_name and f.field_name not in catalog_field_map:
                catalog_field_map[f.field_name] = f

    transformer = _DivisionShieldTransformer(
        epsilon=epsilon,
        catalog_field_map=catalog_field_map,
    )
    new_tree = transformer.visit(tree)

    is_safe = transformer.unprotected_count == 0
    shielded_expr = ast.unparse(new_tree) if not is_safe else expression

    return SafeDivisionLintResult(
        is_safe=is_safe,
        unprotected_div_count=transformer.unprotected_count,
        warnings=transformer.warnings,
        shielded_expression=shielded_expr,
    )


def auto_shield_division_expression(
    expression: str,
    epsilon: float = 0.001,
) -> str:
    """Deterministically transform unprotected divisions into shielded add(abs(b), epsilon)."""
    lint_res = lint_safe_division(expression, epsilon=epsilon)
    return lint_res.shielded_expression or expression
