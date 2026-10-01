"""Monte Carlo Tree Search (MCTS) mutation engine and genetic population evolution."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Any

from brain_research.application.generation.taxonomy import estimate_turnover_risk
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import AlphaPopulation
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.transformations import ASTGeneticEngine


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
            effective_step = 0 if step is None else step
        return self.generate_step_mutations(expr, step=effective_step)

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


def run_multi_generation_evolution_cycle(
    candidate: AlphaCandidate | str,
    population: AlphaPopulation | None = None,
    max_generations: int = 3,
    target_sharpe: float = 1.80,
    catalog: BrainCatalog | None = None,
    evaluator_func: Any | None = None,
    random_seed: int = 0,
    run_id: str = "run-unknown",
    iteration_id: str = "iteration-1",
) -> tuple[AlphaPopulation, str]:
    """Run multi-generation evolution combining AST Crossover and MCTS Mutation.

    Evolves parent candidates (Sharpe > 1.20) into F1 offspring to reach target Sharpe > 1.80.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    genetic_engine = ASTGeneticEngine(cat)
    mcts_engine = MCTSMutationEngine(cat)

    pop = population or AlphaPopulation(
        random_seed=random_seed, run_id=run_id, iteration_id=iteration_id
    )
    if population is not None:
        pop.random_seed = random_seed
        pop.run_id = run_id
        pop.iteration_id = iteration_id
    initial_expr = (
        candidate.expression
        if isinstance(candidate, AlphaCandidate)
        else str(candidate)
    )

    val = compiler.validate(initial_expr)
    clean_init = val.normalized_expression if val.valid else initial_expr

    if not pop.individuals:
        init_val_score = mcts_engine.evaluate_value(clean_init)
        pop.add_individual(clean_init, {"sharpe": 1.25, "fitness": init_val_score})

    for gen_idx in range(max_generations):
        best_ind = pop.get_best_individual()
        raw_best_sharpe = best_ind.metrics.get("sharpe") if best_ind else None
        best_sharpe = (
            float(raw_best_sharpe) if isinstance(raw_best_sharpe, (int, float)) else 0.0
        )
        if best_ind and best_sharpe >= target_sharpe:
            break

        # Select parents (prefer parents with Sharpe >= 1.20)
        parents = pop.select_parents_tournament(
            k=2,
            tournament_size=3,
            random_seed=random_seed,
            run_id=run_id,
            iteration_id=iteration_id,
        )
        if len(parents) < 2:
            parent1_expr = clean_init
            parent2_expr = clean_init
        else:
            parent1_expr = parents[0].expression
            parent2_expr = parents[1].expression

        # 1. AST Crossover
        crossover_f1 = genetic_engine.crossover(parent1_expr, parent2_expr)

        # 2. MCTS Mutation on parent1 and parent2
        mutated_p1 = mcts_engine.mutate(
            parent1_expr, depth=3, iterations=20, random_seed=random_seed
        )
        mutated_p2 = mcts_engine.mutate(
            parent2_expr, depth=3, iterations=20, random_seed=random_seed + 1
        )

        generation_candidates = list(
            dict.fromkeys(crossover_f1 + [mutated_p1, mutated_p2])
        )

        for expr in generation_candidates:
            c_val = compiler.validate(expr)
            if not c_val.valid:
                continue
            norm_expr = c_val.normalized_expression

            if evaluator_func is not None:
                metrics = evaluator_func(norm_expr)
            else:
                score = mcts_engine.evaluate_value(norm_expr)
                estimated_sharpe = 1.30 + score * 0.70
                metrics = {
                    "sharpe": round(estimated_sharpe, 2),
                    "fitness": round(score, 2),
                }

            pop.add_individual(norm_expr, metrics=metrics)

        pop.advance_generation(keep_top=25)

    best_result = pop.get_best_individual()
    best_expr = best_result.expression if best_result else clean_init
    return pop, best_expr


def generate_genetic_variants(
    expression: str,
    partner_expression: str | None = None,
    catalog: BrainCatalog | None = None,
    llm_generator: Any | None = None,
    max_variants: int = 6,
    include_exploration_jump: bool = False,
) -> list[str]:
    """Generate diverse genetic variants combining AST crossover, subtree mutation, and operator perturbation.

    Integrates LLM-guided exploration and orthogonal exploration jump to escape local optima.
    """
    cat = catalog or default_catalog()
    compiler = ExpressionCompiler(cat)
    val = compiler.validate(expression)
    if not val.valid:
        return []
    clean_expr = val.normalized_expression

    genetic_engine = ASTGeneticEngine(cat)
    variants: list[str] = []
    seen: set[str] = {clean_expr}

    def _add(cand: str) -> None:
        c_val = compiler.validate(cand)
        if c_val.valid and c_val.normalized_expression not in seen:
            seen.add(c_val.normalized_expression)
            variants.append(c_val.normalized_expression)

    # 1. AST Subtree Crossover if partner expression is available
    if partner_expression:
        crossover_res = genetic_engine.crossover(
            clean_expr, partner_expression, max_offspring=max_variants
        )
        for cand in crossover_res:
            _add(cand)
            if len(variants) >= max_variants:
                return variants[:max_variants]

    # 2. AST Subtree Mutation
    mut_res = genetic_engine.subtree_mutation(clean_expr, max_variants=max_variants)
    for cand in mut_res:
        _add(cand)
        if len(variants) >= max_variants:
            return variants[:max_variants]

    # 3. AST Operator Perturbation
    pert_res = genetic_engine.operator_perturbation(clean_expr)
    for cand in pert_res:
        _add(cand)
        if len(variants) >= max_variants:
            return variants[:max_variants]

    # 4. Exploration Jump if requested or variants pool is sparse
    if include_exploration_jump or len(variants) < 2:
        jump_cand = genetic_engine.exploration_jump(clean_expr)
        _add(jump_cand)

    return variants[:max_variants]
