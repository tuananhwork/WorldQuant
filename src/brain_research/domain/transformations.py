"""Transformation Library for AST-safe candidate mutation and metric-guided refinement.

Provides generic, samplable expression transformation strategies for local optimization.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Literal

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import StrictModel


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


class TransformationResult(StrictModel):
    """Result of an applied expression transformation."""

    transformation_name: str
    original_expression: str
    transformed_expression: str
    valid: bool
    rationale: str


class TransformationLibrary:
    """Library of reusable candidate expression transformation strategies."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def apply_double_rank(
        self,
        expression: str,
        second_factor: str = "ts_rank(volume, 5)",
        group: str = "subindustry",
    ) -> str:
        """Combine signal with a second factor using rank multiplication.

        e.g. group_neutralize(ts_decay_linear(X, d), subindustry)
        -> group_neutralize(ts_decay_linear(multiply(rank(X), rank(second_factor)), d), subindustry)
        """
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        gn_call = _find_call(expression, "group_neutralize")
        if gn_call is not None and len(gn_call[2]) == 2:
            inner_expr, group = gn_call[2]
            decay_call = _find_call(inner_expr, "ts_decay_linear")
            if decay_call is not None and len(decay_call[2]) == 2:
                core, decay = decay_call[2]
                inner_a = core if core.startswith("rank(") else f"rank({core})"
                inner_b = (
                    second_factor
                    if (
                        second_factor.startswith("rank(")
                        or second_factor.startswith("ts_rank(")
                    )
                    else f"rank({second_factor})"
                )
                transformed = f"group_neutralize(ts_decay_linear(multiply({inner_a}, {inner_b}), {decay}), {group})"
                v = self.compiler.validate(transformed)
                if v.valid:
                    return v.normalized_expression

        inner_a = (
            expression if expression.startswith("rank(") else f"rank({expression})"
        )
        transformed = f"group_neutralize(ts_decay_linear(multiply({inner_a}, rank({second_factor})), 5), subindustry)"
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def apply_decay_tuning(self, expression: str, target_decay: int) -> str:
        """Tune time-series decay window parameter in ts_decay_linear.

        e.g. ts_decay_linear(expr, 10) -> ts_decay_linear(expr, target_decay)
        """
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        decay_call = _find_call(expression, "ts_decay_linear")
        if decay_call is not None and len(decay_call[2]) == 2:
            start_idx, end_idx, args = decay_call
            core = args[0]
            transformed = (
                f"{expression[:start_idx]}"
                f"ts_decay_linear({core}, {target_decay})"
                f"{expression[end_idx:]}"
            )
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"ts_decay_linear({expression}, {target_decay})"
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def apply_volume_weighting(
        self, expression: str, window: int = 5, group: str = "subindustry"
    ) -> str:
        """Multiply signal by time-series volume rank weighting."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        norm_expr = val.normalized_expression
        vol_pattern = f"ts_rank(volume,{window})"
        if vol_pattern in norm_expr or f"ts_rank(volume, {window})" in expression:
            return norm_expr

        gn_call = _find_call(expression, "group_neutralize")
        if gn_call is not None and len(gn_call[2]) == 2:
            inner_expr, group = gn_call[2]
            decay_call = _find_call(inner_expr, "ts_decay_linear")
            if decay_call is not None and len(decay_call[2]) == 2:
                core, decay = decay_call[2]
                transformed = f"group_neutralize(ts_decay_linear(multiply({core}, ts_rank(volume, {window})), {decay}), {group})"
            else:
                transformed = f"group_neutralize(ts_decay_linear(multiply({inner_expr}, ts_rank(volume, {window})), 5), {group})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        decay_call = _find_call(expression, "ts_decay_linear")
        if decay_call is not None and len(decay_call[2]) == 2:
            core, decay = decay_call[2]
            transformed = f"ts_decay_linear(multiply({core}, ts_rank(volume, {window})), {decay})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"group_neutralize(ts_decay_linear(multiply({expression}, ts_rank(volume, {window})), 5), {group})"
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def apply_volatility_normalization(
        self, expression: str, window: int = 20, group: str = "subindustry"
    ) -> str:
        """Divide signal by return volatility to stabilize risk exposure."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        norm_expr = val.normalized_expression
        vol_pattern = f"ts_std_dev(returns,{window})"
        if vol_pattern in norm_expr or f"ts_std_dev(returns, {window})" in expression:
            return norm_expr

        gn_call = _find_call(expression, "group_neutralize")
        if gn_call is not None and len(gn_call[2]) == 2:
            inner_expr, group = gn_call[2]
            decay_call = _find_call(inner_expr, "ts_decay_linear")
            if decay_call is not None and len(decay_call[2]) == 2:
                core, decay = decay_call[2]
                transformed = f"group_neutralize(ts_decay_linear(divide({core}, ts_std_dev(returns, {window})), {decay}), {group})"
            else:
                transformed = f"group_neutralize(ts_decay_linear(divide({inner_expr}, ts_std_dev(returns, {window})), 5), {group})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        decay_call = _find_call(expression, "ts_decay_linear")
        if decay_call is not None and len(decay_call[2]) == 2:
            core, decay = decay_call[2]
            transformed = f"ts_decay_linear(divide({core}, ts_std_dev(returns, {window})), {decay})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"group_neutralize(ts_decay_linear(divide({expression}, ts_std_dev(returns, {window})), 5), {group})"
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def suggest_transformations(
        self,
        expression: str,
        *,
        metrics: dict[str, float] | None = None,
        failure_modes: list[str] | None = None,
    ) -> list[TransformationResult]:
        """Suggest diagnostic-driven expression transformations based on metric feedback."""
        metrics = metrics or {}
        failure_modes = failure_modes or []
        results: list[TransformationResult] = []

        sharpe = metrics.get("sharpe", 0.0)
        fitness = metrics.get("fitness", 0.0)
        turnover = metrics.get("turnover", 0.0)

        # 1. High Turnover diagnosis -> Increase decay smoothing
        if turnover > 0.60 or "HIGH_TURNOVER" in failure_modes:
            curr_decay = 5
            decay_call = _find_call(expression, "ts_decay_linear")
            if decay_call is not None and len(decay_call[2]) == 2:
                try:
                    curr_decay = int(decay_call[2][1])
                except ValueError:
                    pass
            new_decay = min(20, curr_decay + 4)
            t_expr = self.apply_decay_tuning(expression, new_decay)
            if t_expr != expression:
                results.append(
                    TransformationResult(
                        transformation_name="DECAY_SMOOTHING_INCREASE",
                        original_expression=expression,
                        transformed_expression=t_expr,
                        valid=True,
                        rationale=f"High turnover ({turnover:.2f}) -> increase decay window from {curr_decay} to {new_decay}.",
                    )
                )

        # 2. Promising candidate with Fitness deficit (Sharpe >= 1.25, Fitness < 1.0) -> Double Rank or Volume Weighting or Decay Reduction
        if (sharpe >= 1.25 and fitness < 1.0) or "LOW_FITNESS" in failure_modes:
            # 2a. Double rank transformation
            t_double = self.apply_double_rank(
                expression, second_factor="ts_rank(volume, 5)"
            )
            if t_double != expression:
                results.append(
                    TransformationResult(
                        transformation_name="DOUBLE_RANK_VOLUME",
                        original_expression=expression,
                        transformed_expression=t_double,
                        valid=True,
                        rationale=f"Fitness deficit (Fitness={fitness:.2f}, Sharpe={sharpe:.2f}) -> Apply Double Rank volume cross-sectional scaling.",
                    )
                )

            # 2b. Decay reduction if turnover allows (turnover < 0.40)
            if turnover < 0.40 and turnover > 0.0:
                curr_decay = 8
                decay_call = _find_call(expression, "ts_decay_linear")
                if decay_call is not None and len(decay_call[2]) == 2:
                    try:
                        curr_decay = int(decay_call[2][1])
                    except ValueError:
                        pass
                if curr_decay > 4:
                    new_decay = max(4, curr_decay - 2)
                    t_decay = self.apply_decay_tuning(expression, new_decay)
                    if t_decay != expression:
                        results.append(
                            TransformationResult(
                                transformation_name="DECAY_SMOOTHING_REDUCTION",
                                original_expression=expression,
                                transformed_expression=t_decay,
                                valid=True,
                                rationale=f"Low turnover ({turnover:.2f}) -> Reduce decay window from {curr_decay} to {new_decay} to boost returns & fitness.",
                            )
                        )

            # 2c. Volatility normalization
            t_vol = self.apply_volatility_normalization(expression, window=20)
            if t_vol != expression:
                results.append(
                    TransformationResult(
                        transformation_name="VOLATILITY_NORMALIZATION",
                        original_expression=expression,
                        transformed_expression=t_vol,
                        valid=True,
                        rationale="Normalize signal by 20-day return volatility to smooth return distribution.",
                    )
                )

        # 3. Correlation / Satiation failure -> Neutralization or Volume weighting
        if (
            "SELF_CORRELATION" in failure_modes
            or "FACTOR_THEME_SATURATED" in failure_modes
        ):
            t_vol_weight = self.apply_volume_weighting(expression, window=10)
            if t_vol_weight != expression:
                results.append(
                    TransformationResult(
                        transformation_name="VOLUME_WEIGHTING_DIVERSIFY",
                        original_expression=expression,
                        transformed_expression=t_vol_weight,
                        valid=True,
                        rationale="Self-correlation or factor theme saturation detected -> Weight by 10-day volume rank to diversify PnL profile.",
                    )
                )

        return [r for r in results if r.valid]

    def apply_metric_remediation(
        self, expression: str, failure_reasons: list[str]
    ) -> list[str]:
        """Generate remediation candidate expressions targeting metric failure reasons."""
        return apply_metric_remediation(
            expression, failure_reasons, catalog=self.catalog
        )

    def remediate_near_pass_candidate(
        self, expression: str, metrics: dict[str, float]
    ) -> list[str]:
        """Generate parametric variants for near-pass candidates."""
        return remediate_near_pass_candidate(
            expression, metrics, catalog=self.catalog
        )


