"""Alpha generation capability boundary."""

from __future__ import annotations

import re
from typing import Any, Literal, Protocol

from brain_research.application.generation import (
    CrossDatasetPairingEngine,
    GenerationResult,
    MCTSMutationEngine,
    run_multi_generation_evolution_cycle,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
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
    contains_operator_family,
    get_ast_depth,
    sanitize_ast_root_wrappers,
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
        # Options & Implied Volatility (opt_*)
        "iv_skew",
        "implied_volatility_call_30",
        "implied_volatility_put_30",
        "call_breakeven",
        "put_call_ratio",
        "option_volume",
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
    category_map = {field.name: field.category for field in catalog.fields} if catalog is not None else {}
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
                token for token in tokens
                if token.startswith((
                    "ts_", "group_", "rank", "add", "subtract", "multiply", "divide",
                    "trade_when", "bucket", "signed_power", "clip", "winsorize",
                    "if_else", "greater", "less", "scale",
                ))
            )
        signatures.add(tuple(op_tokens))
    categories: dict[str, int] = {}
    price_volume_fields = {
        "close", "open", "high", "low", "volume", "vwap", "returns",
        "adv20", "adv60", "turnover", "sharesout", "market_cap",
    }
    for field in used_fields:
        category = category_map.get(field, "extended")
        categories[category] = categories.get(category, 0) + 1
    unique = len(set(expressions))
    ratio = covered_count / len(expressions)
    non_price_count = sum(1 for field in used_fields if field not in price_volume_fields)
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


def check_extended_field_coverage(expressions: list[str], catalog: BrainCatalog | None = None) -> dict[str, Any]:
    """Deprecated diagnostic alias; this function no longer enforces a pass/fail gate."""
    import warnings
    warnings.warn("check_extended_field_coverage is deprecated; use assess_expression_diversity", DeprecationWarning, stacklevel=2)
    return assess_expression_diversity(expressions, catalog=catalog)


# Preserved for backward/import compatibility only as legacy data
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


