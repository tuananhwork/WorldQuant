"""Ast validator group: validate_densify_units, check_group_logical_operators, check_group_operator_unit_and_arity, has_incompatible_vector_operator."""

from __future__ import annotations

import re

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.transformations import (
    ASTNode,
    parse_fast_expr,
)

GROUP_FIELDS_ALLOWLIST: frozenset[str] = frozenset(GROUP_FIELDS)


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
