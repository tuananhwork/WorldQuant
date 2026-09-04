"""Alpha generation capability boundary."""

from __future__ import annotations

import re
from typing import Any, Protocol

from brain_research.application.generation import (
    CrossDatasetPairingEngine,
    GenerationResult,
    MCTSMutationEngine,
    run_multi_generation_evolution_cycle,
)
from brain_research.application.generation import (
    generate_taxonomy_expressions as app_generate_taxonomy_expressions,
)
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.memory import AlphaPopulation
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentPlan,
    ResearchPacket,
)
from brain_research.domain.transformations import (
    ASTGeneticEngine,
    apply_metric_remediation,
)

EXTENDED_DATASET_FIELDS: frozenset[str] = frozenset(
    {
        # Analyst Estimates (est_*)
        "est_eps",
        "est_sales",
        "est_ebitda",
        "est_net_income",
        "est_recommendation",
        "target_price",
        "eps_estimate",
        "recommendation_mean",
        "eps_revisions",
        "rating_upgrade_ratio",
        "eps_est_revision",
        # Financial Ratios (fnd_*)
        "fnd_pe",
        "fnd_pb",
        "fnd_roe",
        "fnd_roa",
        "fnd_debt_to_equity",
        "fnd_current_ratio",
        "pe",
        "pb",
        "ps",
        "roe",
        "roa",
        "roic",
        "gross_margin",
        "operating_margin",
        "net_margin",
        "debt_equity",
        "current_ratio",
        "ev_ebitda",
        # ESG (esg_*)
        "esg_score",
        "esg_environmental",
        "esg_social",
        "esg_governance",
        # News Sentiment (sent_*)
        "sent_buzz",
        "sent_sentiment_score",
        "news_volume",
        "sentiment_score",
        "news_count",
        # Microstructure & Short (short_*)
        "short_interest",
        "borrow_fee",
        "turnover_ratio",
        "illiquidity",
        # Fundamental Basic & Extended
        "sales",
        "equity",
        "capex",
        "assets",
        "inventory",
        "liabilities",
        "cashflow_op",
        "net_income",
        "working_capital",
        "ebitda",
        "retained_earnings",
        "book_value",
        "bookvalue",
        "fcf",
        "free_cash_flow",
        "interest_expense",
        "debt",
        "cash",
    }
)


def assess_expression_diversity(expressions: list[str], catalog: BrainCatalog | None = None) -> dict[str, Any]:
    """Return informational field and structural diversity metrics, not a gate."""
    if not expressions:
        return {"total": 0, "unique": 0, "unique_ratio": 0.0, "field_coverage_ratio": 0.0, "coverage_ratio": 0.0, "covered_count": 0, "used_fields": [], "categories": {}, "category_count": 0, "structural_diversity": 0.0}
    available = catalog.field_names if catalog is not None else EXTENDED_DATASET_FIELDS
    category_map = {field.name: field.category for field in catalog.fields} if catalog is not None else {}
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
        signatures.add(tuple(sorted(token for token in tokens if token.startswith(("ts_", "group_", "rank", "add", "subtract", "multiply", "divide")))))
    categories: dict[str, int] = {}
    for field in used_fields:
        category = category_map.get(field, "extended")
        categories[category] = categories.get(category, 0) + 1
    unique = len(set(expressions))
    ratio = covered_count / len(expressions)
    return {"total": len(expressions), "unique": unique, "unique_ratio": unique / len(expressions), "field_coverage_ratio": ratio, "coverage_ratio": ratio, "covered_count": covered_count, "used_fields": sorted(used_fields), "categories": categories, "category_count": len(categories), "structural_diversity": len(signatures) / len(expressions)}


def check_extended_field_coverage(expressions: list[str], catalog: BrainCatalog | None = None) -> dict[str, Any]:
    """Deprecated diagnostic alias; this function no longer enforces a pass/fail gate."""
    import warnings
    warnings.warn("check_extended_field_coverage is deprecated; use assess_expression_diversity", DeprecationWarning, stacklevel=2)
    return assess_expression_diversity(expressions, catalog=catalog)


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