def generate_technical_drivers(
    n: int | list[str] = 10,
    signals: list[str] | None = None,
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Return explicit technical drivers (no fixed formulas), returning [] by default.

    Validates signals against the catalog when provided.
    """
    if isinstance(n, (list, tuple, set)):
        if catalog is None and isinstance(signals, BrainCatalog):
            catalog = signals
        signals = list(n)
        n = 10
    del n
    if not signals:
        return []
    candidates = list(dict.fromkeys(signals))
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [s for s in candidates if compiler.validate(s).valid]


def generate_taxonomy_expressions(
    catalog: BrainCatalog | None = None,
    expressions: list[str] | None = None,
    paired_expressions: list[str] | None = None,
    *,
    paired: list[str] | None = None,
    call_pairing_engine: bool = False,
    include_paired: bool = False,
) -> list[str]:
    """Return explicit taxonomy candidates; fail closed by default.

    Does not call CrossDatasetPairingEngine by default.
    Applies explicit catalog validation when a catalog is provided.
    """
    if isinstance(catalog, (list, tuple, set)):
        if expressions is None:
            expressions = list(catalog)
        catalog = None

    effective_paired = paired_expressions or paired or []
    candidates = list(dict.fromkeys((expressions or []) + effective_paired))

    if (call_pairing_engine or include_paired) and catalog is not None:
        engine_paired = CrossDatasetPairingEngine.generate_paired_expressions(catalog=catalog)
        for p in engine_paired:
            if p not in candidates:
                candidates.append(p)

    if not candidates:
        return []
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [expr for expr in candidates if compiler.validate(expr).valid]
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

        tox_denoms = toxic_denominators if toxic_denominators is not None else []
        tgt_denoms = (
            target_denominators
            if target_denominators is not None
            else []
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
        window_configs: list[tuple[str, str, list[str]]] = []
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
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: Any | None = None,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
        regime: str | None = None,
        policy: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        **kwargs: Any,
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
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: Any | None = None,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        force_subspace: bool = False,
        **kwargs: Any,
    ) -> GenerationResult:
        if temperature is not None and hasattr(self.generator, "temperature"):
            try:
                self.generator.temperature = max(0.0, min(float(temperature), 1.5))
            except Exception:
                pass

        effective_packet = packet
        if excluded_expressions or force_subspace:
            constraints: list[str] = []
            if excluded_expressions:
                recent = [e.strip() for e in excluded_expressions[-10:] if e and e.strip()]
                if recent:
                    excluded_lines = "\n".join(f"- {expr}" for expr in recent)
                    constraints.append(
                        "STRICT NEGATIVE CONSTRAINTS (DUPLICATE REJECTION BLACKLIST):\n"
                        "The following expressions were ALREADY DISCOVERED in previous iterations. "
                        "You MUST NOT generate these exact formulas or trivial variants of them:\n"
                        f"{excluded_lines}\n"
                        "Explore completely different fields and mathematical structures."
                    )
            if force_subspace:
                constraints.append(
                    "SUBSPACE FORCING MANDATE:\n"
                    "Prior attempts with standard price/decay formulas produced duplicates. "
                    "You MUST explore non-price alternative datasets (e.g. Fundamental, Analyst, News, Options) "
                    "and employ distinct operator archetypes (e.g. regime switching 'trade_when', ranking, z-score)."
                )
            if constraints:
                injection = "\n\n" + "\n\n".join(constraints)
                current_hyp = packet.hypothesis or ""
                new_hyp = current_hyp + injection
                if len(new_hyp) > 8000:
                    new_hyp = new_hyp[:8000]
                effective_packet = packet.model_copy(update={"hypothesis": new_hyp})

        try:
            return self.generator.generate(
                effective_packet,
                mode=mode,
                parent_candidate=parent_candidate,
                prior_experiments=prior_experiments,
                cartography=cartography,
                known_correlations=known_correlations,
                memory=memory,
                excluded_expressions=excluded_expressions,
                temperature=temperature,
                **kwargs,
            )
        except TypeError:
            try:
                return self.generator.generate(
                    effective_packet,
                    prior_experiments=prior_experiments,
                    cartography=cartography,
                    known_correlations=known_correlations,
                    memory=memory,
                    excluded_expressions=excluded_expressions,
                    temperature=temperature,
                )
            except TypeError:
                return self.generator.generate(
                    effective_packet,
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
        sanitized_expr, _ = sanitize_ast_root_wrappers(
            plan.proposed_expression, getattr(plan, "settings", None)
        )
        validation = self.compiler.validate(sanitized_expr)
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
        explicit_candidates: list[str] | None = None,
    ) -> list[str]:
        """Generate candidate expression strings tailored to evaluation failure
        modes."""

        if self.compiler is not None:
            val = self.compiler.validate(expression)
            if not val.valid:
                return []
            expression = val.normalized_expression

        rejection_reasons = rejection_reasons or []
        if explicit_candidates is not None:
            if self.compiler is None:
                return list(dict.fromkeys(explicit_candidates[:limit]))
            explicit_valid: list[str] = []
            seen_explicit: set[str] = set()
            for candidate in explicit_candidates:
                validation = self.compiler.validate(candidate)
                normalized = validation.normalized_expression
                if validation.valid and normalized != expression and normalized not in seen_explicit:
                    seen_explicit.add(normalized)
                    explicit_valid.append(normalized)
                    if len(explicit_valid) >= limit:
                        break
            return explicit_valid
        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        reason_upper = reason.upper()
        expr_pool: list[str] = []

        if rejection_reasons:
            remediation = apply_metric_remediation(
                expression,
                rejection_reasons,
                catalog=self.compiler.catalog if self.compiler else None,
                explicit_candidates=[],
            )
            expr_pool.extend(remediation)

        catalog = self.compiler.catalog if self.compiler else default_catalog()
        avail_fields = catalog.field_names
        avail_ops = catalog.operator_map

        # Catalog-derived group field candidates
        group_candidates = [
            grp for grp in ("subindustry", "industry", "sector", "market")
            if grp in avail_fields
        ] or [
            f.name for f in catalog.fields
            if getattr(f, "category", "") and str(getattr(f, "category", "")).lower() in ("group", "grouping")
        ]
        target_group = "subindustry"
        for grp in ("subindustry", "industry", "sector", "market"):
            if (f", {grp})" in expression or f",{grp})" in expression) and (not avail_fields or grp in avail_fields):
                target_group = grp
                break
        else:
            if group_candidates:
                target_group = group_candidates[0]

        # Available smoothing operators in catalog
        smoothing_ops = [
            op for op in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
            if op in avail_ops
        ]
        if not smoothing_ops:
            smoothing_ops = [
                op.name for op in catalog.operators
                if op.category and "time" in op.category.lower() and any(k in op.name for k in ("decay", "mean", "smooth"))
            ]

        # Cross-sectional / Ranking operators in catalog
        cs_ops = [
            op for op in ("rank", "zscore", "scale", "normalize")
            if op in avail_ops
        ]

        # Group operators in catalog
        group_ops = [
            op for op in ("group_neutralize", "group_rank", "group_zscore", "group_scale")
            if op in avail_ops
        ]

        # Bounding / Robust operators in catalog
        bounding_ops = [
            op for op in ("winsorize", "clip", "bucket", "signed_power")
            if op in avail_ops
        ]

        # Arithmetic operators
        has_add = "add" in avail_ops
        has_sub = "subtract" in avail_ops
        has_mul = "multiply" in avail_ops
        has_div = "divide" in avail_ops
        has_abs = "abs" in avail_ops

        # Market / Volume / Return / Price fields in catalog
        vol_field = next((f for f in ("volume", "adv20") if f in avail_fields), None)
        ret_field = next((f for f in ("returns", "close") if f in avail_fields), None)
        price_field = next((f for f in ("vwap", "close", "open") if f in avail_fields), None)

        has_self_corr = "SELF_CORRELATION" in reason_upper or "CORRELATION" in reason_upper
        has_turnover = "HIGH_TURNOVER" in reason_upper or ("TURNOVER" in reason_upper and "LOW_TURNOVER" not in reason_upper)
        has_fitness = "LOW_FITNESS" in reason_upper or "LOW_SHARPE" in reason_upper
        has_weight = (
            "CONCENTRATED_WEIGHT" in reason_upper or "SUB_UNIVERSE" in reason_upper
        )

        if has_self_corr:
            decorrelated = self.mutate_decorrelate(expression)
            if not decorrelated:
                genetic_engine = ASTGeneticEngine(catalog)
                decorrelated = (
                    genetic_engine.operator_perturbation(expression)
                    + genetic_engine.subtree_mutation(expression, max_variants=limit * 2)
                )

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

        # Anti-bloat parameter perturbation and genetic subtree mutations
        # When expression is already complex (depth >= 4) or already smoothed/grouped
        if expr_depth >= 4 or (has_turnover and already_has_smoothing) or (has_fitness and already_has_group):
            # 1. Parameter perturbation: adjust window sizes
            window_matches = list(re.finditer(r",\s*(\d+)\)", expression))
            for m in window_matches:
                old_val = int(m.group(1))
                start, end = m.span(1)
                candidate_windows = (20, 15, 30, 10, 5) if has_turnover else (10, 5, 20, 15)
                for w in candidate_windows:
                    if w != old_val:
                        cand = expression[:start] + str(w) + expression[end:]
                        expr_pool.append(cand)

            # 2. Operator perturbation & subtree mutation without increasing depth
            genetic_engine = ASTGeneticEngine(catalog)
            expr_pool.extend(genetic_engine.operator_perturbation(expression))
            expr_pool.extend(genetic_engine.subtree_mutation(expression, max_variants=3))

        # 1. Combined failure: both HIGH_TURNOVER and LOW_FITNESS
        if has_turnover and has_fitness:
            for s_op in smoothing_ops:
                for win in (10, 20):
                    if s_op == "ts_decay_exp_window":
                        expr_pool.append(f"ts_decay_exp_window({expression}, {win}, 0.5)")
                    else:
                        expr_pool.append(f"{s_op}({expression}, {win})")
                if has_mul and cs_ops and vol_field and "ts_rank" in avail_ops:
                    for win in (10, 20):
                        if s_op == "ts_decay_exp_window":
                            expr_pool.append(
                                f"ts_decay_exp_window(multiply({cs_ops[0]}({expression}), ts_rank({vol_field}, {win})), {win}, 0.5)"
                            )
                        else:
                            expr_pool.append(
                                f"{s_op}(multiply({cs_ops[0]}({expression}), ts_rank({vol_field}, {win})), {win})"
                            )
                if has_div and ret_field and "ts_std_dev" in avail_ops:
                    if s_op == "ts_decay_exp_window":
                        expr_pool.append(
                            f"ts_decay_exp_window(divide({expression}, ts_std_dev({ret_field}, 20)), 10, 0.5)"
                        )
                    else:
                        expr_pool.append(
                            f"{s_op}(divide({expression}, ts_std_dev({ret_field}, 20)), 10)"
                        )
                    if group_ops and group_candidates:
                        g_smooth_op = next((g for g in ("group_rank", "group_zscore", "group_scale") if g in group_ops), None)
                        if g_smooth_op:
                            if s_op == "ts_decay_exp_window":
                                expr_pool.append(
                                    f"ts_decay_exp_window({g_smooth_op}(divide({expression}, ts_std_dev({ret_field}, 20)), {target_group}), 15, 0.5)"
                                )
                            else:
                                expr_pool.append(
                                    f"{s_op}({g_smooth_op}(divide({expression}, ts_std_dev({ret_field}, 20)), {target_group}), 15)"
                                )
            if group_ops and group_candidates:
                g_op = next((g for g in ("group_zscore", "group_scale", "group_neutralize") if g in group_ops), group_ops[0])
                if has_div and has_add and "ts_std_dev" in avail_ops and ret_field:
                    expr_pool.append(f"{g_op}(divide({expression}, add(ts_std_dev({ret_field}, 20), 0.001)), {target_group})")
                g_smooth_op = next((g for g in ("group_rank", "group_zscore", "group_scale") if g in group_ops), None)
                if g_smooth_op:
                    for s_op in smoothing_ops:
                        if s_op == "ts_decay_exp_window":
                            expr_pool.append(f"{g_smooth_op}(ts_decay_exp_window({expression}, 15, 0.5), {target_group})")
                        else:
                            expr_pool.append(f"{g_smooth_op}({s_op}({expression}, 15), {target_group})")

        # 2. Targeted mutations for excessive turnover (HIGH_TURNOVER)
        elif has_turnover:
            for s_op in smoothing_ops:
                for win in (10, 20, 5, 15):
                    if s_op == "ts_decay_exp_window":
                        expr_pool.append(f"ts_decay_exp_window({expression}, {win}, 0.5)")
                    else:
                        expr_pool.append(f"{s_op}({expression}, {win})")
                if cs_ops:
                    if s_op == "ts_decay_exp_window":
                        expr_pool.append(f"ts_decay_exp_window({cs_ops[0]}({expression}), 10, 0.5)")
                        expr_pool.append(f"{cs_ops[0]}(ts_decay_exp_window({expression}, 10, 0.5))")
                    else:
                        expr_pool.append(f"{s_op}({cs_ops[0]}({expression}), 10)")
                        expr_pool.append(f"{cs_ops[0]}({s_op}({expression}, 10))")
                if group_ops and group_candidates:
                    for g_op in group_ops:
                        if g_op not in ("group_rank", "group_zscore", "group_scale"):
                            continue
                        if s_op == "ts_decay_exp_window":
                            expr_pool.append(f"ts_decay_exp_window({g_op}({expression}, {target_group}), 15, 0.5)")
                            expr_pool.append(f"{g_op}(ts_decay_exp_window({expression}, 10, 0.5), {target_group})")
                        else:
                            expr_pool.append(f"{s_op}({g_op}({expression}, {target_group}), 15)")
                            expr_pool.append(f"{g_op}({s_op}({expression}, 10), {target_group})")

        # 3. Targeted mutations for weak signal / low Sharpe (LOW_FITNESS)
        elif has_fitness:
            if has_mul and cs_ops and vol_field and "ts_rank" in avail_ops:
                expr_pool.append(f"multiply({cs_ops[0]}({expression}), ts_rank({vol_field}, 10))")
                if group_ops and group_candidates:
                    g_scale = next((g for g in ("group_scale", "group_zscore") if g in group_ops), group_ops[0])
                    expr_pool.append(f"{g_scale}(multiply({cs_ops[0]}({expression}), ts_rank({vol_field}, 10)), {target_group})")
                for s_op in smoothing_ops:
                    if s_op == "ts_decay_exp_window":
                        expr_pool.append(f"ts_decay_exp_window(multiply({cs_ops[0]}({expression}), ts_rank({vol_field}, 10)), 10, 0.5)")
                    else:
                        expr_pool.append(f"{s_op}(multiply({cs_ops[0]}({expression}), ts_rank({vol_field}, 10)), 10)")
            if has_div and ret_field and "ts_std_dev" in avail_ops:
                if has_add:
                    expr_pool.append(f"divide({expression}, add(ts_std_dev({ret_field}, 20), 0.001))")
                else:
                    expr_pool.append(f"divide({expression}, ts_std_dev({ret_field}, 20))")
                for s_op in smoothing_ops:
                    if s_op == "ts_decay_exp_window":
                        expr_pool.append(f"ts_decay_exp_window(divide({expression}, ts_std_dev({ret_field}, 20)), 15, 0.5)")
                    else:
                        expr_pool.append(f"{s_op}(divide({expression}, ts_std_dev({ret_field}, 20)), 15)")
                if group_ops and group_candidates:
                    grp_op = next((g for g in ("group_neutralize", "group_zscore", "group_scale") if g in group_ops), group_ops[0])
                    if not (grp_op == "group_neutralize" and (expression.startswith("ts_decay_linear(") or expression.startswith("ts_decay_exp_window("))):
                        expr_pool.append(f"{grp_op}(divide({expression}, ts_std_dev({ret_field}, 20)), {target_group})")
            if has_div and price_field:
                expr_pool.append(f"divide({expression}, {price_field})")
                if "winsorize" in bounding_ops:
                    expr_pool.append(f"winsorize(divide({expression}, {price_field}), 3)")
            if has_sub and has_div and has_add and "ts_mean" in avail_ops and "ts_std_dev" in avail_ops:
                expr_pool.append(f"divide(subtract({expression}, ts_mean({expression}, 20)), add(ts_std_dev({expression}, 20), 0.001))")
            if group_ops and group_candidates:
                for g_op in group_ops:
                    if g_op == "group_neutralize" and (expression.startswith("ts_decay_linear(") or expression.startswith("ts_decay_exp_window(")):
                        continue
                    expr_pool.append(f"{g_op}({expression}, {target_group})")
                    if "clip" in bounding_ops:
                        expr_pool.append(f"clip({g_op}({expression}, {target_group}), -2.5, 2.5)")
            if cs_ops:
                for cs_op in cs_ops:
                    expr_pool.append(f"{cs_op}({expression})")
            if "ts_rank" in avail_ops:
                expr_pool.append(f"ts_rank({expression}, 22)")

        # 4. Targeted mutations for concentrated risk / sub-universe spread
        elif has_weight:
            if group_ops and group_candidates:
                for g_op in group_ops:
                    if g_op == "group_neutralize" and (expression.startswith("ts_decay_linear(") or expression.startswith("ts_decay_exp_window(")):
                        continue
                    expr_pool.append(f"{g_op}({expression}, {target_group})")
                if cs_ops and "group_neutralize" in group_ops:
                    expr_pool.append(f"group_neutralize({cs_ops[0]}({expression}), {target_group})")
            if bounding_ops:
                for b_op in bounding_ops:
                    if b_op == "winsorize":
                        expr_pool.append(f"winsorize({expression}, 3)")
                        if group_ops and group_candidates:
                            expr_pool.append(f"winsorize({group_ops[0]}({expression}, {target_group}), 3)")
                    elif b_op == "clip":
                        expr_pool.append(f"clip({expression}, -2.5, 2.5)")
                        if group_ops and group_candidates:
                            expr_pool.append(f"clip({group_ops[0]}({expression}, {target_group}), -2.5, 2.5)")

        # 5. Standard robust transformations as fallbacks
        for cs_op in cs_ops:
            expr_pool.append(f"{cs_op}({expression})")
        if not has_turnover and group_ops and group_candidates:
            for g_op in group_ops:
                if g_op == "group_neutralize" and (expression.startswith("ts_decay_linear(") or expression.startswith("ts_decay_exp_window(")):
                    continue
                expr_pool.append(f"{g_op}({expression}, {target_group})")
        if not has_turnover and bounding_ops:
            for b_op in bounding_ops:
                if b_op == "winsorize":
                    expr_pool.append(f"winsorize({expression}, 3)")
                elif b_op == "clip":
                    expr_pool.append(f"clip({expression}, -2.5, 2.5)")
        if has_abs:
            expr_pool.append(f"abs({expression})")
        if not already_has_smoothing:
            for s_op in smoothing_ops:
                if s_op == "ts_decay_exp_window":
                    expr_pool.append(f"ts_decay_exp_window({expression}, 10, 0.5)")
                else:
                    expr_pool.append(f"{s_op}({expression}, 10)")

        valid_exprs: list[str] = []
        seen: set[str] = set()
        max_allowed_depth = max(4, expr_depth)

        for raw_expr in expr_pool:
            if len(valid_exprs) >= limit * 3:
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

            # Anti-bloat guard: prevent adding redundant outer wrappers if expression already had them
            if already_has_smoothing and any(norm_expr.startswith(f"{op}(") for op in ("ts_decay_linear", "ts_decay_exp_window")):
                continue
            if already_has_group and any(norm_expr.startswith(f"{op}(") for op in ("group_neutralize", "group_rank", "group_zscore", "group_scale")):
                continue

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
