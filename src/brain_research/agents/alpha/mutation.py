"""AST Decorrelation, expression mutation, genetic crossover, and MCTS evolution engine."""

from __future__ import annotations

import logging
import re
from typing import Any

from brain_research.agents.alpha.utils import (
    EXTENDED_DATASET_FIELDS,
    _bound_mutation_feedback,
    sanitize_lineage,
)
from brain_research.application.context_compiler import (
    extract_signal_structural_fingerprint,
)
from brain_research.application.generation.mcts import (
    MCTSMutationEngine,
    run_multi_generation_evolution_cycle,
)
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    FieldIntentMapper,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import AlphaPopulation
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
)
from brain_research.domain.transformations import (
    ASTGeneticEngine,
    contains_operator_family,
    get_ast_depth,
)

logger = logging.getLogger(__name__)


def _replace_expression_fields(
    expression: str,
    replacements: dict[str, str] | None,
) -> str:

    replaced = expression
    for source, target in sorted(
        (replacements or {}).items(), key=lambda item: -len(item[0])
    )[:8]:
        source_name = str(source).strip()
        target_name = str(target).strip()
        if not source_name or not target_name or source_name == target_name:
            continue
        replaced = re.sub(
            rf"(?<![A-Za-z0-9_]){re.escape(source_name)}(?![A-Za-z0-9_])",
            target_name,
            replaced,
        )
    return replaced


def has_inner_subtree_mutation(original_expr: str, mutated_expr: str) -> bool:
    if not original_expr or not mutated_expr or original_expr == mutated_expr:
        return False

    skeleton_orig = re.sub(r"\b\d+(\.\d+)?\b", "#", original_expr.replace(" ", ""))
    skeleton_mut = re.sub(r"\b\d+(\.\d+)?\b", "#", mutated_expr.replace(" ", ""))

    return skeleton_orig != skeleton_mut


def _generate_inner_subtree_and_window_mutations(
    expression: str,
    forbid_trivial_window_only: bool = False,
) -> list[str]:
    return []


def assess_expression_diversity(
    expressions: list[str], catalog: BrainCatalog | None = None
) -> dict[str, Any]:
    if not expressions:
        return {
            "total": 0,
            "unique": 0,
            "unique_ratio": 0.0,
            "field_coverage_ratio": 0.0,
            "coverage_ratio": 0.0,
            "covered_count": 0,
            "used_fields": [],
            "categories": {},
            "category_count": 0,
            "non_price_field_ratio": 0.0,
            "structural_diversity": 0.0,
        }
    available = catalog.field_names if catalog is not None else EXTENDED_DATASET_FIELDS
    category_map = (
        {field.name: field.category for field in catalog.fields}
        if catalog is not None
        else {}
    )
    operator_names = set(catalog.operator_map.keys()) if catalog is not None else set()
    normalized_available = {field.lower() for field in available}
    covered_count = 0
    used_fields: set[str] = set()
    signatures: set[tuple[str, ...]] = set()
    for expr in expressions:
        tokens = set(re.findall(r"[a-z_][a-z0-9_]*", expr.lower()))
        matching = tokens.intersection(normalized_available)
        if matching:
            covered_count += 1
            used_fields.update(matching)
        if operator_names:
            op_tokens = sorted(token for token in tokens if token in operator_names)
        else:
            op_tokens = sorted(
                token
                for token in tokens
                if token.startswith(
                    (
                        "ts_",
                        "group_",
                        "rank",
                        "add",
                        "subtract",
                        "multiply",
                        "divide",
                        "trade_when",
                        "bucket",
                        "signed_power",
                        "clip",
                        "winsorize",
                        "if_else",
                        "greater",
                        "less",
                        "scale",
                    )
                )
            )
        signatures.add(tuple(op_tokens))
    categories: dict[str, int] = {}
    price_volume_fields = {
        "close",
        "open",
        "high",
        "low",
        "volume",
        "vwap",
        "returns",
        "adv20",
        "adv60",
        "turnover",
        "sharesout",
        "market_cap",
    }
    for field in used_fields:
        category = category_map.get(field, "extended")
        categories[category] = categories.get(category, 0) + 1
    unique = len(set(expressions))
    ratio = covered_count / len(expressions)
    non_price_count = sum(
        1 for field in used_fields if field not in price_volume_fields
    )
    non_price_ratio = non_price_count / len(used_fields) if used_fields else 0.0
    return {
        "total": len(expressions),
        "unique": unique,
        "unique_ratio": unique / len(expressions),
        "field_coverage_ratio": ratio,
        "coverage_ratio": ratio,
        "covered_count": covered_count,
        "used_fields": sorted(used_fields),
        "categories": categories,
        "category_count": len(categories),
        "non_price_field_ratio": non_price_ratio,
        "structural_diversity": len(signatures) / len(expressions),
    }


def check_extended_field_coverage(
    expressions: list[str], catalog: BrainCatalog | None = None
) -> dict[str, Any]:
    import warnings

    warnings.warn(
        "check_extended_field_coverage is deprecated; use assess_expression_diversity",
        DeprecationWarning,
        stacklevel=2,
    )
    return assess_expression_diversity(expressions, catalog=catalog)


# Preserved for backward/import compatibility only as legacy data
FUNDAMENTAL_TAXONOMY: dict[str, list[str]] = {
    "leverage_assets": [
        "divide(liability_field, asset_field)",
        "divide(working_capital_field, asset_field)",
        "divide(retained_earnings_field, asset_field)",
    ],
    "cashflow_profit": [
        "divide(capex_field, equity_field)",
        "divide(cashflow_op_field, asset_field)",
        "divide(ebitda_field, asset_field)",
        "divide(gross_profit_field, asset_field)",
    ],
    "efficiency_turnover": [
        "divide(inventory_field, equity_field)",
        "divide(sales_field, asset_field)",
        "divide(sales_field, liability_field)",
    ],
}


