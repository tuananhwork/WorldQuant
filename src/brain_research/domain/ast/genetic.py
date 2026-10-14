"""AST Genetic Engine, structural crossover, subtree mutation, and parameter perturbation."""

from __future__ import annotations

from typing import Collection, Sequence

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import (
    get_ast_depth,
    parse_fast_expr,
)
from brain_research.domain.ast.sanitizers import (
    unwrap_outer_groups,
)


class ASTGeneticEngine:
    """Genetic AST Crossover Engine for extracting subtrees and recombining parent expressions."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def extract_subtrees(self, expr: str) -> list[ASTNode]:
        """Extract valid AST subtrees from an expression string."""
        try:
            root = parse_fast_expr(expr)
        except Exception:
            return []

        subtrees: list[ASTNode] = []

        def _traverse(node: ASTNode) -> None:
            subtrees.append(node)
            for child in node.children:
                _traverse(child)

        _traverse(root)
        return subtrees

    def replace_node(
        self, tree: ASTNode, target_expr: str, replacement: ASTNode
    ) -> bool:
        """Replace a node in the tree whose expression or name matches target_expr."""
        target_clean = target_expr.strip()
        if (
            tree.to_expr().strip() == target_clean
            or tree.name == target_clean
            or tree.value == target_clean
        ):
            tree.kind = replacement.kind
            tree.value = replacement.value
            tree.children = [c.clone() for c in replacement.children]
            tree.name = replacement.name
            tree.args = [c.clone() for c in replacement.args]
            tree.node_type = replacement.node_type
            return True

        for i, child in enumerate(tree.children):
            child_expr = child.to_expr().strip()
            if (
                child_expr == target_clean
                or child.name == target_clean
                or child.value == target_clean
            ):
                tree.children[i] = replacement.clone()
                tree.args = tree.children
                return True
            if self.replace_node(child, target_expr, replacement):
                return True
        return False

    def _replace_node(
        self, tree: ASTNode, target_expr: str, replacement: ASTNode
    ) -> bool:
        return self.replace_node(tree, target_expr, replacement)

    def crossover(
        self, parent1_expr: str, parent2_expr: str, max_offspring: int = 6
    ) -> list[str]:
        """Perform AST crossover between two parent expressions to generate F1 offspring."""
        p1_val = self.compiler.validate(parent1_expr)
        p2_val = self.compiler.validate(parent2_expr)
        if not p1_val.valid or not p2_val.valid:
            return []

        e1_clean = p1_val.normalized_expression
        e2_clean = p2_val.normalized_expression

        subtrees1 = self.extract_subtrees(e1_clean)
        subtrees2 = self.extract_subtrees(e2_clean)

        offspring: list[str] = []
        seen = {e1_clean, e2_clean}

        subtrees1_sorted = sorted(
            subtrees1, key=lambda s: (-len(s.to_expr()), s.to_expr())
        )
        subtrees2_sorted = sorted(
            subtrees2, key=lambda s: (-len(s.to_expr()), s.to_expr())
        )

        for s1 in subtrees1_sorted:
            for s2 in subtrees2_sorted:
                if s1.to_expr() == e1_clean or s2.to_expr() == e2_clean:
                    continue

                # 1. Swap s1 into parent2 replacing s2
                try:
                    ast2 = parse_fast_expr(e2_clean)
                    if self.replace_node(ast2, s2.to_expr(), s1):
                        cand_expr = ast2.to_expr()
                        val = self.compiler.validate(cand_expr)
                        if val.valid and val.normalized_expression not in seen:
                            seen.add(val.normalized_expression)
                            offspring.append(val.normalized_expression)
                except Exception:
                    pass

                # 2. Swap s2 into parent1 replacing s1
                try:
                    ast1 = parse_fast_expr(e1_clean)
                    if self.replace_node(ast1, s1.to_expr(), s2):
                        cand_expr = ast1.to_expr()
                        val = self.compiler.validate(cand_expr)
                        if val.valid and val.normalized_expression not in seen:
                            seen.add(val.normalized_expression)
                            offspring.append(val.normalized_expression)
                except Exception:
                    pass

                if len(offspring) >= max_offspring:
                    break
            if len(offspring) >= max_offspring:
                break

        return offspring

    def subtree_mutation(self, expr: str, max_variants: int = 6) -> list[str]:
        """Perform AST Subtree Mutation replacing a node with a valid transformed alternative."""
        val = self.compiler.validate(expr)
        clean_expr = val.normalized_expression if val.valid else expr
        try:
            _ = parse_fast_expr(clean_expr)
        except Exception:
            return []

        subtrees = self.extract_subtrees(clean_expr)
        variants: list[str] = []
        seen = {clean_expr}

        candidate_subtrees = [
            s for s in subtrees if s.to_expr().strip() != clean_expr.strip()
        ]
        if not candidate_subtrees:
            candidate_subtrees = subtrees

        for sub in candidate_subtrees:
            sub_str = sub.to_expr()
            replacement_candidates: list[str] = []

            # Subtree mutation does not invent domain fields, groups, or windows.
            # Compatible alternatives are derived from the active catalog below.
            known_groups = {
                f.name.lower()
                for f in self.catalog.fields
                if str(getattr(f, "data_type", "")).lower()
                in {"group", "classification"}
            } | {"market", "subindustry", "sector", "industry"}
            if sub.children:
                for child in sub.children:
                    c_expr = child.to_expr().strip()
                    if c_expr.lower() not in known_groups:
                        replacement_candidates.append(c_expr)
            if not replacement_candidates:
                sub_clean = sub_str.strip()
                if sub_clean.isdigit():
                    int_val = int(sub_clean)
                    replacement_candidates.extend(
                        str(w) for w in (5, 10, 15, 20, 30, 60) if w != int_val
                    )
                elif sub_clean.lower() in self.catalog.field_names:
                    replacement_candidates.extend(
                        [
                            f
                            for f in ("open", "close", "volume", "returns", "vwap")
                            if f in self.catalog.field_names and f != sub_clean.lower()
                        ]
                    )

            for rep_str in replacement_candidates:
                try:
                    rep_ast = parse_fast_expr(rep_str)
                    cloned_root = parse_fast_expr(clean_expr)
                    if self.replace_node(cloned_root, sub_str, rep_ast):
                        cand_expr = cloned_root.to_expr()
                        c_val = self.compiler.validate(cand_expr)
                        if (
                            c_val.valid
                            and bool(c_val.referenced_operators)
                            and c_val.normalized_expression not in seen
                        ):
                            seen.add(c_val.normalized_expression)
                            variants.append(c_val.normalized_expression)
                            if len(variants) >= max_variants:
                                return variants
                except Exception:
                    continue

        return variants

    def operator_perturbation(self, expr: str) -> list[str]:
        """Perturb compatible operators in the AST (ts_rank <-> ts_zscore, ts_mean <-> ts_decay_linear)."""
        val = self.compiler.validate(expr)
        clean_expr = val.normalized_expression if val.valid else expr
        try:
            _ = parse_fast_expr(clean_expr)
        except Exception:
            return []

        subtrees = self.extract_subtrees(clean_expr)
        variants: list[str] = []
        seen = {clean_expr}

        # Derive substitutions solely from the active catalog and call arity.
        # Operator names/families are not preferences; validation remains the gate.
        op_substitutions: dict[str, list[str]] = {}
        for node in subtrees:
            if node.node_type != "operator":
                continue
            original_op = node.value
            if original_op in op_substitutions:
                continue
            arity = len(node.children)
            orig_op_obj = next(
                (op for op in self.catalog.operators if op.name == original_op), None
            )
            orig_cat = getattr(orig_op_obj, "category", None) if orig_op_obj else None
            has_non_scalar_second_arg = False
            if len(node.children) >= 2:
                arg2_str = node.children[1].to_expr().strip()
                try:
                    float(arg2_str)
                except ValueError:
                    has_non_scalar_second_arg = True

            op_substitutions[original_op] = sorted(
                op.name
                for op in self.catalog.operators
                if op.name != original_op
                and op.min_args <= arity <= op.max_args
                and (
                    (
                        orig_cat == "Logical"
                        and getattr(op, "category", None) == "Logical"
                    )
                    or (
                        orig_cat != "Logical"
                        and getattr(op, "category", None)
                        not in ("Logical", "Transformational")
                    )
                )
                and not (
                    has_non_scalar_second_arg
                    and op.name
                    in {
                        "last_diff_value",
                        "hump",
                        "ts_rank",
                        "ts_mean",
                        "ts_sum",
                        "ts_std_dev",
                        "ts_delta",
                        "ts_delay",
                        "ts_min",
                        "ts_max",
                        "ts_decay_linear",
                        "ts_zscore",
                        "ts_kurtosis",
                        "ts_skewness",
                    }
                )
            )
        if not any(op_substitutions.values()):
            return []

        # Use only active-catalog substitutions.

        for sub in subtrees:
            if sub.value in op_substitutions:
                original_op = sub.value
                for alt_op in op_substitutions[original_op]:
                    try:
                        cloned_root = parse_fast_expr(clean_expr)
                        cloned_sub = sub.clone()
                        cloned_sub.value = alt_op
                        cloned_sub.name = alt_op
                        if self.replace_node(cloned_root, sub.to_expr(), cloned_sub):
                            cand_expr = cloned_root.to_expr()
                            c_val = self.compiler.validate(cand_expr)
                            if c_val.valid and c_val.normalized_expression not in seen:
                                seen.add(c_val.normalized_expression)
                                variants.append(c_val.normalized_expression)
                    except Exception:
                        continue

        return variants

    def exploration_jump(
        self,
        expr: str,
        unexplored_field: str | None = None,
        *,
        operator: str | None = None,
        window: int | None = None,
        allowed_fields: Collection[str] | None = None,
    ) -> str:
        """Inject an orthogonal factor into expression to escape local optima stagnation."""
        val = self.compiler.validate(expr)
        if not val.valid:
            return expr
        clean_expr = val.normalized_expression

        used_fields: set[str] = set()
        try:
            for node in self.extract_subtrees(clean_expr):
                if node.node_type == "field" or node.kind == "field":
                    used_fields.add(node.value)
        except Exception:
            pass
        if val.referenced_fields:
            used_fields.update(val.referenced_fields)

        if unexplored_field is not None and str(unexplored_field).strip():
            chosen_field = str(unexplored_field).strip()
            if (
                self.catalog.field_names
                and chosen_field not in self.catalog.field_names
            ):
                return clean_expr
            field_val = self.compiler.validate(chosen_field)
            if not field_val.valid:
                return clean_expr
        else:
            pool = set(allowed_fields) if allowed_fields else self.catalog.field_names
            available_fields = sorted(pool - used_fields)
            if not available_fields:
                return clean_expr
            chosen_field = available_fields[0]

        if operator is not None:
            clean_op = str(operator).strip()
            if clean_op not in self.catalog.operator_map:
                return clean_expr
            op_def = self.catalog.operator_map[clean_op]
            if window is not None:
                if op_def.min_args > 2 or op_def.max_args < 2:
                    return clean_expr
                factors = [f"{clean_op}({chosen_field}, {window})"]
            else:
                if op_def.min_args > 1 or op_def.max_args < 1:
                    return clean_expr
                factors = [f"{clean_op}({chosen_field})"]
        else:
            if window is not None:
                ts_window_ops = [
                    op_name
                    for op_name, op in sorted(self.catalog.operator_map.items())
                    if op.min_args <= 2 <= op.max_args
                    and (
                        "time series" in f"{op_name} {op.category or ''}".lower()
                        or op_name.startswith("ts_")
                    )
                ]
                factors = [f"{op}({chosen_field}, {window})" for op in ts_window_ops]
            else:
                discrete_step_ops = {
                    "days_from_last_change",
                    "hump",
                    "bucket",
                    "is_nan",
                    "is_finite",
                }
                ts_unary_ops = [
                    op_name
                    for op_name, op in sorted(self.catalog.operator_map.items())
                    if op.min_args <= 1 <= op.max_args
                    and op_name not in discrete_step_ops
                    and (
                        "time series" in f"{op_name} {op.category or ''}".lower()
                        or op_name.startswith("ts_")
                    )
                ]
                preferred_other = ["rank", "zscore", "scale", "normalize", "sign"]
                other_unary_ops = [
                    op_name
                    for op_name in preferred_other
                    if op_name in self.catalog.operator_map
                ] + [
                    op_name
                    for op_name, op in sorted(self.catalog.operator_map.items())
                    if op.min_args <= 1 <= op.max_args
                    and op_name not in discrete_step_ops
                    and op_name not in ts_unary_ops
                    and op_name not in preferred_other
                ]
                factors = [
                    f"{op}({chosen_field})" for op in other_unary_ops + ts_unary_ops
                ]

        if not factors:
            return clean_expr

        combiners = [
            c
            for c in ("add", "subtract", "multiply", "divide")
            if c in self.catalog.operator_map
        ]
        if not combiners:
            return clean_expr

        for factor in factors:
            for combiner in combiners:
                candidate_jump = f"{combiner}({clean_expr}, {factor})"
                val_jump = self.compiler.validate(candidate_jump)
                if val_jump.valid:
                    return val_jump.normalized_expression

        return clean_expr

    def structural_mutation(
        self,
        expr: str,
        *,
        failure_reasons: Sequence[str] | None = None,
        max_variants: int = 10,
    ) -> list[str]:
        """Generate catalog-driven structural mutations tailored to evaluation failure modes."""
        val = self.compiler.validate(expr)
        if not val.valid:
            return []
        clean_expr = val.normalized_expression
        expr_depth = get_ast_depth(clean_expr)

        avail_ops = self.catalog.operator_map
        avail_fields = self.catalog.field_names

        reasons_upper = " ".join(failure_reasons).upper() if failure_reasons else ""
        has_turnover = "HIGH_TURNOVER" in reasons_upper or (
            "TURNOVER" in reasons_upper and "LOW_TURNOVER" not in reasons_upper
        )
        has_fitness = "LOW_FITNESS" in reasons_upper or "LOW_SHARPE" in reasons_upper
        has_weight = (
            "CONCENTRATED_WEIGHT" in reasons_upper or "SUB_UNIVERSE" in reasons_upper
        )

        smoothing_ops = [op for op in ("ts_decay_linear", "ts_mean") if op in avail_ops]
        if not smoothing_ops:
            smoothing_ops = [
                op_name
                for op_name, op in avail_ops.items()
                if op.category
                and "time" in op.category.lower()
                and any(k in op_name for k in ("decay", "mean", "smooth"))
                and op.min_args <= 2 <= op.max_args
            ]

        group_ops = [
            op
            for op in ("group_neutralize", "group_rank", "group_zscore", "group_scale")
            if op in avail_ops
        ]
        group_candidates = [
            f.name
            for f in self.catalog.fields
            if (f.category or "").lower() == "group"
            or f.name in ("subindustry", "industry", "sector", "market")
        ]
        target_group = group_candidates[0] if group_candidates else None
        bounding_ops = [
            op
            for op in ("winsorize", "clip", "bucket", "signed_power")
            if op in avail_ops
        ]

        vol_field = next((f for f in ("volume", "adv20") if f in avail_fields), None)
        ret_field = next((f for f in ("returns", "close") if f in avail_fields), None)
        price_field = next(
            (f for f in ("vwap", "close", "open") if f in avail_fields), None
        )
        cs_ops = [
            op
            for op in ("rank", "zscore", "scale", "normalize")
            if op in avail_ops and avail_ops[op].min_args <= 1 <= avail_ops[op].max_args
        ]

        candidates: list[str] = []

        # 0. Combined Turnover + Low Fitness: generate smoothed weighted/normalized variants first
        if has_turnover and has_fitness:
            base_arg = f"{cs_ops[0]}({clean_expr})" if cs_ops else clean_expr
            if (
                "multiply" in avail_ops
                and "ts_rank" in avail_ops
                and vol_field
                and smoothing_ops
            ):
                vol_w = f"multiply({base_arg}, ts_rank({vol_field}, 10))"
                for s_op in smoothing_ops:
                    for win in (10, 20):
                        candidates.append(f"{s_op}({vol_w}, {win})")
            if (
                "divide" in avail_ops
                and "ts_std_dev" in avail_ops
                and ret_field
                and smoothing_ops
            ):
                volat_n = f"divide({clean_expr}, ts_std_dev({ret_field}, 20))"
                for s_op in smoothing_ops:
                    for win in (10, 20):
                        candidates.append(f"{s_op}({volat_n}, {win})")

        # 1. Turnover remediation
        if has_turnover:
            for s_op in smoothing_ops:
                for win in (10, 20, 15, 5):
                    candidates.append(f"{s_op}({clean_expr}, {win})")
                if cs_ops:
                    candidates.append(f"{s_op}({cs_ops[0]}({clean_expr}), 10)")
                    candidates.append(f"{cs_ops[0]}({s_op}({clean_expr}, 10))")
                if group_ops and target_group:
                    for g_op in group_ops:
                        if g_op in ("group_rank", "group_zscore", "group_scale"):
                            candidates.append(
                                f"{s_op}({g_op}({clean_expr}, {target_group}), 15)"
                            )

        # 2. Low fitness remediation
        if has_fitness:
            base_arg = f"{cs_ops[0]}({clean_expr})" if cs_ops else clean_expr
            for s_op in smoothing_ops:
                candidates.append(f"{s_op}({clean_expr}, 10)")
                candidates.append(f"{s_op}({clean_expr}, 20)")
            if bounding_ops and "winsorize" in bounding_ops:
                candidates.append(f"winsorize({clean_expr}, 3)")
            if "multiply" in avail_ops and "ts_rank" in avail_ops and vol_field:
                vol_weighted = f"multiply({base_arg}, ts_rank({vol_field}, 10))"
                candidates.append(vol_weighted)
                for s_op in smoothing_ops:
                    candidates.append(f"{s_op}({vol_weighted}, 10)")
            if "divide" in avail_ops and "ts_std_dev" in avail_ops and ret_field:
                volat_norm = f"divide({clean_expr}, ts_std_dev({ret_field}, 20))"
                candidates.append(volat_norm)
                for s_op in smoothing_ops:
                    candidates.append(f"{s_op}({volat_norm}, 10)")
                    candidates.append(f"{s_op}({volat_norm}, 15)")
                if group_ops and target_group:
                    g_op = next(
                        (
                            g
                            for g in ("group_zscore", "group_scale", "group_rank")
                            if g in group_ops
                        ),
                        group_ops[0],
                    )
                    candidates.append(f"{g_op}({volat_norm}, {target_group})")
            if "divide" in avail_ops and price_field and price_field != clean_expr:
                candidates.append(f"divide({clean_expr}, {price_field})")
                if "winsorize" in bounding_ops:
                    candidates.append(
                        f"winsorize(divide({clean_expr}, {price_field}), 3)"
                    )

        # 3. Concentrated weight / sub-universe risk
        if has_weight:
            if group_ops and target_group:
                for g_op in group_ops:
                    candidates.append(f"{g_op}({clean_expr}, {target_group})")
            if bounding_ops:
                if "winsorize" in bounding_ops:
                    candidates.append(f"winsorize({clean_expr}, 3)")
                    if group_ops and target_group:
                        candidates.append(
                            f"winsorize({group_ops[0]}({clean_expr}, {target_group}), 3)"
                        )
                if "clip" in bounding_ops:
                    candidates.append(f"clip({clean_expr}, -2.5, 2.5)")
                    if group_ops and target_group:
                        candidates.append(
                            f"clip({group_ops[0]}({clean_expr}, {target_group}), -2.5, 2.5)"
                        )

        # 4. Fallback robust / standard transformations when not specifically targeted
        if not has_turnover and group_ops and target_group:
            for g_op in group_ops:
                candidates.append(f"{g_op}({clean_expr}, {target_group})")
        if not has_turnover and bounding_ops:
            if "winsorize" in bounding_ops:
                candidates.append(f"winsorize({clean_expr}, 3)")
            if "clip" in bounding_ops:
                candidates.append(f"clip({clean_expr}, -2.5, 2.5)")
        for cs_op in cs_ops:
            candidates.append(f"{cs_op}({clean_expr})")

        variants: list[str] = []
        seen = {clean_expr}
        max_allowed_depth = max(4, expr_depth + 1)
        for raw in candidates:
            if len(variants) >= max_variants:
                break
            v = self.compiler.validate(raw)
            if not v.valid:
                continue
            norm = v.normalized_expression
            if get_ast_depth(norm) > max_allowed_depth:
                continue
            if norm not in seen:
                seen.add(norm)
                variants.append(norm)

        return variants


def ast_structural_mutation(
    expr: str,
    failure_reasons: Sequence[str] | None = None,
    catalog: BrainCatalog | None = None,
    max_variants: int = 10,
) -> list[str]:
    """Perform AST Structural Mutation tailored to evaluation failure modes."""
    engine = ASTGeneticEngine(catalog)
    return engine.structural_mutation(
        expr, failure_reasons=failure_reasons, max_variants=max_variants
    )


def ast_crossover(
    parent1_expr: str,
    parent2_expr: str,
    catalog: BrainCatalog | None = None,
    max_offspring: int = 6,
) -> list[str]:
    """Perform AST Subtree Crossover between two parent expressions."""
    engine = ASTGeneticEngine(catalog)
    return engine.crossover(parent1_expr, parent2_expr, max_offspring=max_offspring)


def ast_subtree_mutation(
    expr: str,
    catalog: BrainCatalog | None = None,
    max_variants: int = 6,
) -> list[str]:
    """Perform AST Subtree Mutation replacing a subtree with a catalog-compatible alternative."""
    engine = ASTGeneticEngine(catalog)
    return engine.subtree_mutation(expr, max_variants=max_variants)


def ast_operator_perturbation(
    expr: str,
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Perform AST Operator Perturbation substituting compatible operators."""
    engine = ASTGeneticEngine(catalog)
    return engine.operator_perturbation(expr)


