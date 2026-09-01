"""Transformation Library for AST-safe candidate mutation and metric-guided refinement.

Provides generic, samplable expression transformation strategies for local optimization.
"""

from __future__ import annotations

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

    if has_weight:
        candidates_raw.extend([
            f"group_rank({clean_expr}, {target_group})",
            f"group_neutralize({clean_expr}, {target_group})",
        ])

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
