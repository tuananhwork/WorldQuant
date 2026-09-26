"""Transformation Library for AST-safe candidate mutation and metric-guided refinement.

Provides generic, samplable expression transformation strategies for local optimization.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import random
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Collection, Literal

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
            if str(field.category or "").lower()
            in {"group", "grouping", "classification"}
        ]

    def _group_operators(self) -> list[str]:
        """Return catalog-backed two-argument group operators."""
        return [
            op.name
            for op in sorted(self.catalog.operators, key=lambda item: item.name)
            if op.min_args <= 2 <= op.max_args
            and "group"
            in f"{op.name} {op.category or ''} {op.description or ''}".lower()
        ]

    def _smoothing_operators(self) -> list[str]:
        """Return catalog-backed operators whose metadata describes smoothing."""
        terms = (
            "moving average",
            "weighted average",
            "exponential average",
            "smoothing",
        )
        return [
            op.name
            for op in sorted(self.catalog.operators, key=lambda item: item.name)
            if op.min_args <= 2 <= op.max_args
            and "time series" in f"{op.category or ''}".lower()
            and any(
                term in f"{op.name} {op.description or ''}".lower() for term in terms
            )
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

    def _default_second_factor(
        self, requested: str | None, expression: str
    ) -> str | None:
        if requested:
            return requested
        fields = [
            field.name for field in self.catalog.fields if field.name not in expression
        ]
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
                    inner_expr
                    if inner_expr.startswith("rank(")
                    else f"rank({inner_expr})"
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
                    f"{expression[:start_idx]}{replacement}{expression[end_idx:]}"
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
                target_grp_val = group or self._default_group(group)
                transformed = (
                    _format_group_op(smoothed, group_op, target_grp_val)
                    if target_grp_val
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
        if has_explicit_smoothing and smoothing_op is not None and decay is not None:
            inner = _format_smoothing(inner, smoothing_op, decay)

        if has_explicit_group and group_op is not None:
            target_group_opt = group or self._default_group(group)
            if target_group_opt is None:
                return norm_expr
            transformed = _format_group_op(inner, group_op, target_group_opt)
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
                target_grp_val = group or self._default_group(group)
                transformed = (
                    _format_group_op(smoothed, group_op, target_grp_val)
                    if target_grp_val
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
        if has_explicit_smoothing and smoothing_op is not None and decay is not None:
            inner = _format_smoothing(inner, smoothing_op, decay)

        if has_explicit_group and group_op is not None:
            target_group_opt = group or self._default_group(group)
            if target_group_opt is None:
                return norm_expr
            transformed = _format_group_op(inner, group_op, target_group_opt)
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

        pnl = metrics.get("pnl", 0.0)
        normalized_failure_modes = {str(mode).strip().upper() for mode in failure_modes}
        has_sub_universe_failure = any(
            "SUB_UNIVERSE" in mode for mode in normalized_failure_modes
        )
        has_concentrated_weight = any(
            term in mode
            for mode in normalized_failure_modes
            for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
        )
        is_high_pnl_or_promising_low_turnover = (
            pnl >= 200_000.0
            or (turnover < 0.10 and turnover > 0.0)
            or (sharpe >= 0.40 and turnover < 0.15 and turnover > 0.0)
            or has_sub_universe_failure
            or has_concentrated_weight
        )
        if is_high_pnl_or_promising_low_turnover:
            from brain_research.domain.alpha import ExpressionCompiler, default_catalog

            cat = self.catalog or default_catalog()
            comp = ExpressionCompiler(cat)
            smooth_call = _find_smoothing_call(expression)
            for w in (2, 4, 5, 10):
                if smooth_call is not None:
                    t_decay = self.apply_decay_tuning(expression, w)
                else:
                    t_decay = f"ts_mean({expression}, {w})"
                t_neutral = f"group_neutralize({t_decay}, subindustry)"
                val = comp.validate(t_neutral)
                if val.valid and val.normalized_expression != expression:
                    results.append(
                        TransformationResult(
                            transformation_name="GROUP_NEUTRALIZATION_REDUCED_DECAY",
                            original_expression=expression,
                            transformed_expression=val.normalized_expression,
                            valid=True,
                            rationale=f"High PnL (${pnl:,.0f}) / Low Turnover ({turnover:.4f}) candidate -> Reduce smooth window to {w} combined with group_neutralize(..., subindustry) to eliminate latency and sector risk.",
                        )
                    )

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

        # 2. Near-pass candidate with Fitness deficit -> Double Rank or
        # Volume Weighting or Decay Reduction. The graph routes candidates
        # with Sharpe >= 0.35 and low turnover to local refinement, so the
        # optimizer must not silently skip a stronger 1.0+ Sharpe candidate
        # merely because it has not reached the acceptance threshold yet.
        # Failure labels are often prefixed by the WQ check/threshold layer;
        # retain the semantic code instead of requiring an exact string.
        normalized_failure_modes = {str(mode).strip().upper() for mode in failure_modes}
        has_low_fitness_failure = any(
            "LOW_FITNESS" in mode or mode.endswith(":FITNESS")
            for mode in normalized_failure_modes
        )
        if (sharpe >= 1.00 and fitness < 1.0) or has_low_fitness_failure:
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
        return remediate_near_pass_candidate(expression, metrics, catalog=self.catalog)

    def ast_crossover(
        self, parent1: str, parent2: str, max_offspring: int = 6
    ) -> list[str]:
        """Perform AST Subtree Crossover between two parent expressions."""
        return ast_crossover(
            parent1, parent2, catalog=self.catalog, max_offspring=max_offspring
        )

    def ast_subtree_mutation(self, expression: str, max_variants: int = 6) -> list[str]:
        """Perform AST Subtree Mutation replacing a subtree with a catalog-compatible alternative."""
        return ast_subtree_mutation(
            expression, catalog=self.catalog, max_variants=max_variants
        )

    def ast_node_replacement(
        self, expression: str, target: str, replacement: str
    ) -> str:
        """Replace a specific AST node or subtree in expression with replacement."""
        return ast_node_replacement(
            expression, target, replacement, catalog=self.catalog
        )

    def ast_operator_perturbation(self, expression: str) -> list[str]:
        """Perturb compatible operators in the expression AST."""
        return ast_operator_perturbation(expression, catalog=self.catalog)

    def exploration_jump(
        self,
        expression: str,
        unexplored_field: str | None = None,
        *,
        operator: str | None = None,
        window: int | None = None,
    ) -> str:
        """Inject an orthogonal factor into expression to escape local optima stagnation."""
        return exploration_jump(
            expression,
            unexplored_field=unexplored_field,
            catalog=self.catalog,
            operator=operator,
            window=window,
        )


class SubUniverseStabilizer:
    """AST / Expression transformation stabilizer for sub-universe risk mitigation.

    Wraps signals with liquidity/market-cap weighting and group neutralization to stabilize
    Sharpe ratio when narrowing investment universe from TOP3000 to TOP1000/TOP500.
    """

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

    def apply_liquidity_weighting(self, expr: str, volume_field: str = "volume") -> str:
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
            transformed = (
                f"group_rank(multiply({inner_expr}, log({volume_field})), {group})"
            )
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

    def apply_group_neutralization(self, expr: str, group_field: str = "sector") -> str:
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

    def generate_stabilized_variants(
        self,
        expr: str,
        explicit_candidates: list[str] | None = None,
        failure_reasons: list[str] | None = None,
    ) -> list[str]:
        """Validate explicit remediation candidates; fail-closed without hardcoded templates.

        In accordance with LLM Formula Sovereignty, deterministic code must NEVER fabricate
        hardcoded formula templates. If explicit_candidates is None or empty, returns [] so that
        the LLM AlphaRefiner decides mathematical transformations.
        """
        if not explicit_candidates:
            return []

        val = self.compiler.validate(expr)
        if not val.valid:
            return []

        variants: list[str] = []
        seen: set[str] = {expr, val.normalized_expression}

        for candidate in explicit_candidates:
            v_check = self.compiler.validate(candidate)
            if (
                v_check.valid
                and v_check.operator_depth <= 10
                and v_check.normalized_expression not in seen
            ):
                seen.add(v_check.normalized_expression)
                variants.append(v_check.normalized_expression)
        return variants[:5]


def apply_metric_remediation(
    expression: str,
    failure_reasons: list[str],
    catalog: BrainCatalog | None = None,
    explicit_candidates: list[str] | None = None,
) -> list[str]:
    """Validate explicitly supplied remediation candidates; fail-closed without hardcoded templates.

    Deterministic code must NEVER fabricate formula templates. If explicit_candidates is None
    or empty, returns [] so that LLM Refiner handles remediation via diagnostic feedback.
    """
    if not expression or catalog is None or not explicit_candidates:
        return []

    compiler = ExpressionCompiler(catalog)
    return list(
        dict.fromkeys(
            validation.normalized_expression
            for candidate in explicit_candidates
            if (validation := compiler.validate(candidate)).valid
        )
    )


def remediate_near_pass_candidate(
    expression: str,
    metrics: dict[str, float] | None = None,
    catalog: BrainCatalog | None = None,
    explicit_candidates: list[str] | None = None,
) -> list[str]:
    """Validate explicit near-pass remediation candidates; fail closed otherwise.

    Metrics may gate remediation policy, but never select a formula family.
    """
    if not expression or catalog is None or not explicit_candidates:
        return []

    compiler = ExpressionCompiler(catalog)
    return list(
        dict.fromkeys(
            validation.normalized_expression
            for candidate in explicit_candidates
            if (validation := compiler.validate(candidate)).valid
        )
    )


def _get_node_precedence(node: ASTNode) -> int:
    """Get the operator precedence level of an ASTNode for parenthesis formatting."""
    val = node.value or node.name
    kind = node.kind
    children = node.children or node.args
    if kind == "binary_op" or (len(children) == 2 and val in ("+", "-", "*", "/")):
        if val in ("*", "/"):
            return 2
        return 1
    if kind == "unary_op" or (len(children) == 1 and val in ("+", "-")):
        return 3
    return 4


@dataclass
class ASTNode:
    """Syntax tree node representation for FASTEXPR AST expressions."""

    kind: Literal[
        "function", "binary_op", "unary_op", "field", "number", "operator", "constant"
    ] = "field"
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
        """Convert ASTNode subtree back into a valid FASTEXPR string with precedence preservation."""
        effective_kind = self.kind
        effective_val = self.value or self.name
        effective_children = self.children or self.args

        if effective_kind in ("number", "constant"):
            return effective_val
        elif effective_kind == "field" or (
            self.node_type == "field" and not effective_children
        ):
            return effective_val
        elif effective_kind == "binary_op" or (
            len(effective_children) == 2 and effective_val in ("+", "-", "*", "/")
        ):
            left_node = effective_children[0]
            right_node = effective_children[1]
            my_prec = 2 if effective_val in ("*", "/") else 1

            left_str = left_node.to_expr()
            left_prec = _get_node_precedence(left_node)
            if left_prec < my_prec:
                left_str = f"({left_str})"

            right_str = right_node.to_expr()
            right_prec = _get_node_precedence(right_node)
            if right_prec < my_prec or (
                right_prec == my_prec and effective_val in ("-", "/")
            ):
                right_str = f"({right_str})"

            return f"{left_str} {effective_val} {right_str}"
        elif effective_kind == "unary_op" or (
            len(effective_children) == 1 and effective_val in ("+", "-")
        ):
            operand_node = effective_children[0]
            operand_str = operand_node.to_expr()
            if _get_node_precedence(operand_node) <= 2:
                operand_str = f"({operand_str})"
            return f"{effective_val}{operand_str}"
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


def get_ast_depth(expr_or_node: str | ASTNode) -> int:
    """Compute the maximum depth of an AST expression or ASTNode.

    A leaf node (field, constant, number) has depth 1.
    Unary/binary ops or function calls add 1 to the maximum child depth.
    Returns 0 if the expression is empty or cannot be parsed.
    """
    if isinstance(expr_or_node, ASTNode):
        node = expr_or_node
    else:
        if not expr_or_node or not str(expr_or_node).strip():
            return 0
        try:
            node = parse_fast_expr(str(expr_or_node).strip())
        except Exception:
            return 0

    def _calc_depth(n: ASTNode) -> int:
        effective_children = n.children or n.args
        if not effective_children:
            return 1
        return 1 + max(_calc_depth(c) for c in effective_children)

    return _calc_depth(node)


def contains_operator_family(
    expr: str,
    family: Collection[str],
) -> bool:
    """Check whether an expression contains any operator in the specified family."""
    if not expr or not family:
        return False
    target_set = {f.lower().strip() for f in family if f}
    try:
        node = parse_fast_expr(expr.strip())
        ops_in_expr: set[str] = set()

        def _collect_ops(n: ASTNode) -> None:
            val = (n.value or n.name or "").lower().strip()
            effective_children = n.children or n.args
            if effective_children or n.kind in (
                "function",
                "operator",
                "binary_op",
                "unary_op",
            ):
                if val:
                    ops_in_expr.add(val)
            for c in effective_children:
                _collect_ops(c)

        _collect_ops(node)
        return bool(ops_in_expr & target_set)
    except Exception:
        clean_expr = expr.lower()
        return any(op in clean_expr for op in target_set)


_DEFAULT_COMPILER: ExpressionCompiler | None = None


def _get_default_compiler() -> ExpressionCompiler:
    global _DEFAULT_COMPILER
    if _DEFAULT_COMPILER is None:
        _DEFAULT_COMPILER = ExpressionCompiler(default_catalog())
    return _DEFAULT_COMPILER


def _has_outer_matching_parens(expression: str) -> bool:
    """Check if the entire expression is enclosed in a single matching pair of parentheses."""
    trimmed = expression.strip()
    if not (trimmed.startswith("(") and trimmed.endswith(")")):
        return False
    depth = 0
    for i, char in enumerate(trimmed):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                return i == len(trimmed) - 1
    return False


def sanitize_ast_root_wrappers(
    expression: str,
    settings: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Sanitize redundant AST wrappers matching simulation settings across root and subtrees.

    Rules:
    1. If any node in the walk is group_neutralize(X, G) and G.upper() == settings['neutralization']
       (case-insensitive, defaulting to "SUBINDUSTRY" if omitted):
       Strip wrapper -> X, keeping inner expression intact.
    2. If any node in the walk is ts_decay_linear(X, W):
       Strip wrapper -> X, update settings['decay'] = int(W).
    3. Traverses root wrappers as well as binary / unary operations combining alpha terms
       (e.g. (rank(close) + rank(volume)) * group_neutralize(returns, subindustry)).
    4. Subtree operators inside factor-conditioning functions (e.g. divide(group_neutralize(...), ...))
       remain strictly untouched.
    5. Fallback safely if expression is invalid or empty.
    6. Respect immutability of settings.
    """
    clean_settings: dict[str, Any] = (
        copy.deepcopy(settings) if settings is not None else {}
    )

    if not isinstance(expression, str) or not expression.strip():
        return expression or "", clean_settings

    try:
        root = parse_fast_expr(expression.strip())
    except Exception:
        return expression, clean_settings

    had_outer_parens = _has_outer_matching_parens(expression)

    # 1. Root-spine unwrapping: strictly unwrap group_neutralize and ts_decay_linear
    # only at the outermost root wrapper chain. Never recurse into child branches of
    # mathematical operations (multiply, divide, add, subtract, group_rank, etc.).
    current = root
    root_unwrapped = False

    while True:
        # Check for group_neutralize at root spine
        if (
            current.kind in ("function", "operator") or current.node_type == "operator"
        ) and (
            current.value == "group_neutralize" or current.name == "group_neutralize"
        ):
            children = current.children or current.args
            if len(children) == 2:
                inner_node = children[0]
                group_node = children[1]
                group_name = (group_node.value or group_node.name or "").strip()
                current_neut = str(
                    clean_settings.get("neutralization", "SUBINDUSTRY")
                ).strip()
                if (
                    group_name
                    and current_neut
                    and group_name.upper() == current_neut.upper()
                ):
                    clean_settings.setdefault("neutralization", group_name.upper())
                    current = inner_node
                    root_unwrapped = True
                    continue

        # Check for ts_decay_linear at root spine
        if (
            current.kind in ("function", "operator") or current.node_type == "operator"
        ) and (current.value == "ts_decay_linear" or current.name == "ts_decay_linear"):
            children = current.children or current.args
            if len(children) == 2:
                inner_node = children[0]
                window_node = children[1]
                window_str = (window_node.value or window_node.name or "").strip()
                try:
                    window_val = int(float(window_str))
                    if window_val > 0:
                        clean_settings["decay"] = window_val
                        current = inner_node
                        root_unwrapped = True
                        continue
                except ValueError, TypeError:
                    pass

        break

    # 2. Normalize single-arity operators (winsorize, scale) throughout the AST tree without
    # unwrapping any internal mathematical or time-series operators (e.g. ts_decay_linear).
    def _normalize_single_arity_operators(node: ASTNode) -> tuple[ASTNode, bool]:
        children = node.children or node.args
        if not children:
            return node.clone(), False

        any_modified = False
        new_children: list[ASTNode] = []
        for child in children:
            new_child, child_modified = _normalize_single_arity_operators(child)
            if child_modified:
                any_modified = True
            new_children.append(new_child)

        effective_val = node.value or node.name
        effective_kind = node.kind
        if effective_val in ("winsorize", "scale") and len(new_children) > 1:
            new_children = [new_children[0]]
            any_modified = True

        return ASTNode(
            kind=effective_kind,
            value=effective_val,
            children=new_children,
            name=effective_val,
            args=new_children,
            node_type=node.node_type,
        ), any_modified

    new_root, arity_modified = _normalize_single_arity_operators(current)
    unwrapped = root_unwrapped or arity_modified
    if not unwrapped:
        return expression, clean_settings

    clean_expr = new_root.to_expr()
    if had_outer_parens and (
        new_root.kind == "binary_op" or len(new_root.children or new_root.args) == 2
    ):
        clean_expr = f"({clean_expr})"

    # Validate via compiler if possible
    try:
        compiler = _get_default_compiler()
        compiler.validate(clean_expr)
    except Exception:
        pass

    return clean_expr, clean_settings


