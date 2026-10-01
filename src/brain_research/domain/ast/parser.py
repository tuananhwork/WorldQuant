"""FASTEXPR AST parser, depth calculation, operator family detection, and structural decomposition."""

from __future__ import annotations

import math
from typing import Collection

from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.ast.node import ASTNode

_DEFAULT_COMPILER: ExpressionCompiler | None = None


def _get_default_compiler() -> ExpressionCompiler:
    global _DEFAULT_COMPILER
    if _DEFAULT_COMPILER is None:
        _DEFAULT_COMPILER = ExpressionCompiler(default_catalog())
    return _DEFAULT_COMPILER


COMBINER_FUNCTIONS: frozenset[str] = frozenset(
    {"add", "subtract", "multiply", "divide"}
)
COMBINER_OPS: frozenset[str] = frozenset({"+", "-", "*", "/"})
WRAPPER_FUNCTIONS: frozenset[str] = frozenset(
    {
        "group_neutralize",
        "group_scale",
        "group_zscore",
        "scale",
        "rank",
        "ts_decay_linear",
        "ts_mean",
    }
)

CANONICAL_TRAP_SKELETONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("group_rank", "ts_decay_linear"),
        ("group_rank", "ts_decay_exp_window"),
        ("group_rank", "ts_mean"),
        ("group_neutralize", "ts_decay_linear"),
        ("group_neutralize", "ts_decay_exp_window"),
        ("group_neutralize", "ts_mean"),
        ("group_zscore", "ts_decay_linear"),
        ("group_zscore", "ts_decay_exp_window"),
    }
)

MAX_SAME_ROOT_FRACTION: float = 0.6
MAX_CANONICAL_SKELETON_FRACTION: float = 0.5

def _find_call(expr: str, func_name: str) -> tuple[int, int, list[str]] | None:
    """Find the top-level call to func_name in expr.

    Returns (start_idx, end_idx, list_of_top_level_arguments) if found, else None.
    """
    prefix = func_name + "("
    pos = expr.find(prefix)
    if pos == -1:
        return None

    start_idx = pos
    args_start = pos + len(prefix)
    depth = 1
    i = args_start
    args: list[str] = []
    current_arg: list[str] = []

    while i < len(expr):
        char = expr[i]
        if char == "(":
            depth += 1
            current_arg.append(char)
        elif char == ")":
            depth -= 1
            if depth == 0:
                args.append("".join(current_arg).strip())
                end_idx = i + 1
                return start_idx, end_idx, args
            else:
                current_arg.append(char)
        elif char == "," and depth == 1:
            args.append("".join(current_arg).strip())
            current_arg = []
        else:
            current_arg.append(char)
        i += 1
    return None


SUPPORTED_GROUP_OPERATORS: tuple[str, ...] = (
    "group_neutralize",
    "group_zscore",
    "group_scale",
    "group_rank",
)

SUPPORTED_SMOOTHING_OPERATORS: tuple[str, ...] = (
    "ts_decay_linear",
    "ts_mean",
    "ts_decay_exp_window",
)


def _detect_group_call(expr: str) -> tuple[str, int, int, list[str]] | None:
    """Detect top-level supported group operator call in expr."""
    trimmed = expr.strip()
    for op in SUPPORTED_GROUP_OPERATORS:
        prefix = op + "("
        if trimmed.startswith(prefix):
            res = _find_call(expr, op)
            if res is not None and len(res[2]) == 2:
                return op, res[0], res[1], res[2]
    return None


def _detect_top_smoothing_call(expr: str) -> tuple[str, int, int, list[str]] | None:
    """Detect top-level supported smoothing operator call in expr."""
    trimmed = expr.strip()
    for op in SUPPORTED_SMOOTHING_OPERATORS:
        prefix = op + "("
        if trimmed.startswith(prefix):
            res = _find_call(expr, op)
            if res is not None and len(res[2]) >= 2:
                return op, res[0], res[1], res[2]
    return None


def _find_smoothing_call(expr: str) -> tuple[str, int, int, list[str]] | None:
    """Find the earliest occurrence of any supported smoothing operator in expr."""
    best: tuple[str, int, int, list[str]] | None = None
    best_pos = len(expr) + 1
    for op in SUPPORTED_SMOOTHING_OPERATORS:
        res = _find_call(expr, op)
        if res is not None and len(res[2]) >= 2:
            if res[0] < best_pos:
                best_pos = res[0]
                best = (op, res[0], res[1], res[2])
    return best


