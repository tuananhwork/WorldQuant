"""Alpha generation capability boundary."""

from __future__ import annotations

from typing import Any, Protocol

from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentPlan,
    ResearchPacket,
)


class AlphaGenerationPort(Protocol):
    """Minimal typed port exposed to the Alpha Agent."""

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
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

    def generate(
        self,
        packet: ResearchPacket,
        *,
        prior_experiments: list[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
    ) -> GenerationResult:
        return self.generator.generate(
            packet,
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
        validation = self.compiler.validate(plan.proposed_expression)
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

    def mutate_expression(
        self,
        expression: str,
        *,
        rejection_reasons: list[str] | None = None,
        limit: int = 3,
    ) -> list[str]:
        """Generate candidate expression strings tailored to evaluation failure
        modes."""

        if self.compiler is not None:
            val = self.compiler.validate(expression)
            if not val.valid:
                return []
            expression = val.normalized_expression

        rejection_reasons = rejection_reasons or []
        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        reason_upper = reason.upper()
        expr_pool: list[str] = []

        has_turnover = "HIGH_TURNOVER" in reason_upper or "TURNOVER" in reason_upper
        has_fitness = "LOW_FITNESS" in reason_upper or "LOW_SHARPE" in reason_upper
        has_weight = (
            "CONCENTRATED_WEIGHT" in reason_upper or "SUB_UNIVERSE" in reason_upper
        )

        # 1. Combined failure: both HIGH_TURNOVER and LOW_FITNESS
        if has_turnover and has_fitness:
            expr_pool.extend(
                [
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10)",
                    f"ts_decay_linear(multiply(group_rank({expression}, "
                    f"subindustry), ts_rank(volume, 10)), 15)",
                    f"ts_decay_linear(divide({expression}, "
                    f"ts_std_dev(returns, 20)), 10)",
                    f"ts_decay_linear(group_neutralize(divide({expression}, "
                    f"ts_std_dev(returns, 20)), subindustry), 15)",
                    f"ts_decay_linear(divide({expression}, vwap), 20)",
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 20)), 20)",
                    f"ts_mean(multiply(rank({expression}), ts_rank(volume, 10)), 20)",
                ]
            )

        # 2. Targeted mutations for excessive turnover (HIGH_TURNOVER)
        elif has_turnover:
            expr_pool.extend(
                [
                    f"ts_decay_linear({expression}, 10)",
                    f"ts_decay_linear({expression}, 20)",
                    f"ts_decay_linear(rank({expression}), 10)",
                    f"ts_mean({expression}, 10)",
                    f"ts_mean({expression}, 20)",
                    f"rank(ts_decay_linear({expression}, 10))",
                    f"ts_decay_linear(group_neutralize({expression}, subindustry), 15)",
                    f"ts_decay_linear({expression}, 5)",
                ]
            )

        # 3. Targeted mutations for weak signal / low Sharpe (LOW_FITNESS)
        elif has_fitness:
            expr_pool.extend(
                [
                    f"ts_decay_linear(multiply(rank({expression}), "
                    f"ts_rank(volume, 10)), 10)",
                    f"multiply(rank({expression}), ts_rank(volume, 10))",
                    f"ts_decay_linear(divide({expression}, "
                    f"ts_std_dev(returns, 20)), 15)",
                    f"divide({expression}, ts_std_dev(returns, 20))",
                    f"group_neutralize(divide({expression}, "
                    f"ts_std_dev(returns, 20)), subindustry)",
                    f"multiply(group_rank({expression}, subindustry), "
                    f"ts_rank(volume, 20))",
                    f"divide({expression}, vwap)",
                    f"group_rank({expression}, subindustry)",
                    f"ts_rank({expression}, 22)",
                    f"rank({expression})",
                ]
            )

        # 4. Targeted mutations for concentrated risk / sub-universe spread
        elif has_weight:
            expr_pool.extend(
                [
                    f"group_rank({expression}, subindustry)",
                    f"group_zscore({expression}, subindustry)",
                    f"group_neutralize(rank({expression}), subindustry)",
                    f"ts_decay_linear(group_neutralize({expression}, subindustry), 10)",
                ]
            )

        # 5. Standard robust transformations as fallbacks
        expr_pool.extend(
            [
                f"rank({expression})",
                f"zscore({expression})",
                f"abs({expression})",
                f"ts_mean({expression}, 10)",
                f"ts_decay_linear({expression}, 10)",
            ]
        )

        valid_exprs: list[str] = []
        seen: set[str] = set()

        for raw_expr in expr_pool:
            if len(valid_exprs) >= limit * 3:
                break
            if self.compiler is not None:
                val = self.compiler.validate(raw_expr)
                if not val.valid:
                    continue
                norm_expr = val.normalized_expression
            else:
                norm_expr = raw_expr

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