class SubUniverseStabilizer:
    """AST / Expression transformation stabilizer for sub-universe risk mitigation.

    Wraps signals with liquidity/market-cap weighting and group neutralization to stabilize
    Sharpe ratio when narrowing investment universe from TOP3000 to TOP1000/TOP500.
    """

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def apply_liquidity_weighting(
        self, expr: str, volume_field: str = "volume"
    ) -> str:
        """Wrap expression with liquidity weighting e.g. multiply(expr, log(volume_field))
        or multiply(expr, rank(volume_field)).
        """
        val = self.compiler.validate(expr)
        if not val.valid:
            return expr

        # If expression is group_neutralized or group_ranked, attempt inserting inside
        gn_call = _find_call(expr, "group_neutralize")
        if gn_call is not None and len(gn_call[2]) == 2:
            inner_expr, group = gn_call[2]
            transformed = f"group_neutralize(multiply({inner_expr}, log({volume_field})), {group})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        gr_call = _find_call(expr, "group_rank")
        if gr_call is not None and len(gr_call[2]) == 2:
            inner_expr, group = gr_call[2]
            transformed = f"group_rank(multiply({inner_expr}, log({volume_field})), {group})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"multiply({expr}, log({volume_field}))"
        v = self.compiler.validate(transformed)
        if v.valid:
            return v.normalized_expression

        transformed_rank = f"multiply({expr}, rank({volume_field}))"
        v_rank = self.compiler.validate(transformed_rank)
        if v_rank.valid:
            return v_rank.normalized_expression

        return val.normalized_expression

    def apply_group_neutralization(
        self, expr: str, group_field: str = "sector"
    ) -> str:
        """Wrap expression with group normalization e.g. group_rank(expr, group_field)
        or group_neutralize(expr, group_field).
        """
        val = self.compiler.validate(expr)
        if not val.valid:
            return expr

        transformed = f"group_rank({expr}, {group_field})"
        v = self.compiler.validate(transformed)
        if v.valid:
            return v.normalized_expression

        transformed_neut = f"group_neutralize({expr}, {group_field})"
        v_neut = self.compiler.validate(transformed_neut)
        if v_neut.valid:
            return v_neut.normalized_expression

        return val.normalized_expression

    def generate_stabilized_variants(self, expr: str) -> list[str]:
        """Generate 2-4 stabilized expression variants combining weighting and group neutralization."""
        val = self.compiler.validate(expr)
        if not val.valid:
            return []

        variants: list[str] = []
        seen: set[str] = {expr, val.normalized_expression}

        def add_variant(v_str: str) -> None:
            v_check = self.compiler.validate(v_str)
            if v_check.valid and v_check.normalized_expression not in seen:
                seen.add(v_check.normalized_expression)
                variants.append(v_check.normalized_expression)

        # 1. Group rank with sector
        add_variant(f"group_rank({expr}, sector)")

        # 2. Liquidity weighting with volume
        add_variant(f"multiply({expr}, log(volume))")

        # 3. Group rank + liquidity weighting
        add_variant(f"group_rank(multiply({expr}, log(volume)), sector)")

        # 4. Group neutralize + liquidity weighting
        add_variant(f"group_neutralize(multiply({expr}, log(volume)), sector)")

        # Fallbacks if needed
        if len(variants) < 2:
            add_variant(f"group_rank({expr}, subindustry)")
        if len(variants) < 2:
            add_variant(f"multiply({expr}, rank(volume))")

        return variants[:4]


