"""Alpha Agent Facade coordinating Strategist reflection and Modeler refinement."""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any, Literal, Protocol, Sequence

from brain_research.agents.alpha import (
    AlphaModeler,
    AlphaStrategist,
    _curate_grouping_fields,
    _resolve_thematic_fields,
)
from brain_research.agents.alpha.utils import EXTENDED_DATASET_FIELDS
from brain_research.application.generation import (
    FUNDAMENTAL_TAXONOMY,
    CrossDatasetPairingEngine,
    GenerationResult,
    generate_technical_drivers,
    synthesize_remediation_directives,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateExperiment,
    CandidateSimulation,
    ExperimentPlan,
    ResearchHypothesis,
    ResearchPacket,
    SynthesisReflectionDecision,
)
from brain_research.domain.transformations import (
    apply_metric_remediation,
)

logger = logging.getLogger(__name__)


def _safe_candidate_id(
    base_id: str | None = None,
    action: str = "cand",
    extra: str = "",
    max_len: int = 48,
) -> str:
    """Generate a safe bounded candidate ID."""
    clean_root = "cand"
    if base_id:
        clean_root = re.split(
            r"-(?:jump|plan|opt|rob|cross|cr\d+|refine|smut|inv|mut)", base_id
        )[0][:12]
        clean_root = re.sub(r"[^a-zA-Z0-9_]", "", clean_root) or "cand"
    seed_str = f"{base_id}_{action}_{extra}"
    entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
    action_tag = action[:6]
    candidate_id = f"{clean_root}-{action_tag}-{entropy_hash}"
    if len(candidate_id) > max_len:
        candidate_id = candidate_id[:max_len]
    return candidate_id


