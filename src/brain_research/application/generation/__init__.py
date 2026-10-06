"""Alpha generation package coordinating prompt compilation, catalog resolution, and AST compilation."""

from __future__ import annotations

from brain_research.application.generation.fallbacks import (
    _catalog_fallback_expressions,
    _select_diverse_expressions,
)
from brain_research.application.generation.feedback import (
    EVENT_TYPE_BACKFILL_DIRECTIVE,
    LOOKBACK_POSITIVE_DIRECTIVE,
    _build_cartography_feedback,
    _build_correlation_feedback,
    _build_prior_feedback,
    _extract_experiment_details,
    _format_compact_experiment_feedback,
    abstract_diagnostic_culprit,
    build_remediation_feedback,
    lint_prompt_compliance,
    lint_prompt_text,
    synthesize_remediation_directives,
)
from brain_research.application.generation.formatting import (
    CORE_PROMPT_FIELDS,
    StructuralFieldSlots,
    _format_arity_range,
    _format_arity_signature,
    _format_prompt_fields,
    _format_prompt_operators,
    _get_dynamic_prompt_fields,
    _legacy_select_prompt_fields,
    _resolve_catalog_fields,
    _select_prompt_fields,
    format_structural_slots_for_prompt,
    organize_structural_field_slots,
)
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.mcts import (
    MCTSMutationEngine,
    MCTSNode,
    generate_genetic_variants,
    run_multi_generation_evolution_cycle,
)
from brain_research.application.generation.models import (
    CatalogContextUnsupportedError,
    CompatibleFieldList,
    GeneratedAlphaBatch,
    GenerationResult,
    GenerationScopeUnsupportedError,
)
from brain_research.application.generation.taxonomy import (
    ABSTRACT_MATH_PRIMITIVES,
    DATASET_SAMPLING_WEIGHTS,
    EXPLORATION_DIVERSITY_GUIDANCE,
    FIELD_MAPPINGS,
    FUNDAMENTAL_TAXONOMY,
    OPERATOR_FAMILIES,
    CrossDatasetPairingEngine,
    estimate_turnover_risk,
    generate_taxonomy_expressions,
    generate_technical_drivers,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_contracts import ExpressionFeasibilityGate
from brain_research.domain.memory import RelevantMemoryItem

__all__ = [
    "ABSTRACT_MATH_PRIMITIVES",
    "AlphaGenerator",
    "CatalogContextUnsupportedError",
    "CompatibleFieldList",
    "CORE_PROMPT_FIELDS",
    "StructuralFieldSlots",
    "format_structural_slots_for_prompt",
    "organize_structural_field_slots",
    "CrossDatasetPairingEngine",
    "DATASET_SAMPLING_WEIGHTS",
    "EVENT_TYPE_BACKFILL_DIRECTIVE",
    "EXPLORATION_DIVERSITY_GUIDANCE",
    "ExpressionFeasibilityGate",
    "FIELD_MAPPINGS",
    "FUNDAMENTAL_TAXONOMY",
    "GeneratedAlphaBatch",
    "GenerationResult",
    "GenerationScopeUnsupportedError",
    "LOOKBACK_POSITIVE_DIRECTIVE",
    "MCTSMutationEngine",
    "MCTSNode",
    "OPERATOR_FAMILIES",
    "OpenAICompatibleClient",
    "RelevantMemoryItem",
    "_build_cartography_feedback",
    "_build_correlation_feedback",
    "_build_prior_feedback",
    "_catalog_fallback_expressions",
    "_extract_experiment_details",
    "_format_arity_range",
    "_format_arity_signature",
    "_format_compact_experiment_feedback",
    "_format_prompt_fields",
    "_format_prompt_operators",
    "_get_dynamic_prompt_fields",
    "_legacy_select_prompt_fields",
    "_resolve_catalog_fields",
    "_select_diverse_expressions",
    "_select_prompt_fields",
    "abstract_diagnostic_culprit",
    "build_remediation_feedback",
    "estimate_turnover_risk",
    "generate_genetic_variants",
    "generate_taxonomy_expressions",
    "generate_technical_drivers",
    "lint_prompt_compliance",
    "lint_prompt_text",
    "run_multi_generation_evolution_cycle",
    "synthesize_remediation_directives",
]