def apply_metric_remediation(
    expression: str,
    failure_reasons: list[str],
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Generate metric-driven remediation candidate expressions targeting specific failure reasons:

    1. HIGH_TURNOVER (> 0.70):
       - ts_decay_linear(expr, 5)
       - ts_mean(expr, 10)
       - ts_delay(expr, 1)
    2. CONCENTRATED_WEIGHT / High Variance:
       - group_rank(expr, subindustry)
       - group_neutralize(expr, subindustry)
    3. LOW_SHARPE (< 1.25):
       - add(expr, ts_rank(close, 20))
       - multiply(expr, ts_rank(close, 20))
       - add(expr, ts_zscore(returns, 10))
       - multiply(expr, ts_zscore(returns, 10))
    """
    if not expression:
        return []

    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)

    base_val = compiler.validate(expression)
    clean_expr = base_val.normalized_expression if base_val.valid else expression

    reasons_upper = [r.upper() for r in failure_reasons]
    reasons_str = " ".join(reasons_upper)

    has_turnover = "HIGH_TURNOVER" in reasons_str or "TURNOVER" in reasons_str
    has_weight = (
        "CONCENTRATED_WEIGHT" in reasons_str
        or "CONCENTRATED" in reasons_str
        or "HIGH_VARIANCE" in reasons_str
        or "SUB_UNIVERSE" in reasons_str
    )
    has_low_sharpe = (
        "LOW_SHARPE" in reasons_str
        or "LOW_FITNESS" in reasons_str
        or "SHARPE" in reasons_str
        or "FITNESS" in reasons_str
    )
    has_self_correlation = (
        "SELF_CORRELATION" in reasons_str
        or "CORRELATION" in reasons_str
        or "FACTOR_THEME_SATURATED" in reasons_str
    )

    target_group = "subindustry"
    for grp in ("subindustry", "industry", "sector", "market"):
        if f", {grp})" in clean_expr or f",{grp})" in clean_expr:
            target_group = grp
            break

    candidates_raw: list[str] = []

    if has_turnover:
        candidates_raw.extend([
            f"ts_decay_linear({clean_expr}, 10)",
            f"ts_decay_linear({clean_expr}, 5)",
            f"ts_mean({clean_expr}, 10)",
            f"ts_delay({clean_expr}, 1)",
        ])

    if has_weight or "LOW_SUB_UNIVERSE_SHARPE" in reasons_str or "SUB_UNIVERSE" in reasons_str:
        candidates_raw.extend([
            f"group_rank({clean_expr}, {target_group})",
            f"group_neutralize({clean_expr}, {target_group})",
        ])
        stabilizer = SubUniverseStabilizer(cat)
        candidates_raw.extend(stabilizer.generate_stabilized_variants(clean_expr))

    if has_low_sharpe:
        candidates_raw.extend([
            f"add({clean_expr}, ts_rank(close, 20))",
            f"multiply({clean_expr}, ts_rank(close, 20))",
            f"add({clean_expr}, ts_zscore(returns, 10))",
            f"multiply({clean_expr}, ts_zscore(returns, 10))",
        ])

    if has_self_correlation:
        lib = TransformationLibrary(cat)
        decay_var = lib.apply_decay_tuning(clean_expr, 5 if "10" in clean_expr else 8)
        if decay_var != clean_expr:
            candidates_raw.append(decay_var)
        vol_var = lib.apply_volume_weighting(clean_expr, window=10)
        if vol_var != clean_expr:
            candidates_raw.append(vol_var)
        diff_expr_sales = "group_neutralize(ts_decay_linear(add(group_rank(subtract(divide(sales, equity), divide(liabilities, assets)), subindustry), group_rank(divide(subtract(open, close), add(subtract(high, low), 0.001)), subindustry)), 5), subindustry)"
        diff_expr_cf = "group_neutralize(ts_decay_linear(add(group_rank(subtract(divide(cashflow_op, equity), divide(liabilities, assets)), subindustry), group_rank(divide(subtract(open, close), add(subtract(high, low), 0.001)), subindustry)), 5), subindustry)"
        candidates_raw.extend([diff_expr_sales, diff_expr_cf])

    if not candidates_raw and failure_reasons:
        candidates_raw.extend([
            f"ts_decay_linear({clean_expr}, 5)",
            f"group_neutralize({clean_expr}, {target_group})",
            f"group_rank({clean_expr}, {target_group})",
        ])

    results: list[str] = []
    seen: set[str] = {clean_expr, expression}

    for raw in candidates_raw:
        val = compiler.validate(raw)
        if val.valid:
            norm = val.normalized_expression
            if norm not in seen:
                seen.add(norm)
                results.append(norm)

    return results


def remediate_near_pass_candidate(
    expression: str,
    metrics: dict[str, float] | None = None,
    catalog: BrainCatalog | None = None,
) -> list[str]:
    """Generate parametric remediation candidates for near-pass alphas (Sharpe 1.00-1.24 or Fitness 0.70-0.99):
    1. Vary decay windows ([3, 5, 8, 12, 15])
    2. Neutralization adjustment ('subindustry' vs 'industry')
    3. Applying group_rank wrappers to technical / fundamental components
    4. Applying non-linear transformations (rank, scale, ts_rank)
    """
    if not expression:
        return []

    metrics = metrics or {}
    sharpe = float(metrics.get("sharpe", 0.0))
    fitness = float(metrics.get("fitness", 0.0))

    is_near_pass = (
        (1.00 <= sharpe <= 1.24 or 1.00 <= abs(sharpe) <= 1.24)
        or (0.70 <= fitness <= 0.99 or 0.70 <= abs(fitness) <= 0.99)
    )
    if metrics and not is_near_pass:
        return []

    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    lib = TransformationLibrary(cat)

    base_val = compiler.validate(expression)
    clean_expr = base_val.normalized_expression if base_val.valid else expression
    if not base_val.valid and not clean_expr:
        return []

    candidates_raw: list[str] = []

    # 1. Decay window tuning ([3, 5, 8, 12, 15])
    decay_windows = [3, 5, 8, 12, 15]
    if "ts_decay_linear" in clean_expr:
        for d in decay_windows:
            decay_expr = lib.apply_decay_tuning(clean_expr, d)
            if decay_expr and decay_expr != clean_expr:
                candidates_raw.append(decay_expr)
    else:
        for d in decay_windows:
            candidates_raw.append(f"ts_decay_linear({clean_expr}, {d})")

    # 2. Group Neutralization adjustment ('subindustry' vs 'industry')
    if ", subindustry)" in clean_expr or ",subindustry)" in clean_expr:
        candidates_raw.append(clean_expr.replace("subindustry", "industry"))
    elif ", industry)" in clean_expr or ",industry)" in clean_expr:
        candidates_raw.append(clean_expr.replace("industry", "subindustry"))

    if "group_neutralize" not in clean_expr:
        candidates_raw.append(f"group_neutralize({clean_expr}, subindustry)")
        candidates_raw.append(f"group_neutralize({clean_expr}, industry)")

    # 3. Applying group_rank wrappers to technical / fundamental components
    if "group_rank" not in clean_expr:
        candidates_raw.append(f"group_rank({clean_expr}, subindustry)")
        candidates_raw.append(f"group_rank({clean_expr}, industry)")

    gn_call = _find_call(clean_expr, "group_neutralize")
    if gn_call is not None and len(gn_call[2]) == 2:
        inner_expr, group = gn_call[2]
        decay_call = _find_call(inner_expr, "ts_decay_linear")
        if decay_call is not None and len(decay_call[2]) == 2:
            core, decay = decay_call[2]
            if not core.startswith("group_rank("):
                candidates_raw.append(
                    f"group_neutralize(ts_decay_linear(group_rank({core}, subindustry), {decay}), {group})"
                )

    # 4. Applying non-linear transformations (rank, scale, ts_rank)
    candidates_raw.extend([
        f"rank({clean_expr})",
        f"scale({clean_expr})",
        f"ts_rank({clean_expr}, 10)",
        f"ts_rank({clean_expr}, 5)",
        f"ts_rank({clean_expr}, 15)",
    ])

    v_expr = lib.apply_volume_weighting(clean_expr, window=5)
    if v_expr != clean_expr:
        candidates_raw.append(v_expr)

    vol_expr = lib.apply_volatility_normalization(clean_expr, window=20)
    if vol_expr != clean_expr:
        candidates_raw.append(vol_expr)

    results: list[str] = []
    seen: set[str] = {clean_expr, expression}

    for raw in candidates_raw:
        val = compiler.validate(raw)
        if val.valid:
            norm = val.normalized_expression
            if norm not in seen:
                seen.add(norm)
                results.append(norm)

    return results


@dataclass
class ASTNode:
    """Syntax tree node representation for FASTEXPR AST expressions."""

    kind: Literal["function", "binary_op", "unary_op", "field", "number"]
    value: str
    children: list[ASTNode] = field(default_factory=list)

    def to_expr(self) -> str:
        """Convert ASTNode subtree back into a valid FASTEXPR string."""
        if self.kind in ("number", "field"):
            return self.value
        elif self.kind == "function":
            child_exprs = [c.to_expr() for c in self.children]
            return f"{self.value}({', '.join(child_exprs)})"
        elif self.kind == "binary_op":
            left = self.children[0].to_expr()
            right = self.children[1].to_expr()
            return f"{left} {self.value} {right}"
        elif self.kind == "unary_op":
            operand = self.children[0].to_expr()
            return f"{self.value}{operand}"
        return self.value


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

    def _replace_node(self, tree: ASTNode, target_expr: str, replacement: ASTNode) -> bool:
        for i, child in enumerate(tree.children):
            if child.to_expr() == target_expr:
                tree.children[i] = copy.deepcopy(replacement)
                return True
            if self._replace_node(child, target_expr, replacement):
                return True
        return False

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

        subtrees1_sorted = sorted(subtrees1, key=lambda s: len(s.to_expr()), reverse=True)
        subtrees2_sorted = sorted(subtrees2, key=lambda s: len(s.to_expr()), reverse=True)

        for s1 in subtrees1_sorted:
            for s2 in subtrees2_sorted:
                if s1.to_expr() == e1_clean or s2.to_expr() == e2_clean:
                    continue

                # 1. Swap s1 into parent2 replacing s2
                try:
                    ast2 = parse_fast_expr(e2_clean)
                    if self._replace_node(ast2, s2.to_expr(), s1):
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
                    if self._replace_node(ast1, s1.to_expr(), s2):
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
