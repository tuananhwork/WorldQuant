"""Transformation Library for AST-safe candidate mutation and metric-guided refinement.

Provides generic, samplable expression transformation strategies for local optimization.
"""

from __future__ import annotations

import copy
import math
import random
import re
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

    def _group_fields(self) -> list[str]:
        """Return catalog fields usable as cross-sectional grouping keys."""
        return [
            field.name
            for field in self.catalog.fields
            if str(field.category or "").lower() in {"group", "grouping", "classification"}
        ]

    def _group_operators(self) -> list[str]:
        """Return catalog-backed two-argument group operators."""
        return [
            op.name
            for op in sorted(self.catalog.operators, key=lambda item: item.name)
            if op.min_args <= 2 <= op.max_args
            and "group" in f"{op.name} {op.category or ''} {op.description or ''}".lower()
        ]

    def _smoothing_operators(self) -> list[str]:
        """Return catalog-backed operators whose metadata describes smoothing."""
        terms = ("moving average", "weighted average", "exponential average", "smoothing")
        return [
            op.name
            for op in sorted(self.catalog.operators, key=lambda item: item.name)
            if op.min_args <= 2 <= op.max_args
            and "time series" in f"{op.category or ''}".lower()
            and any(term in f"{op.name} {op.description or ''}".lower() for term in terms)
        ]

    def _default_group(self, requested: str | None = None) -> str | None:
        groups = self._group_fields()
        if requested and requested in groups:
            return requested
        return groups[0] if groups else requested

    def _default_group_operator(self, requested: str | None = None) -> str | None:
        operators = self._group_operators()
        if requested and requested in operators:
            return requested
        return operators[0] if operators else requested

    def _default_smoothing_operator(self, requested: str | None = None) -> str | None:
        operators = self._smoothing_operators()
        if requested and requested in operators:
            return requested
        return operators[0] if operators else requested

    def _default_second_factor(self, requested: str | None, expression: str) -> str | None:
        if requested:
            return requested
        fields = [field.name for field in self.catalog.fields if field.name not in expression]
        return fields[0] if fields else None

    def apply_factor_interaction(
        self,
        expression: str,
        second_factor: str | None = None,
        group: str | None = None,
        *,
        smoothing_op: str | None = None,
        group_op: str | None = None,
        decay: int | str | None = None,
    ) -> str:
        """Combine signal with a second factor using rank multiplication.

        Supports alternative smoothing (ts_decay_linear, ts_mean, ts_decay_exp_window)
        and group operators (group_neutralize, group_scale, group_zscore, group_rank).
        """
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        second_factor = self._default_second_factor(second_factor, expression)
        if second_factor is None:
            return expression
        group = self._default_group(group)
        if group is None:
            return expression

        group_call = _detect_group_call(expression)
        if group_call is not None:
            detected_group_op, _, _, (inner_expr, detected_group) = group_call
            target_group_op = group_op or detected_group_op
            target_group = group or detected_group
            smoothing_call = _find_smoothing_call(inner_expr)
            if smoothing_call is not None:
                detected_smooth_op, _, _, smooth_args = smoothing_call
                core = smooth_args[0]
                target_decay = decay if decay is not None else smooth_args[1]
                target_smooth_op = smoothing_op or detected_smooth_op
                inner_a = core if core.startswith("rank(") else f"rank({core})"
                inner_b = (
                    second_factor
                    if (
                        second_factor.startswith("rank(")
                        or second_factor.startswith("ts_rank(")
                    )
                    else f"rank({second_factor})"
                )
                smoothed = _format_smoothing(
                    f"multiply({inner_a}, {inner_b})", target_smooth_op, target_decay
                )
                transformed = _format_group_op(smoothed, target_group_op, target_group)
                v = self.compiler.validate(transformed)
                if v.valid:
                    return v.normalized_expression
            else:
                target_smooth_op = smoothing_op or "ts_decay_linear"
                target_decay = decay if decay is not None else 5
                inner_a = (
                    inner_expr if inner_expr.startswith("rank(") else f"rank({inner_expr})"
                )
                inner_b = (
                    second_factor
                    if (
                        second_factor.startswith("rank(")
                        or second_factor.startswith("ts_rank(")
                    )
                    else f"rank({second_factor})"
                )
                smoothed = _format_smoothing(
                    f"multiply({inner_a}, {inner_b})", target_smooth_op, target_decay
                )
                transformed = _format_group_op(smoothed, target_group_op, target_group)
                v = self.compiler.validate(transformed)
                if v.valid:
                    return v.normalized_expression

        smoothing_call = _detect_top_smoothing_call(expression)
        if smoothing_call is not None and group_op is None:
            detected_smooth_op, _, _, smooth_args = smoothing_call
            core = smooth_args[0]
            target_decay = decay if decay is not None else smooth_args[1]
            target_smooth_op = smoothing_op or detected_smooth_op
            inner_a = core if core.startswith("rank(") else f"rank({core})"
            inner_b = (
                second_factor
                if (
                    second_factor.startswith("rank(")
                    or second_factor.startswith("ts_rank(")
                )
                else f"rank({second_factor})"
            )
            transformed = _format_smoothing(
                f"multiply({inner_a}, {inner_b})", target_smooth_op, target_decay
            )
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        if group_op is None or smoothing_op is None or decay is None:
            return expression
        target_group_op = group_op
        target_smooth_op = smoothing_op
        target_decay = decay
        inner_a = (
            expression if expression.startswith("rank(") else f"rank({expression})"
        )
        inner_b = (
            second_factor
            if (
                second_factor.startswith("rank(")
                or second_factor.startswith("ts_rank(")
            )
            else f"rank({second_factor})"
        )
        smoothed = _format_smoothing(
            f"multiply({inner_a}, {inner_b})", target_smooth_op, target_decay
        )
        transformed = _format_group_op(smoothed, target_group_op, group)
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def apply_double_rank(
        self,
        expression: str,
        second_factor: str | None = None,
        group: str | None = None,
        *,
        smoothing_op: str | None = None,
        group_op: str | None = None,
        decay: int | str | None = None,
    ) -> str:
        """Combine signal with a second factor using rank multiplication (alias for apply_factor_interaction)."""
        return self.apply_factor_interaction(
            expression,
            second_factor=second_factor,
            group=group,
            smoothing_op=smoothing_op,
            group_op=group_op,
            decay=decay,
        )

    def apply_decay_tuning(self, expression: str, target_decay: int) -> str:
        """Tune time-series decay window parameter in ts_decay_linear, ts_mean, or ts_decay_exp_window.

        e.g. ts_decay_linear(expr, 10) -> ts_decay_linear(expr, target_decay)
        """
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        smooth_call = _find_smoothing_call(expression)
        if smooth_call is not None:
            op_name, start_idx, end_idx, args = smooth_call
            if len(args) >= 2:
                core = args[0]
                if op_name == "ts_decay_exp_window" and len(args) == 3:
                    factor = args[2]
                    replacement = f"{op_name}({core}, {target_decay}, {factor})"
                else:
                    replacement = f"{op_name}({core}, {target_decay})"
                transformed = (
                    f"{expression[:start_idx]}"
                    f"{replacement}"
                    f"{expression[end_idx:]}"
                )
                v = self.compiler.validate(transformed)
                if v.valid:
                    return v.normalized_expression

        # Do not invent a smoothing operator when the expression has no
        # catalog-supported temporal call to tune.
        return expression

    def apply_volume_weighting(
        self,
        expression: str,
        window: int = 5,
        group: str | None = None,
        *,
        smoothing_op: str | None = None,
        group_op: str | None = None,
        decay: int | str | None = None,
    ) -> str:
        """Multiply signal by time-series volume rank weighting."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        norm_expr = val.normalized_expression
        vol_pattern = f"ts_rank(volume,{window})"
        if vol_pattern in norm_expr or f"ts_rank(volume, {window})" in expression:
            return norm_expr

        group_call = _detect_group_call(expression)
        if group_call is not None:
            detected_group_op, _, _, (inner_expr, detected_group) = group_call
            target_group_op = group_op or detected_group_op
            target_group = group or detected_group
            smoothing_call = _find_smoothing_call(inner_expr)
            if smoothing_call is not None:
                detected_smooth_op, _, _, smooth_args = smoothing_call
                core = smooth_args[0]
                target_decay = decay if decay is not None else smooth_args[1]
                target_smooth_op = smoothing_op or detected_smooth_op
                smoothed = _format_smoothing(
                    f"multiply({core}, ts_rank(volume, {window}))",
                    target_smooth_op,
                    target_decay,
                )
                transformed = _format_group_op(smoothed, target_group_op, target_group)
            else:
                target_smooth_op = smoothing_op or "ts_decay_linear"
                target_decay = decay if decay is not None else 5
                smoothed = _format_smoothing(
                    f"multiply({inner_expr}, ts_rank(volume, {window}))",
                    target_smooth_op,
                    target_decay,
                )
                transformed = _format_group_op(smoothed, target_group_op, target_group)
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        smoothing_call = _detect_top_smoothing_call(expression)
        if smoothing_call is not None:
            detected_smooth_op, _, _, smooth_args = smoothing_call
            core = smooth_args[0]
            target_decay = decay if decay is not None else smooth_args[1]
            target_smooth_op = smoothing_op or detected_smooth_op
            smoothed = _format_smoothing(
                f"multiply({core}, ts_rank(volume, {window}))",
                target_smooth_op,
                target_decay,
            )
            if group_op is not None:
                target_group = group or self._default_group(group)
                transformed = (
                    _format_group_op(smoothed, group_op, target_group)
                    if target_group
                    else smoothed
                )
            else:
                transformed = smoothed
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        has_explicit_smoothing = smoothing_op is not None and decay is not None
        has_explicit_group = group_op is not None
        if not has_explicit_smoothing and not has_explicit_group:
            return norm_expr

        inner = f"multiply({norm_expr}, ts_rank(volume, {window}))"
        if has_explicit_smoothing:
            inner = _format_smoothing(inner, smoothing_op, decay)

        if has_explicit_group:
            target_group = group or self._default_group(group)
            if target_group is None:
                return norm_expr
            transformed = _format_group_op(inner, group_op, target_group)
        else:
            transformed = inner

        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else norm_expr

    def apply_volatility_normalization(
        self,
        expression: str,
        window: int = 20,
        group: str | None = None,
        *,
        smoothing_op: str | None = None,
        group_op: str | None = None,
        decay: int | str | None = None,
    ) -> str:
        """Divide signal by return volatility to stabilize risk exposure."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        norm_expr = val.normalized_expression
        vol_pattern = f"ts_std_dev(returns,{window})"
        if vol_pattern in norm_expr or f"ts_std_dev(returns, {window})" in expression:
            return norm_expr

        group_call = _detect_group_call(expression)
        if group_call is not None:
            detected_group_op, _, _, (inner_expr, detected_group) = group_call
            target_group_op = group_op or detected_group_op
            target_group = group or detected_group
            smoothing_call = _find_smoothing_call(inner_expr)
            if smoothing_call is not None:
                detected_smooth_op, _, _, smooth_args = smoothing_call
                core = smooth_args[0]
                target_decay = decay if decay is not None else smooth_args[1]
                target_smooth_op = smoothing_op or detected_smooth_op
                smoothed = _format_smoothing(
                    f"divide({core}, ts_std_dev(returns, {window}))",
                    target_smooth_op,
                    target_decay,
                )
                transformed = _format_group_op(smoothed, target_group_op, target_group)
            else:
                target_smooth_op = smoothing_op or "ts_decay_linear"
                target_decay = decay if decay is not None else 5
                smoothed = _format_smoothing(
                    f"divide({inner_expr}, ts_std_dev(returns, {window}))",
                    target_smooth_op,
                    target_decay,
                )
                transformed = _format_group_op(smoothed, target_group_op, target_group)
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        smoothing_call = _detect_top_smoothing_call(expression)
        if smoothing_call is not None:
            detected_smooth_op, _, _, smooth_args = smoothing_call
            core = smooth_args[0]
            target_decay = decay if decay is not None else smooth_args[1]
            target_smooth_op = smoothing_op or detected_smooth_op
            smoothed = _format_smoothing(
                f"divide({core}, ts_std_dev(returns, {window}))",
                target_smooth_op,
                target_decay,
            )
            if group_op is not None:
                target_group = group or self._default_group(group)
                transformed = (
                    _format_group_op(smoothed, group_op, target_group)
                    if target_group
                    else smoothed
                )
            else:
                transformed = smoothed
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        has_explicit_smoothing = smoothing_op is not None and decay is not None
        has_explicit_group = group_op is not None
        if not has_explicit_smoothing and not has_explicit_group:
            return norm_expr

        inner = f"divide({norm_expr}, ts_std_dev(returns, {window}))"
        if has_explicit_smoothing:
            inner = _format_smoothing(inner, smoothing_op, decay)

        if has_explicit_group:
            target_group = group or self._default_group(group)
            if target_group is None:
                return norm_expr
            transformed = _format_group_op(inner, group_op, target_group)
        else:
            transformed = inner

        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else norm_expr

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
            smooth_call = _find_smoothing_call(expression)
            if smooth_call is not None and len(smooth_call[3]) >= 2:
                try:
                    curr_decay = int(smooth_call[3][1])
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
                smooth_call = _find_smoothing_call(expression)
                if smooth_call is not None and len(smooth_call[3]) >= 2:
                    try:
                        curr_decay = int(smooth_call[3][1])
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

    def ast_crossover(
        self, parent1: str, parent2: str, max_offspring: int = 6
    ) -> list[str]:
        """Perform AST Subtree Crossover between two parent expressions."""
        return ast_crossover(parent1, parent2, catalog=self.catalog, max_offspring=max_offspring)

    def ast_subtree_mutation(
        self, expression: str, max_variants: int = 6
    ) -> list[str]:
        """Perform AST Subtree Mutation replacing a subtree with a catalog-compatible alternative."""
        return ast_subtree_mutation(expression, catalog=self.catalog, max_variants=max_variants)

    def ast_node_replacement(
        self, expression: str, target: str, replacement: str
    ) -> str:
        """Replace a specific AST node or subtree in expression with replacement."""
        return ast_node_replacement(expression, target, replacement, catalog=self.catalog)

    def ast_operator_perturbation(self, expression: str) -> list[str]:
        """Perturb compatible operators in the expression AST."""
        return ast_operator_perturbation(expression, catalog=self.catalog)

    def exploration_jump(
        self, expression: str, unexplored_field: str | None = None
    ) -> str:
        """Inject an orthogonal factor into expression to escape local optima stagnation."""
        return exploration_jump(expression, unexplored_field=unexplored_field, catalog=self.catalog)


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
       - Do not use ts_delay as a turnover remedy; it shifts timing but does not smooth positions.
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
            f"ts_decay_exp_window({clean_expr}, 10, 0.5)",
        ])

    if has_weight or "LOW_SUB_UNIVERSE_SHARPE" in reasons_str or "SUB_UNIVERSE" in reasons_str:
        candidates_raw.extend([
            f"group_rank({clean_expr}, {target_group})",
            f"group_neutralize({clean_expr}, {target_group})",
            f"group_scale({clean_expr}, {target_group})",
            f"group_zscore({clean_expr}, {target_group})",
            f"winsorize({clean_expr}, 3)",
            f"clip({clean_expr}, -2.5, 2.5)",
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
        vol_norm = lib.apply_volatility_normalization(clean_expr, window=20)
        if vol_norm != clean_expr:
            candidates_raw.append(vol_norm)
        # Real dynamic AST transformations to escape self-correlation without hardcoded alpha bias
        perturbed = lib.ast_operator_perturbation(clean_expr)
        candidates_raw.extend(perturbed[:3])
        subtrees = lib.ast_subtree_mutation(clean_expr, max_variants=3)
        candidates_raw.extend(subtrees[:3])
        try:
            jump_expr = lib.exploration_jump(clean_expr)
            if jump_expr and jump_expr != clean_expr:
                candidates_raw.append(jump_expr)
        except Exception:
            pass

    if not candidates_raw and failure_reasons:
        candidates_raw.extend([
            f"ts_decay_linear({clean_expr}, 5)",
            f"ts_mean({clean_expr}, 10)",
            f"group_neutralize({clean_expr}, {target_group})",
            f"group_rank({clean_expr}, {target_group})",
            f"group_zscore({clean_expr}, {target_group})",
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

    kind: Literal["function", "binary_op", "unary_op", "field", "number", "operator", "constant"] = "field"
    value: str = ""
    children: list[ASTNode] = field(default_factory=list)
    name: str = ""
    args: list[ASTNode] = field(default_factory=list)
    node_type: Literal["operator", "field", "constant", ""] = ""

    def __post_init__(self) -> None:
        if self.name and not self.value:
            self.value = self.name
        elif self.value and not self.name:
            self.name = self.value

        if self.args and not self.children:
            self.children = self.args
        elif self.children and not self.args:
            self.args = self.children

        if self.node_type and (not self.kind or self.kind == "field"):
            if self.node_type == "operator":
                self.kind = "function"
            elif self.node_type == "constant":
                self.kind = "number"
            elif self.node_type == "field":
                self.kind = "field"

        if not self.node_type:
            if self.kind in ("function", "binary_op", "unary_op", "operator"):
                self.node_type = "operator"
            elif self.kind in ("number", "constant"):
                self.node_type = "constant"
            else:
                self.node_type = "field"

    def to_expr(self) -> str:
        """Convert ASTNode subtree back into a valid FASTEXPR string."""
        effective_kind = self.kind
        effective_val = self.value or self.name
        effective_children = self.children or self.args

        if effective_kind in ("number", "constant"):
            return effective_val
        elif effective_kind == "field" or (self.node_type == "field" and not effective_children):
            return effective_val
        elif effective_kind == "binary_op" or (len(effective_children) == 2 and effective_val in ("+", "-", "*", "/")):
            left = effective_children[0].to_expr()
            right = effective_children[1].to_expr()
            return f"{left} {effective_val} {right}"
        elif effective_kind == "unary_op" or (len(effective_children) == 1 and effective_val in ("+", "-")):
            operand = effective_children[0].to_expr()
            return f"{effective_val}{operand}"
        elif effective_kind in ("function", "operator") or effective_children:
            child_exprs = [c.to_expr() for c in effective_children]
            return f"{effective_val}({', '.join(child_exprs)})"
        return effective_val

    def clone(self) -> ASTNode:
        """Return a deep copy of this ASTNode subtree."""
        return copy.deepcopy(self)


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

    def replace_node(
        self, tree: ASTNode, target_expr: str, replacement: ASTNode
    ) -> bool:
        """Replace a node in the tree whose expression or name matches target_expr."""
        target_clean = target_expr.strip()
        if tree.to_expr().strip() == target_clean or tree.name == target_clean or tree.value == target_clean:
            tree.kind = replacement.kind
            tree.value = replacement.value
            tree.children = [c.clone() for c in replacement.children]
            tree.name = replacement.name
            tree.args = [c.clone() for c in replacement.args]
            tree.node_type = replacement.node_type
            return True

        for i, child in enumerate(tree.children):
            child_expr = child.to_expr().strip()
            if child_expr == target_clean or child.name == target_clean or child.value == target_clean:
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

        subtrees1_sorted = sorted(subtrees1, key=lambda s: (-len(s.to_expr()), s.to_expr()))
        subtrees2_sorted = sorted(subtrees2, key=lambda s: (-len(s.to_expr()), s.to_expr()))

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

    def subtree_mutation(
        self, expr: str, max_variants: int = 6
    ) -> list[str]:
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

        candidate_subtrees = [s for s in subtrees if s.to_expr().strip() != clean_expr.strip()]
        if not candidate_subtrees:
            candidate_subtrees = subtrees

        for sub in candidate_subtrees:
            sub_str = sub.to_expr()
            replacement_candidates: list[str] = []

            # Specific prompt target: ts_mean(close, 10) -> ts_decay_linear(group_rank(close, sector), 15)
            if sub.value in ("ts_mean", "ts_decay_linear", "ts_rank", "ts_zscore"):
                first_arg = sub.children[0].to_expr() if sub.children else "close"
                replacement_candidates.extend([
                    f"ts_decay_linear(group_rank({first_arg}, sector), 15)",
                    f"ts_decay_linear(group_rank({first_arg}, subindustry), 10)",
                    f"group_rank({sub_str}, sector)",
                    f"group_rank({sub_str}, subindustry)",
                    f"ts_decay_linear({first_arg}, 10)",
                    f"ts_zscore({first_arg}, 20)",
                ])
            elif sub.node_type == "field" or sub.kind == "field":
                replacement_candidates.extend([
                    f"group_rank({sub_str}, sector)",
                    f"group_rank({sub_str}, subindustry)",
                    f"ts_decay_linear({sub_str}, 10)",
                    f"ts_zscore({sub_str}, 20)",
                ])
            else:
                replacement_candidates.extend([
                    f"group_rank({sub_str}, sector)",
                    f"ts_decay_linear({sub_str}, 10)",
                    f"ts_zscore({sub_str}, 20)",
                ])

            for rep_str in replacement_candidates:
                try:
                    rep_ast = parse_fast_expr(rep_str)
                    cloned_root = parse_fast_expr(clean_expr)
                    if self.replace_node(cloned_root, sub_str, rep_ast):
                        cand_expr = cloned_root.to_expr()
                        c_val = self.compiler.validate(cand_expr)
                        if c_val.valid and c_val.normalized_expression not in seen:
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

        op_substitutions = {
            # Time Series
            "ts_rank": ["ts_zscore", "ts_quantile", "ts_scale", "ts_decay_linear"],
            "ts_zscore": ["ts_rank", "ts_scale", "ts_av_diff", "ts_decay_linear"],
            "ts_scale": ["ts_zscore", "ts_rank"],
            "ts_quantile": ["ts_rank", "ts_scale"],
            "ts_mean": ["ts_decay_linear", "ts_decay_exp_window", "ts_sum"],
            "ts_decay_linear": ["ts_mean", "ts_decay_exp_window"],
            "ts_decay_exp_window": ["ts_decay_linear", "ts_mean"],
            "ts_sum": ["ts_mean", "ts_product"],
            "ts_product": ["ts_sum"],
            "ts_std_dev": ["ts_av_diff", "ts_skewness", "ts_kurtosis"],
            "ts_av_diff": ["ts_std_dev", "ts_delta"],
            "ts_skewness": ["ts_kurtosis", "ts_std_dev"],
            "ts_kurtosis": ["ts_skewness", "ts_std_dev"],
            "ts_corr": ["ts_covariance", "ts_regression"],
            "ts_covariance": ["ts_corr", "ts_regression"],
            "ts_delta": ["ts_delay", "ts_av_diff"],
            "ts_delay": ["ts_delta"],
            "ts_min": ["ts_max", "ts_argmin"],
            "ts_max": ["ts_min", "ts_argmax"],
            # Group & Cross-Sectional
            "group_rank": ["group_neutralize", "group_zscore", "group_scale"],
            "group_neutralize": ["group_rank", "group_zscore", "group_scale"],
            "group_zscore": ["group_scale", "group_rank", "group_neutralize"],
            "group_scale": ["group_zscore", "group_rank", "group_neutralize"],
            "group_mean": ["group_median"],
            "group_median": ["group_mean"],
            "rank": ["zscore", "scale", "quantile"],
            "zscore": ["rank", "scale", "normalize"],
            "scale": ["normalize", "zscore", "rank"],
            "normalize": ["scale", "zscore"],
            "quantile": ["rank", "scale"],
            # Robust & Bounding
            "winsorize": ["clip"],
            "clip": ["winsorize"],
            # Logical & Conditional
            "greater": ["less", "greater_equal"],
            "less": ["greater", "less_equal"],
            "greater_equal": ["greater", "equal"],
            "less_equal": ["less", "equal"],
            "equal": ["not_equal"],
            "not_equal": ["equal"],
            # Arithmetic
            "add": ["subtract", "multiply"],
            "subtract": ["add", "divide"],
            "multiply": ["divide", "add"],
            "divide": ["multiply", "subtract"],
            "min": ["max"],
            "max": ["min"],
        }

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
        self, expr: str, unexplored_field: str | None = None
    ) -> str:
        """Inject an orthogonal factor into expression to escape local optima stagnation."""
        val = self.compiler.validate(expr)
        clean_expr = val.normalized_expression if val.valid else expr

        used_fields: set[str] = set()
        try:
            for node in self.extract_subtrees(clean_expr):
                if node.node_type == "field" or node.kind == "field":
                    used_fields.add(node.value)
        except Exception:
            pass

        if unexplored_field:
            chosen_field = unexplored_field
        else:
            available_fields = sorted(list(self.catalog.field_names - used_fields))
            preferred_fields = [
                "volume", "sales", "assets", "cap", "open", "high", "low",
                "vwap", "sharesout", "ebitda", "cashflow", "debt", "equity"
            ]
            chosen_field = next(
                (f for f in preferred_fields if f in available_fields),
                available_fields[0] if available_fields else (next(iter(self.catalog.field_names)) if self.catalog.field_names else "volume")
            )

        candidate_jump = f"add({clean_expr}, multiply(0.3, ts_zscore({chosen_field}, 20)))"
        val_jump = self.compiler.validate(candidate_jump)
        if val_jump.valid:
            return val_jump.normalized_expression

        fallback_jump_1 = f"add({clean_expr}, multiply(ts_zscore({chosen_field}, 20), 0.3))"
        v1 = self.compiler.validate(fallback_jump_1)
        if v1.valid:
            return v1.normalized_expression

        fallback_jump_2 = f"ts_decay_linear(add({clean_expr}, ts_zscore({chosen_field}, 20)), 5)"
        v2 = self.compiler.validate(fallback_jump_2)
        if v2.valid:
            return v2.normalized_expression

        return clean_expr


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
) -> str:
    """Inject an orthogonal factor into expression to escape local optima stagnation."""
    engine = ASTGeneticEngine(catalog)
    return engine.exploration_jump(expr, unexplored_field=unexplored_field)


COMBINER_FUNCTIONS: frozenset[str] = frozenset({"add", "subtract", "multiply", "divide"})
COMBINER_OPS: frozenset[str] = frozenset({"+", "-", "*", "/"})
WRAPPER_FUNCTIONS: frozenset[str] = frozenset(
    {"group_neutralize", "group_scale", "group_zscore", "scale", "rank"}
)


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
        if curr.kind == "function" and curr.value in WRAPPER_FUNCTIONS and curr.children:
            first_child = curr.children[0]
            if (
                (first_child.kind == "function" and first_child.value in COMBINER_FUNCTIONS)
                or (first_child.kind == "binary_op" and first_child.value in COMBINER_OPS)
                or (first_child.kind == "function" and first_child.value in WRAPPER_FUNCTIONS)
            ):
                curr = first_child
                continue
        break

    def _extract(node: ASTNode) -> list[str]:
        if node.kind == "function" and node.value in COMBINER_FUNCTIONS:
            res: list[str] = []
            for child in node.children:
                if node.value in ("add", "subtract") and child.kind == "function" and child.value in ("add", "subtract"):
                    res.extend(_extract(child))
                elif node.value == "multiply" and child.kind == "function" and child.value == "multiply":
                    res.extend(_extract(child))
                elif node.value in ("add", "subtract") and child.kind == "binary_op" and child.value in ("+", "-"):
                    res.extend(_extract(child))
                elif node.value == "multiply" and child.kind == "binary_op" and child.value == "*":
                    res.extend(_extract(child))
                else:
                    res.append(child.to_expr())
            return res
        elif node.kind == "binary_op" and node.value in COMBINER_OPS:
            res_bin: list[str] = []
            for child in node.children:
                if node.value in ("+", "-") and child.kind == "binary_op" and child.value in ("+", "-"):
                    res_bin.extend(_extract(child))
                elif node.value == "*" and child.kind == "binary_op" and child.value == "*":
                    res_bin.extend(_extract(child))
                elif node.value in ("+", "-") and child.kind == "function" and child.value in ("add", "subtract"):
                    res_bin.extend(_extract(child))
                elif node.value == "*" and child.kind == "function" and child.value == "multiply":
                    res_bin.extend(_extract(child))
                else:
                    res_bin.append(child.to_expr())
            return res_bin
        return [node.to_expr()]

    components = _extract(curr)
    out = [c.strip() for c in components if c.strip()]
    return out or [clean]


def classify_component_role(component: str, *, is_denominator: bool = False) -> str:
    """Classify the quantitative role of a signal component into one of three domain categories:

    - Core Alpha Driver: Carries primary cross-sectional / time-series predictive information.
    - Normalizer / Filter: Smooths noise or neutralizes sector/industry exposure.
    - Noise / Toxic Denominator: Generates volatility or division instabilities (e.g. cap, near-zero).
    """
    norm = component.strip()

    # 1. Noise / Toxic Denominator
    if is_denominator:
        return "Noise / Toxic Denominator"
    if norm in {"cap", "market_cap", "sharesout"} or norm.endswith("/ cap") or norm.endswith(", cap)"):
        return "Noise / Toxic Denominator"
    if norm.startswith("divide(") and any(x in norm for x in (", cap)", ", 0)", ", volume)")):
        return "Noise / Toxic Denominator"
    if any(x in norm for x in ("/ cap", "/ 0", "/ volume")):
        return "Noise / Toxic Denominator"

    # 2. Normalizer / Filter
    if any(
        norm.startswith(p)
        for p in (
            "group_rank(",
            "group_neutralize(",
            "group_scale(",
            "group_zscore(",
            "ts_decay_linear(",
            "ts_zscore(",
            "scale(",
        )
    ):
        return "Normalizer / Filter"

    # 3. Core Alpha Driver
    return "Core Alpha Driver"


def estimate_turnover_risk(expression: str) -> str:
    """Estimate turnover risk from expression structure. Returns LOW/MEDIUM/HIGH."""
    low = expression.lower()

    def _extract_window(func_name: str) -> int:
        max_w = 0
        for m in re.finditer(rf"\b{func_name}\s*\(", low):
            depth = 1
            comma_idx = None
            i = m.end()
            while i < len(low) and depth:
                if low[i] == "(":
                    depth += 1
                elif low[i] == ")":
                    depth -= 1
                    if depth == 0:
                        break
                elif low[i] == "," and depth == 1:
                    comma_idx = i
                i += 1
            if comma_idx is not None:
                last_arg = low[comma_idx + 1 : i].strip()
                if last_arg.isdigit():
                    max_w = max(max_w, int(last_arg))
        return max_w

    decay_window = max(
        _extract_window("ts_decay_linear"),
        _extract_window("ts_mean"),
        _extract_window("ts_decay_exp_window"),
        _extract_window("ts_regression"),
        _extract_window("ts_covariance"),
        _extract_window("ts_corr"),
        _extract_window("ts_std_dev"),
        _extract_window("ts_av_diff"),
        _extract_window("ts_skewness"),
        _extract_window("ts_kurtosis"),
    )

    has_decay = (
        "ts_decay_linear" in low
        or "ts_mean" in low
        or "ts_decay_exp_window" in low
        or "trade_when" in low
    )

    # High-frequency signals without smoothing
    raw_price_signals = any(
        p in low
        for p in [
            "close-open",
            "close - open",
            "open-close",
            "subtract(close,open)",
            "subtract(close, open)",
        ]
    )
    uses_ts_delay = "ts_delay" in low

    if not has_decay:
        if raw_price_signals or uses_ts_delay:
            return "HIGH"  # Expected turnover > 0.80
        return "HIGH"  # Any unsmoothed signal is risky

    if decay_window >= 10 or "trade_when" in low:
        return "LOW"  # Expected turnover < 0.40
    if decay_window >= 5:
        return "MEDIUM"  # Expected turnover 0.30-0.60
    return "MEDIUM"  # Short decay windows still help


@dataclass
class MCTSNode:
    """Node representation in Monte Carlo Tree Search for expression mutation."""

    expression: str
    parent: MCTSNode | None = None
    children: list[MCTSNode] = field(default_factory=list)
    visits: int = 0
    value_sum: float = 0.0
    step: int = 0
    action: str = ""

    @property
    def mean_value(self) -> float:
        return self.value_sum / self.visits if self.visits > 0 else 0.0

    def ucb1(self, exploration: float = 1.414) -> float:
        if self.visits == 0:
            return float("inf")
        parent_visits = self.parent.visits if self.parent else 1
        return self.mean_value + exploration * math.sqrt(
            math.log(parent_visits) / self.visits
        )


class MCTSMutationEngine:
    """Multi-Step Monte Carlo Tree Search Mutation Engine for deep multi-step Alpha transformation."""

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def evaluate_value(self, expression: str) -> float:
        """Value Function / Rollout Policy estimating expected Sharpe / quality score."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return 0.0

        expr = val.normalized_expression
        score = 0.50

        # Estimated turnover risk evaluation
        risk = estimate_turnover_risk(expr)
        if risk == "LOW":
            score += 0.30
        elif risk == "MEDIUM":
            score += 0.10
        else:
            score -= 0.15

        # Decay / Smoothing filter evaluation
        if any(s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")):
            score += 0.20

        # Sector / Industry Neutralization & Group / Robust transform evaluation
        if "group_neutralize" in expr:
            score += 0.20
        elif any(op in expr for op in ("group_rank", "group_scale", "group_zscore")):
            score += 0.18
        elif any(op in expr for op in ("winsorize", "clip", "bucket")):
            score += 0.15

        # Microstructure / Volatility / Volume scaling evaluation
        if "volume" in expr or "ts_std_dev" in expr or "returns" in expr:
            score += 0.15

        # Penalize excessive depth or nested rank overload
        if val.operator_depth > 6 or val.rank_nesting_count > 2:
            score -= 0.25

        return max(0.0, score)

    def generate_step_mutations(self, expression: str, step: int) -> list[str]:
        """Generate candidate transformations targeted at a specific sequential mutation step."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return []
        expr = val.normalized_expression
        candidates: list[str] = []

        # Step 1: Operator substitution across expanded families
        if step == 1 or step == 0:
            substitutions = [
                ("ts_rank", "ts_zscore"),
                ("ts_zscore", "ts_rank"),
                ("group_neutralize", "group_rank"),
                ("group_rank", "group_neutralize"),
                ("group_neutralize", "group_zscore"),
                ("group_rank", "group_scale"),
                ("group_zscore", "group_scale"),
                ("group_scale", "group_zscore"),
                ("subtract", "divide"),
                ("divide", "subtract"),
                ("ts_mean", "ts_decay_linear"),
                ("ts_decay_linear", "ts_mean"),
                ("ts_decay_linear", "ts_decay_exp_window"),
                ("ts_decay_exp_window", "ts_decay_linear"),
                ("ts_std_dev", "ts_av_diff"),
                ("ts_av_diff", "ts_std_dev"),
                ("ts_skewness", "ts_kurtosis"),
                ("ts_kurtosis", "ts_skewness"),
                ("ts_corr", "ts_covariance"),
                ("ts_covariance", "ts_corr"),
            ]
            for old_op, new_op in substitutions:
                if old_op in expr:
                    cand = expr.replace(old_op, new_op)
                    c_val = self.compiler.validate(cand)
                    if c_val.valid and c_val.normalized_expression != expr:
                        candidates.append(c_val.normalized_expression)

        # Step 2: Lookback period tuning (10 -> 20, 5 -> 10, etc.)
        if step == 2 or step == 0:
            windows = ["5", "10", "15", "20"]
            for w in windows:
                for target_w in ["10", "20", "15", "5"]:
                    if w != target_w and (f",{w})" in expr or f", {w})" in expr):
                        cand = expr.replace(f",{w})", f",{target_w})").replace(
                            f", {w})", f",{target_w})"
                        )
                        c_val = self.compiler.validate(cand)
                        if c_val.valid and c_val.normalized_expression != expr:
                            candidates.append(c_val.normalized_expression)

        # Step 3: Add smoothing filter or robust transform
        if step == 3 or step == 0:
            if not any(s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")):
                for d in [5, 10, 15]:
                    for smooth_op in ["ts_decay_linear", "ts_mean", "ts_decay_exp_window"]:
                        c1 = f"{smooth_op}({expr}, {d})"
                        c_val = self.compiler.validate(c1)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)
            if "winsorize" not in expr and "clip" not in expr:
                c1 = f"winsorize({expr}, 3)"
                c_val = self.compiler.validate(c1)
                if c_val.valid:
                    candidates.append(c_val.normalized_expression)

        # Step 4: Sector neutralization or group transforms / capital / volume weighting
        if step == 4 or step == 0:
            if not any(g in expr for g in ("group_neutralize", "group_rank", "group_scale", "group_zscore")):
                for grp in ["subindustry", "industry"]:
                    for grp_op in ["group_neutralize", "group_rank", "group_zscore", "group_scale"]:
                        c = f"{grp_op}({expr}, {grp})"
                        c_val = self.compiler.validate(c)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)

        return list(dict.fromkeys(candidates))

    def mutate(
        self, expression: str, depth: int = 3, iterations: int = 30, *, random_seed: int = 0
    ) -> str:
        """Perform MCTS search for a 3-5 step deep sequential mutation."""
        root_val = self.compiler.validate(expression)
        init_expr = root_val.normalized_expression if root_val.valid else expression
        root_score = self.evaluate_value(init_expr)

        root = MCTSNode(expression=init_expr, visits=1, value_sum=root_score, step=0)
        rng = random.Random(random_seed)

        for _ in range(iterations):
            # 1. Selection
            node = root
            while node.children:
                node = max(node.children, key=lambda c: c.ucb1())

            # 2. Expansion
            if node.step < depth:
                next_step = node.step + 1
                mutations = self.generate_step_mutations(node.expression, step=next_step)
                for mut in mutations:
                    if not any(c.expression == mut for c in node.children):
                        child = MCTSNode(expression=mut, parent=node, step=next_step)
                        node.children.append(child)

                if node.children:
                    ranked = sorted(node.children, key=lambda c: (-c.ucb1(), c.expression))
                    node = ranked[rng.randrange(len(ranked))]

            # 3. Rollout / Simulation
            val_score = self.evaluate_value(node.expression)

            # 4. Backpropagation
            curr: MCTSNode | None = node
            while curr is not None:
                curr.visits += 1
                curr.value_sum += val_score
                curr = curr.parent

        all_nodes: list[MCTSNode] = []

        def _collect(n: MCTSNode) -> None:
            all_nodes.append(n)
            for c in n.children:
                _collect(c)

        _collect(root)
        best_node = max(all_nodes, key=lambda n: self.evaluate_value(n.expression))
        return best_node.expression
