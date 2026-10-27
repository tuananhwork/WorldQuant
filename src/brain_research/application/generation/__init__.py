"""Alpha generation package coordinating prompt compilation, catalog resolution, and AST compilation."""

from __future__ import annotations

from brain_research.application.generation.diversity import _select_diverse_expressions
from brain_research.application.generation.feedback import (
    _build_cartography_feedback,
    _build_correlation_feedback,
    _build_prior_feedback,
    abstract_diagnostic_culprit,
    build_remediation_feedback,
    lint_prompt_compliance,
    lint_prompt_text,
    synthesize_remediation_directives,
)
from brain_research.application.generation.feedback_compact import (
    EVENT_TYPE_BACKFILL_DIRECTIVE,
    LOOKBACK_POSITIVE_DIRECTIVE,
)
from brain_research.application.generation.feedback_prior import (
    _extract_experiment_details,
    _format_compact_experiment_feedback,
)
from brain_research.application.generation.formatting import (
    CORE_PROMPT_FIELDS,
    StructuralFieldSlots,
    _format_arity_range,
    _format_arity_signature,
    _format_prompt_fields,
    _format_prompt_operators,
    _get_dynamic_prompt_fields,
    _resolve_catalog_fields,
    _select_prompt_fields,
    format_structural_slots_for_prompt,
    organize_structural_field_slots,
)
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.models import (
    CatalogContextUnsupportedError,
    CompatibleFieldList,
    GeneratedAlphaBatch,
    GenerationRequest,
    GenerationResult,
    GenerationScopeUnsupportedError,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.memory_items import RelevantMemoryItem

__all__ = [
    "AlphaGenerator",
    "CatalogContextUnsupportedError",
    "CompatibleFieldList",
    "CORE_PROMPT_FIELDS",
    "GenerationRequest",
    "GenerationResult",
    "StructuralFieldSlots",
    "format_structural_slots_for_prompt",
    "organize_structural_field_slots",
    "EVENT_TYPE_BACKFILL_DIRECTIVE",
    "ExpressionFeasibilityGate",
    "GeneratedAlphaBatch",
    "GenerationResult",
    "GenerationScopeUnsupportedError",
    "LOOKBACK_POSITIVE_DIRECTIVE",
    "OpenAICompatibleClient",
    "RelevantMemoryItem",
    "_build_cartography_feedback",
    "_build_correlation_feedback",
    "_build_prior_feedback",
    "_extract_experiment_details",
    "_format_arity_range",
    "_format_arity_signature",
    "_format_compact_experiment_feedback",
    "_format_prompt_fields",
    "_format_prompt_operators",
    "_get_dynamic_prompt_fields",
    "_resolve_catalog_fields",
    "_select_diverse_expressions",
    "_select_prompt_fields",
    "abstract_diagnostic_culprit",
    "build_remediation_feedback",
    "lint_prompt_compliance",
    "lint_prompt_text",
    "synthesize_remediation_directives",
]
