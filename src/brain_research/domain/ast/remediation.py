"""Quantitative metric remediation, SubUniverse stabilization, and ratio normalization transforms."""

from __future__ import annotations

import logging
import re
from typing import Sequence

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.ast.genetic import (
    ast_crossover,
    ast_node_replacement,
    ast_operator_perturbation,
    ast_subtree_mutation,
    exploration_jump,
)
from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import (
    _detect_group_call,
    _detect_top_smoothing_call,
    _find_call,
    _find_smoothing_call,
    _format_group_op,
    _format_smoothing,
    parse_fast_expr,
)
from brain_research.domain.ast.sanitizers import (
    remove_duplicate_outer_neutralization,
    unwrap_outer_groups,
)
from brain_research.domain.ast.stabilizers import (
    KNOWN_GROUP_FIELDS,
    _is_rank_wrapped,
    smooth_inner_ast_fields,
)
from brain_research.domain.models import StrictModel

logger = logging.getLogger(__name__)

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
