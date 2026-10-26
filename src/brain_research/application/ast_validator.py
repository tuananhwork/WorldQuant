"""AST Validation and Semantic Unit Verification Module for FASTEXPR."""

from __future__ import annotations

import re

from brain_research.domain.alpha import (
    BrainCatalog,
    CatalogField,
    ExpressionCompiler,
    ExpressionValidation,
    ExpressionValidationError,
    default_catalog,
)
from brain_research.domain.expression_limits import (
    MAX_GROUP_OPERATOR_NESTING,
    MAX_PARALLEL_RANKS,
    MAX_RANK_NESTING,
    MAX_RAW_ADD_OPERATORS,
)
from brain_research.domain.transformations import (
    ASTNode,
    has_unconstrained_divide,
    parse_fast_expr,
)
from brain_research.domain.unit_validation import (
    candidate_validation_errors,
    expression_validation_errors,
)

__all__ = [
    "StrictAstPreflightValidator",
    "check_add_accumulation",
    "check_days_from_last_change_composition",
    "check_derivative_zscore_safety",
    "check_derivative_timeseries_safety",
    "check_group_operator_nesting",
    "compute_group_operator_depth",
    "check_group_operator_unit_and_arity",
    "check_normalize_arity",
    "check_rank_hygiene",
    "compute_rank_topology",
    "has_incompatible_vector_operator",
    "validate_ast_expression",
    "validate_densify_units",
    "validate_event_compatibility",
    "is_event_field",
    "candidate_validation_errors",
    "expression_validation_errors",
    "ExpressionCompiler",
    "ExpressionValidation",
    "ExpressionValidationError",
    "sanitize_fastexpr_syntax",
]

GROUP_FIELDS_ALLOWLIST: frozenset[str] = frozenset(
    {
        "subindustry",
        "industry",
        "sector",
        "exchange",
        "market",
        "country",
    }
)


def sanitize_fastexpr_syntax(expression: str) -> str:
    """Pre-sanitize raw FASTEXPR string by converting informal infix comparisons to functional form.

    Transforms infix comparison operators (>, <, >=, <=, ==, !=) commonly emitted in conditional
    statements (if_else, trade_when) into valid FASTEXPR functional operators (greater, less, etc.).
    """
    if not expression or not any(c in expression for c in (">", "<", "==", "!=")):
        return expression

    expr = expression
    op_map = {
        ">=": "greater_equal",
        "<=": "less_equal",
        ">": "greater",
        "<": "less",
        "==": "equal",
        "!=": "not_equal",
    }

    def replace_infix(match: re.Match[str]) -> str:
        left = match.group(1).strip()
        op = match.group(2).strip()
        right = match.group(3).strip()
        fn = op_map.get(op, "greater")
        return f"{fn}({left}, {right})"

    pattern_if_else = re.compile(
        r"if_else\s*\(\s*(.+?)\s*(>=|<=|>|<|==|!=)\s*([^,]+?)\s*,"
    )
    pattern_trade_when = re.compile(
        r"trade_when\s*\(\s*(.+?)\s*(>=|<=|>|<|==|!=)\s*([^,]+?)\s*,"
    )

    for _ in range(5):
        new_expr = pattern_if_else.sub(lambda m: f"if_else({replace_infix(m)},", expr)
        new_expr = pattern_trade_when.sub(
            lambda m: f"trade_when({replace_infix(m)},", new_expr
        )
        if new_expr == expr:
            break
        expr = new_expr

    return expr


def validate_ast_expression(
    expression: str,
    catalog: BrainCatalog | None = None,
) -> ExpressionValidation:
    """Validate a FASTEXPR expression against the catalog AST and semantic unit rules."""
    active_catalog = catalog if catalog is not None else default_catalog()
    return ExpressionCompiler(active_catalog).validate(expression)