def ast_node_replacement(
    expr: str,
    target_node: str,
    replacement_node: str,
    catalog: BrainCatalog | None = None,
) -> str:
    """Replace a specific AST node or subtree in expr with replacement_node."""
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    engine = ASTGeneticEngine(cat)

    clean_target = target_node.strip()
    clean_replacement = replacement_node.strip()

    try:
        root = parse_fast_expr(expr)
        rep_ast = parse_fast_expr(clean_replacement)
        if engine.replace_node(root, clean_target, rep_ast):
            candidate = root.to_expr()
            val = compiler.validate(candidate)
            return val.normalized_expression if val.valid else candidate
    except Exception:
        pass

    if clean_target in expr:
        replaced = expr.replace(clean_target, clean_replacement, 1)
        val = compiler.validate(replaced)
        if val.valid:
            return val.normalized_expression

    return expr


def exploration_jump(
    expr: str,
    unexplored_field: str | None = None,
    catalog: BrainCatalog | None = None,
    *,
    operator: str | None = None,
    window: int | None = None,
    allowed_fields: Collection[str] | None = None,
) -> str:
    """Inject an orthogonal factor into expression to escape local optima stagnation."""
    engine = ASTGeneticEngine(catalog)
    return engine.exploration_jump(
        expr,
        unexplored_field=unexplored_field,
        operator=operator,
        window=window,
        allowed_fields=allowed_fields,
    )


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




def has_inner_subtree_mutation(original_expr: str, mutated_expr: str) -> bool:
    """Check if mutated_expr mutates inner AST subtrees compared to original_expr."""
    if not original_expr or not mutated_expr or original_expr == mutated_expr:
        return False
    try:
        orig_ast = parse_fast_expr(original_expr)
        mut_ast = parse_fast_expr(mutated_expr)

        orig_inner = unwrap_outer_groups(orig_ast).to_expr().replace(" ", "")
        mut_inner = unwrap_outer_groups(mut_ast).to_expr().replace(" ", "")

        return orig_inner != mut_inner
    except Exception:
        return False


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

