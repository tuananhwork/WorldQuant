"""Alpha generation capability boundary."""

from __future__ import annotations

import re
from typing import Any, Protocol

from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentPlan,
    ResearchPacket,
)
from brain_research.domain.transformations import apply_metric_remediation

FUNDAMENTAL_TAXONOMY: dict[str, list[str]] = {
    "leverage_assets": [
        "divide(liabilities, assets)",
        "divide(working_capital, assets)",
        "divide(retained_earnings, assets)",
    ],
    "cashflow_profit": [
        "divide(capex, equity)",
        "divide(cashflow_op, assets)",
        "divide(ebitda, assets)",
        "divide(gross_profit, assets)",
    ],
    "efficiency_turnover": [
        "divide(inventory, equity)",
        "divide(sales, assets)",
        "divide(sales, liabilities)",
    ],
}


def generate_taxonomy_expressions() -> list[str]:
    """Generate candidate expression strings alternating across all 3 fundamental taxonomy categories:
    leverage_assets, cashflow_profit, efficiency_turnover.
    Combines taxonomy ratios with short-term price dispersion signals:
    divide(subtract(open, close), add(subtract(high, low), 0.001))
    """
    price_signal = "divide(subtract(open, close), add(subtract(high, low), 0.001))"
    exprs: list[str] = []
    groups = ["leverage_assets", "cashflow_profit", "efficiency_turnover"]
    max_len = max(len(FUNDAMENTAL_TAXONOMY[g]) for g in groups)

    for i in range(max_len):
        for g in groups:
            ratios = FUNDAMENTAL_TAXONOMY[g]
            if i < len(ratios):
                ratio = ratios[i]
                expr = f"ts_decay_linear(group_neutralize(multiply({ratio}, {price_signal}), subindustry), 10)"
                exprs.append(expr)
    return exprs


class ASTDecorrelator:
    @staticmethod
    def _find_call_args(
        expr: str, func_name: str
    ) -> list[tuple[int, int, str, list[str]]]:
        """Find function calls like `func_name(...)` handling balanced parentheses.
        Returns list of (start_idx, end_idx, full_matched_substring, [arg_strings]).
        """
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
        """Generate a list of decorrelated candidate expressions with balanced parentheses parsing:
        1. Replace divide(X, cap) -> divide(X, equity), divide(X, assets), divide(X, liabilities)
        2. Replace multiply(rank(A), rank(B)) -> add(group_rank(A, industry), group_rank(B, industry))
        3. Shift time window parameters (ts_std_dev 20 -> 15/25, ts_decay_linear 5 -> 7/8, ts_rank 5 -> 20/30)
        """
        if not expression:
            return []

        tox_denoms = toxic_denominators if toxic_denominators is not None else ["cap"]
        tgt_denoms = (
            target_denominators
            if target_denominators is not None
            else ["equity", "assets", "liabilities"]
        )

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
                    new_expr = (
                        expression[:start_i] + replaced + expression[end_i:]
                    )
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

                    group_rank_variant = f"add(group_rank({inner0}, industry), group_rank({inner1}, industry))"
                    _add(
                        expression[:start_i]
                        + group_rank_variant
                        + expression[end_i:]
                    )

                    rank_variant = f"add(rank({inner0}), rank({inner1}))"
                    _add(
                        expression[:start_i]
                        + rank_variant
                        + expression[end_i:]
                    )

                gen_variant = f"add({arg0}, {arg1})"
                _add(expression[:start_i] + gen_variant + expression[end_i:])

        if "*" in expression and "/*" not in expression:
            parts = expression.split("*")
            if len(parts) == 2:
                _add(f"{parts[0].strip()} + {parts[1].strip()}")

        # 3. Window Rescaling with balanced parens
        window_configs = [
            ("ts_std_dev", "20", ["15", "25"]),
            ("ts_rank", "5", ["20", "30"]),
            ("ts_decay_linear", "5", ["7", "8"]),
        ]
        for func_name, target_win, rescaled_wins in window_configs:
            fn_calls = ASTDecorrelator._find_call_args(expression, func_name)
            for start_i, end_i, _full_match, args in fn_calls:
                if len(args) == 2 and args[1].strip() == target_win:
                    inner_var = args[0]
                    for rw in rescaled_wins:
                        replaced = f"{func_name}({inner_var}, {rw})"
                        new_expr = (
                            expression[:start_i] + replaced + expression[end_i:]
                        )
                        _add(new_expr)

        return results