def validate_densify_units(
    arg: str,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str | None]:
    """Verify that an operand passed to 'densify' represents a valid Group unit.

    Returns:
        (True, None) if operand is a valid Group unit.
        (False, error_message) if operand is a continuous/matrix or invalid input.
    """
    clean_arg = arg.strip()
    active_catalog = catalog if catalog is not None else default_catalog()

    # Direct check against allowlist
    if clean_arg in GROUP_FIELDS_ALLOWLIST:
        return True, None

    # If clean_arg is an expression (e.g. bucket(...)), check its unit via compiler
    if "(" in clean_arg and clean_arg.endswith(")"):
        v = ExpressionCompiler(active_catalog).validate(clean_arg)
        if v.valid and v.unit == "Group":
            return True, None

    # Check catalog metadata if available
    field_meta = (
        active_catalog.field_map.get(clean_arg)
        if hasattr(active_catalog, "field_map")
        else None
    )
    if field_meta is None:
        # Search fields in catalog
        matched = [
            f
            for f in active_catalog.fields
            if f.name == clean_arg or f.field_name == clean_arg
        ]
        if matched:
            field_meta = matched[0]

    if field_meta is not None:
        data_type = str(field_meta.data_type or "").lower()
        category = str(field_meta.category or "").lower()
        unit = str(field_meta.unit or "").lower()
        if (
            data_type in {"group", "classification"}
            or category in {"classification", "group"}
            or "group" in unit
            or clean_arg in GROUP_FIELDS_ALLOWLIST
        ):
            return True, None

        return (
            False,
            f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit "
            f"(e.g. subindustry, sector, exchange), but found continuous/matrix input '{clean_arg}' "
            f"(type={data_type}, unit={unit}).",
        )

    # If it's a known non-group field or unknown matrix expression
    return (
        False,
        f"SEMANTIC_DENSIFY_UNIT_MISMATCH: densify operator expects a Group unit "
        f"(e.g. subindustry, sector, exchange), but found continuous/matrix input '{clean_arg}'.",
    )


def is_event_field(field: CatalogField) -> bool:
    """Determine whether a catalog field represents an event data type."""
    if field.is_event is True:
        return True
    data_type = str(field.data_type or "").strip().lower()
    return data_type in {"event", "event_type", "event-type"}


def validate_event_compatibility(
    expression: str,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str | None]:
    """Verify that an expression does not use raw event fields in operators that do not support events.

    Returns:
        (True, None) if expression is event-compatible.
        (False, error_message) if expression has incompatible event usage.
    """
    active_catalog = catalog if catalog is not None else default_catalog()
    validation = ExpressionCompiler(active_catalog).validate(expression)
    for err in validation.error_details:
        if err.rule_code == "SEMANTIC_EVENT_TYPE_INCOMPATIBLE":
            return False, err.message
    return True, None