def _format_smoothing(core: str, smoothing_op: str, decay: int | str) -> str:
    """Format smoothing operator expression."""
    if smoothing_op == "ts_decay_exp_window":
        return f"ts_decay_exp_window({core}, {decay}, 0.5)"
    return f"{smoothing_op}({core}, {decay})"


def _format_group_op(core: str, group_op: str, group: str) -> str:
    """Format group operator expression."""
    return f"{group_op}({core}, {group})"




def parse_fast_expr(expression: str) -> ASTNode:
    """Parse a valid FASTEXPR string into an ASTNode syntax tree."""
    tokens = ExpressionCompiler._tokenize(expression)
    pos = 0

    def parse_expr() -> ASTNode:
        return parse_additive()

    def parse_additive() -> ASTNode:
        nonlocal pos
        node = parse_multiplicative()
        while pos < len(tokens) and tokens[pos].value in ("+", "-"):
            op = tokens[pos].value
            pos += 1
            right = parse_multiplicative()
            node = ASTNode(kind="binary_op", value=op, children=[node, right])
        return node

    def parse_multiplicative() -> ASTNode:
        nonlocal pos
        node = parse_primary()
        while pos < len(tokens) and tokens[pos].value in ("*", "/"):
            op = tokens[pos].value
            pos += 1
            right = parse_primary()
            node = ASTNode(kind="binary_op", value=op, children=[node, right])
        return node

    def parse_primary() -> ASTNode:
        nonlocal pos
        if pos >= len(tokens):
            raise ValueError("Unexpected end of expression tokens")
        tok = tokens[pos]
        pos += 1

        if tok.value in ("+", "-"):
            child = parse_primary()
            return ASTNode(kind="unary_op", value=tok.value, children=[child])

        if tok.value == "(":
            sub = parse_expr()
            if pos < len(tokens) and tokens[pos].value == ")":
                pos += 1
            return sub

        if tok.kind == "number":
            return ASTNode(kind="number", value=tok.value)

        if tok.kind == "name":
            name = tok.value
            if pos < len(tokens) and tokens[pos].value == "(":
                pos += 1
                args: list[ASTNode] = []
                if pos < len(tokens) and tokens[pos].value == ")":
                    pos += 1
                else:
                    while True:
                        args.append(parse_expr())
                        if pos < len(tokens) and tokens[pos].value == ",":
                            pos += 1
                        elif pos < len(tokens) and tokens[pos].value == ")":
                            pos += 1
                            break
                        else:
                            break
                return ASTNode(kind="function", value=name, children=args)
            else:
                return ASTNode(kind="field", value=name)

        raise ValueError(f"Unexpected token: {tok.value}")

    return parse_expr()


def get_ast_depth(expr_or_node: str | ASTNode) -> int:
    """Compute the maximum depth of an AST expression or ASTNode.

    A leaf node (field, constant, number) has depth 1.
    Unary/binary ops or function calls add 1 to the maximum child depth.
    Returns 0 if the expression is empty or cannot be parsed.
    """
    if isinstance(expr_or_node, ASTNode):
        node = expr_or_node
    else:
        if not expr_or_node or not str(expr_or_node).strip():
            return 0
        try:
            node = parse_fast_expr(str(expr_or_node).strip())
        except Exception:
            return 0

    def _calc_depth(n: ASTNode) -> int:
        effective_children = n.children or n.args
        if not effective_children:
            return 1
        return 1 + max(_calc_depth(c) for c in effective_children)

    return _calc_depth(node)


def contains_operator_family(
    expr: str,
    family: Collection[str],
) -> bool:
    """Check whether an expression contains any operator in the specified family."""
    if not expr or not family:
        return False
    target_set = {f.lower().strip() for f in family if f}
    try:
        node = parse_fast_expr(expr.strip())
        ops_in_expr: set[str] = set()

        def _collect_ops(n: ASTNode) -> None:
            val = (n.value or n.name or "").lower().strip()
            effective_children = n.children or n.args
            if effective_children or n.kind in (
                "function",
                "operator",
                "binary_op",
                "unary_op",
            ):
                if val:
                    ops_in_expr.add(val)
            for c in effective_children:
                _collect_ops(c)

        _collect_ops(node)
        return bool(ops_in_expr & target_set)
    except Exception:
        clean_expr = expr.lower()
        return any(op in clean_expr for op in target_set)


