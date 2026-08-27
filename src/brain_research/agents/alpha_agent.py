"""Alpha generation capability boundary."""

from __future__ import annotations

from typing import Protocol

from brain_research.application.generation import GenerationResult
from brain_research.domain.alpha import BrainCatalog, ExpressionCompiler
from brain_research.domain.models import AlphaCandidate, ResearchPacket


class AlphaGenerationPort(Protocol):
    """Minimal typed port exposed to the Alpha Agent."""

    def generate(self, packet: ResearchPacket) -> GenerationResult:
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

    def generate(self, packet: ResearchPacket) -> GenerationResult:
        return self.generator.generate(packet)

    def mutate(
        self,
        candidate: AlphaCandidate,
        *,
        rejection_reasons: list[str],
        limit: int = 3,
    ) -> list[AlphaCandidate]:
        """Create bounded, lineage-tracked variants after an evaluation failure."""

        if self.compiler is None or "mutation-v1" in candidate.lineage:
            return []
        expressions = (
            f"rank({candidate.expression})",
            f"zscore({candidate.expression})",
            f"abs({candidate.expression})",
        )
        reason = ",".join(sorted(set(rejection_reasons))) or "evaluation_failed"
        mutations: list[AlphaCandidate] = []
        seen: set[str] = set()
        for index, expression in enumerate(expressions[: max(1, min(limit, 3))], 1):
            validation = self.compiler.validate(expression)
            if not validation.valid:
                continue
            mutated = self.compiler.compile(
                candidate_id=f"{candidate.candidate_id}-mutation-{index}",
                expression=validation.normalized_expression,
                lineage=[
                    *candidate.lineage,
                    candidate.candidate_id,
                    "mutation-v1",
                    reason,
                ],
            )
            if mutated.fingerprint in seen:
                continue
            seen.add(mutated.fingerprint)
            mutations.append(mutated)
        return mutations