LOGICAL_COMPARISON_OPS: frozenset[str] = frozenset(
    {
        "and",
        "or",
        "equal",
        "not",
        "less",
        "greater",
        "not_equal",
        "less_equal",
        "greater_equal",
    }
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


def check_group_logical_operators(
    expression: str,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str | None]:
    """Reject logical/comparison operators operating directly on group/industry fields."""
    group_fields_set = set(GROUP_FIELDS_ALLOWLIST)
    active_catalog = catalog if catalog is not None else default_catalog()
    if active_catalog and hasattr(active_catalog, "fields"):
        for f in active_catalog.fields:
            dt = str(getattr(f, "data_type", "") or "").lower()
            u = str(getattr(f, "unit", "") or "").lower()
            cat = str(getattr(f, "category", "") or "").lower()
            if (
                dt in {"group", "classification"}
                or u == "group"
                or cat in {"group", "classification"}
            ):
                group_fields_set.add(f.name)
                fname = getattr(f, "field_name", None)
                if fname:
                    group_fields_set.add(str(fname))

    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|[(),]", expression)
    for i, tok in enumerate(tokens):
        if (
            tok.lower() in LOGICAL_COMPARISON_OPS
            and i + 1 < len(tokens)
            and tokens[i + 1] == "("
        ):
            depth = 1
            j = i + 2
            current_arg_tokens = []
            args_tokens_list = []
            while j < len(tokens) and depth > 0:
                t = tokens[j]
                if t == "(":
                    depth += 1
                    current_arg_tokens.append(t)
                elif t == ")":
                    depth -= 1
                    if depth > 0:
                        current_arg_tokens.append(t)
                elif t == "," and depth == 1:
                    args_tokens_list.append(current_arg_tokens)
                    current_arg_tokens = []
                else:
                    current_arg_tokens.append(t)
                j += 1
            if current_arg_tokens:
                args_tokens_list.append(current_arg_tokens)

            for arg_toks in args_tokens_list:
                if len(arg_toks) == 1 and arg_toks[0].lower() in group_fields_set:
                    return True, (
                        f"SEMANTIC_LOGICAL_GROUP_MISMATCH: Group input '{arg_toks[0]}' cannot be used as logical input in '{tok}'"
                    )
                elif len(arg_toks) <= 2 and any(
                    t.lower() in group_fields_set for t in arg_toks
                ):
                    for t in arg_toks:
                        if t.lower() in group_fields_set:
                            return True, (
                                f"SEMANTIC_LOGICAL_GROUP_MISMATCH: Group input '{t}' cannot be used as logical input in '{tok}'"
                            )

    return False, None


def check_group_operator_unit_and_arity(
    expression: str,
    catalog: BrainCatalog | None = None,
) -> tuple[bool, str | None]:
    """Reject expressions with group operators ('group_neutralize', 'group_rank', 'group_zscore', 'group_scale') having invalid arity or wrong unit for the 2nd argument (group parameter)."""
    group_ops = {"group_neutralize", "group_rank", "group_zscore", "group_scale"}
    group_allowlist = set(GROUP_FIELDS_ALLOWLIST)
    group_allowlist.add("group")

    active_catalog = catalog if catalog is not None else default_catalog()
    if active_catalog and hasattr(active_catalog, "fields"):
        for f in active_catalog.fields:
            dt = str(getattr(f, "data_type", "") or "").lower()
            u = str(getattr(f, "unit", "") or "").lower()
            cat = str(getattr(f, "category", "") or "").lower()
            if (
                dt in {"group", "classification"}
                or u == "group"
                or cat in {"group", "classification"}
            ):
                group_allowlist.add(f.name.lower())
                fname = getattr(f, "field_name", None)
                if fname:
                    group_allowlist.add(str(fname).lower())

    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|\d+(?:\.\d+)?|[(),]", expression)
    for i, tok in enumerate(tokens):
        tok_lower = tok.lower()
        if tok_lower in group_ops and i + 1 < len(tokens) and tokens[i + 1] == "(":
            depth = 1
            j = i + 2
            current_arg_tokens = []
            args_tokens_list = []
            while j < len(tokens) and depth > 0:
                t = tokens[j]
                if t == "(":
                    depth += 1
                    current_arg_tokens.append(t)
                elif t == ")":
                    depth -= 1
                    if depth > 0:
                        current_arg_tokens.append(t)
                elif t == "," and depth == 1:
                    args_tokens_list.append(current_arg_tokens)
                    current_arg_tokens = []
                else:
                    current_arg_tokens.append(t)
                j += 1
            if current_arg_tokens:
                args_tokens_list.append(current_arg_tokens)

            if len(args_tokens_list) != 2:
                return True, (
                    f"OPERATOR_ARITY_MISMATCH: group operator '{tok}' expects exactly 2 arguments {tok}(expr, group), "
                    f"but received {len(args_tokens_list)} arguments."
                )

            arg2_tokens = args_tokens_list[1]
            arg2_str = "".join(arg2_tokens).strip().lower()
            if arg2_str not in group_allowlist:
                return True, (
                    f"SEMANTIC_GROUP_OPERATOR_UNIT_MISMATCH: group operator '{tok}' expects a valid Group classification field "
                    f"(subindustry, sector, industry, group, exchange, market) as 2nd argument at index 1, "
                    f"but found '{arg2_str}'."
                )

    return False, None


def check_normalize_arity(expression: str) -> tuple[bool, str | None]:
    """Reject expressions where 'normalize' operator is called with invalid arity (must be exactly 1 argument 'normalize(x)')."""
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_.]*|\d+(?:\.\d+)?|[(),]", expression)
    for i, tok in enumerate(tokens):
        if tok.lower() == "normalize" and i + 1 < len(tokens) and tokens[i + 1] == "(":
            depth = 1
            j = i + 2
            args_count = 0
            has_tokens_in_arg = False
            while j < len(tokens) and depth > 0:
                t = tokens[j]
                if t == "(":
                    depth += 1
                    has_tokens_in_arg = True
                elif t == ")":
                    depth -= 1
                    if depth == 0:
                        if has_tokens_in_arg:
                            args_count += 1
                        break
                    has_tokens_in_arg = True
                elif t == "," and depth == 1:
                    if has_tokens_in_arg:
                        args_count += 1
                    has_tokens_in_arg = False
                else:
                    has_tokens_in_arg = True
                j += 1
            if args_count != 1:
                return True, (
                    f"OPERATOR_ARITY_MISMATCH: operator 'normalize' expects exactly 1 argument normalize(x), "
                    f"but received {args_count} arguments."
                )
    return False, None


