"""Monte Carlo Tree Search (MCTS) mutation engine for AST expressions."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)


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

        score = 0.50

        # Penalize excessive depth or nested rank overload
        if val.operator_depth > 10 or val.rank_nesting_count > 3:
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

        # Step 3: Add smoothing filter, robust transform, or statistical operator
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
            for robust_cand in [
                f"winsorize({expr}, 3)",
                f"clip({expr}, -2.5, 2.5)",
                f"scale({expr})",
                f"signed_power({expr}, 2)",
            ]:
                c_val = self.compiler.validate(robust_cand)
                if c_val.valid and c_val.normalized_expression != expr:
                    candidates.append(c_val.normalized_expression)
            for ts_op in ["ts_zscore", "ts_rank", "ts_std_dev", "ts_skewness"]:
                c_ts = f"{ts_op}({expr}, 20)"
                c_val = self.compiler.validate(c_ts)
                if c_val.valid and c_val.normalized_expression != expr:
                    candidates.append(c_val.normalized_expression)

        # Step 4: Sector neutralization or group transforms
        if step == 4 or step == 0:
            if not any(
                g in expr
                for g in (
                    "group_neutralize",
                    "group_rank",
                    "group_scale",
                    "group_zscore",
                    "group_mean",
                )
            ):
                for grp in ["subindustry", "industry", "sector"]:
                    for grp_op in [
                        "group_neutralize",
                        "group_rank",
                        "group_zscore",
                        "group_scale",
                        "group_mean",
                    ]:
                        c = f"{grp_op}({expr}, {grp})"
                        c_val = self.compiler.validate(c)
                        if c_val.valid:
                            candidates.append(c_val.normalized_expression)

        return list(dict.fromkeys(candidates))

    def expand_node(
        self, expression_or_node: MCTSNode | str, step: int | None = None
    ) -> list[str]:
        """Generate candidate transformations for node expansion."""
        if isinstance(expression_or_node, MCTSNode):
            expr = expression_or_node.expression
            effective_step = expression_or_node.step + 1 if step is None else step
        else:
            expr = expression_or_node
            effective_step = 1 if step is None else step

        return self.generate_step_mutations(expr, effective_step)

    def select(self, root: MCTSNode) -> MCTSNode:
        """Select node to expand using UCB1."""
        node = root
        while node.children:
            node = max(node.children, key=lambda n: n.ucb1())
        return node

    def backpropagate(self, node: MCTSNode | None, value: float) -> None:
        """Backpropagate rollout value to root."""
        curr = node
        while curr is not None:
            curr.visits += 1
            curr.value_sum += value
            curr = curr.parent

    def mutate(
        self,
        expression: str,
        depth: int = 3,
        iterations: int = 25,
        random_seed: int = 0,
    ) -> str:
        """Execute MCTS search from root expression for specified depth and iterations."""
        val = self.compiler.validate(expression)
        if not val.valid:
            return expression
        root_expr = val.normalized_expression

        root = MCTSNode(expression=root_expr, step=0)
        rng = random.Random(random_seed)

        for _ in range(iterations):
            leaf = self.select(root)

            if leaf.step >= depth:
                value = self.evaluate_value(leaf.expression)
                self.backpropagate(leaf, value)
                continue

            mutations = self.expand_node(leaf)
            if not mutations:
                value = self.evaluate_value(leaf.expression)
                self.backpropagate(leaf, value)
                continue

            rng.shuffle(mutations)
            for m in mutations[:5]:
                child = MCTSNode(
                    expression=m,
                    parent=leaf,
                    step=leaf.step + 1,
                    action=f"step_{leaf.step + 1}",
                )
                leaf.children.append(child)

            chosen_child = leaf.children[0] if leaf.children else leaf
            value = self.evaluate_value(chosen_child.expression)
            self.backpropagate(chosen_child, value)

        # Return best child based on visit count
        if not root.children:
            return root_expr

        best_child = max(root.children, key=lambda n: n.visits)
        return best_child.expression