class AlphaGenerationPort(Protocol):
    """Minimal typed port exposed to the Alpha Agent."""

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
    ) -> GenerationResult:
        """Generate typed candidate output from a research packet."""


class AlphaAgent:
    """Generate and locally validate candidates; it has no browser permissions."""

    def __init__(
        self,
        generator: AlphaGenerationPort,
        *,
        catalog: BrainCatalog | None = None,
    ) -> None:
        self.generator = generator
        self.compiler = ExpressionCompiler(catalog) if catalog is not None else None

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
    ) -> GenerationResult:
        return self.generator.generate(
            packet,
            prior_experiments=prior_experiments,
            cartography=cartography,
            known_correlations=known_correlations,
            memory=memory,
        )

    def compile_plan(
        self,
        plan: ExperimentPlan,
        *,
        base_candidate: AlphaCandidate | None = None,
    ) -> AlphaCandidate | None:
        """Compile a planned experiment into a statically validated candidate."""
        if self.compiler is None or not plan.proposed_expression:
            return None
        validation = self.compiler.validate(plan.proposed_expression)
        if not validation.valid:
            return None
        parent_id = base_candidate.candidate_id if base_candidate else "plan"
        lineage = (
            [*base_candidate.lineage, parent_id, plan.experiment_type.value]
            if base_candidate
            else [plan.plan_id, plan.experiment_type.value]
        )
        return self.compiler.compile(
            candidate_id=f"cand-{plan.plan_id}",
            expression=validation.normalized_expression,
            lineage=lineage,
        )

    def mutate_decorrelate(self, expression: str) -> list[str]:
        """Generate decorrelated expression variants for expressions that triggered self-correlation."""
        return ASTDecorrelator.decorrelate_expression(expression)

    def mutate_expression(
        self,
        expression: str,
        *,
        rejection_reasons: list[str] | None = None,
        limit: int = 3,
    ) -> list[str]:
        """Generate candidate expression strings tailored to evaluation failure
        modes."""

        if self.compiler is not None:
            val = self.compiler.validate(expression)
            if not val.valid:
                return []
            expression = val.normalized_expression

        rejection_reasons = rejection_reasons or []
        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        reason_upper = reason.upper()
        expr_pool: list[str] = []

        if rejection_reasons:
            remediation = apply_metric_remediation(
                expression,
                rejection_reasons,
                catalog=self.compiler.catalog if self.compiler else None,
            )
            expr_pool.extend(remediation)

        target_group = "subindustry"
        for grp in ("subindustry", "industry", "sector", "market"):
            if f", {grp})" in expression or f",{grp})" in expression:
                target_group = grp
                break

        has_self_corr = "SELF_CORRELATION" in reason_upper or "CORRELATION" in reason_upper
        has_turnover = "HIGH_TURNOVER" in reason_upper or "TURNOVER" in reason_upper
        has_fitness = "LOW_FITNESS" in reason_upper or "LOW_SHARPE" in reason_upper
        has_weight = (
            "CONCENTRATED_WEIGHT" in reason_upper or "SUB_UNIVERSE" in reason_upper
        )

        if has_self_corr:
            expr_pool.extend(self.mutate_decorrelate(expression))

        # 1. Combined failure: both HIGH_TURNOVER and LOW_FITNESS
        if has_turnover and has_fitness:
            expr_pool.extend(
                [
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10)",
                    f"ts_decay_linear(multiply(group_rank({expression}, "
                    f"{target_group}), ts_rank(volume, 10)), 15)",
                    f"ts_decay_linear(divide({expression}, "
                    f"ts_std_dev(returns, 20)), 10)",
                    f"ts_decay_linear(group_neutralize(divide({expression}, "
                    f"ts_std_dev(returns, 20)), {target_group}), 15)",
                    f"ts_decay_linear(divide({expression}, vwap), 20)",
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 20)), 20)",
                    f"ts_mean(multiply(rank({expression}), ts_rank(volume, 10)), 20)",
                ]
            )

        # 2. Targeted mutations for excessive turnover (HIGH_TURNOVER)
        elif has_turnover:
            expr_pool.extend(
                [
                    f"ts_decay_linear({expression}, 10)",
                    f"ts_decay_linear({expression}, 20)",
                    f"ts_decay_linear(rank({expression}), 10)",
                    f"ts_mean({expression}, 10)",
                    f"ts_mean({expression}, 20)",
                    f"rank(ts_decay_linear({expression}, 10))",
                    f"ts_decay_linear(group_neutralize({expression}, {target_group}), 15)",
                    f"ts_decay_linear({expression}, 5)",
                ]
            )

        # 3. Targeted mutations for weak signal / low Sharpe (LOW_FITNESS)
        elif has_fitness:
            expr_pool.extend(
                [
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10)",
                    f"multiply(rank({expression}), ts_rank(volume, 10))",
                    f"ts_decay_linear(divide({expression}, "
                    f"ts_std_dev(returns, 20)), 15)",
                    f"divide({expression}, ts_std_dev(returns, 20))",
                    f"group_neutralize(divide({expression}, "
                    f"ts_std_dev(returns, 20)), {target_group})",
                    f"multiply(group_rank({expression}, {target_group}), "
                    f"ts_rank(volume, 20))",
                    f"divide({expression}, vwap)",
                    f"group_rank({expression}, {target_group})",
                    f"ts_rank({expression}, 22)",
                    f"rank({expression})",
                ]
            )

        # 4. Targeted mutations for concentrated risk / sub-universe spread
        elif has_weight:
            expr_pool.extend(
                [
                    f"group_rank({expression}, {target_group})",
                    f"group_zscore({expression}, {target_group})",
                    f"group_neutralize(rank({expression}), {target_group})",
                    f"ts_decay_linear(group_neutralize({expression}, {target_group}), 10)",
                ]
            )

        # 5. Standard robust transformations as fallbacks
        expr_pool.extend(
            [
                f"rank({expression})",
                f"zscore({expression})",
                f"abs({expression})",
                f"ts_mean({expression}, 10)",
                f"ts_decay_linear({expression}, 10)",
            ]
        )

        valid_exprs: list[str] = []
        seen: set[str] = set()

        for raw_expr in expr_pool:
            if len(valid_exprs) >= limit * 3:
                break
            if self.compiler is not None:
                val = self.compiler.validate(raw_expr)
                if not val.valid:
                    continue
                norm_expr = val.normalized_expression
            else:
                norm_expr = raw_expr

            if norm_expr not in seen and norm_expr != expression:
                seen.add(norm_expr)
                valid_exprs.append(norm_expr)

        return valid_exprs

    def mutate(
        self,
        candidate: AlphaCandidate,
        *,
        rejection_reasons: list[str],
        limit: int = 3,
        max_mutation_depth: int = 2,
    ) -> list[AlphaCandidate]:
        """Create bounded variants tailored to evaluation failure modes."""

        current_depth = sum(
            1
            for item in candidate.lineage
            if isinstance(item, str)
            and (item.startswith("mutation-hop-") or item == "mutation-v1")
        )
        if self.compiler is None or current_depth >= max_mutation_depth:
            return []

        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        candidate_limit = max(1, min(limit, 3))

        mutated_exprs = self.mutate_expression(
            candidate.expression,
            rejection_reasons=rejection_reasons,
            limit=candidate_limit,
        )

        mutations: list[AlphaCandidate] = []
        seen: set[str] = set()
        for expr in mutated_exprs:
            if len(mutations) >= candidate_limit:
                break
            val = self.compiler.validate(expr)
            if not val.valid:
                continue
            mutated = self.compiler.compile(
                candidate_id=f"{candidate.candidate_id}-mut-{current_depth + 1}-{len(mutations) + 1}",
                expression=val.normalized_expression,
                lineage=[
                    *candidate.lineage,
                    candidate.candidate_id,
                    f"mutation-hop-{current_depth + 1}",
                    reason,
                ],
            )
            if (
                mutated.fingerprint in seen
                or mutated.fingerprint == candidate.fingerprint
            ):
                continue
            seen.add(mutated.fingerprint)
            mutations.append(mutated)

        return mutations