def check_derivative_timeseries_safety(expression: str) -> tuple[bool, str | None]:
    """Check if expression applies direct ts_delta or ts_zscore on discrete step/derivative fields prone to zero variance.

    Returns:
        (True, None) if safe.
        (False, error_message) if expression directly wraps ts_delta/ts_zscore over discrete step/derivative fields
        without smoothing (e.g. ts_decay_linear or ts_mean).
    """
    pattern = r"\b(ts_zscore|ts_delta)\s*\(\s*([a-zA-Z0-9_]+)\s*,"
    for match in re.finditer(pattern, expression, re.IGNORECASE):
        op_name = match.group(1).lower()
        field_name = match.group(2).lower()
        if any(
            suffix in field_name
            for suffix in ("_derivative", "_diff", "_change", "revision_rank", "sparse")
        ):
            return False, (
                f"DISCRETE_DERIVATIVE_TIMESERIES_UNSTABLE (SPARSE_DERIVATIVE_ZSCORE): Field '{field_name}' in '{op_name}' has discrete step-variance; "
                f"smooth using ts_decay_linear/ts_mean or use ts_rank({field_name}, window) instead."
            )
    return True, None


def check_derivative_zscore_safety(expression: str) -> tuple[bool, str | None]:
    """Backward-compatible alias for check_derivative_timeseries_safety."""
    return check_derivative_timeseries_safety(expression)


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


def check_group_operator_nesting(
    expression: str,
    max_depth: int = MAX_GROUP_OPERATOR_NESTING,
) -> tuple[bool, str | None]:
    """Reject expressions nesting group operators more than max_depth levels deep.

    Stacking 3+ group operators destroys underlying cross-sectional variance and dilutes signal.
    """
    depth = compute_group_operator_depth(expression)
    if depth > max_depth:
        return True, (
            f"EXCESSIVE_GROUP_OPERATOR_NESTING: group operator nesting depth ({depth} > {max_depth}) "
            "destroys cross-sectional variance and dilutes true alpha signal"
        )
    return False, None


def check_event_operator_compatibility(
    expression: str, catalog: BrainCatalog | None = None
) -> tuple[bool, str | None]:
    """Check if time-series operators like ts_backfill are improperly applied to event fields.

    WorldQuant Brain throws a hard simulation error:
    'Operator ts_backfill does not support event inputs'.
    """
    field_map: dict[str, CatalogField] = {}
    if catalog is not None and hasattr(catalog, "fields"):
        for f in catalog.fields:
            if hasattr(f, "name"):
                field_map[f.name.lower()] = f

    pattern = r"ts_backfill\s*\(\s*([a-zA-Z0-9_]+)\s*,"
    for match in re.finditer(pattern, expression, re.IGNORECASE):
        field_name = match.group(1).lower()
        is_event = False
        fld = field_map.get(field_name)
        if fld is not None:
            if is_event_field(fld):
                is_event = True
            elif getattr(fld, "data_type", "") == "vector" and (
                "event" in field_name
                or getattr(fld, "category", "").lower() in ("news", "event")
            ):
                is_event = True
        if not is_event:
            # Fallback heuristic: event in field name or known event naming conventions
            if "event" in field_name or "qevent" in field_name:
                is_event = True
        if is_event:
            return True, (
                f"INCOMPATIBLE_EVENT_OPERATOR: Operator 'ts_backfill' does not support event inputs for field '{field_name}'. "
                f"Event inputs must not be passed to continuous matrix time-series operators."
            )
    return False, None


