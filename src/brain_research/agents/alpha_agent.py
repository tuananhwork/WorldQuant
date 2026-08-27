"""Alpha generation capability boundary."""

from __future__ import annotations

from typing import Protocol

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
    ) -> GenerationResult:
        return self.generator.generate(packet, prior_experiments=prior_experiments)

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

    def mutate(
        self,
        candidate: AlphaCandidate,
        *,
        rejection_reasons: list[str],
        limit: int = 3,
    ) -> list[AlphaCandidate]:
        """Create bounded variants tailored to evaluation failure modes."""

        if self.compiler is None or "mutation-v1" in candidate.lineage:
            return []

        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        reason_upper = reason.upper()
        expr_pool: list[str] = []

        # 1. Targeted mutations for excessive turnover
        if "HIGH_TURNOVER" in reason_upper or "TURNOVER" in reason_upper:
            expr_pool.extend(
                [
                    f"ts_decay_linear({candidate.expression}, 5)",
                    f"ts_decay_linear(rank({candidate.expression}), 10)",
                    f"ts_mean({candidate.expression}, 10)",
                    f"rank(ts_decay_linear({candidate.expression}, 8))",
                ]
            )

        # 2. Targeted mutations for concentrated risk / sub-universe spread
        elif "CONCENTRATED_WEIGHT" in reason_upper or "SUB_UNIVERSE" in reason_upper:
            expr_pool.extend(
                [
                    f"group_rank({candidate.expression}, subindustry)",
                    f"group_zscore({candidate.expression}, subindustry)",
                    f"group_neutralize(rank({candidate.expression}), subindustry)",
                ]
            )

        # 3. Targeted mutations for weak signal / low Sharpe
        elif "LOW_SHARPE" in reason_upper or "LOW_FITNESS" in reason_upper:
            expr_pool.extend(
                [
                    f"group_rank({candidate.expression}, subindustry)",
                    f"multiply(rank({candidate.expression}), rank(volume))",
                    f"ts_rank({candidate.expression}, 22)",
                    f"rank({candidate.expression})",
                ]
            )

        # 4. Standard robust transformations as fallbacks
        expr_pool.extend(
            [
                f"rank({candidate.expression})",
                f"zscore({candidate.expression})",
                f"abs({candidate.expression})",
                f"ts_mean({candidate.expression}, 5)",
            ]
        )

        mutations: list[AlphaCandidate] = []
        seen: set[str] = set()
        for _, expression in enumerate(expr_pool, 1):
            if len(mutations) >= max(1, min(limit, 3)):
                break
            validation = self.compiler.validate(expression)
            if not validation.valid:
                continue
            mutated = self.compiler.compile(
                candidate_id=f"{candidate.candidate_id}-mutation-{len(mutations) + 1}",
                expression=validation.normalized_expression,
                lineage=[
                    *candidate.lineage,
                    candidate.candidate_id,
                    "mutation-v1",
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