_DEFAULT_COMPILER: ExpressionCompiler | None = None




def _has_outer_matching_parens(expression: str) -> bool:
    """Check if the entire expression is enclosed in a single matching pair of parentheses."""
    trimmed = expression.strip()
    if not (trimmed.startswith("(") and trimmed.endswith(")")):
        return False
    depth = 0
    for i, char in enumerate(trimmed):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return i == len(trimmed) - 1
    return False




def decompose_signal_components(expression: str) -> list[str]:
    """Decompose complex compound alpha expression into independent sub-signal components.

    e.g. "add(ts_rank(volume, 5), group_rank(close, sector))"
         -> ["ts_rank(volume, 5)", "group_rank(close, sector)"]
    """
    clean = expression.strip()
    try:
        ast = parse_fast_expr(clean)
    except Exception:
        return [clean]

    # Unwrap outer wrappers (e.g. group_neutralize, rank, scale) if core is compound
    curr = ast
    while True:
        if (
            curr.kind == "function"
            and curr.value in WRAPPER_FUNCTIONS
            and curr.children
        ):
            first_child = curr.children[0]
            if (
                (
                    first_child.kind == "function"
                    and first_child.value in COMBINER_FUNCTIONS
                )
                or (
                    first_child.kind == "binary_op"
                    and first_child.value in COMBINER_OPS
                )
                or (
                    first_child.kind == "function"
                    and first_child.value in WRAPPER_FUNCTIONS
                )
            ):
                curr = first_child
                continue
        break

    def _extract(node: ASTNode) -> list[str]:
        if node.kind == "function" and node.value in COMBINER_FUNCTIONS:
            res: list[str] = []
            for child in node.children:
                if (
                    node.value in ("add", "subtract")
                    and child.kind == "function"
                    and child.value in ("add", "subtract")
                ):
                    res.extend(_extract(child))
                elif (
                    node.value == "multiply"
                    and child.kind == "function"
                    and child.value == "multiply"
                ):
                    res.extend(_extract(child))
                elif (
                    node.value in ("add", "subtract")
                    and child.kind == "binary_op"
                    and child.value in ("+", "-")
                ):
                    res.extend(_extract(child))
                elif (
                    node.value == "multiply"
                    and child.kind == "binary_op"
                    and child.value == "*"
                ):
                    res.extend(_extract(child))
                else:
                    res.append(child.to_expr())
            return res
        elif node.kind == "binary_op" and node.value in COMBINER_OPS:
            res_bin: list[str] = []
            for child in node.children:
                if (
                    node.value in ("+", "-")
                    and child.kind == "binary_op"
                    and child.value in ("+", "-")
                ):
                    res_bin.extend(_extract(child))
                elif (
                    node.value == "*"
                    and child.kind == "binary_op"
                    and child.value == "*"
                ):
                    res_bin.extend(_extract(child))
                elif (
                    node.value in ("+", "-")
                    and child.kind == "function"
                    and child.value in ("add", "subtract")
                ):
                    res_bin.extend(_extract(child))
                elif (
                    node.value == "*"
                    and child.kind == "function"
                    and child.value == "multiply"
                ):
                    res_bin.extend(_extract(child))
                else:
                    res_bin.append(child.to_expr())
            return res_bin
        return [node.to_expr()]

    components = _extract(curr)
    out = [c.strip() for c in components if c.strip()]
    return out or [clean]




def extract_expression_root_signature(expression: str) -> str:
    """Extract the root-operator signature of a FASTEXPR expression.

    Returns the outermost operator name as a string, or an empty string if the
    expression cannot be parsed or is a bare field reference.

    Examples::

        extract_expression_root_signature("group_rank(ts_decay_linear(close, 10), subindustry)")
        # -> "group_rank"

        extract_expression_root_signature("ts_decay_linear(rank(close), 10)")
        # -> "ts_decay_linear"

        extract_expression_root_signature("close")
        # -> ""
    """
    if not expression or not isinstance(expression, str):
        return ""
    try:
        node = parse_fast_expr(expression.strip())
    except Exception:
        return ""
    if node.kind in ("function", "operator", "binary_op") and node.value:
        return node.value.strip().lower()
    return ""