def has_incompatible_vector_operator(
    expression: str, catalog: BrainCatalog | None = None
) -> tuple[bool, str | None]:
    """Check if continuous matrix/time-series operators receive un-aggregated vector fields.

    WorldQuant Brain vector fields (e.g. analyst estimates or multi-value event records)
    must be aggregated into continuous matrix series using vec_avg(x) or vec_sum(x)
    before being passed to time-series or cross-sectional operators.
    """
    if not expression:
        return False, None

    active_catalog = catalog
    if active_catalog is None:
        try:
            from brain_research.domain.alpha import resolve_active_catalog

            active_catalog = resolve_active_catalog()
        except Exception:
            active_catalog = default_catalog()

    vector_fields: dict[str, str] = {}
    if active_catalog and hasattr(active_catalog, "fields"):
        for f in active_catalog.fields:
            if str(getattr(f, "data_type", "") or "").strip().lower() == "vector":
                name = getattr(f, "name", None)
                if name:
                    vector_fields[name.lower()] = name
                field_name = getattr(f, "field_name", None)
                if field_name:
                    vector_fields[field_name.lower()] = field_name
    if active_catalog and hasattr(active_catalog, "field_map"):
        for fname, f in active_catalog.field_map.items():
            if str(getattr(f, "data_type", "") or "").strip().lower() == "vector":
                vector_fields[fname.lower()] = fname
                name = getattr(f, "name", None)
                if name:
                    vector_fields[name.lower()] = name

    if not vector_fields:
        return False, None

    try:
        ast = parse_fast_expr(expression)
    except Exception:
        for vf_lower, vf_orig in vector_fields.items():
            pattern = rf"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(\s*{re.escape(vf_lower)}\b"
            for m in re.finditer(pattern, expression, re.IGNORECASE):
                op_name = m.group(1)
                if not op_name.lower().startswith("vec_"):
                    return True, (
                        f"INCOMPATIBLE_VECTOR_OPERATOR: Operator '{op_name}' does not support raw vector input '{vf_orig}'. "
                        f"Aggregate vector fields with vec_avg({vf_orig}) or vec_sum({vf_orig}) first."
                    )
        return False, None

    def _walk(node: ASTNode) -> tuple[bool, str | None]:
        children = node.children or node.args or []
        op_name = (node.value or node.name or "").strip()
        op_lower = op_name.lower()
        is_op = (
            getattr(node, "kind", "")
            in ("function", "operator", "binary_op", "unary_op")
            or getattr(node, "node_type", "") == "operator"
            or bool(children)
        )

        if is_op and not op_lower.startswith("vec_"):
            for child in children:
                child_children = child.children or child.args or []
                child_kind = getattr(child, "kind", "")
                child_type = getattr(child, "node_type", "")
                is_leaf = (
                    not child_children
                    and (child_kind in ("field", "") or child_type in ("field", ""))
                    and child_kind not in ("number", "constant")
                    and child_type not in ("constant", "operator")
                )
                if is_leaf:
                    field_name = (child.value or child.name or "").strip()
                    if field_name.lower() in vector_fields:
                        orig_name = vector_fields.get(field_name.lower(), field_name)
                        return True, (
                            f"INCOMPATIBLE_VECTOR_OPERATOR: Operator '{op_name}' does not support raw vector input '{orig_name}'. "
                            f"Aggregate vector fields with vec_avg({orig_name}) or vec_sum({orig_name}) first."
                        )

        for child in children:
            has_err, err = _walk(child)
            if has_err:
                return True, err

        return False, None

    return _walk(ast)


