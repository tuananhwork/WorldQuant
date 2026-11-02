"""The Modeler: Translates strategic directives into concrete FASTEXPR expressions with AST self-repair."""

from __future__ import annotations

import logging
from typing import Any, Sequence

from brain_research.agents.alpha.modeler_prompt import (
    _RefinementPrompt,
)
from brain_research.agents.alpha.modeler_refinement_loop import _RefinementLoop
from brain_research.agents.alpha.modeler_strategic import _StrategicRefinement
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_research import ResearchHypothesis, ResearchPacket
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.refinement.prompts import (
    build_refinement_system_prompt,
)
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision

logger = logging.getLogger(__name__)


_TASK_MODE_STATEMENTS: dict[str, str] = {
    "refine": "Refine the candidate to resolve the observed failures.",
    "restructure": (
        "Restructure the candidate expression to resolve the diagnosed bottleneck while "
        "keeping the hypothesis mechanism."
    ),
    "exploration_jump": (
        "Exploration jump: the lineage has stagnated; integrate a complementary factor "
        "dimension available in the catalog into the core expression."
    ),
    "elite": (
        "Multi-turn refinement of a high-performing candidate: resolve the failing checks "
        "without diluting the signal that produces the observed performance."
    ),
}


class _LlmRefinement(_RefinementLoop):
    """Method-object form of `AlphaModeler.refine_candidate_with_llm`: locals become attributes, phases become methods."""

    def run(
        self,
        candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 6,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        self.target_candidate = candidate
        self.simulation = simulation
        self.evaluation = evaluation
        self.failed_checks = failed_checks
        self.rejection_reasons = rejection_reasons
        self.negative_memory_prior_variants = negative_memory_prior_variants
        self.hypothesis = hypothesis
        self.packet = packet
        self.policy = policy
        self.excluded_expressions = excluded_expressions
        self.limit = limit
        self.temperature = temperature
        self.max_repair_attempts = max_repair_attempts
        self.mode = mode
        self.generation_depth = generation_depth
        self.max_depth = max_depth
        self.prior_generation_batch_outcomes = prior_generation_batch_outcomes
        self.excluded_field_names = excluded_field_names
        self.reflection_directives = reflection_directives
        self.diagnostic_culprits = diagnostic_culprits
        self.quarantined_fields = quarantined_fields
        if self.owner.compiler is None:
            self.owner.compiler = ExpressionCompiler(default_catalog())
        self.compiler = self.owner.compiler

        self._resolve_candidate_context()

        early = self._resolve_client()
        if early is not None:
            return early

        self.sys_prompt, self.user_prompt = self.owner._build_refinement_prompt(
            candidate=self.target_candidate,
            simulation=self.simulation,
            evaluation=self.evaluation,
            failed_checks=self.failed_checks,
            rejection_reasons=self.rejection_reasons,
            negative_memory_prior_variants=self.negative_memory_prior_variants,
            hypothesis=self.hypothesis,
            packet=self.packet,
            policy=self.policy,
            mode=self.mode,
            generation_depth=self.generation_depth,
            max_depth=self.max_depth,
            prior_generation_batch_outcomes=self.prior_generation_batch_outcomes,
            excluded_field_names=self.excluded_field_names,
            reflection_directives=self.reflection_directives,
            diagnostic_culprits=self.diagnostic_culprits,
            quarantined_fields=self.quarantined_fields,
        )

        early = self._request_refinements()
        if early is not None:
            return early

        return self._refine_candidates()


class AlphaModeler:
    def __init__(
        self,
        *,
        catalog: BrainCatalog | None = None,
        client: OpenAICompatibleClient | None = None,
        generator: Any | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.client = client
        self.generator = generator

    @classmethod
    def _build_system_prompt(
        cls,
        policy: PolicyRequirements | None = None,
        task_mode: str = "refine",
    ) -> str:
        """Shared refinement system prompt plus a one-line task-mode statement."""
        return (
            f"{build_refinement_system_prompt(policy)}\n\n"
            f"TASK MODE: {_TASK_MODE_STATEMENTS.get(task_mode, _TASK_MODE_STATEMENTS['refine'])}"
        )

    def _build_refinement_prompt(
        self,
        candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> tuple[str, str]:
        return _RefinementPrompt(self).run(
            candidate=candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            mode=mode,
            generation_depth=generation_depth,
            max_depth=max_depth,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )

    def refine_candidate_with_llm(
        self,
        candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 6,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        return _LlmRefinement(self).run(
            candidate=candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            excluded_expressions=excluded_expressions,
            limit=limit,
            temperature=temperature,
            max_repair_attempts=max_repair_attempts,
            mode=mode,
            generation_depth=generation_depth,
            max_depth=max_depth,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )

    def refine_with_strategic_directive(
        self,
        decision: SynthesisReflectionDecision,
        target_candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 6,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        return _StrategicRefinement(self).run(
            decision=decision,
            target_candidate=target_candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            excluded_expressions=excluded_expressions,
            limit=limit,
            temperature=temperature,
            max_repair_attempts=max_repair_attempts,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )
