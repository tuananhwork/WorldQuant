"""Transformation Library for AST-safe candidate mutation and metric-guided refinement.

Provides generic, samplable expression transformation strategies for local optimization.
"""

from __future__ import annotations

import re

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import StrictModel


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
        self, expression: str, second_factor: str = "ts_rank(volume, 5)"
    ) -> str:
        """Combine signal with a second factor using rank multiplication.

        e.g. group_neutralize(ts_decay_linear(X, d), subindustry)
        -> group_neutralize(ts_decay_linear(multiply(rank(X), rank(second_factor)), d), subindustry)
        """
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression

        pattern = r"group_neutralize(s*ts_decay_linear(s*(.*?)s*,s*(d+)s*)s*,s*(w+)s*)"
        match = re.search(pattern, expression)
        if match:
            core = match.group(1).strip()
            decay = match.group(2)
            group = match.group(3)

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

        pattern = r"ts_decay_linear(s*(.*?)s*,s*d+s*)"
        match = re.search(pattern, expression)
        if match:
            core = match.group(1)
            transformed = re.sub(
                pattern, f"ts_decay_linear({core}, {target_decay})", expression
            )
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"ts_decay_linear({expression}, {target_decay})"
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def apply_volume_weighting(self, expression: str, window: int = 5) -> str:
        """Multiply signal by time-series volume rank weighting."""
        pattern = r"group_neutralize(s*ts_decay_linear(s*(.*?)s*,s*(d+)s*)s*,s*(w+)s*)"
        match = re.search(pattern, expression)
        if match:
            core = match.group(1).strip()
            decay = match.group(2)
            group = match.group(3)
            transformed = f"group_neutralize(ts_decay_linear(multiply({core}, ts_rank(volume, {window})), {decay}), {group})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"group_neutralize(ts_decay_linear(multiply({expression}, ts_rank(volume, {window})), 5), subindustry)"
        v = self.compiler.validate(transformed)
        return v.normalized_expression if v.valid else expression

    def apply_volatility_normalization(self, expression: str, window: int = 20) -> str:
        """Divide signal by return volatility to stabilize risk exposure."""
        pattern = r"group_neutralize(s*ts_decay_linear(s*(.*?)s*,s*(d+)s*)s*,s*(w+)s*)"
        match = re.search(pattern, expression)
        if match:
            core = match.group(1).strip()
            decay = match.group(2)
            group = match.group(3)
            transformed = f"group_neutralize(ts_decay_linear(divide({core}, ts_std_dev(returns, {window})), {decay}), {group})"
            v = self.compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

        transformed = f"group_neutralize(ts_decay_linear(divide({expression}, ts_std_dev(returns, {window})), 5), subindustry)"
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
            curr_decay_match = re.search(r"ts_decay_linear([^,]+,s*(d+))", expression)
            curr_decay = int(curr_decay_match.group(1)) if curr_decay_match else 5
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
                curr_decay_match = re.search(
                    r"ts_decay_linear([^,]+,s*(d+))", expression
                )
                curr_decay = int(curr_decay_match.group(1)) if curr_decay_match else 8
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
