"""Deterministic parameter sweeps and candidate validation for post-evaluation remediation."""

from __future__ import annotations

import logging
import re
from typing import Sequence

from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.ast.node import ASTNode
from brain_research.domain.ast.parser import _find_smoothing_call, parse_fast_expr
from brain_research.domain.ast.sanitizers import unwrap_outer_groups

logger = logging.getLogger(__name__)


def retune_smoothing_decay(
    compiler: ExpressionCompiler, expression: str, target_decay: int
) -> str:
    """Tune time-series decay window parameter in ts_decay_linear, ts_mean, or ts_decay_exp_window.

    e.g. ts_decay_linear(expr, 10) -> ts_decay_linear(expr, target_decay)
    """
    val = compiler.validate(expression)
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
            transformed = f"{expression[:start_idx]}{replacement}{expression[end_idx:]}"
            v = compiler.validate(transformed)
            if v.valid:
                return v.normalized_expression

    # Do not invent a smoothing operator when the expression has no
    # catalog-supported temporal call to tune.
    return expression


class SubUniverseStabilizer:
    """Validates explicitly supplied sub-universe stabilization candidates (LLM-authored).

    Deterministic code never fabricates formulas: without candidates it returns no variants.
    """

    def __init__(self, catalog: BrainCatalog | None = None) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)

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

    # 1. If expression already has outer or inner smoothing call, perform decay tuning sweep
    smooth_call = _find_smoothing_call(norm_orig)
    if smooth_call is not None:
        for d in decays:
            tuned = retune_smoothing_decay(compiler, norm_orig, d)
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
        logger.debug(
            "Suppressed exception in generate_near_miss_parameter_variants()",
            exc_info=True,
        )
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