def extract_expression_skeleton(expression: str) -> tuple[str, str]:
    """Extract a two-level structural skeleton (root_op, first_child_op).

    Returns a tuple of the outermost operator name and the outermost operator
    of its first argument (first child).  Either component may be an empty
    string when the level does not exist.

    Examples::

        extract_expression_skeleton("group_rank(ts_decay_linear(close, 10), subindustry)")
        # -> ("group_rank", "ts_decay_linear")

        extract_expression_skeleton("ts_decay_linear(rank(close), 10)")
        # -> ("ts_decay_linear", "rank")

        extract_expression_skeleton("close")
        # -> ("", "")
    """
    if not expression or not isinstance(expression, str):
        return ("", "")
    try:
        node = parse_fast_expr(expression.strip())
    except Exception:
        return ("", "")

    root_op = ""
    if node.kind in ("function", "operator", "binary_op") and node.value:
        root_op = node.value.strip().lower()

    # Find the first non-literal child to extract its operator name
    children = node.children or node.args or []
    child_op = ""
    for child in children:
        if child.kind in ("function", "operator", "binary_op") and child.value:
            child_op = child.value.strip().lower()
            break

    return (root_op, child_op)


def is_canonical_trap_skeleton(expression: str) -> bool:
    """Return True when the expression matches a known canonical two-branch trap skeleton.

    A canonical trap skeleton is defined by an outer *group operator* wrapping
    an inner *time-series smoothing operator* as the dominant structural pattern
    (e.g. group_rank(ts_decay_linear(...), subindustry)).

    This is a *structural* check only -- it does not evaluate the expression's
    economic validity.
    """
    skeleton = extract_expression_skeleton(expression)
    return skeleton in CANONICAL_TRAP_SKELETONS


def filter_batch_canonical_trap(
    expressions: list[str],
    *,
    max_same_root_fraction: float = MAX_SAME_ROOT_FRACTION,
    max_canonical_skeleton_fraction: float = MAX_CANONICAL_SKELETON_FRACTION,
) -> list[str]:
    """Filter a candidate batch to prevent canonical two-branch trap domination.

    Two structural constraints are enforced:

    1. **Same-root constraint**: no single root operator may account for more
       than *max_same_root_fraction* of the batch.  When the limit is exceeded
       the excess candidates with that root are dropped (keeping the
       highest-priority ones -- i.e. those appearing earliest in the list).

    2. **Canonical skeleton constraint**: the CANONICAL_TRAP_SKELETONS set
       of (outer_group_op, inner_smoothing_op) patterns may not account for
       more than *max_canonical_skeleton_fraction* of the batch in aggregate.
       Excess canonical-skeleton candidates are dropped.

    The function is *order-preserving*: retained candidates keep their
    relative position from the input list.

    Args:
        expressions: Ordered list of expression strings (earlier = higher priority).
        max_same_root_fraction: Upper bound on any single root operator's share.
        max_canonical_skeleton_fraction: Upper bound on canonical skeleton share.

    Returns:
        A filtered list respecting both structural-diversity constraints.
    """
    if not expressions:
        return []

    n = len(expressions)
    max_same_root = max(1, int(math.ceil(n * max_same_root_fraction)))
    max_canonical = max(1, int(math.ceil(n * max_canonical_skeleton_fraction)))

    root_counts: dict[str, int] = {}
    canonical_count = 0
    retained: list[str] = []

    for expr in expressions:
        root = extract_expression_root_signature(expr)
        skeleton = extract_expression_skeleton(expr)
        is_canonical = skeleton in CANONICAL_TRAP_SKELETONS

        # Check per-root cap
        if root:
            current_root_count = root_counts.get(root, 0)
            if current_root_count >= max_same_root:
                continue  # Drop: same-root cap exceeded

        # Check canonical-skeleton cap
        if is_canonical and canonical_count >= max_canonical:
            continue  # Drop: canonical skeleton cap exceeded

        # Accept
        if root:
            root_counts[root] = root_counts.get(root, 0) + 1
        if is_canonical:
            canonical_count += 1
        retained.append(expr)

    return retained