def generate_technical_drivers(n: int = 10) -> list[str]:
    """Generate varied technical drivers across microstructure, intraday position,
    return volatility, and trend divergence.
    """
    return [
        f"ts_corr(close, volume, {n})",
        f"divide(volume, add(ts_mean(volume, {n}), 0.001))",
        "divide(subtract(close, low), add(subtract(high, low), 0.001))",
        "divide(subtract(open, close), add(subtract(high, low), 0.001))",
        f"divide(returns, add(ts_std_dev(returns, {n}), 0.001))",
        f"divide(subtract(close, ts_mean(close, {n})), add(ts_std_dev(close, {n}), 0.001))",
    ]


def generate_taxonomy_expressions(catalog: BrainCatalog | None = None) -> list[str]:
    """Generate candidate expression strings from the available catalog when supplied:

    Delegates to brain_research.application.generation.generate_taxonomy_expressions
    to ensure diverse structural patterns (smoothing, dispersion, robust bounding,
    conditional trigger, mean-reversion residual, volatility normalization) and
    supplements with cross-dataset paired expressions.
    """
    exprs = list(app_generate_taxonomy_expressions(catalog=catalog))
    paired = CrossDatasetPairingEngine.generate_paired_expressions(catalog=catalog)
    for p in paired:
        if p not in exprs:
            exprs.append(p)

    if catalog is not None:
        compiler = ExpressionCompiler(catalog)
        exprs = [expr for expr in exprs if compiler.validate(expr).valid]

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

    def assess_expression_diversity(self, expressions: list[str]) -> dict[str, Any]:
        """Return informational diversity diagnostics without rejecting a batch."""
        return assess_expression_diversity(
            expressions, catalog=self.compiler.catalog if self.compiler else None
        )

    def check_extended_field_coverage(self, expressions: list[str]) -> dict[str, Any]:
        """Deprecated compatibility alias for :meth:`assess_expression_diversity`."""
        return self.assess_expression_diversity(expressions)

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
            expr_pool = self.mutate_decorrelate(expression) + expr_pool

        # 1. Combined failure: both HIGH_TURNOVER and LOW_FITNESS
        if has_turnover and has_fitness:
            expr_pool.extend(
                [
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10)",
                    f"ts_mean(multiply(rank({expression}), ts_rank(volume, 10)), 15)",
                    f"ts_decay_exp_window(multiply(group_rank({expression}, "
                    f"{target_group}), ts_rank(volume, 10)), 10, 0.5)",
                    f"ts_decay_linear(divide({expression}, "
                    f"ts_std_dev(returns, 20)), 10)",
                    f"ts_mean(group_neutralize(divide({expression}, "
                    f"ts_std_dev(returns, 20)), {target_group}), 15)",
                    f"group_zscore(divide({expression}, "
                    f"add(ts_std_dev(returns, 20), 0.001)), {target_group})",
                    f"group_scale(ts_decay_exp_window({expression}, 15, 0.5), {target_group})",
                    f"clip(ts_decay_linear(divide({expression}, vwap), 20), -2.5, 2.5)",
                    f"winsorize(ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10), 3)",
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
                    f"ts_mean({expression}, 10)",
                    f"ts_mean({expression}, 20)",
                    f"ts_decay_exp_window({expression}, 10, 0.5)",
                    f"ts_decay_exp_window({expression}, 20, 0.5)",
                    f"ts_decay_linear(rank({expression}), 10)",
                    f"ts_decay_linear(group_neutralize({expression}, {target_group}), 15)",
                    f"group_scale(ts_decay_linear({expression}, 10), {target_group})",
                    f"group_zscore(ts_mean({expression}, 10), {target_group})",
                    f"winsorize(ts_decay_linear({expression}, 10), 3)",
                    f"clip(ts_mean({expression}, 15), -2.5, 2.5)",
                    f"rank(ts_decay_linear({expression}, 10))",
                    f"ts_decay_linear({expression}, 5)",
                ]
            )

        # 3. Targeted mutations for weak signal / low Sharpe (LOW_FITNESS)
        elif has_fitness:
            expr_pool.extend(
                [
                    f"multiply(rank({expression}), ts_rank(volume, 10))",
                    f"divide({expression}, add(ts_std_dev(returns, 20), 0.001))",
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10)",
                    f"ts_decay_exp_window(multiply(group_rank({expression}, "
                    f"{target_group}), ts_rank(volume, 20)), 10, 0.5)",
                    f"ts_mean(divide({expression}, add(ts_std_dev(returns, 20), 0.001)), 10)",
                    f"group_zscore({expression}, {target_group})",
                    f"group_scale(multiply(rank({expression}), ts_rank(volume, 10)), {target_group})",
                    f"ts_decay_linear(divide({expression}, "
                    f"ts_std_dev(returns, 20)), 15)",
                    f"group_neutralize(divide({expression}, "
                    f"ts_std_dev(returns, 20)), {target_group})",
                    f"divide({expression}, vwap)",
                    f"winsorize(divide({expression}, vwap), 3)",
                    f"clip(group_zscore({expression}, {target_group}), -2.5, 2.5)",
                    f"divide(subtract({expression}, ts_mean({expression}, 20)), "
                    f"add(ts_std_dev({expression}, 20), 0.001))",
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
                    f"group_scale({expression}, {target_group})",
                    f"winsorize(group_zscore({expression}, {target_group}), 3)",
                    f"clip(group_neutralize({expression}, {target_group}), -2.5, 2.5)",
                    f"group_neutralize(rank({expression}), {target_group})",
                    f"ts_decay_linear(group_neutralize({expression}, {target_group}), 10)",
                    f"ts_mean(group_scale({expression}, {target_group}), 10)",
                    f"ts_decay_exp_window(group_zscore({expression}, {target_group}), 10, 0.5)",
                ]
            )

        # 5. Standard robust transformations as fallbacks
        expr_pool.extend(
            [
                f"rank({expression})",
                f"zscore({expression})",
                f"group_scale({expression}, {target_group})",
                f"group_zscore({expression}, {target_group})",
                f"winsorize({expression}, 3)",
                f"clip({expression}, -2.5, 2.5)",
                f"abs({expression})",
                f"ts_mean({expression}, 10)",
                f"ts_decay_exp_window({expression}, 10, 0.5)",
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

    def crossover(
        self,
        parent1: AlphaCandidate,
        parent2: AlphaCandidate,
        max_offspring: int = 4,
    ) -> list[AlphaCandidate]:
        """Perform AST Crossover between two parent candidates to produce F1 offspring."""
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
        """Perform 3-5 step deep sequential MCTS mutation on a candidate."""
        if self.compiler is None:
            return None
        mcts_engine = MCTSMutationEngine(self.compiler.catalog)
        best_expr = mcts_engine.mutate(candidate.expression, depth=depth, iterations=iterations)
        val = self.compiler.validate(best_expr)
        if not val.valid:
            return None

        cand_id = f"{candidate.candidate_id}-mcts-mut"
        if len(cand_id) > 128:
            cand_id = cand_id[:128]
        return self.compiler.compile(
            candidate_id=cand_id,
            expression=val.normalized_expression,
            lineage=[*candidate.lineage, candidate.candidate_id, f"mcts-mutation-{depth}step"],
        )

    def run_evolution(
        self,
        candidate: AlphaCandidate,
        population: AlphaPopulation | None = None,
        max_generations: int = 3,
        target_sharpe: float = 1.80,
    ) -> tuple[AlphaPopulation, AlphaCandidate]:
        """Run multi-generation evolution combining AST Crossover and MCTS Mutation."""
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