class ASTDecorrelator:
    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog

    @staticmethod
    def _find_call_args(
        expr: str, func_name: str
    ) -> list[tuple[int, int, str, list[str]]]:
        results: list[tuple[int, int, str, list[str]]] = []
        pattern = re.compile(rf"\b{re.escape(func_name)}\s*\(", re.IGNORECASE)
        for match in pattern.finditer(expr):
            start_idx = match.start()
            open_paren_idx = match.end() - 1

            depth = 0
            current_arg: list[str] = []
            args: list[str] = []
            i = open_paren_idx
            while i < len(expr):
                ch = expr[i]
                if ch == "(":
                    if depth > 0:
                        current_arg.append(ch)
                    depth += 1
                elif ch == ")":
                    depth -= 1
                    if depth == 0:
                        args.append("".join(current_arg).strip())
                        end_idx = i + 1
                        full_match = expr[start_idx:end_idx]
                        results.append((start_idx, end_idx, full_match, args))
                        break
                    else:
                        current_arg.append(ch)
                elif ch == "," and depth == 1:
                    args.append("".join(current_arg).strip())
                    current_arg = []
                else:
                    if depth > 0:
                        current_arg.append(ch)
                i += 1
        return results

    @staticmethod
    def decorrelate_expression(
        expression: str,
        toxic_denominators: list[str] | None = None,
        target_denominators: list[str] | None = None,
    ) -> list[str]:
        if not expression:
            return []

        tox_denoms = toxic_denominators if toxic_denominators is not None else []
        tgt_denoms = target_denominators if target_denominators is not None else []

        results: list[str] = []

        def _add(expr: str) -> None:
            if expr and expr != expression and expr not in results:
                results.append(expr)

        # 1. Denominator Swapping using balanced paren parser
        div_calls = ASTDecorrelator._find_call_args(expression, "divide")
        for start_i, end_i, _full_match, args in div_calls:
            if len(args) == 2 and args[1].strip() in tox_denoms:
                num = args[0]
                for target in tgt_denoms:
                    replaced = f"divide({num}, {target})"
                    new_expr = expression[:start_i] + replaced + expression[end_i:]
                    _add(new_expr)

        # Fallback slash division: X / cap
        for td in tox_denoms:
            slash_pattern = re.compile(rf"/\s*{re.escape(td)}\b", re.IGNORECASE)
            if slash_pattern.search(expression):
                for target in tgt_denoms:
                    new_expr = slash_pattern.sub(f"/ {target}", expression)
                    _add(new_expr)

        # 2. Operator Swapping: multiply -> add with balanced parens
        mult_calls = ASTDecorrelator._find_call_args(expression, "multiply")
        for start_i, end_i, _full_match, args in mult_calls:
            if len(args) == 2:
                arg0, arg1 = args[0], args[1]

                rank0_calls = ASTDecorrelator._find_call_args(arg0, "rank")
                rank1_calls = ASTDecorrelator._find_call_args(arg1, "rank")

                if (
                    len(rank0_calls) == 1
                    and rank0_calls[0][0] == 0
                    and rank0_calls[0][1] == len(arg0)
                    and len(rank1_calls) == 1
                    and rank1_calls[0][0] == 0
                    and rank1_calls[0][1] == len(arg1)
                ):
                    inner0 = rank0_calls[0][3][0]
                    inner1 = rank1_calls[0][3][0]

                    rank_variant = f"add(rank({inner0}), rank({inner1}))"
                    _add(expression[:start_i] + rank_variant + expression[end_i:])

                gen_variant = f"add({arg0}, {arg1})"
                _add(expression[:start_i] + gen_variant + expression[end_i:])

        if "*" in expression and "/*" not in expression:
            parts = expression.split("*")
            if len(parts) == 2:
                _add(f"{parts[0].strip()} + {parts[1].strip()}")

        # 3. Window Rescaling with balanced parens
        window_configs: list[tuple[str, str, list[str]]] = []
        for func_name, target_win, rescaled_wins in window_configs:
            fn_calls = ASTDecorrelator._find_call_args(expression, func_name)
            for start_i, end_i, _full_match, args in fn_calls:
                if len(args) == 2 and args[1].strip() == target_win:
                    inner_var = args[0]
                    for rw in rescaled_wins:
                        replaced = f"{func_name}({inner_var}, {rw})"
                        new_expr = expression[:start_i] + replaced + expression[end_i:]
                        _add(new_expr)

        return results


