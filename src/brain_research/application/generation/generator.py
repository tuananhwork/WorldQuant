"""Alpha Generation Service Module Flow Map:
[GenerationRequest / ResearchPacket + Cartography Fields]
                            │
                            ▼
           [Compile System Prompt & User Prompt]
           (100% Pure English, Zero Sample Alphas)
                            │
                            ▼
       AlphaGenerationTask.execute_with_reprompt()
       • ExpressionStabilizer.validate_and_diagnose()
       • Self-correction reprompt loop (NO AST mutation)
                            │
             ┌──────────────┴──────────────┐
             ▼                             ▼
    [Valid Expressions]           [0 Valid Expressions]
             │                             │
             ▼                             ▼
   (GenerationResult)         [FAIL-CLOSED: Empty Result]
"""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any, Literal, Sequence

from brain_research.application.context_compiler_compression import (
    extract_academic_math_context,
)
from brain_research.application.generation.generator_pass import (
    _GenerationPass,
)
from brain_research.application.generation.models import (
    GenerationRequest,
    GenerationResult,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import load_settings
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_research import ResearchPacket
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.generation import (
    AlphaGenerationInput,
    AlphaGenerationTask,
)

logger = logging.getLogger(__name__)


class AlphaGenerator:
    """Ask the LLM for ideas, then make the local compiler the source of truth."""

    def __init__(
        self,
        *,
        client: OpenAICompatibleClient,
        catalog: BrainCatalog,
        prompt_version: str = "alpha-generation-v2",
        max_candidates: int = 8,
        temperature: float = 0.6,
    ) -> None:
        self.client = client
        self.compiler = ExpressionCompiler(catalog)
        self.prompt_version = prompt_version
        self.max_candidates = max(1, min(max_candidates, 32))
        self.temperature = max(0.0, min(float(temperature), 2.0))

    def _build_parent_telemetry(
        self,
        parent_candidate: Any,
        policy: Any | None = None,
        mutation_targets: list[str] | None = None,
    ) -> str:
        """Build structured parent telemetry lines for exploitation mutation."""
        if not parent_candidate:
            return ""
        if isinstance(parent_candidate, dict):
            parent_id = str(
                parent_candidate.get("candidate_id")
                or parent_candidate.get("experiment_id")
                or "unknown"
            )
            parent_expr = str(
                parent_candidate.get("expression")
                or parent_candidate.get("alpha")
                or ""
            )
            metrics = parent_candidate.get("metrics") or {}
            parent_sharpe = float(metrics.get("sharpe", 0.0))
            parent_turnover = float(metrics.get("turnover", 0.0))
            parent_fitness = float(metrics.get("fitness", 0.0))
        else:
            cand = getattr(parent_candidate, "candidate", None) or parent_candidate
            parent_expr = str(getattr(cand, "expression", str(cand)))
            parent_id = str(
                getattr(
                    cand,
                    "candidate_id",
                    getattr(parent_candidate, "experiment_id", "unknown"),
                )
            )
            sim = getattr(parent_candidate, "simulation", None)
            metrics = (
                (getattr(sim, "metrics", {}) if sim else None)
                or getattr(parent_candidate, "metrics", {})
                or {}
            )
            parent_sharpe = float(metrics.get("sharpe", 0.0))
            parent_turnover = float(metrics.get("turnover", 0.0))
            parent_fitness = float(metrics.get("fitness", 0.0))

        targets = list(mutation_targets) if mutation_targets else []
        if not targets:
            max_to_thresh = resolve_policy_thresholds(policy).max_turnover
            if parent_turnover > max_to_thresh:
                targets.append("REDUCE_TURNOVER")
            targets.extend(
                ["OPTIMIZE_DECAY", "DEEPEN_NEUTRALIZATION", "OUTLIER_HANDLING"]
            )

        parent_fingerprint = (
            hashlib.sha256(
                re.sub(r"\s+", "", parent_expr.lower()).encode("utf-8")
            ).hexdigest()[:16]
            if parent_expr
            else "unknown"
        )
        parent_token_count = len(re.findall(r"[a-z_][a-z0-9_]*", parent_expr.lower()))
        parent_telemetry_lines = [
            "BAND 2 EXPLOITATION TELEMETRY (PARENT CANDIDATE LINEAGE):",
            "- Parent Lineage Target: Structural Topology",
            f"- Parent Alpha ID: {parent_id}",
            f"- Parent Structural Fingerprint: {parent_fingerprint}; token_count={parent_token_count}",
            f"- Performance Metrics: Sharpe={parent_sharpe:.2f}, Turnover={parent_turnover:.2f}, Fitness={parent_fitness:.2f}",
            f"- Targeted Mutation Goals: {', '.join(targets)}",
            "- Mutation Constraint: preserve the core economic mechanism without copying the exact formula syntax.",
        ]
        hurdle = resolve_policy_thresholds(policy).min_sharpe
        if parent_sharpe < hurdle:
            parent_telemetry_lines.append(
                f"- Parent Sharpe ({parent_sharpe:.2f}) is below the policy hurdle ({hurdle:.2f}) by {hurdle - parent_sharpe:.2f}."
            )
        return "\n".join(parent_telemetry_lines)

    def _system_prompt_inputs(
        self, packet: Any, policy: Any | None = None
    ) -> dict[str, Any]:
        """Typed fields that parameterize the single generation system prompt."""
        catalog = self.compiler.catalog
        return {
            "policy": PolicyRequirements.resolve(policy, load_settings()),
            "max_candidates": min(self.max_candidates, 16),
            "operator_categories": sorted(
                {op.category for op in catalog.operators if op.category}
            ),
            "field_categories": sorted(
                {
                    f.category.upper()
                    for f in catalog.fields
                    if f.category
                    and str(f.category).lower() not in ("unknown", "other", "")
                }
            ),
            "research_context": extract_academic_math_context(packet) or "",
        }

    def build_system_prompt(self, packet: Any, policy: Any | None = None) -> str:
        """Render the generation system prompt exactly as generate() will send it."""
        payload = AlphaGenerationInput(
            hypothesis_statement=str(getattr(packet, "hypothesis", "") or ""),
            **self._system_prompt_inputs(packet, policy),
        )
        return AlphaGenerationTask().build_system_prompt(payload)

    def generate(
        self,
        packet: ResearchPacket | GenerationRequest,
        *,
        mode: Literal["exploration", "exploitation"] | str = "exploration",
        parent_candidate: AlphaCandidate
        | CandidateExperiment
        | dict[str, Any]
        | None = None,
        mutation_targets: list[str] | None = None,
        ast_distance_constraints: tuple[float, float] | None = None,
        prior_experiments: Sequence[CandidateExperiment] | None = None,
        cartography: Any | None = None,
        known_correlations: list[dict[str, Any]] | list[Any] | Any | None = None,
        memory: Any | None = None,
        topic: str | None = None,
        regime: str | None = None,
        policy: Any | None = None,
        excluded_expressions: list[str] | None = None,
        temperature: float | None = None,
        reflection_directives: list[str] | None = None,
        diagnostic_culprits: list[str] | None = None,
        negative_constraints: str | list[str] | None = None,
        excluded_field_names: list[str] | set[str] | None = None,
        failure_context: Any | None = None,
        **kwargs: Any,
    ) -> GenerationResult:
        return _GenerationPass(self).run(
            packet,
            mode=mode,
            parent_candidate=parent_candidate,
            mutation_targets=mutation_targets,
            ast_distance_constraints=ast_distance_constraints,
            prior_experiments=prior_experiments,
            cartography=cartography,
            known_correlations=known_correlations,
            memory=memory,
            topic=topic,
            regime=regime,
            policy=policy,
            excluded_expressions=excluded_expressions,
            temperature=temperature,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            negative_constraints=negative_constraints,
            excluded_field_names=excluded_field_names,
            failure_context=failure_context,
            **kwargs,
        )