def check_piecewise_returns_conditioning(expression: str) -> tuple[bool, str | None]:
    """Detect and reject formulas containing excessive or nested piecewise if_else conditioning on returns."""
    if (
        not expression
        or "if_else" not in expression.lower()
        or "returns" not in expression.lower()
    ):
        return False, None
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return False, None

    if_else_returns_count = 0

    def _walk(node: ASTNode) -> None:
        nonlocal if_else_returns_count
        op_name = (node.value or node.name or "").strip().lower()
        if op_name == "if_else":
            children = node.children or node.args or []
            if children:
                cond_expr = (
                    children[0].to_expr().lower()
                    if hasattr(children[0], "to_expr")
                    else str(children[0]).lower()
                )
                if "returns" in cond_expr:
                    if_else_returns_count += 1
        for child in node.children or node.args or []:
            _walk(child)

    _walk(ast)
    if if_else_returns_count >= 2:
        return True, (
            "EXCESSIVE_PIECEWISE_IF_ELSE_CONDITIONING: multiple piecewise if_else clauses on returns "
            "destroy cross-sectional rank variance; use continuous monotonic transformations."
        )
    return False, None


def check_arbitrary_magic_weights(expression: str) -> tuple[bool, str | None]:
    """Detect and reject formulas using arbitrary magic constant multipliers like multiply(0.7, X)."""
    if not expression:
        return False, None
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return False, None

    def _walk(node: ASTNode) -> tuple[bool, str | None]:
        op_name = (node.value or node.name or "").strip().lower()
        children = node.children or node.args or []
        if op_name == "multiply" and len(children) == 2:
            for child in children:
                val_str = (child.value or child.name or "").strip()
                try:
                    float_val = float(val_str)
                    if float_val not in (-1.0, 0.0, 1.0, 2.0, 0.5):
                        c0_expr = (
                            children[0].to_expr()
                            if hasattr(children[0], "to_expr")
                            else str(children[0])
                        )
                        c1_expr = (
                            children[1].to_expr()
                            if hasattr(children[1], "to_expr")
                            else str(children[1])
                        )
                        return True, (
                            f"ARBITRARY_MAGIC_WEIGHTS: constant scaling multiplier '{val_str}' in multiply({c0_expr}, {c1_expr}) "
                            f"is an arbitrary magic weight; combine factors additively with rank uniformization or volatility weighting."
                        )
                except ValueError:
                    pass
        for child in children:
            has_err, err = _walk(child)
            if has_err:
                return True, err
        return False, None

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


def check_homogeneous_quantile_alignment(expression: str) -> tuple[bool, str | None]:
    """Reject expressions performing addition/subtraction between bounded quantile space and raw unranked continuous metrics (ADR-168)."""
    if not expression or not any(
        op in expression.lower() for op in ("subtract", "add")
    ):
        return False, None
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return False, None

    errors: list[str] = []

    def _walk(node: ASTNode) -> None:
        val = (
            str(getattr(node, "value", None) or getattr(node, "name", ""))
            .lower()
            .strip()
        )
        children = getattr(node, "children", None) or getattr(node, "args", []) or []
        if val in ("subtract", "add") and len(children) >= 2:
            left_space = _get_node_metric_space(children[0])
            right_space = _get_node_metric_space(children[1])

            is_left_quantile = left_space == "QUANTILE"
            is_right_quantile = right_space == "QUANTILE"
            is_left_raw = left_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT")
            is_right_raw = right_space in ("CONTINUOUS_RAW", "CONTINUOUS_PRODUCT")

            if (is_left_quantile and is_right_raw) or (
                is_right_quantile and is_left_raw
            ):
                msg = (
                    f"HETEROGENEOUS_QUANTILE_ALIGNMENT: Arithmetic '{val}' combines bounded quantile rank space "
                    f"with unranked continuous variable (left={left_space}, right={right_space}). "
                    f"Align both terms into homogeneous quantile space using group_rank/rank before combining."
                )
                errors.append(msg)

        for c in children:
            _walk(c)

    _walk(ast)
    if errors:
        return True, errors[0]
    return False, None