sanitize_ast_wrappers = sanitize_ast_root_wrappers


def _canonical_expression_structure(expression: str) -> str:
    """Serialize an expression AST deterministically for request identity."""
    try:
        root = parse_fast_expr(expression.strip())
    except Exception:
        return " ".join(expression.split())

    def _serialize(node: ASTNode) -> list[Any]:
        value = node.value or node.name
        if node.kind in ("number", "constant"):
            try:
                value = format(float(value), ".15g")
            except TypeError, ValueError:
                pass
        children = node.children or node.args
        return [node.kind, value, [_serialize(child) for child in children]]

    return json.dumps(_serialize(root), separators=(",", ":"), ensure_ascii=True)


def _canonical_setting_value(key: str, value: Any) -> Any:
    """Normalize values whose external request representation is typed."""
    if key in {"delay", "decay"}:
        try:
            return int(value)
        except TypeError, ValueError:
            return value
    if key == "truncation":
        try:
            return float(value)
        except TypeError, ValueError:
            return value
    if key == "visualization":
        if isinstance(value, str):
            return value.lower() in ("true", "1", "yes")
        return bool(value)
    if key == "neutralization" and value is not None:
        return str(value).strip().upper()
    if key in {"region", "universe"} and value is not None:
        return str(value)
    return value