class AlphaMutationEngine:
    def __init__(
        self,
        catalog: BrainCatalog | None = None,
        *,
        generator: Any | None = None,
        client: Any | None = None,
        refine_candidate_with_llm: Any | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.genetic_engine = ASTGeneticEngine(self.catalog)
        self.decorrelator = ASTDecorrelator(self.catalog)
        self.mcts_engine = MCTSMutationEngine(self.catalog)
        self.generator = generator
        self.client = client
        self._refine_candidate_with_llm = refine_candidate_with_llm

    def refine_candidate_with_llm(self, *args: Any, **kwargs: Any) -> list[Any]:
        if self._refine_candidate_with_llm is not None:
            return list(self._refine_candidate_with_llm(*args, **kwargs))
        return []

    def mutate_decorrelate(self, expression: str) -> list[str]:
        return self.decorrelator.decorrelate_expression(expression)

    def mutate_expression(
        self,
        expression: str,
        *,
        rejection_reasons: list[str] | None = None,
        limit: int = 3,
        explicit_candidates: list[str] | None = None,
    ) -> list[str]:
        from brain_research.domain.transformations import ASTGeneticEngine

        if self.compiler is not None:
            val = self.compiler.validate(expression)
            if not val.valid:
                return []
            expression = val.normalized_expression
            parent_fields = set(val.referenced_fields)
        else:
            parent_fields = set()

        rejection_reasons = rejection_reasons or []
        if explicit_candidates is not None:
            if self.compiler is None:
                return list(dict.fromkeys(explicit_candidates[:limit]))
            explicit_valid: list[str] = []
            seen_explicit: set[str] = set()
            for candidate in explicit_candidates:
                validation = self.compiler.validate(candidate)
                normalized = validation.normalized_expression
                if (
                    validation.valid
                    and normalized != expression
                    and normalized not in seen_explicit
                ):
                    seen_explicit.add(normalized)
                    explicit_valid.append(normalized)
                    if len(explicit_valid) >= limit:
                        break
            return explicit_valid
        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        reason_upper = reason.upper()
        expr_pool: list[str] = []

        catalog = self.compiler.catalog if self.compiler else default_catalog()

        # Available smoothing and group families are only used for the
        # shallow-expression wrapper guard below. Deep expressions use the
        # stricter depth-preserving path above.
        avail_ops = catalog.operator_map
        smoothing_ops = [
            op
            for op in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
            if op in avail_ops
        ]
        if not smoothing_ops:
            smoothing_ops = [
                op.name
                for op in catalog.operators
                if op.category
                and "time" in op.category.lower()
                and any(k in op.name for k in ("decay", "mean", "smooth"))
            ]
        group_ops = [
            op
            for op in ("group_neutralize", "group_rank", "group_zscore", "group_scale")
            if op in avail_ops
        ]

        has_self_corr = (
            "SELF_CORRELATION" in reason_upper or "CORRELATION" in reason_upper
        )
        has_turnover = "HIGH_TURNOVER" in reason_upper or (
            "TURNOVER" in reason_upper and "LOW_TURNOVER" not in reason_upper
        )
        has_negative_pnl = any(
            term in reason_upper
            for term in (
                "NEGATIVE_PNL",
                "NEGATIVE_SHARPE",
                "DEEP_NEGATIVE_PNL",
                "SHARPE_NEGATIVE",
            )
        )

        if has_self_corr:
            decorrelated = self.mutate_decorrelate(expression)
            if not decorrelated:
                genetic_engine = ASTGeneticEngine(catalog)
                decorrelated = genetic_engine.operator_perturbation(
                    expression
                ) + genetic_engine.subtree_mutation(expression, max_variants=limit * 2)

            valid_decorr: list[str] = []
            seen_decorr: set[str] = set()
            for cand in decorrelated:
                if len(valid_decorr) >= limit * 3:
                    break
                if self.compiler is not None:
                    val = self.compiler.validate(cand)
                    if not val.valid:
                        continue
                    norm = val.normalized_expression
                else:
                    norm = cand
                if (
                    norm != expression
                    and norm not in seen_decorr
                    and not norm.startswith("group_neutralize(ts_decay_linear(")
                    and not norm.startswith("group_neutralize(ts_decay_exp_window(")
                    and "group_neutralize(ts_decay_linear(" not in norm
                    and "group_neutralize(ts_decay_exp_window(" not in norm
                ):
                    seen_decorr.add(norm)
                    valid_decorr.append(norm)
            return valid_decorr

        expr_depth = get_ast_depth(expression)
        already_has_smoothing = contains_operator_family(expression, smoothing_ops)
        already_has_group = contains_operator_family(expression, group_ops)

        group_fields = {
            f.name.lower()
            for f in catalog.fields
            if str(getattr(f, "category", "")).lower() in ("group", "classification")
            or f.name in ("subindustry", "sector", "industry", "market")
        }
        auxiliary_fields = set(group_fields)
        if any(
            r in reason_upper for r in ("FITNESS", "SHARPE", "VOLUME", "VOLATILITY")
        ):
            auxiliary_fields.update(
                {"volume", "returns", "vwap", "adv20", "adv60", "volatility"}
            )

        def is_pure_field_preserving(norm_expr: str) -> bool:
            if self.compiler is None or not parent_fields:
                return True
            validation = self.compiler.validate(norm_expr)
            return (
                validation.valid and set(validation.referenced_fields) <= parent_fields
            )

        def is_aux_preserving(norm_expr: str) -> bool:
            if self.compiler is None or not parent_fields:
                return True
            validation = self.compiler.validate(norm_expr)
            if not validation.valid:
                return False
            return (
                set(validation.referenced_fields) - auxiliary_fields
            ) <= parent_fields

        # Hard Diagnostic Directives: inject structural risk control wrappers for low Sharpe / fitness / positive candidate optimization
        has_low_sharpe = any(
            r in reason_upper
            for r in (
                "SHARPE",
                "FITNESS",
                "LOW_SHARPE",
                "LOW_FITNESS",
                "LOW_SUB_UNIVERSE_SHARPE",
                "PROMISING",
                "OPTIMIZE",
                "POSITIVE",
                "CONCENTRATED_WEIGHT",
                "WEIGHT_CONCENTRATION",
                "SUB_UNIVERSE",
                "HIGH_PNL",
            )
        )
        if has_low_sharpe or has_turnover:
            expr_pool.extend(
                _generate_inner_subtree_and_window_mutations(
                    expression, forbid_trivial_window_only=has_negative_pnl
                )
            )

        if has_low_sharpe:
            try:
                from brain_research.domain.ast.parser import parse_fast_expr
                from brain_research.domain.transformations import (
                    unwrap_outer_groups,
                )

                core_expr = unwrap_outer_groups(parse_fast_expr(expression)).to_expr()
            except Exception:
                core_expr = expression

            expr_pool.extend(
                [
                    f"ts_decay_linear(divide(rank({core_expr}), ts_std_dev(returns, 20)), 10)",
                    f"ts_decay_linear(divide(rank({core_expr}), ts_std_dev(returns, 20)), 20)",
                    f"ts_mean(divide(rank({core_expr}), ts_std_dev(returns, 20)), 10)",
                    f"ts_mean(multiply(rank({core_expr}), rank(volume)), 10)",
                    f"ts_decay_linear(multiply(rank({core_expr}), rank(volume)), 5)",
                ]
            )

            if not already_has_group:
                expr_pool.append(f"group_zscore(ts_mean({expression}, 5), subindustry)")
            if not already_has_smoothing:
                expr_pool.append(f"ts_decay_linear({expression}, 5)")
                expr_pool.append(f"ts_decay_linear({expression}, 10)")
                expr_pool.append(f"ts_zscore({expression}, 20)")

            genetic_engine = ASTGeneticEngine(catalog)
            ast_candidates = (
                genetic_engine.operator_perturbation(expression)
                + genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
                + _generate_inner_subtree_and_window_mutations(
                    expression, forbid_trivial_window_only=has_negative_pnl
                )
            )
            for cand in ast_candidates:
                if self.compiler is not None:
                    val = self.compiler.validate(cand)
                    if val.valid and val.normalized_expression != expression:
                        expr_pool.append(val.normalized_expression)
                else:
                    expr_pool.append(cand)

        if has_turnover:
            if not already_has_smoothing:
                expr_pool.append(f"ts_decay_linear({expression}, 5)")
                expr_pool.append(f"ts_decay_linear({expression}, 10)")
                expr_pool.append(f"ts_mean({expression}, 5)")
            if not already_has_group:
                expr_pool.append(
                    f"group_rank(ts_decay_linear({expression}, 5), sector)"
                )
                expr_pool.append(f"group_rank(ts_mean({expression}, 5), subindustry)")

        parent_structural_fp = extract_signal_structural_fingerprint(expression)

        # Anti-bloat parameter perturbation and genetic subtree mutations
        # When expression is already complex (depth >= 4), mutate parameters or subtrees and return immediately
        if expr_depth >= 4:
            # 1. Parameter perturbation: adjust window sizes (skipped if has_negative_pnl)
            if not has_negative_pnl:
                window_matches = list(re.finditer(r",\s*(\d+)\)", expression))
                for m in window_matches:
                    old_val = int(m.group(1))
                    start, end = m.span(1)
                    candidate_windows = (
                        (20, 15, 30, 10, 5)
                        if (has_turnover or has_low_sharpe)
                        else (10, 5, 20, 15)
                    )
                    for w in candidate_windows:
                        if w != old_val:
                            cand = expression[:start] + str(w) + expression[end:]
                            expr_pool.append(cand)

            if has_low_sharpe:
                if not already_has_group:
                    expr_pool.append(
                        f"group_neutralize(ts_decay_linear({expression}, 5), subindustry)"
                    )
                if not already_has_smoothing:
                    expr_pool.append(f"ts_decay_linear({expression}, 5)")
                    expr_pool.append(f"ts_decay_linear({expression}, 10)")
                if not already_has_group and not already_has_smoothing:
                    expr_pool.append(
                        f"group_neutralize(ts_decay_linear({expression}, 5), subindustry)"
                    )

            # 2. Operator perturbation & subtree mutation without increasing depth
            genetic_engine = ASTGeneticEngine(catalog)
            expr_pool.extend(genetic_engine.operator_perturbation(expression))
            expr_pool.extend(
                genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
            )
            expr_pool.extend(
                _generate_inner_subtree_and_window_mutations(
                    expression, forbid_trivial_window_only=has_negative_pnl
                )
            )

            # Must return immediately: do not fall-through to structural wrapping below
            valid_exprs: list[str] = []
            seen: set[str] = set()
            for raw_expr in expr_pool:
                if len(valid_exprs) >= max(limit * 8, 24):
                    break
                if self.compiler is not None:
                    val = self.compiler.validate(raw_expr)
                    if not val.valid:
                        continue
                    norm_expr = val.normalized_expression
                else:
                    norm_expr = raw_expr
                if any(
                    f"{op}({op}(" in norm_expr
                    for op in (
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                        "ts_decay_linear",
                        "ts_mean",
                    )
                ):
                    continue
                if norm_expr not in seen and norm_expr != expression:
                    seen.add(norm_expr)
                    valid_exprs.append(norm_expr)
            valid_exprs.sort(
                key=lambda item: (
                    not is_pure_field_preserving(item),
                    extract_signal_structural_fingerprint(item) == parent_structural_fp,
                    not is_aux_preserving(item),
                )
            )
            return valid_exprs[: limit * 3]

        # Delegate structural and genetic mutations to ASTGeneticEngine
        genetic_engine = ASTGeneticEngine(catalog)
        expr_pool.extend(
            genetic_engine.structural_mutation(
                expression,
                failure_reasons=rejection_reasons,
                max_variants=limit * 3,
            )
        )
        expr_pool.extend(genetic_engine.operator_perturbation(expression))
        expr_pool.extend(
            genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
        )
        expr_pool.extend(
            _generate_inner_subtree_and_window_mutations(
                expression, forbid_trivial_window_only=has_negative_pnl
            )
        )

        if has_negative_pnl:
            expr_pool = [
                e for e in expr_pool if has_inner_subtree_mutation(expression, e)
            ]

        valid_exprs = []
        seen = set()
        max_allowed_depth = (
            max(6, expr_depth + 2)
            if (has_turnover or has_low_sharpe)
            else max(4, expr_depth)
        )

        for raw_expr in expr_pool:
            if len(valid_exprs) >= max(limit * 8, 24):
                break
            # raw_expr root wrappers are sanitized in compile_plan, preserve expression here
            if self.compiler is not None:
                val = self.compiler.validate(raw_expr)
                if not val.valid:
                    continue
                norm_expr = val.normalized_expression
            else:
                norm_expr = raw_expr

            cand_depth = get_ast_depth(norm_expr)
            if cand_depth > max_allowed_depth:
                continue

            # Keep the historical shallow-expression wrapper guard: these
            # checks prevent adding redundant outer layers while still letting
            # same-depth operator replacements and field-preserving wrappers
            # escape a failed composed expression.
            if (
                already_has_smoothing
                and any(
                    norm_expr.startswith(f"{op}(")
                    for op in ("ts_decay_linear", "ts_decay_exp_window")
                )
                and cand_depth > expr_depth
            ):
                continue
            if (
                already_has_group
                and any(
                    norm_expr.startswith(f"{op}(")
                    for op in (
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                    )
                )
                and cand_depth > expr_depth
            ):
                continue
            if any(
                f"{op}({op}(" in norm_expr
                for op in (
                    "group_neutralize",
                    "group_rank",
                    "group_zscore",
                    "group_scale",
                    "ts_decay_linear",
                    "ts_mean",
                )
            ):
                continue

            if norm_expr not in seen and norm_expr != expression:
                seen.add(norm_expr)
                valid_exprs.append(norm_expr)

        # Enforce AST Topology Fingerprint Novelty: prioritize novel AST topology over identical parent AST structure
        valid_exprs.sort(
            key=lambda item: (
                not (
                    (has_turnover or has_low_sharpe)
                    and any(
                        op in item
                        for op in (
                            "ts_decay_linear",
                            "ts_mean",
                            "group_rank",
                            "volume",
                            "ts_std_dev",
                        )
                    )
                ),
                extract_signal_structural_fingerprint(item) == parent_structural_fp,
                not is_aux_preserving(item),
            )
        )
        return valid_exprs[: limit * 3]

    def mutate(
        self,
        candidate: AlphaCandidate,
        *,
        mutate_expression_fn: Any | None = None,
        rejection_reasons: list[str],
        reflection_feedback: str | None = None,
        diagnostic_culprits: list[str] | None = None,
        reflection_directives: list[str] | None = None,
        field_replacements: dict[str, str] | None = None,
        forbidden_unchanged_subtrees: list[str] | None = None,
        limit: int = 3,
        max_mutation_depth: int = 2,
        metrics: dict[str, float] | None = None,
        pnl: float | None = None,
        sharpe: float | None = None,
        **kwargs: Any,
    ) -> list[AlphaCandidate]:

        current_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and (
                item.startswith("mutation-hop-")
                or item == "mutation-v1"
                or item.startswith("mcts-mutation-")
            )
        )

        current_param_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and any(
                p in item.lower()
                for p in ("param", "decay", "window", "smooth", "ts_decay")
            )
            and not any(
                s in item.lower()
                for s in (
                    "neutralize",
                    "orthogonal",
                    "crossover",
                    "stabilize",
                    "ratio",
                    "structural",
                )
            )
        )
        current_structural_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and any(
                s in item.lower()
                for s in (
                    "neutralize",
                    "orthogonal",
                    "crossover",
                    "stabilize",
                    "ratio",
                    "structural",
                    "group_rank",
                )
            )
        )

        is_structural_change = any(
            keyword in str(r).lower()
            for r in rejection_reasons
            for keyword in (
                "neutralize",
                "orthogonal",
                "crossover",
                "stabilize",
                "ratio",
                "structural",
                "sub_universe",
                "concentrated",
                "diversify",
            )
        ) or any(
            keyword in str(d).lower()
            for d in (reflection_directives or [])
            for keyword in (
                "neutralize",
                "orthogonal",
                "crossover",
                "stabilize",
                "ratio",
                "structural",
                "sub_universe",
                "concentrated",
                "diversify",
            )
        )

        if self.compiler is None:
            return []

        if is_structural_change:
            effective_max_depth = max(max_mutation_depth, 4)
            if (
                current_structural_depth >= effective_max_depth
                or current_depth >= effective_max_depth
            ):
                return []
        else:
            effective_max_depth = min(max_mutation_depth, 2)
            if (
                current_param_depth >= effective_max_depth
                or current_depth >= effective_max_depth
            ):
                return []

        mutation_context, bounded_culprits, bounded_directives = (
            _bound_mutation_feedback(
                reflection_feedback,
                diagnostic_culprits,
                reflection_directives,
            )
        )
        mutation_reasons = [
            str(reason).strip()[:256]
            for reason in rejection_reasons
            if str(reason).strip()
        ]
        mutation_reasons.extend(
            f"DIAGNOSTIC_CULPRIT:{value}" for value in bounded_culprits
        )
        mutation_reasons.extend(
            f"REFLECTION_DIRECTIVE:{value}" for value in bounded_directives
        )
        if mutation_context:
            mutation_reasons.append(f"ANALYZE_FEEDBACK:{mutation_context}")
        bounded_replacements = {
            str(source).strip()[:128]: str(target).strip()[:128]
            for source, target in (field_replacements or {}).items()
            if str(source).strip()
            and str(target).strip()
            and str(source).strip() != str(target).strip()
        }
        mutation_reasons.extend(
            f"FIELD_PROXY_REPLACEMENT:{source}->{target}"
            for source, target in sorted(bounded_replacements.items())[:8]
        )
        forbidden_list = list(
            dict.fromkeys(
                [
                    str(s).strip()
                    for s in (
                        forbidden_unchanged_subtrees
                        or kwargs.get("forbidden_unchanged_subtrees")
                        or []
                    )
                    if str(s).strip()
                ]
            )
        )
        # Expand forbidden subtrees with unwrapped inner cores for accurate AST matching
        expanded_forbidden: list[str] = []
        for item in forbidden_list:
            if item not in expanded_forbidden:
                expanded_forbidden.append(item)
            try:
                from brain_research.domain.ast.parser import parse_fast_expr
                from brain_research.domain.transformations import unwrap_outer_groups

                item_ast = parse_fast_expr(item)
                item_core = unwrap_outer_groups(item_ast).to_expr()
                if item_core and item_core not in expanded_forbidden:
                    expanded_forbidden.append(item_core)
            except Exception:
                pass
        forbidden_list = expanded_forbidden

        mutation_reasons.extend(
            f"FORBIDDEN_UNCHANGED_SUBTREE:{sub[:128]}" for sub in forbidden_list[:4]
        )
        mutation_reasons = list(dict.fromkeys(mutation_reasons))[:24]
        reason = ",".join(sorted(set(mutation_reasons))) or "evaluation_failed"
        candidate_limit = max(1, min(limit, 3))

        cand_pnl = pnl
        cand_sharpe = sharpe
        cand_turnover = (
            float(metrics["turnover"])
            if (metrics and "turnover" in metrics and metrics["turnover"] is not None)
            else None
        )
        if metrics:
            if cand_pnl is None and "pnl" in metrics:
                cand_pnl = float(metrics["pnl"])
            if cand_sharpe is None:
                if "sharpe" in metrics:
                    cand_sharpe = float(metrics["sharpe"])
                elif "is_sharpe" in metrics:
                    cand_sharpe = float(metrics["is_sharpe"])

        # Identify candidates with PnL > $200,000 USD or Turnover < 0.10 or Sharpe >= 0.20
        is_high_pnl_or_promising_sharpe = (
            (cand_pnl is not None and cand_pnl > 200000.0)
            or (
                cand_turnover is not None
                and cand_turnover < 0.10
                and cand_turnover > 0.0
            )
            or (
                cand_sharpe is not None
                and cand_sharpe >= 0.20
                and (cand_turnover is None or cand_turnover < 0.15)
            )
            or (cand_sharpe is not None and cand_sharpe >= 0.40)
            or any("HIGH_PNL" in r or "PROMISING_SHARPE" in r for r in mutation_reasons)
        )

        parent_fields: set[str] = set()
        if self.compiler:
            parent_val = self.compiler.validate(candidate.expression)
            if parent_val.valid:
                parent_fields = set(parent_val.referenced_fields)

        expected_required_fields = {
            bounded_replacements.get(f, f) for f in parent_fields
        }

        mutation_bases = [candidate.expression]
        replacement_expression = _replace_expression_fields(
            candidate.expression,
            bounded_replacements,
        )
        if replacement_expression != candidate.expression:
            if (
                self.compiler is None
                or self.compiler.validate(replacement_expression).valid
            ):
                mutation_bases.insert(0, replacement_expression)

        parent_norm = (
            self.compiler.validate(candidate.expression).normalized_expression
            if self.compiler
            else candidate.expression
        )
        mutated_exprs: list[str] = []
        seen_mutated_exprs: set[str] = {parent_norm, candidate.expression}

        long_count = (
            metrics.get("longCount")
            if (metrics and "longCount" in metrics)
            else (metrics.get("long_count") if metrics else None)
        )
        short_count = (
            metrics.get("shortCount")
            if (metrics and "shortCount" in metrics)
            else (metrics.get("short_count") if metrics else None)
        )
        try:
            long_num = float(long_count) if long_count is not None else None
        except ValueError, TypeError:
            long_num = None
        try:
            short_num = float(short_count) if short_count is not None else None
        except ValueError, TypeError:
            short_num = None
        has_low_stock_count = (long_num is not None and long_num < 20) or (
            short_num is not None and short_num < 20
        )
        has_concentrated_weight = (
            any(
                term in r
                for r in mutation_reasons
                for term in (
                    "CONCENTRATED_WEIGHT",
                    "WEIGHT_CONCENTRATION",
                    "SUB_UNIVERSE",
                    "HIGH_PNL",
                    "POSITIVE",
                )
            )
            or is_high_pnl_or_promising_sharpe
            or has_low_stock_count
        )
        if has_concentrated_weight or has_low_stock_count:
            mutation_reasons.append(
                "DIVERSIFY_FIELD_SUBSET:FIELD_EXPANSION_DIRECTIVE:add_orthogonal_liquidity_fundamental_field_or_sector_neutralization"
            )

        ref_depth = sum(
            1
            for step in getattr(candidate, "lineage", [])
            if isinstance(step, str)
            and ("refine" in step.lower() or "llm_refinement" in step.lower())
            and not (
                step.lower().startswith("cand") or step.lower().startswith("candidate")
            )
        )
        cand_pnl = float(metrics.get("pnl", 0.0) or 0.0) if metrics else 0.0
        cand_sharpe = float(metrics.get("sharpe", 0.0) or 0.0) if metrics else 0.0
        cand_fitness = float(metrics.get("fitness", 0.0) or 0.0) if metrics else 0.0
        if cand_pnl >= 1000000.0 or cand_sharpe >= 1.25:
            max_depth = 4
        elif (
            cand_pnl >= 500000.0
            or (cand_sharpe >= 0.80 and cand_fitness >= 0.40)
            or cand_sharpe >= 0.80
        ):
            max_depth = 3
        else:
            max_depth = 2

        group_valid_exprs: list[str] = []
        if (
            (has_concentrated_weight or is_high_pnl_or_promising_sharpe)
            and ref_depth < max_depth
            and (self.client or (self.generator and hasattr(self.generator, "client")))
        ):
            try:
                refined = self.refine_candidate_with_llm(
                    candidate=candidate,
                    rejection_reasons=mutation_reasons,
                    limit=limit,
                    generation_depth=ref_depth + 1,
                )
            except Exception as exc:
                logger.warning("LLM mutation refinement failed (%s); proceeding with genetic mutations", exc)
                refined = []
            for ref_c in refined:
                if (
                    ref_c.expression != candidate.expression
                    and ref_c.expression not in group_valid_exprs
                ):
                    group_valid_exprs.append(ref_c.expression)

        # Collect genetic & field mutations from mutate_expression
        expr_mutations: list[str] = []
        for mutation_base in mutation_bases:
            if (
                mutation_base != candidate.expression
                and mutation_base not in expr_mutations
            ):
                expr_mutations.append(mutation_base)
            expr_mutator = mutate_expression_fn or self.mutate_expression
            for mutated_expr in expr_mutator(
                mutation_base,
                rejection_reasons=mutation_reasons,
                limit=candidate_limit,
            ):
                if (
                    mutated_expr not in expr_mutations
                    and mutated_expr != candidate.expression
                ):
                    expr_mutations.append(mutated_expr)

        # Prioritize structural smoothing/neutralization remediation for high Sharpe / concentration candidates
        if has_concentrated_weight or is_high_pnl_or_promising_sharpe:
            for g_expr in group_valid_exprs:
                if g_expr not in seen_mutated_exprs:
                    mutated_exprs.append(g_expr)
                    seen_mutated_exprs.add(g_expr)
            for e_expr in expr_mutations:
                if e_expr not in seen_mutated_exprs:
                    mutated_exprs.append(e_expr)
                    seen_mutated_exprs.add(e_expr)
        else:
            max_comb = max(len(expr_mutations), len(group_valid_exprs))
            for i in range(max_comb):
                if (
                    i < len(expr_mutations)
                    and expr_mutations[i] not in seen_mutated_exprs
                ):
                    mutated_exprs.append(expr_mutations[i])
                    seen_mutated_exprs.add(expr_mutations[i])
                if (
                    i < len(group_valid_exprs)
                    and group_valid_exprs[i] not in seen_mutated_exprs
                ):
                    mutated_exprs.append(group_valid_exprs[i])
                    seen_mutated_exprs.add(group_valid_exprs[i])

        card: CanonicalHypothesisCard | None = kwargs.get(
            "hypothesis_card"
        ) or kwargs.get("card")
        intent_map = None
        if card is not None and self.compiler is not None:
            intent_map = FieldIntentMapper(self.compiler.catalog).map(card)

        def _is_forbidden_unchanged(mut_expr: str) -> bool:
            if not forbidden_list:
                return False
            try:
                from brain_research.domain.ast.parser import parse_fast_expr
                from brain_research.domain.transformations import (
                    is_complex_subtree,
                    unwrap_outer_groups,
                )

                mut_ast = parse_fast_expr(mut_expr)
                mut_core = unwrap_outer_groups(mut_ast).to_expr().replace(" ", "")
            except Exception:
                mut_core = mut_expr.replace(" ", "")

            for forb in forbidden_list:
                try:
                    from brain_research.application.context_compiler import (
                        parse_fast_expr,
                    )
                    from brain_research.domain.transformations import (
                        is_complex_subtree,
                        unwrap_outer_groups,
                    )

                    forb_ast = parse_fast_expr(forb)
                    if is_complex_subtree(forb_ast):
                        forb_core = (
                            unwrap_outer_groups(forb_ast).to_expr().replace(" ", "")
                        )
                        if mut_core == forb_core:
                            return True
                    elif mut_expr.replace(" ", "") == forb.replace(" ", ""):
                        return True
                except Exception:
                    if mut_expr.replace(" ", "") == forb.replace(" ", ""):
                        return True
            return False

        if self.compiler is not None:
            parent_fields = set(
                self.compiler.validate(candidate.expression).referenced_fields
            )
            group_fields = {"subindustry", "sector", "industry", "market", "exchange"}

            def _is_extra_fields(e: str) -> bool:
                v = self.compiler.validate(e)
                if not v.valid:
                    return True
                return bool((set(v.referenced_fields) - group_fields) - parent_fields)

            mutated_exprs.sort(key=_is_extra_fields)

        mutations: list[AlphaCandidate] = []
        seen: set[str] = set()
        for expr in mutated_exprs:
            if len(mutations) >= candidate_limit:
                break
            clean_expr = expr
            val = self.compiler.validate(clean_expr)
            if not val.valid:
                continue

            if _is_forbidden_unchanged(val.normalized_expression):
                continue

            # Ensure mutated candidate preserves required fields/intents from parent or card
            gate_check = None
            if card is not None and intent_map is not None:
                gate_check = ExpressionFeasibilityGate(self.compiler.catalog).check(
                    card,
                    val.normalized_expression,
                    field_intent_map=intent_map,
                )
                gate_admitted = gate_check.passed or (
                    gate_check.coverage and gate_check.coverage.covered_intents
                )
                if not gate_admitted:
                    continue
            elif (
                expected_required_fields
                and "divide(" not in val.normalized_expression
                and not expected_required_fields.issubset(set(val.referenced_fields))
            ):
                continue

            mutated = self.compiler.compile(
                candidate_id=f"{candidate.candidate_id}-mut-{current_depth + 1}-{len(mutations) + 1}",
                expression=val.normalized_expression,
                lineage=sanitize_lineage(
                    [
                        *candidate.lineage,
                        candidate.candidate_id,
                        f"mutation-hop-{current_depth + 1}",
                        reason,
                    ]
                ),
            )
            field_intents_to_set = list(candidate.field_intents)
            if card and getattr(card, "required_intents", None):
                field_intents_to_set.extend(card.required_intents)
            if intent_map and getattr(intent_map, "required_intents", None):
                field_intents_to_set.extend(intent_map.required_intents)
            if (
                gate_check
                and gate_check.coverage
                and gate_check.coverage.covered_intents
            ):
                field_intents_to_set.extend(gate_check.coverage.covered_intents)
            field_intents_to_set = list(dict.fromkeys(field_intents_to_set))

            mutated = mutated.model_copy(
                update={
                    "hypothesis_id": candidate.hypothesis_id
                    or (card.hypothesis_id if card else None),
                    "card_hash": candidate.card_hash
                    or (card.card_hash if card else None),
                    "field_intents": field_intents_to_set,
                }
            )

            if (
                mutated.fingerprint in seen
                or mutated.fingerprint == candidate.fingerprint
            ):
                continue
            seen.add(mutated.fingerprint)
            mutations.append(mutated)

        return mutations

    def crossover(
        self,
        parent1: AlphaCandidate,
        parent2: AlphaCandidate,
        max_offspring: int = 4,
    ) -> list[AlphaCandidate]:
        if self.compiler is None:
            return []
        genetic_engine = ASTGeneticEngine(self.compiler.catalog)
        offspring_exprs = genetic_engine.crossover(
            parent1.expression, parent2.expression, max_offspring=max_offspring
        )

        offspring_candidates: list[AlphaCandidate] = []
        seen: set[str] = {parent1.fingerprint, parent2.fingerprint}

        for idx, expr in enumerate(offspring_exprs):
            val = self.compiler.validate(expr)
            if not val.valid:
                continue
            cand = self.compiler.compile(
                candidate_id=f"f1-{parent1.candidate_id}-{parent2.candidate_id}-{idx + 1}",
                expression=val.normalized_expression,
                lineage=[
                    *parent1.lineage,
                    *parent2.lineage,
                    "ast-crossover-f1",
                ],
            )
            cand = cand.model_copy(
                update={
                    "hypothesis_id": parent1.hypothesis_id or parent2.hypothesis_id,
                    "card_hash": parent1.card_hash or parent2.card_hash,
                    "field_intents": list(
                        dict.fromkeys(
                            (parent1.field_intents or [])
                            + (parent2.field_intents or [])
                        )
                    ),
                }
            )
            if cand.fingerprint not in seen:
                seen.add(cand.fingerprint)
                offspring_candidates.append(cand)

        return offspring_candidates

    def mutate_mcts(
        self,
        candidate: AlphaCandidate,
        depth: int = 3,
        iterations: int = 25,
    ) -> AlphaCandidate | None:
        if self.compiler is None:
            return None
        mcts_engine = MCTSMutationEngine(self.compiler.catalog)
        best_expr = mcts_engine.mutate(
            candidate.expression, depth=depth, iterations=iterations
        )
        val = self.compiler.validate(best_expr)
        if not val.valid:
            return None

        cand_id = f"{candidate.candidate_id}-mcts-mut"
        if len(cand_id) > 128:
            cand_id = cand_id[:128]
        compiled = self.compiler.compile(
            candidate_id=cand_id,
            expression=val.normalized_expression,
            lineage=[
                *candidate.lineage,
                candidate.candidate_id,
                f"mcts-mutation-{depth}step",
            ],
        )
        return compiled.model_copy(
            update={
                "hypothesis_id": candidate.hypothesis_id,
                "card_hash": candidate.card_hash,
                "field_intents": list(candidate.field_intents),
            }
        )

    def run_evolution(
        self,
        candidate: AlphaCandidate,
        population: AlphaPopulation | None = None,
        max_generations: int = 3,
        target_sharpe: float = 1.80,
    ) -> tuple[AlphaPopulation, AlphaCandidate]:
        pop, best_expr = run_multi_generation_evolution_cycle(
            candidate,
            population=population,
            max_generations=max_generations,
            target_sharpe=target_sharpe,
            catalog=self.compiler.catalog if self.compiler else None,
        )
        compiled_best = (
            self.compiler.compile(
                candidate_id=f"evolved-{candidate.candidate_id}",
                expression=best_expr,
                lineage=[*candidate.lineage, "multi-gen-evolution"],
            )
            if self.compiler
            else candidate
        )
        return pop, compiled_best