def check_days_from_last_change_composition(
    expression: str,
) -> tuple[bool, str | None]:
    """Reject expressions applying days_from_last_change directly on ts_backfill.

    On WorldQuant Brain, scanning backward across a dense, backfilled matrix
    causes heavy CPU computation and triggers 300s platform timeouts (ADR-208, ADR-209).
    """
    if not expression or "days_from_last_change" not in expression.lower():
        return False, None
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return False, None

    def _walk(node: ASTNode) -> tuple[bool, str | None]:
        val = (
            str(getattr(node, "value", None) or getattr(node, "name", ""))
            .lower()
            .strip()
        )
        children = getattr(node, "children", None) or getattr(node, "args", []) or []
        if val == "days_from_last_change" and children:
            child = children[0]
            c_val = (
                str(getattr(child, "value", None) or getattr(child, "name", ""))
                .lower()
                .strip()
            )
            if c_val == "ts_backfill":
                return True, (
                    "INVALID_OPERATOR_COMPOSITION: days_from_last_change must not wrap ts_backfill; "
                    "use ts_delta on backfilled series or apply days_from_last_change directly to raw discrete series."
                )
        for c in children:
            has_err, err = _walk(c)
            if has_err:
                return True, err
        return False, None

    return _walk(ast)


class StrictAstPreflightValidator:
    """Preflight AST & semantic validator enforcing operator signatures, arity, and grouping fields."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog if catalog is not None else default_catalog()

    def validate_expression(self, expression: str) -> tuple[bool, list[str]]:
        """Validate syntax, operator arity, parameter types, and grouping fields locally.

        Returns:
            (is_valid, list_of_error_messages)
        """
        has_days_backfill_err, days_backfill_msg = (
            check_days_from_last_change_composition(expression)
        )
        if has_days_backfill_err and days_backfill_msg:
            return False, [days_backfill_msg]

        if has_unconstrained_divide(expression):
            return False, [
                "UNCONSTRAINED_DIVIDE: division operation requires denominator protection using non-zero offset bounds or cross-sectional scale normalization"
            ]
        has_piecewise_err, piecewise_err = check_piecewise_returns_conditioning(
            expression
        )
        if has_piecewise_err and piecewise_err:
            return False, [piecewise_err]

        has_magic_err, magic_err = check_arbitrary_magic_weights(expression)
        if has_magic_err and magic_err:
            return False, [magic_err]

        has_quantile_mismatch, quantile_mismatch_msg = (
            check_homogeneous_quantile_alignment(expression)
        )
        if has_quantile_mismatch and quantile_mismatch_msg:
            return False, [quantile_mismatch_msg]

        has_add_trap, add_err = check_add_accumulation(expression)
        if has_add_trap and add_err:
            return False, [add_err]

        is_safe_ts, ts_err = check_derivative_timeseries_safety(expression)
        if not is_safe_ts and ts_err:
            return False, [ts_err]

        has_grp_err, grp_err = check_group_logical_operators(expression, self.catalog)
        if has_grp_err and grp_err:
            return False, [grp_err]

        has_norm_err, norm_err = check_normalize_arity(expression)
        if has_norm_err and norm_err:
            return False, [norm_err]

        has_grp_unit_err, grp_unit_err = check_group_operator_unit_and_arity(
            expression, self.catalog
        )
        if has_grp_unit_err and grp_unit_err:
            return False, [grp_unit_err]

        has_grp_nest_err, grp_nest_msg = check_group_operator_nesting(
            expression, max_depth=2
        )
        if has_grp_nest_err and grp_nest_msg:
            return False, [grp_nest_msg]

        has_rank_err, rank_err = check_rank_hygiene(expression)
        if has_rank_err and rank_err:
            return False, [rank_err]

        has_event_err, event_err = check_event_operator_compatibility(
            expression, self.catalog
        )
        if has_event_err and event_err:
            return False, [event_err]

        has_vec_err, vec_err = has_incompatible_vector_operator(
            expression, self.catalog
        )
        if has_vec_err and vec_err:
            return False, [vec_err]

        validation = ExpressionCompiler(self.catalog).validate(expression)
        if not validation.valid:
            errors = [err.message for err in validation.error_details]
            if not errors and validation.errors:
                errors = list(validation.errors)
            return False, errors
        return True, []


def compute_rank_topology(expression: str) -> tuple[int, int]:
    """Compute (max_nested_rank_depth, total_parallel_rank_count) from AST.

    Distinguishes raw 'rank' from time-series ('ts_rank') or group-level ('group_rank') transforms.
    """
    if not expression or "rank" not in expression.lower():
        return 0, 0
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return 0, 0

    def _walk(node: ASTNode) -> tuple[int, int]:
        val = (getattr(node, "value", "") or getattr(node, "name", "") or "").lower()
        is_rank = val == "rank" and (
            getattr(node, "kind", "") in ("function", "operator")
            or getattr(node, "node_type", "") == "operator"
        )
        children = node.children or node.args or []

        child_depths = []
        child_counts = []
        for c in children:
            d, n = _walk(c)
            child_depths.append(d)
            child_counts.append(n)

        max_child_depth = max(child_depths) if child_depths else 0
        depth = (1 + max_child_depth) if is_rank else max_child_depth
        count = (1 if is_rank else 0) + sum(child_counts)
        return depth, count

    return _walk(ast)


def check_rank_hygiene(
    expression: str,
    *,
    max_nesting: int = MAX_RANK_NESTING,
    max_parallel: int = MAX_PARALLEL_RANKS,
) -> tuple[bool, str | None]:
    """Check rank hygiene rules: reject deep nested rank (> max_nesting) and excessive parallel rank (> max_parallel)."""
    depth, count = compute_rank_topology(expression)
    if depth > max_nesting:
        return (
            True,
            f"EXCESSIVE_RANK_NESTING: excessive nested rank depth ({depth} > {max_nesting} distorting signal distribution)",
        )
    if count > max_parallel:
        return (
            True,
            f"EXCESSIVE_PARALLEL_RANK: excessive parallel rank count ({count} > {max_parallel} distinct rank transforms)",
        )
    return False, None


SAFE_LARGE_CAP_DENOMINATORS: frozenset[str] = frozenset(
    {
        "cap",
        "market_capitalization",
        "assets",
        "total_assets",
        "equity",
        "total_equity",
        "debt",
        "total_debt",
        "sales",
        "revenue",
    }
)


def detect_unconstrained_denominators(
    expression: str,
    *,
    universe: str | None = None,
) -> list[str]:
    """Detect unconstrained or volatile near-zero denominator fields in an expression.

    In large-cap equity universes (TOP500, TOP1000, TOP3000), balance sheet scale and
    market capitalization metrics (cap, assets, equity) are strictly positive scalars
    and not unconstrained zero-division risks.
    """
    if not expression or not isinstance(expression, str):
        return []
    import re

    is_large_cap = bool(
        universe and str(universe).upper() in {"TOP500", "TOP1000", "TOP3000"}
    )
    denominators: list[str] = []

    # Match divide(x, y)
    for match in re.finditer(
        r"divide\s*\(\s*[^,]+,\s*([a-zA-Z0-9_]+)\s*\)", expression
    ):
        denom = match.group(1).lower().strip()
        if is_large_cap and denom in SAFE_LARGE_CAP_DENOMINATORS:
            continue
        if denom not in denominators:
            denominators.append(denom)

    # Match x / y
    for match in re.finditer(r"/\s*([a-zA-Z0-9_]+)\b", expression):
        denom = match.group(1).lower().strip()
        if is_large_cap and denom in SAFE_LARGE_CAP_DENOMINATORS:
            continue
        if denom not in denominators:
            denominators.append(denom)

    return denominators