class AlphaGenerationPort(Protocol):
    """Protocol decoupling candidate generation implementations."""

    def generate(
        self,
        packet: ResearchPacket,
        *,
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: Any | None = None,
        prior_experiments: Sequence[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: Sequence[dict[str, Any]] | None = None,
        memory: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        **kwargs: Any,
    ) -> GenerationResult: ...


def generate_taxonomy_expressions(
    catalog: BrainCatalog | None = None,
    expressions: list[str] | None = None,
    paired_expressions: list[str] | None = None,
    *,
    paired: list[str] | None = None,
    call_pairing_engine: bool = False,
    include_paired: bool = False,
) -> list[str]:
    """Return explicit taxonomy candidates; fail closed by default.

    Does not call CrossDatasetPairingEngine by default.
    Applies explicit catalog validation when a catalog is provided.
    """
    if isinstance(catalog, (list, tuple, set)):
        if expressions is None:
            expressions = list(catalog)
        catalog = None

    effective_paired = paired_expressions or paired or []
    candidates = list(dict.fromkeys((expressions or []) + effective_paired))

    if (call_pairing_engine or include_paired) and catalog is not None:
        engine_paired = CrossDatasetPairingEngine.generate_paired_expressions(
            catalog=catalog
        )
        for p in engine_paired:
            if p not in candidates:
                candidates.append(p)

    if not candidates:
        return []
    if catalog is None:
        return candidates
    compiler = ExpressionCompiler(catalog)
    return [expr for expr in candidates if compiler.validate(expr).valid]


class AlphaAgent:
    """Unified Alpha Research Agent coordinating Strategist reflection and Modeler refinement."""

    def __init__(
        self,
        generator: AlphaGenerationPort | None = None,
        *,
        catalog: BrainCatalog | None = None,
        client: Any | None = None,
    ) -> None:
        self.generator = generator
        self.catalog = catalog or (
            generator.compiler.catalog
            if generator and hasattr(generator, "compiler") and generator.compiler
            else default_catalog()
        )
        self.compiler = ExpressionCompiler(self.catalog)
        self.client = client or (
            getattr(generator, "client", None) if generator is not None else None
        )

        self.strategist = AlphaStrategist(
            catalog=self.catalog, client=self.client, generator=self.generator
        )
        self.modeler = AlphaModeler(
            catalog=self.catalog, client=self.client, generator=self.generator
        )

    def generate(
        self,
        packet: ResearchPacket,
        *,
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: Any | None = None,
        prior_experiments: Sequence[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: Sequence[dict[str, Any]] | None = None,
        memory: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        force_subspace: bool = False,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        if self.generator is None:
            from brain_research.application.generation import AlphaGenerator
            from brain_research.application.llm import OpenAICompatibleClient
            from brain_research.config import load_settings

            self.generator = AlphaGenerator(
                client=self.client or OpenAICompatibleClient(load_settings()),
                catalog=self.catalog,
            )

        if temperature is not None and hasattr(self.generator, "temperature"):
            try:
                self.generator.temperature = max(0.0, min(float(temperature), 2.0))
            except Exception:
                logger.debug("Suppressed exception in generate()", exc_info=True)
                pass

        negative_constraints: list[str] = []
        if excluded_expressions:
            negative_constraints.append(
                "CREATIVE FACTOR SYNTHESIS GUIDANCE:\n"
                "Focus on novel orthogonal factor synthesis and clear economic causation derived directly from the provided hypothesis and catalog metadata. "
                "Combine required economic intents across mapped fields dynamically."
            )
        if force_subspace:
            negative_constraints.append(
                "DIVERSITY EXPLORATION GUIDANCE:\n"
                "Prior results indicate that additional structural diversity is warranted. "
                "Explore the catalog freely and select structures based on the economic mechanism, "
                "observed diagnostics, and valid field/operator contracts; do not assume a preferred domain or operator family."
            )

        excluded_field_names: set[str] = set()
        catalog = self.compiler.catalog if self.compiler is not None else None
        known_field_names = (
            {f.name.lower() for f in catalog.fields} if catalog is not None else set()
        )

        if diagnostic_culprits:
            for culprit in diagnostic_culprits:
                tokens = re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", culprit)
                for t in tokens:
                    if known_field_names and t.lower() in known_field_names:
                        excluded_field_names.add(t)

        existing_excluded_fields = kwargs.get("excluded_field_names")
        if existing_excluded_fields:
            if isinstance(existing_excluded_fields, (list, tuple, set, frozenset)):
                excluded_field_names.update(existing_excluded_fields)
            elif isinstance(existing_excluded_fields, str):
                excluded_field_names.add(existing_excluded_fields)

        gen_kwargs = dict(kwargs)
        if negative_constraints:
            existing_neg = gen_kwargs.get("negative_constraints")
            if existing_neg:
                combined_neg = (
                    list(existing_neg)
                    if isinstance(existing_neg, list)
                    else [str(existing_neg)]
                )
                combined_neg.extend(negative_constraints)
                gen_kwargs["negative_constraints"] = combined_neg
            else:
                gen_kwargs["negative_constraints"] = "\n\n".join(negative_constraints)
        gen_kwargs["excluded_field_names"] = sorted(excluded_field_names)

        if reflection_directives:
            reflection_directives = synthesize_remediation_directives(
                reflection_directives
            )

        return self.generator.generate(
            packet,
            mode=mode,
            parent_candidate=parent_candidate,
            prior_experiments=prior_experiments,
            cartography=cartography,
            known_correlations=known_correlations,
            memory=memory,
            excluded_expressions=excluded_expressions,
            temperature=temperature,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            **gen_kwargs,
        )

    def reflect_and_decide_strategy(
        self,
        candidate: AlphaCandidate | dict[str, Any] | None = None,
        *,
        candidate_batch: Sequence[AlphaCandidate | dict[str, Any]] | None = None,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        simulation_batch: Sequence[CandidateSimulation | dict[str, Any]] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        hypotheses: Sequence[ResearchHypothesis | dict[str, Any]] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        catalog: BrainCatalog | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        temperature: float = 0.5,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
        findings: Sequence[Any] | None = None,
    ) -> SynthesisReflectionDecision:
        return self.strategist.reflect_and_decide_strategy(
            candidate=candidate,
            candidate_batch=candidate_batch,
            simulation=simulation,
            simulation_batch=simulation_batch,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            experiments=experiments,
            hypothesis=hypothesis,
            hypotheses=hypotheses,
            packet=packet,
            policy=policy,
            catalog=catalog or self.catalog,
            negative_memory_prior_variants=negative_memory_prior_variants,
            temperature=temperature,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
            findings=findings,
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
        return self.modeler._build_refinement_prompt(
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
        mode: str = "refine",
        limit: int = 4,
        temperature: float = 0.6,
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        max_repair_attempts: int = 2,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        return self.modeler.refine_candidate_with_llm(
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
            mode=mode,
            limit=limit,
            temperature=temperature,
            generation_depth=generation_depth,
            max_depth=max_depth,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            max_repair_attempts=max_repair_attempts,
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
        limit: int = 4,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        return self.modeler.refine_with_strategic_directive(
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


__all__ = [
    "AlphaAgent",
    "AlphaGenerationPort",
    "EXTENDED_DATASET_FIELDS",
    "FUNDAMENTAL_TAXONOMY",
    "_curate_grouping_fields",
    "_resolve_thematic_fields",
    "_safe_candidate_id",
    "apply_metric_remediation",
    "generate_taxonomy_expressions",
    "generate_technical_drivers",
]