def _canonical_settings_structure(settings: dict[str, Any]) -> dict[str, Any]:
    """Return a detached, JSON-stable representation of simulation settings."""
    return {
        str(key): _canonical_setting_value(str(key), copy.deepcopy(value))
        for key, value in settings.items()
    }


def canonical_simulation_request_identity(
    expression: str,
    settings: dict[str, Any] | None = None,
) -> str:
    """Return a stable identity for the sanitized external simulation request."""
    clean_expression, clean_settings = sanitize_ast_root_wrappers(expression, settings)
    payload = {
        "expression": _canonical_expression_structure(clean_expression),
        "settings": _canonical_settings_structure(clean_settings),
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def is_noop_simulation_request(
    baseline_expression: str,
    baseline_settings: dict[str, Any] | None,
    candidate_expression: str,
    candidate_settings: dict[str, Any] | None,
) -> bool:
    """Check whether candidate sanitization leaves the external request unchanged."""
    return canonical_simulation_request_identity(
        baseline_expression, baseline_settings
    ) == canonical_simulation_request_identity(candidate_expression, candidate_settings)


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
                    val = int(sub_clean)
                    replacement_candidates.extend(
                        str(w) for w in (5, 10, 15, 20, 30, 60) if w != val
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
        if (
            curr.kind == "function"
            and curr.value in WRAPPER_FUNCTIONS
            and curr.children
        ):
            first_child = curr.children[0]
            if (
                (
                    first_child.kind == "function"
                    and first_child.value in COMBINER_FUNCTIONS
                )
                or (
                    first_child.kind == "binary_op"
                    and first_child.value in COMBINER_OPS
                )
                or (
                    first_child.kind == "function"
                    and first_child.value in WRAPPER_FUNCTIONS
                )
            ):
                curr = first_child
                continue
        break

    def _extract(node: ASTNode) -> list[str]:
        if node.kind == "function" and node.value in COMBINER_FUNCTIONS:
            res: list[str] = []
            for child in node.children:
                if (
                    node.value in ("add", "subtract")
                    and child.kind == "function"
                    and child.value in ("add", "subtract")
                ):
                    res.extend(_extract(child))
                elif (
                    node.value == "multiply"
                    and child.kind == "function"
                    and child.value == "multiply"
                ):
                    res.extend(_extract(child))
                elif (
                    node.value in ("add", "subtract")
                    and child.kind == "binary_op"
                    and child.value in ("+", "-")
                ):
                    res.extend(_extract(child))
                elif (
                    node.value == "multiply"
                    and child.kind == "binary_op"
                    and child.value == "*"
                ):
                    res.extend(_extract(child))
                else:
                    res.append(child.to_expr())
            return res
        elif node.kind == "binary_op" and node.value in COMBINER_OPS:
            res_bin: list[str] = []
            for child in node.children:
                if (
                    node.value in ("+", "-")
                    and child.kind == "binary_op"
                    and child.value in ("+", "-")
                ):
                    res_bin.extend(_extract(child))
                elif (
                    node.value == "*"
                    and child.kind == "binary_op"
                    and child.value == "*"
                ):
                    res_bin.extend(_extract(child))
                elif (
                    node.value in ("+", "-")
                    and child.kind == "function"
                    and child.value in ("add", "subtract")
                ):
                    res_bin.extend(_extract(child))
                elif (
                    node.value == "*"
                    and child.kind == "function"
                    and child.value == "multiply"
                ):
                    res_bin.extend(_extract(child))
                else:
                    res_bin.append(child.to_expr())
            return res_bin
        return [node.to_expr()]

    components = _extract(curr)
    out = [c.strip() for c in components if c.strip()]
    return out or [clean]


def _has_division_node(node: ASTNode) -> bool:
    """Recursively search AST for division function or binary operator '/'."""
    if node.kind == "function" and node.value == "divide":
        return True
    if node.kind == "binary_op" and node.value == "/":
        return True
    children = node.children or node.args
    return any(_has_division_node(child) for child in children)


def has_division_operator(expression: str) -> bool:
    """Check if expression contains division operations either as function or operator."""
    clean = expression.strip()
    if "divide(" in clean or " / " in clean or "/" in clean:
        try:
            ast = parse_fast_expr(clean)
            return _has_division_node(ast)
        except Exception:
            # Fallback to lexical verification if AST fails
            return "divide(" in clean or "/" in clean
    return False


def extract_denominator_components(expression: str) -> list[str]:
    """Extract sub-expressions that act strictly as denominators in division operations."""
    clean = expression.strip()
    if not has_division_operator(clean):
        return []
    try:
        ast = parse_fast_expr(clean)
    except Exception:
        return []

    denominators: list[str] = []

    def _walk(node: ASTNode) -> None:
        children = node.children or node.args
        if node.kind == "function" and node.value == "divide" and len(children) >= 2:
            # The second child is the denominator: divide(numerator, denominator)
            denominators.append(children[1].to_expr().strip())
        elif node.kind == "binary_op" and node.value == "/" and len(children) >= 2:
            # The right child is the denominator: left / right
            denominators.append(children[1].to_expr().strip())
        for child in children:
            _walk(child)

    _walk(ast)
    return denominators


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
    if (
        norm in {"cap", "market_cap", "sharesout"}
        or norm.endswith("/ cap")
        or norm.endswith(", cap)")
    ):
        return "Noise / Toxic Denominator"
    if norm.startswith("divide(") and any(
        x in norm for x in (", cap)", ", 0)", ", volume)")
    ):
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

        ref_ops = {
            op.lower(): self.catalog.operator_map.get(op)
            for op in val.referenced_operators
        }
        op_cats = {
            str(getattr(op, "category", "")).lower()
            for op in ref_ops.values()
            if op is not None
        }
        op_names = {op.lower() for op in val.referenced_operators}

        # Decay / Smoothing filter evaluation
        if "time series" in op_cats or any(
            s in op_names for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
        ):
            score += 0.20

        # Sector / Industry Neutralization & Group / Robust transform evaluation
        if "group_neutralize" in op_names or any(
            "neutral" in name for name in op_names
        ):
            score += 0.20
        elif "group" in op_cats or any("group" in name for name in op_names):
            score += 0.20
        elif "robust" in op_cats or any(
            op in op_names for op in ("winsorize", "clip", "bucket")
        ):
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
            if not any(
                s in expr for s in ("ts_decay_linear", "ts_mean", "ts_decay_exp_window")
            ):
                for d in [5, 10, 15]:
                    for smooth_op in [
                        "ts_decay_linear",
                        "ts_mean",
                        "ts_decay_exp_window",
                    ]:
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
            if not any(
                g in expr
                for g in (
                    "group_neutralize",
                    "group_rank",
                    "group_scale",
                    "group_zscore",
                )
            ):
                for grp in ["subindustry", "industry"]:
                    for grp_op in [
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                    ]:
                        c = f"{grp_op}({expr}, {grp})"
                        c_val = self.compiler.validate(c)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)

        return list(dict.fromkeys(candidates))

    def mutate(
        self,
        expression: str,
        depth: int = 3,
        iterations: int = 30,
        *,
        random_seed: int = 0,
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
                mutations = self.generate_step_mutations(
                    node.expression, step=next_step
                )
                for mut in mutations:
                    if not any(c.expression == mut for c in node.children):
                        child = MCTSNode(expression=mut, parent=node, step=next_step)
                        node.children.append(child)

                if node.children:
                    ranked = sorted(
                        node.children, key=lambda c: (-c.ucb1(), c.expression)
                    )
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


# ---------------------------------------------------------------------------
# Problem 2: Canonical Two-Branch Trap -- Generation/Selection Constraints
# ---------------------------------------------------------------------------

#: Known canonical two-branch trap skeleton: outer group op + inner smoothing op.
#: Any batch where >MAX_CANONICAL_FRACTION candidates share this skeleton is
#: considered to have converged on the canonical trap and must be diversified.
CANONICAL_TRAP_SKELETONS: frozenset[tuple[str, str]] = frozenset(
    {
        ("group_rank", "ts_decay_linear"),
        ("group_rank", "ts_decay_exp_window"),
        ("group_rank", "ts_mean"),
        ("group_neutralize", "ts_decay_linear"),
        ("group_neutralize", "ts_decay_exp_window"),
        ("group_neutralize", "ts_mean"),
        ("group_zscore", "ts_decay_linear"),
        ("group_zscore", "ts_decay_exp_window"),
    }
)

#: Maximum fraction of a batch allowed to share the same root operator.
MAX_SAME_ROOT_FRACTION: float = 0.6

#: Maximum fraction of a batch allowed to share the same canonical two-branch
#: trap skeleton (outer group op + inner smoothing op).
MAX_CANONICAL_SKELETON_FRACTION: float = 0.5


def extract_expression_root_signature(expression: str) -> str:
    """Extract the root-operator signature of a FASTEXPR expression.

    Returns the outermost operator name as a string, or an empty string if the
    expression cannot be parsed or is a bare field reference.

    Examples::

        extract_expression_root_signature("group_rank(ts_decay_linear(close, 10), subindustry)")
        # -> "group_rank"

        extract_expression_root_signature("ts_decay_linear(rank(close), 10)")
        # -> "ts_decay_linear"

        extract_expression_root_signature("close")
        # -> ""
    """
    if not expression or not isinstance(expression, str):
        return ""
    try:
        node = parse_fast_expr(expression.strip())
    except Exception:
        return ""
    if node.kind in ("function", "operator", "binary_op") and node.value:
        return node.value.strip().lower()
    return ""


def extract_expression_skeleton(expression: str) -> tuple[str, str]:
    """Extract a two-level structural skeleton (root_op, first_child_op).

    Returns a tuple of the outermost operator name and the outermost operator
    of its first argument (first child).  Either component may be an empty
    string when the level does not exist.

    Examples::

        extract_expression_skeleton("group_rank(ts_decay_linear(close, 10), subindustry)")
        # -> ("group_rank", "ts_decay_linear")

        extract_expression_skeleton("ts_decay_linear(rank(close), 10)")
        # -> ("ts_decay_linear", "rank")

        extract_expression_skeleton("close")
        # -> ("", "")
    """
    if not expression or not isinstance(expression, str):
        return ("", "")
    try:
        node = parse_fast_expr(expression.strip())
    except Exception:
        return ("", "")

    root_op = ""
    if node.kind in ("function", "operator", "binary_op") and node.value:
        root_op = node.value.strip().lower()

    # Find the first non-literal child to extract its operator name
    children = node.children or node.args or []
    child_op = ""
    for child in children:
        if child.kind in ("function", "operator", "binary_op") and child.value:
            child_op = child.value.strip().lower()
            break

    return (root_op, child_op)


def is_canonical_trap_skeleton(expression: str) -> bool:
    """Return True when the expression matches a known canonical two-branch trap skeleton.

    A canonical trap skeleton is defined by an outer *group operator* wrapping
    an inner *time-series smoothing operator* as the dominant structural pattern
    (e.g. group_rank(ts_decay_linear(...), subindustry)).

    This is a *structural* check only -- it does not evaluate the expression's
    economic validity.
    """
    skeleton = extract_expression_skeleton(expression)
    return skeleton in CANONICAL_TRAP_SKELETONS


def filter_batch_canonical_trap(
    expressions: list[str],
    *,
    max_same_root_fraction: float = MAX_SAME_ROOT_FRACTION,
    max_canonical_skeleton_fraction: float = MAX_CANONICAL_SKELETON_FRACTION,
) -> list[str]:
    """Filter a candidate batch to prevent canonical two-branch trap domination.

    Two structural constraints are enforced:

    1. **Same-root constraint**: no single root operator may account for more
       than *max_same_root_fraction* of the batch.  When the limit is exceeded
       the excess candidates with that root are dropped (keeping the
       highest-priority ones -- i.e. those appearing earliest in the list).

    2. **Canonical skeleton constraint**: the CANONICAL_TRAP_SKELETONS set
       of (outer_group_op, inner_smoothing_op) patterns may not account for
       more than *max_canonical_skeleton_fraction* of the batch in aggregate.
       Excess canonical-skeleton candidates are dropped.

    The function is *order-preserving*: retained candidates keep their
    relative position from the input list.

    Args:
        expressions: Ordered list of expression strings (earlier = higher priority).
        max_same_root_fraction: Upper bound on any single root operator's share.
        max_canonical_skeleton_fraction: Upper bound on canonical skeleton share.

    Returns:
        A filtered list respecting both structural-diversity constraints.
    """
    if not expressions:
        return []

    n = len(expressions)
    max_same_root = max(1, int(math.ceil(n * max_same_root_fraction)))
    max_canonical = max(1, int(math.ceil(n * max_canonical_skeleton_fraction)))

    root_counts: dict[str, int] = {}
    canonical_count = 0
    retained: list[str] = []

    for expr in expressions:
        root = extract_expression_root_signature(expr)
        skeleton = extract_expression_skeleton(expr)
        is_canonical = skeleton in CANONICAL_TRAP_SKELETONS

        # Check per-root cap
        if root:
            current_root_count = root_counts.get(root, 0)
            if current_root_count >= max_same_root:
                continue  # Drop: same-root cap exceeded

        # Check canonical-skeleton cap
        if is_canonical and canonical_count >= max_canonical:
            continue  # Drop: canonical skeleton cap exceeded

        # Accept
        if root:
            root_counts[root] = root_counts.get(root, 0) + 1
        if is_canonical:
            canonical_count += 1
        retained.append(expr)

    return retained


def is_constant_number(s: str) -> bool:
    s_clean = s.strip()
    try:
        float(s_clean)
        return True
    except ValueError:
        return False


def _is_already_stabilized_denom(denom_expr: str) -> bool:
    return is_denominator_stabilized(denom_expr)


def is_denominator_stabilized(denom_expr: str) -> bool:
    """Check whether a denominator sub-expression is protected against near-zero division.

    Protected patterns include:
    - Bounded addition/max with positive constant epsilon: add(abs(x), eps), max(abs(x), eps), add(x, eps) where eps >= 1e-6
    - Normalized bounds: rank(x), group_rank(x, g), ts_rank(x, d)
    - Standardized bounds: ts_zscore, group_zscore, zscore (when properly bounded)
    - Non-zero numeric constants: e.g. '10', '100.0'
    """
    s = denom_expr.strip()
    if not s:
        return False
    if is_constant_number(s):
        try:
            return float(s) != 0.0
        except ValueError:
            return False

    normalized_prefixes = (
        "rank(",
        "group_rank(",
        "ts_rank(",
        "ts_zscore(",
        "group_zscore(",
        "zscore(",
        "group_neutralize(",
    )
    if any(s.startswith(op) for op in normalized_prefixes):
        return True

    if s.startswith(("add(", "max(")):
        try:
            node = parse_fast_expr(s)
            if (
                node.kind in ("function", "operator") or node.node_type == "operator"
            ) and node.value in ("add", "max"):
                for child in node.children or node.args or []:
                    if child.kind == "number":
                        try:
                            if float(child.value) >= 1e-6:
                                return True
                        except ValueError:
                            pass
        except Exception:
            m = re.search(r",\s*([0-9]+(?:\.[0-9]+)?(?:[eE][-+]?[0-9]+)?)\s*\)", s)
            if m:
                try:
                    if float(m.group(1)) >= 1e-6:
                        return True
                except ValueError:
                    pass
    return False


def find_unconstrained_denominators(
    expression: str, catalog: BrainCatalog | None = None
) -> list[str]:
    """Parse expression AST and return a list of raw denominator sub-expressions
    lacking zero-division or extreme-leverage protection.
    """
    if not expression or ("divide" not in expression and "/" not in expression):
        return []
    try:
        ast = parse_fast_expr(expression)
    except Exception:
        return []

    unconstrained: list[str] = []

    def _walk(node: ASTNode) -> None:
        children = node.children or node.args
        val = node.value or node.name
        if (
            (node.kind in ("function", "operator") or node.node_type == "operator")
            and val == "divide"
            and len(children) >= 2
        ):
            denom_str = children[1].to_expr().strip()
            if not is_denominator_stabilized(denom_str):
                unconstrained.append(denom_str)
        elif node.kind == "binary_op" and val == "/" and len(children) >= 2:
            denom_str = children[1].to_expr().strip()
            if not is_denominator_stabilized(denom_str):
                unconstrained.append(denom_str)
        for child in children:
            _walk(child)

    _walk(ast)
    return unconstrained


def has_unconstrained_divide(expression: str) -> bool:
    """Check if expression contains division operations with raw/unconstrained denominators."""
    return bool(find_unconstrained_denominators(expression))


def stabilize_unstable_denominators(
    expression: str, catalog: BrainCatalog | None = None
) -> str:
    """Deprecated passthrough: does NOT mutate expressions to preserve LLM formula sovereignty.

    All mathematical formulation decisions belong 100% to the LLM via Diagnostic Feedback.
    """
    return expression


KNOWN_GROUP_FIELDS: set[str] = {
    "subindustry",
    "sector",
    "industry",
    "market",
    "group",
    "subindustry_id",
    "sector_id",
}


def smooth_inner_ast_fields(
    node: ASTNode,
    window: int = 10,
    parent_op: str = "",
    convert_mult_to_add: bool = False,
    smooth_op: str = "ts_decay_linear",
) -> ASTNode:
    """Recursively smooth inner AST field nodes with smooth_op(field, window)."""
    if node.kind == "field":
        if node.value.lower() in KNOWN_GROUP_FIELDS or parent_op in (
            "group_rank",
            "group_neutralize",
            "group_zscore",
            "group_scale",
        ):
            return node
        if parent_op not in (
            "ts_decay_linear",
            "ts_mean",
            "ts_decay_exp_window",
            "ts_zscore",
            "ts_std_dev",
            "ts_min",
            "ts_max",
            "ts_delta",
        ):
            return ASTNode(
                kind="function",
                value=smooth_op,
                children=[node, ASTNode(kind="number", value=str(window))],
            )
        return node

    new_children: list[ASTNode] = []
    current_op = node.value if node.kind == "function" else parent_op
    for child in getattr(node, "children", []):
        new_children.append(
            smooth_inner_ast_fields(
                child, window, current_op, convert_mult_to_add, smooth_op=smooth_op
            )
        )

    op_val = node.value
    if convert_mult_to_add and node.kind == "binary_op" and node.value == "*":
        op_val = "+"

    return ASTNode(kind=node.kind, value=op_val, children=new_children)


def is_complex_subtree(node: ASTNode) -> bool:
    """Check if AST node contains mathematical operators or binary operations forming a complex subterm."""
    val = getattr(node, "value", None) or getattr(node, "name", None)
    kind = getattr(node, "kind", None)
    if kind == "binary_op" or val in (
        "subtract",
        "add",
        "multiply",
        "divide",
        "+",
        "-",
        "*",
        "/",
    ):
        return True
    children = getattr(node, "children", []) or getattr(node, "args", [])
    return any(is_complex_subtree(c) for c in children)


def unwrap_outer_groups(node: ASTNode) -> ASTNode:
    """Unwrap outer group neutralization / rank / zscore / smoothing wrappers to access inner AST core."""
    curr = node
    outer_ops = (
        "group_neutralize",
        "group_zscore",
        "group_rank",
        "group_scale",
        "ts_decay_linear",
        "ts_mean",
        "ts_decay_exp_window",
        "ts_zscore",
        "ts_rank",
        "rank",
        "zscore",
        "scale",
        "winsorize",
        "clip",
    )
    while curr.kind == "function" and (
        (getattr(curr, "value", None) in outer_ops)
        or (getattr(curr, "name", None) in outer_ops)
    ):
        children = getattr(curr, "children", []) or getattr(curr, "args", [])
        if children:
            curr = children[0]
        else:
            break
    return curr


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


def transform_multiply_rank_normalization(
    node: ASTNode, group: str = "subindustry"
) -> ASTNode:
    """Recursively wrap un-ranked factor operands in multiply(A, B) with group_rank(factor, group)."""
    new_children = []
    for c in getattr(node, "children", []):
        new_children.append(transform_multiply_rank_normalization(c, group=group))

    is_mult = (node.kind == "function" and node.value == "multiply") or (
        node.kind == "binary_op" and node.value == "*"
    )
    if is_mult:
        norm_children = []
        for c in new_children:
            if not _is_rank_wrapped(c):
                group_node = ASTNode(kind="field", value=group)
                rank_c = ASTNode(
                    kind="function", value="group_rank", children=[c, group_node]
                )
                norm_children.append(rank_c)
            else:
                norm_children.append(c)
        return ASTNode(kind="function", value="multiply", children=norm_children)

    return ASTNode(kind=node.kind, value=node.value, children=new_children)


def smooth_returns_in_ast(
    node: ASTNode,
    smooth_op: str = "ts_decay_linear",
    window: int = 5,
    parent_op: str = "",
) -> ASTNode:
    """Replace raw returns or zscore(returns) with smooth_op(returns, window) or ts_rank(returns, window)."""
    if node.kind == "function" and node.value in (
        "zscore",
        "group_zscore",
        "ts_zscore",
    ):
        children = getattr(node, "children", []) or getattr(node, "args", [])
        if children and len(children) >= 1:
            first_child = children[0]
            if (
                first_child.kind == "field"
                and str(first_child.value).lower() == "returns"
            ):
                return ASTNode(
                    kind="function",
                    value=smooth_op,
                    children=[first_child, ASTNode(kind="number", value=str(window))],
                )

    if node.kind == "field" and str(node.value).lower() == "returns":
        if parent_op not in (
            "ts_decay_linear",
            "ts_rank",
            "ts_mean",
            "ts_decay_exp_window",
            "ts_zscore",
            "ts_std_dev",
            "group_rank",
            "rank",
        ):
            return ASTNode(
                kind="function",
                value=smooth_op,
                children=[node, ASTNode(kind="number", value=str(window))],
            )
        return node

    new_children = []
    current_op = node.value if node.kind == "function" else parent_op
    for child in getattr(node, "children", []) or getattr(node, "args", []) or []:
        new_children.append(
            smooth_returns_in_ast(
                child, smooth_op=smooth_op, window=window, parent_op=current_op
            )
        )
    return ASTNode(kind=node.kind, value=node.value, children=new_children)


def remove_duplicate_outer_neutralization(
    expr: str, catalog: BrainCatalog | None = None
) -> str:
    """Remove redundant nested double/triple outer group_neutralize wrappers from an expression."""
    if not expr or "group_neutralize" not in expr:
        return expr
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    try:
        ast = parse_fast_expr(expr)

        def _has_inner_gn(node: ASTNode) -> bool:
            children = getattr(node, "children", []) or getattr(node, "args", [])
            for c in children:
                val = getattr(c, "value", None)
                if val == "group_neutralize":
                    return True
                if _has_inner_gn(c):
                    return True
            return False

        def _clean_ast(node: ASTNode) -> ASTNode:
            if (
                getattr(node, "kind", None) == "function"
                and getattr(node, "value", None) == "group_neutralize"
            ):
                children = getattr(node, "children", []) or getattr(node, "args", [])
                if children and _has_inner_gn(children[0]):
                    return _clean_ast(children[0])
            children = getattr(node, "children", []) or getattr(node, "args", [])
            if children:
                node.children = [_clean_ast(c) for c in children]
            return node

        cleaned_ast = _clean_ast(ast)
        cleaned_expr = cleaned_ast.to_expr()
        val = compiler.validate(cleaned_expr)
        if val.valid:
            return val.normalized_expression
    except Exception:
        pass
    return expr


def apply_delta_to_ast_fields(
    node: ASTNode,
    delta_window: int = 5,
    parent_op: str = "",
) -> ASTNode:
    """Wrap fundamental/estimate fields in ts_delta(field, delta_window) if not already inside a time-series operation."""
    if node.kind == "field":
        if node.value.lower() in KNOWN_GROUP_FIELDS:
            return node
        if parent_op not in (
            "ts_decay_linear",
            "ts_mean",
            "ts_decay_exp_window",
            "ts_zscore",
            "ts_std_dev",
            "ts_min",
            "ts_max",
            "ts_delta",
        ):
            return ASTNode(
                kind="function",
                value="ts_delta",
                children=[node, ASTNode(kind="number", value=str(delta_window))],
            )
        return node

    new_children: list[ASTNode] = []
    current_op = node.value if node.kind == "function" else parent_op
    for child in getattr(node, "children", []):
        new_children.append(
            apply_delta_to_ast_fields(
                child, delta_window=delta_window, parent_op=current_op
            )
        )
    return ASTNode(kind=node.kind, value=node.value, children=new_children)


def transform_high_pnl_expression(
    expr: str,
    window: int = 10,
    group: str = "subindustry",
    convert_mult_to_add: bool = True,
    catalog: BrainCatalog | None = None,
    smooth_op: str = "ts_decay_linear",
    use_delta: bool = False,
    delta_window: int = 5,
) -> str:
    """Transform high PnL candidate expressions by applying inner field temporal decay
    smoothing, velocity/rate-of-change delta transformations, and additive rank neutralization
    structure without double outer wrapping.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    try:
        ast = parse_fast_expr(expr)
        inner_ast = unwrap_outer_groups(ast)

        if use_delta:
            inner_ast = apply_delta_to_ast_fields(inner_ast, delta_window=delta_window)

        smoothed_ast = smooth_returns_in_ast(
            inner_ast, smooth_op=smooth_op, window=window
        )
        smoothed_ast = smooth_inner_ast_fields(
            smoothed_ast,
            window=window,
            convert_mult_to_add=convert_mult_to_add,
            smooth_op=smooth_op,
        )
        smoothed_ast = transform_multiply_rank_normalization(smoothed_ast, group=group)
        smoothed_expr = smoothed_ast.to_expr()

        candidates_to_try: list[str] = []

        if "subtract(" in smoothed_expr or "-" in smoothed_expr:
            ratio_smoothed = convert_subtractions_to_financial_ratios(
                smoothed_expr, catalog=cat
            )
            candidates_to_try.extend(
                [
                    f"{smooth_op}(group_neutralize(group_rank({ratio_smoothed}, {group}), {group}), {window})",
                    f"group_neutralize(group_rank({ratio_smoothed}, {group}), {group})",
                    f"group_neutralize({ratio_smoothed}, {group})",
                ]
            )

        if _is_rank_wrapped(smoothed_ast):
            candidates_to_try.extend(
                [
                    f"{smooth_op}(group_neutralize({smoothed_expr}, {group}), {window})",
                    f"group_neutralize({smoothed_expr}, {group})",
                ]
            )
        else:
            candidates_to_try.extend(
                [
                    f"{smooth_op}(group_neutralize(group_rank({smoothed_expr}, {group}), {group}), {window})",
                    f"group_neutralize(group_rank({smoothed_expr}, {group}), {group})",
                    f"group_neutralize({smoothed_expr}, {group})",
                ]
            )

        candidates_to_try.append(smoothed_expr)

        for cand in candidates_to_try:
            cand_clean = remove_duplicate_outer_neutralization(cand, catalog=cat)
            val = compiler.validate(cand_clean)
            if val.valid:
                return val.normalized_expression

        return expr
    except Exception:
        return expr


def convert_subtractions_to_financial_ratios(
    expr: str, catalog: BrainCatalog | None = None
) -> str:
    """Convert raw accounting/financial variable subtractions into normalized financial ratios.

    E.g. convert nested subtractions of unscaled accounting dollar variables (such as sales,
    assets, operating_income, ebitda, working_capital, max_net_income_guidance) into
    normalized financial ratios (such as divide(operating_income, abs(assets)),
    divide(reverse(operating_income), abs(reverse(assets))), divide(sales, abs(assets)), etc.).
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    try:
        from brain_research.application.context_compiler import parse_fast_expr

        ast = parse_fast_expr(expr)
        core_ast = unwrap_outer_groups(ast)
        core_expr = core_ast.to_expr()

        if "subtract(" not in core_expr and "-" not in core_expr:
            return expr

        def _extract_field_names(node: ASTNode) -> list[str]:
            fields = []
            if node.kind == "field" and node.value:
                fields.append(node.value)
            for c in getattr(node, "children", []) or getattr(node, "args", []) or []:
                fields.extend(_extract_field_names(c))
            return list(dict.fromkeys(fields))

        ref_fields = _extract_field_names(core_ast)
        if not ref_fields:
            return expr

        denom_candidates = [
            "assets",
            "total_assets",
            "market_cap",
            "cap",
            "sales",
            "working_capital",
            "equity",
        ]
        denom_field = None
        for df in denom_candidates:
            if df in ref_fields:
                denom_field = df
                break
        if not denom_field:
            denom_field = ref_fields[-1]

        num_candidates = [
            "sales_estimate_average",
            "sales_estimate_count_2",
            "operating_income",
            "ebitda",
            "net_income",
            "max_net_income_guidance",
            "sales",
            "working_capital",
        ]
        num_field = None
        for nf in num_candidates:
            if nf in ref_fields and nf != denom_field:
                num_field = nf
                break
        if not num_field:
            remaining = [f for f in ref_fields if f != denom_field]
            num_field = remaining[0] if remaining else ref_fields[0]

        has_reverse = "reverse(" in core_expr

        num_str = f"reverse({num_field})" if has_reverse else num_field
        denom_str = f"reverse({denom_field})" if has_reverse else denom_field

        ratio_options = [
            f"divide({num_str}, max(abs({denom_str}), 0.001))",
            f"divide({num_field}, max(abs({denom_field}), 0.001))",
        ]

        for ratio_expr in ratio_options:
            val_ratio = compiler.validate(ratio_expr)
            if val_ratio.valid:
                return val_ratio.normalized_expression

        return expr
    except Exception:
        return expr


def normalize_financial_ratio_expression(
    expr: str,
    catalog: BrainCatalog | None = None,
    smooth_op: str = "ts_decay_linear",
    decay: int = 4,
    group: str = "subindustry",
) -> str:
    """Convert unscaled dollar subtractions into financial ratio and wrap with time-series decay
    and group rank neutralization structure without double outer wrapping:
    ts_decay_linear(group_neutralize(group_rank(ratio_expr, group), group), decay)
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    try:
        from brain_research.application.context_compiler import parse_fast_expr

        ast = parse_fast_expr(expr)
        core_expr = unwrap_outer_groups(ast).to_expr()
    except Exception:
        core_expr = expr

    try:
        ratio_expr = convert_subtractions_to_financial_ratios(core_expr, catalog=cat)
        wrapped = f"{smooth_op}(group_neutralize(group_rank({ratio_expr}, {group}), {group}), {decay})"
        val = compiler.validate(wrapped)
        if val.valid:
            return val.normalized_expression

        fallback = f"group_neutralize(group_rank({ratio_expr}, {group}), {group})"
        val_fb = compiler.validate(fallback)
        if val_fb.valid:
            return val_fb.normalized_expression

        return ratio_expr
    except Exception:
        return expr


def remediate_raw_fundamental_fields(
    expr: str, catalog: BrainCatalog | None = None
) -> str:
    """Transform unscaled raw dollar fundamental fields into size-neutral financial ratios or growth rates."""
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)

    raw_dollar_fields = [
        "sales_estimate_average",
        "sales_estimate_count_2",
        "sales",
        "est_sales",
        "revenue",
        "operating_income",
        "ebitda",
        "net_income",
        "working_capital",
    ]

    try:
        ast = parse_fast_expr(expr)
    except Exception:
        return expr

    scale_fields = {"market_cap", "cap", "assets", "total_assets", "equity"}

    denom_fields: set[str] = set()

    def _find_denominators(node: ASTNode) -> None:
        val = node.value or node.name
        children = getattr(node, "children", []) or getattr(node, "args", []) or []
        if (
            (node.kind in ("function", "operator") or node.node_type == "operator")
            and val == "divide"
            and len(children) == 2
        ):
            denom_ast = children[1]

            def _get_fields(n: ASTNode) -> list[str]:
                f_list = []
                if n.kind == "field" and n.value:
                    f_list.append(n.value)
                for c in getattr(n, "children", []) or getattr(n, "args", []) or []:
                    f_list.extend(_get_fields(c))
                return f_list

            denom_fields.update(_get_fields(denom_ast))
        for c in children:
            _find_denominators(c)

    _find_denominators(ast)
    if denom_fields & scale_fields:
        return expr

    denom_field = (
        "market_cap"
        if "market_cap" in cat.field_names
        else ("assets" if "assets" in cat.field_names else "cap")
    )

    def _replace_raw_field(node: ASTNode, wrap_fn: str) -> ASTNode:
        val = node.value or node.name
        children = getattr(node, "children", []) or getattr(node, "args", []) or []
        if node.kind == "field" and val in raw_dollar_fields:
            field_node = ASTNode(kind="field", value=val)
            denom_node = ASTNode(kind="field", value=denom_field)
            abs_node = ASTNode(kind="function", value="abs", children=[denom_node])
            const_node = ASTNode(kind="number", value="0.0001")
            bound_node = ASTNode(
                kind="function", value=wrap_fn, children=[abs_node, const_node]
            )
            return ASTNode(
                kind="function", value="divide", children=[field_node, bound_node]
            )
        new_children = [_replace_raw_field(c, wrap_fn) for c in children]
        return ASTNode(kind=node.kind, value=val, children=new_children)

    try:
        for fn in ("max", "add"):
            try:
                new_ast = _replace_raw_field(ast, fn)
                res = new_ast.to_expr()
                v = compiler.validate(res)
                if v.valid:
                    return v.normalized_expression
            except Exception:
                continue
        return expr
    except Exception:
        return expr


def remediate_sentiment_buzz_fields(
    expr: str, catalog: BrainCatalog | None = None
) -> str:
    """Apply zero-centering denoising and semantic polarity correction to sentiment buzz fields (snt_buzz_bfl)."""
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)

    if "snt_buzz_bfl" not in expr:
        return expr

    try:
        ast = parse_fast_expr(expr)
    except Exception:
        return expr

    def _transform_buzz_ast(node: ASTNode) -> ASTNode:
        val = node.value or node.name
        children = getattr(node, "children", []) or getattr(node, "args", []) or []

        if (
            (node.kind in ("function", "operator") or node.node_type == "operator")
            and val == "add"
            and len(children) == 2
        ):
            left, right = children[0], children[1]
            left_str = left.to_expr()
            right_str = right.to_expr()
            if "snt_buzz_bfl" in right_str and "snt_buzz_bfl" not in left_str:
                return ASTNode(
                    kind="function",
                    value="subtract",
                    children=[_transform_buzz_ast(left), _transform_buzz_ast(right)],
                )
            if "snt_buzz_bfl" in left_str and "snt_buzz_bfl" not in right_str:
                return ASTNode(
                    kind="function",
                    value="subtract",
                    children=[_transform_buzz_ast(right), _transform_buzz_ast(left)],
                )

        if node.kind == "field" and val == "snt_buzz_bfl":
            buzz_field = ASTNode(kind="field", value="snt_buzz_bfl")
            one_const = ASTNode(kind="number", value="1.0")
            return ASTNode(
                kind="function", value="subtract", children=[buzz_field, one_const]
            )

        new_children = [_transform_buzz_ast(c) for c in children]
        return ASTNode(kind=node.kind, value=val, children=new_children)

    try:
        new_ast = _transform_buzz_ast(ast)
        res = new_ast.to_expr()
        v = compiler.validate(res)
        if v.valid:
            return v.normalized_expression
        return expr
    except Exception:
        return expr


def generate_near_miss_parameter_variants(
    expression: str,
    catalog: BrainCatalog | None = None,
    decays: Sequence[int] = (4, 6, 8, 10, 15),
    groups: Sequence[str] = ("subindustry", "industry"),
) -> list[str]:
    """Generate deterministic parameter grid sweep variants for high-performing / near-miss alphas
    to optimize turnover and fitness without altering core factor logic.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    val_orig = compiler.validate(expression)
    if not val_orig.valid:
        return []

    norm_orig = val_orig.normalized_expression
    variants: list[str] = []
    seen: set[str] = {norm_orig}
    lib = TransformationLibrary(cat)

    # 1. If expression already has outer or inner smoothing call, perform decay tuning sweep
    smooth_call = _find_smoothing_call(norm_orig)
    if smooth_call is not None:
        for d in decays:
            tuned = lib.apply_decay_tuning(norm_orig, d)
            v_tuned = compiler.validate(tuned)
            if v_tuned.valid and v_tuned.normalized_expression not in seen:
                seen.add(v_tuned.normalized_expression)
                variants.append(v_tuned.normalized_expression)

    # 2. Extract unwrapped core expression and apply standard group/decay wrappers
    try:
        ast = parse_fast_expr(norm_orig)
        core_expr = unwrap_outer_groups(ast).to_expr()
    except Exception:
        core_expr = norm_orig

    for group in groups:
        for d in decays:
            wrapped = f"ts_decay_linear(group_neutralize(group_rank({core_expr}, {group}), {group}), {d})"
            val_w = compiler.validate(wrapped)
            if val_w.valid and val_w.normalized_expression not in seen:
                seen.add(val_w.normalized_expression)
                variants.append(val_w.normalized_expression)

    # 3. Inner returns & high-frequency field smoothing for high Sharpe / high turnover signals
    try:
        ast = parse_fast_expr(norm_orig)
        inner_ast = unwrap_outer_groups(ast)
        for ret_w in (3, 5, 8, 10):
            smoothed_inner = smooth_returns_in_ast(
                inner_ast, smooth_op="ts_decay_linear", window=ret_w
            )
            smoothed_inner_expr = smoothed_inner.to_expr()
            if smoothed_inner_expr != core_expr:
                for group in groups:
                    for d in (4, 5, 6, 8, 10):
                        wrapped = f"ts_decay_linear(group_neutralize(group_rank({smoothed_inner_expr}, {group}), {group}), {d})"
                        val_w = compiler.validate(wrapped)
                        if val_w.valid and val_w.normalized_expression not in seen:
                            seen.add(val_w.normalized_expression)
                            variants.append(val_w.normalized_expression)
    except Exception:
        pass

    return variants
