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
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Literal, Sequence

from brain_research.application.ast_validator import (
    compute_rank_topology,
)
from brain_research.application.context_compiler import (
    build_abstract_operator_grammar_and_intuition,
    build_dynamic_exploration_guidance,
    build_objective_hierarchy,
    build_options_sparsity_safeguard_directive,
    check_options_coverage_sparsity,
    compress_research_evidence,
    extract_academic_math_context,
    extract_signal_structural_fingerprint,
    is_field_incompatible_with_short_horizon,
    is_short_horizon_context,
)
from brain_research.application.generation.fallbacks import (
    _catalog_fallback_expressions,
    _select_diverse_expressions,
)
from brain_research.application.generation.feedback import (
    _build_cartography_feedback,
    _build_correlation_feedback,
    _build_prior_feedback,
    analyze_field_cluster_exhaustion,
    build_field_exhaustion_feedback,
    build_remediation_feedback,
)
from brain_research.application.generation.formatting import (
    _format_prompt_fields,
    _format_prompt_operators,
    _resolve_catalog_fields,
    _select_prompt_fields,
)
from brain_research.application.generation.models import (
    CatalogContextUnsupportedError,
    CompatibleFieldList,
    GenerationRequest,
    GenerationResult,
    GenerationScopeUnsupportedError,
)
from brain_research.application.generation.taxonomy import (
    ABSTRACT_MATH_PRIMITIVES,
    EXPLORATION_DIVERSITY_GUIDANCE,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    normalize_pipeline_mode,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CanonicalHypothesisCard,
    ExpressionCoverage,
    ResearchPacket,
)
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
            max_to_thresh = (
                float(getattr(policy, "max_turnover", None) or 0.70) if policy else 0.70
            )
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
            "- Directed Mutation Directives: Formulate orthogonal structural parameter adjustments, multi-scale smoothing, or outlier demotion while strictly preserving the core economic mechanism without copying exact formula syntax.",
        ]
        if 0.80 <= parent_sharpe < 1.0:
            parent_telemetry_lines.append(
                "- Non-Linear Interaction & Structural Transformation Guidance: Candidate Sharpe is approaching the hurdle threshold. Experiment with non-linear scale transformations (such as ratio scaling or time-series standardization) or temporal smoothing to optimize Fitness while preserving core economic intuition."
            )
        return "\n".join(parent_telemetry_lines)

    def _build_system_prompt(
        self, packet: ResearchPacket, prompt_fields: list[str]
    ) -> str:
        cat_op_categories = sorted(
            {op.category for op in self.compiler.catalog.operators if op.category}
        )
        cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.compiler.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        catalog_meta_parts: list[str] = []
        if cat_op_categories:
            catalog_meta_parts.append(
                f"- Available Operator Categories: {', '.join(cat_op_categories)}"
            )
        if cat_field_categories:
            catalog_meta_parts.append(
                f"- Available Field Categories: {', '.join(cat_field_categories)}"
            )
        catalog_meta_section = "\n".join(catalog_meta_parts)
        if catalog_meta_section:
            catalog_meta_section = f"\n\nCATALOG METADATA:\n{catalog_meta_section}"

        objective_hierarchy_section = build_objective_hierarchy()
        math_context_section = extract_academic_math_context(packet)

        return (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema matching GeneratedAlphaBatch "
            "(keys: 'hypothesis' and 'expressions').\n"
            "Use only catalog-resolved fields and operators explicitly provided in the allowed lists.\n"
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds.\n\n"
            f"{catalog_meta_section}\n\n"
            f"{math_context_section}\n\n"
            f"{objective_hierarchy_section}\n\n"
            f"{ABSTRACT_MATH_PRIMITIVES}\n\n"
            f"{EXPLORATION_DIVERSITY_GUIDANCE}\n\n"
            "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:\n"
            f"- Return 1 to {self.max_candidates} valid, distinct FASTEXPR expressions.\n"
            "- AST Depth Limit: Maximum AST depth is 8. Construct mathematically cohesive expressions with appropriate depth matching the hypothesis mechanism.\n"
            "- Functional Formulation: Use explicit functional operators (multiply, divide, add, subtract) instead of infix operators (+, -, *, /) or comparisons (>, <).\n"
            "- Grouping Fields: Group operators (group_rank, group_neutralize) require a valid categorical field (subindustry, industry, sector).\n"
            "- Time-Series Operators: Lookback window must be an integer >= 1 matching data frequency.\n"
            "- Operator Arity & Signature Guard: Strictly respect catalog bounds for all multi-argument operators (verify required lookback horizons, conditional predicates, and valid group classification fields matching operator signatures).\n"
            "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division ratio must explicitly bound its denominator away from zero using dynamic scale metrics, cross-sectional normalization, or protective non-zero lower bounds. Bare unconstrained denominators violate preflight execution rules.\n"
            "- Dimensionless Consistency: Never mix dimensionless constants directly with raw dimensional matrix fields in add/subtract.\n"
            "- Homogeneous Metric Space: When combining multi-factor signals, ensure terms share a compatible normalized scale space (such as rank or z-score transforms).\n"
            "- SIMULATOR PORTFOLIO EXECUTION & POLARITY CONVENTION: The backtest simulator universally allocates Long capital (positive weights) to equities with the HIGHEST algebraic signal scores, and Short capital (negative weights) to equities with the LOWEST algebraic signal scores. When a hypothesis asserts that equities with high factor X underperform, structure the expression such that high factor X produces a LOW numerical score. Maintain consistent trade polarity without redundant compounding inversions.\n\n"
            "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:\n"
            "- Scale Normalization & Financial Ratio Consistency: When formulating accounting ratios, always normalize by a scale denominator like assets, equity, sales, or cap before ranking. Never divide dollar metrics by volume shares without price; sales divided by adv20 is prohibited.\n"
            "- Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing.\n"
            "- Weight Concentration Guard: Bound factors using catalog transforms to maintain balanced cross-sectional capital distribution.\n"
            "- Volatility Metric Selection: Prioritize continuous intraday volatility metrics like Parkinson over sparse options indicators.\n"
            "- Units Consistency Guard: Avoid dimensional mismatches. Ensure ratio denominators maintain dimensional homogeneity by bounding fields with rolling statistics of the same metric, or mapping inputs into rank space.\n"
            "Ensure each candidate expression has a distinct mathematical formulation and economic rationale across the batch."
        )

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
        actual_packet: ResearchPacket
        if isinstance(packet, GenerationRequest):
            req = packet
            actual_packet = req.packet
            mode = req.mode
            parent_candidate = req.parent_candidate
            mutation_targets = req.mutation_targets
            prior_experiments = req.prior_experiments
            cartography = req.cartography
            known_correlations = req.known_correlations
            memory = req.memory
            topic = req.topic
            regime = req.regime
            policy = req.policy
            excluded_expressions = req.excluded_expressions
            temperature = req.temperature
            reflection_directives = req.reflection_directives
            diagnostic_culprits = req.diagnostic_culprits
            negative_constraints = req.negative_constraints
            excluded_field_names = req.excluded_field_names
            failure_context = req.failure_context
            kwargs = {
                "region": req.region,
                "delay": req.delay,
                "universe": req.universe,
                "target_keywords": req.target_keywords,
                "target_categories": req.target_categories,
                "allocation_contract": req.allocation_contract,
                "simulation_settings": req.simulation_settings,
                "canonical_hypothesis_card": req.canonical_hypothesis_card,
                "field_intent_map": req.field_intent_map,
                "pipeline_v2_mode": req.pipeline_v2_mode,
                "quarantined_fields": req.quarantined_fields,
                "selected_prompt_fields": req.selected_prompt_fields,
                "force_subspace": req.force_subspace,
                "expected_direction": req.expected_direction,
                "concept_mappings": req.concept_mappings,
                **kwargs,
            }
        else:
            actual_packet = packet

        import brain_research.application.generation as _pkg

        raw_select = kwargs.get("select_prompt_fields_fn") or getattr(
            _pkg, "_select_prompt_fields", _select_prompt_fields
        )
        select_prompt_fields_fn: Callable[..., Any] = (
            raw_select if callable(raw_select) else _select_prompt_fields
        )
        catalog_fallback_fn = getattr(
            _pkg, "_catalog_fallback_expressions", _catalog_fallback_expressions
        )
        feasibility_gate_cls = getattr(
            _pkg, "ExpressionFeasibilityGate", ExpressionFeasibilityGate
        )

        is_exploitation = mode == "exploitation"
        evidence_section = compress_research_evidence(actual_packet)
        hypothesis_id = getattr(actual_packet, "hypothesis_id", None)
        lineage_id = (
            getattr(actual_packet, "lineage_id", None) or actual_packet.packet_id
        )
        context_snapshot_hash = getattr(actual_packet, "context_snapshot_hash", None)
        if context_snapshot_hash is None:
            context_snapshot_hash = hashlib.sha256(
                json.dumps(
                    actual_packet.model_dump(mode="json"),
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
        sim_region = (
            kwargs.get("region")
            or (getattr(policy, "target_region", None) if policy else None)
            or "USA"
        )
        sim_delay = kwargs.get("delay")
        if sim_delay is None and policy is not None:
            raw_d = getattr(policy, "target_delay", None)
            sim_delay = int(raw_d) if raw_d is not None and str(raw_d).isdigit() else 1
        elif sim_delay is None:
            sim_delay = 1
        sim_universe = (
            kwargs.get("universe")
            or (getattr(policy, "target_universe", None) if policy else None)
            or "TOP3000"
        )
        sim_keywords = kwargs.get("target_keywords") or getattr(
            actual_packet, "target_field_keywords", None
        )
        sim_categories = kwargs.get("target_categories") or getattr(
            actual_packet, "target_categories", None
        )
        allocation_contract = kwargs.get("allocation_contract") or {}
        if isinstance(allocation_contract, dict):
            allocation_contract_data = dict(allocation_contract)
        elif hasattr(allocation_contract, "model_dump"):
            allocation_contract_data = allocation_contract.model_dump(mode="json")
        else:
            allocation_contract_data = {}

        target_h_days: int | None = None
        if hasattr(actual_packet, "horizon") and actual_packet.horizon:
            val = getattr(actual_packet.horizon, "value", None)
            if isinstance(val, int):
                target_h_days = val
        if target_h_days is None:
            target_h_days = getattr(actual_packet, "target_horizon_days", None)

        short_horizon = is_short_horizon_context(
            topic=topic,
            target_horizon_days=target_h_days,
            packet=actual_packet,
        )
        # ADR-185: Determine if topic is strictly pure liquidity without fundamental/valuation dimensions
        topic_str = str(topic or "").lower()
        cats_str = " ".join(
            str(c).lower()
            for c in getattr(actual_packet, "target_categories", []) or []
        )
        combined_topic = f"{topic_str} {cats_str}"
        is_pure_liq = any(
            k in combined_topic for k in ("liquidity", "turnover", "order_flow")
        ) and not any(
            k in combined_topic
            for k in (
                "fundamental",
                "value",
                "growth",
                "earnings",
                "profitability",
                "quality",
                "analyst",
            )
        )

        allocation_candidate_fields, unresolved_allocation_fields = (
            _resolve_catalog_fields(
                self.compiler.catalog,
                allocation_contract_data.get("candidate_fields", []),
            )
        )
        if short_horizon:
            cleaned_alloc: list[str] = []
            for name in allocation_candidate_fields:
                meta = next(
                    (
                        item
                        for item in self.compiler.catalog.fields
                        if item.name == name
                    ),
                    None,
                )
                if is_field_incompatible_with_short_horizon(
                    name, meta, is_pure_liquidity_topic=is_pure_liq
                ):
                    if name not in unresolved_allocation_fields:
                        unresolved_allocation_fields.append(name)
                else:
                    cleaned_alloc.append(name)
            allocation_candidate_fields = cleaned_alloc

        allocation_diagnostics: list[dict[str, str]] = [
            {"field": name, "reason": "unresolved_catalog_field"}
            for name in unresolved_allocation_fields
        ]

        def _is_regular_catalog_field(field_name: str) -> bool:
            field = next(
                (
                    item
                    for item in self.compiler.catalog.fields
                    if item.name == field_name
                ),
                None,
            )
            return field is None or getattr(field, "is_event", False) is not True

        regular_allocation_candidate_fields = [
            name
            for name in allocation_candidate_fields
            if _is_regular_catalog_field(name)
        ]
        event_allocation_fields = [
            name
            for name in allocation_candidate_fields
            if not _is_regular_catalog_field(name)
        ]
        for name in event_allocation_fields:
            if name not in unresolved_allocation_fields:
                unresolved_allocation_fields.append(name)
            allocation_diagnostics.append(
                {"field": name, "reason": "event_field_excluded"}
            )
        # ADR-131: Enforce hard minimum coverage (0.65 for TOP3000 / standard universes)
        # to eliminate low-coverage datafields that cause NaN dropping on large cross-sections.
        default_min_cov = (
            0.65
            if str(sim_universe).upper()
            in ("TOP3000", "TOP2000", "TOP1000", "TOP500", "")
            else 0.50
        )
        sim_min_cov = kwargs.get("min_coverage", default_min_cov)
        sim_excluded_fields = (
            excluded_field_names
            if excluded_field_names is not None
            else kwargs.get("excluded_field_names")
        )
        quarantined_fields = kwargs.get("quarantined_fields")
        if negative_constraints is None:
            negative_constraints = kwargs.get("negative_constraints")

        pre_field_intent_map = kwargs.get("field_intent_map")
        pre_req_fields: list[str] = []
        if pre_field_intent_map is not None:
            bindings = getattr(pre_field_intent_map, "bindings", None)
            if bindings is None and isinstance(pre_field_intent_map, dict):
                bindings = pre_field_intent_map.get("bindings", [])
            for b in bindings or []:
                selected = (
                    getattr(b, "selected_fields", None)
                    if not isinstance(b, dict)
                    else b.get("selected_fields")
                )
                for f in selected or []:
                    pre_req_fields.append(str(f))

        if sim_excluded_fields and pre_req_fields:
            sim_excluded_fields = [
                f
                for f in sim_excluded_fields
                if str(f).lower() not in {p.lower() for p in pre_req_fields}
            ]

        effective_excluded = list(
            set(
                (list(sim_excluded_fields) if sim_excluded_fields else [])
                + (list(quarantined_fields) if quarantined_fields else [])
            )
        )

        raw_custom = kwargs.get("selected_prompt_fields")
        if raw_custom is None and hasattr(actual_packet, "selected_prompt_fields"):
            val = getattr(actual_packet, "selected_prompt_fields", None)
            if isinstance(val, (list, tuple, set)) and val:
                raw_custom = val
        filtered_custom: list[str] | None = None
        if isinstance(raw_custom, (list, tuple, set)) and raw_custom:
            # [GUARD:QUARANTINE] Purge effective exclusions including quarantined fields
            effective_lower = {str(f).strip().lower() for f in effective_excluded}
            filtered_custom = [
                str(f)
                for f in raw_custom
                if str(f).strip().lower() not in effective_lower
            ]

        if filtered_custom:
            # Sovereign DataCartographer Primacy (ADR-182):
            # Directly consume verified fields from DataCartographyContract after purging exclusions.
            prompt_fields = CompatibleFieldList(
                filtered_custom[:20],
                compatibility={
                    "catalog_supported": True,
                    "is_supported": True,
                    "catalog_support_basis": "DATACARTOGRAPHER_CONTRACT",
                },
            )
        else:
            prompt_fields = select_prompt_fields_fn(
                self.compiler.catalog,
                actual_packet,
                topic=topic,
                max_fields=20,
                region=str(sim_region) if sim_region else None,
                delay=sim_delay,
                universe=str(sim_universe) if sim_universe else None,
                min_coverage=sim_min_cov,
                target_keywords=sim_keywords,
                target_categories=sim_categories,
                excluded_field_names=effective_excluded,
                quarantined_fields=quarantined_fields,
                expected_lineage_id=getattr(actual_packet, "lineage_id", None),
                expected_context_snapshot_hash=getattr(
                    actual_packet, "context_snapshot_hash", None
                ),
                regular_inputs_only=True,
            )
        field_intent_map = kwargs.get("field_intent_map")
        intent_map_status = ""
        intent_bindings: list[Any] = []
        if field_intent_map is not None:
            bindings = getattr(field_intent_map, "bindings", None)
            if bindings is None and isinstance(field_intent_map, dict):
                bindings = field_intent_map.get("bindings", [])
            intent_bindings = list(bindings or [])
            raw_status = getattr(field_intent_map, "status", None)
            if isinstance(field_intent_map, dict):
                raw_status = field_intent_map.get("status", raw_status)
            intent_map_status = str(
                getattr(raw_status, "value", raw_status) or ""
            ).upper()

        # A SUPPORTED map is the only authoritative intent binding.  Partial or
        # unsupported mappings may still be rendered when their names resolve,
        # but they cannot expand the required semantic scope.
        required_intent_fields: list[str] = []
        prompt_contract_fields: list[str] = []
        incompatible_required_intent_fields: list[str] = []
        for binding in intent_bindings:
            selected = getattr(binding, "selected_fields", None)
            intent = getattr(binding, "intent", None)
            mapping_kind = getattr(binding, "mapping_kind", None)
            if isinstance(binding, dict):
                selected = binding.get("selected_fields", [])
                intent = binding.get("intent")
                mapping_kind = binding.get("mapping_kind")
            binding_is_supported = (
                str(getattr(mapping_kind, "value", mapping_kind) or "").upper()
                != "UNSUPPORTED"
            )
            resolved, _ = _resolve_catalog_fields(self.compiler.catalog, selected or [])
            if binding_is_supported:
                for name in resolved:
                    if not _is_regular_catalog_field(name):
                        if name not in incompatible_required_intent_fields:
                            incompatible_required_intent_fields.append(name)
                        continue
                    meta = next(
                        (
                            item
                            for item in self.compiler.catalog.fields
                            if item.name == name
                        ),
                        None,
                    )
                    if short_horizon and is_field_incompatible_with_short_horizon(
                        name, meta
                    ):
                        continue
                    if name not in prompt_contract_fields:
                        prompt_contract_fields.append(name)
                    if (
                        intent_map_status == "SUPPORTED"
                        and name not in required_intent_fields
                    ):
                        required_intent_fields.append(name)

        compatibility = dict(getattr(prompt_fields, "compatibility", {}) or {})
        intent_map_is_authoritative = (
            intent_map_status == "SUPPORTED"
            and bool(required_intent_fields)
            and all(
                name in self.compiler.catalog.field_names
                for name in required_intent_fields
            )
        )
        if intent_map_is_authoritative:
            # The raw research keywords are discovery hints, not the
            # authoritative semantic contract.  FieldIntentMapper has
            # already resolved them to catalog-backed direct/proxy fields;
            # carrying that decision across this boundary prevents a
            # second lexical gate from rejecting valid proxy mappings.
            compatibility.update(
                {
                    "catalog_supported": True,
                    "is_supported": True,
                    "catalog_support_basis": "SUPPORTED_FIELD_INTENT_MAP",
                    "field_intent_map_status": intent_map_status,
                }
            )
        if intent_map_status == "SUPPORTED" and incompatible_required_intent_fields:
            incompatible_names = ", ".join(incompatible_required_intent_fields)
            raise GenerationScopeUnsupportedError(
                "REGULAR_INPUT_SCOPE_UNSUPPORTED: SUPPORTED field intent map resolves "
                "one or more required intents to event-only fields; regular expression "
                f"generation cannot use them; incompatible_required_intent_fields={incompatible_names}",
                incompatible_required_intent_fields=incompatible_required_intent_fields,
                unresolved_allocation_fields=unresolved_allocation_fields,
                allocation_diagnostics=allocation_diagnostics,
            )
        compatibility.update(
            {
                "regular_inputs_only": True,
                "incompatible_required_intent_fields": list(
                    incompatible_required_intent_fields
                ),
                "event_fields_excluded": list(
                    compatibility.get("event_fields_excluded", []) or []
                ),
            }
        )
        raw_selected_prompt_fields = list(prompt_fields)
        # ADR-175 Pure VFR Architecture: 100% Vector RAG Primacy.
        # Completely eliminate legacy regex contract fields (FieldIntentMapper) from prompt_fields.
        # The fields presented to the LLM are exclusively the semantic fields retrieved by VFR
        # matching the research hypothesis target_data_descriptions.
        max_prompt_cap = 20
        vfr_field_list = list(prompt_fields)[:max_prompt_cap]

        prompt_fields = CompatibleFieldList(vfr_field_list, compatibility=compatibility)
        raw_prompt_field_set = {
            str(field).lower() for field in raw_selected_prompt_fields
        }
        regular_prompt_contract_fields = {
            str(field).lower() for field in prompt_contract_fields
        }
        regular_required_intent_fields = {
            str(field).lower() for field in required_intent_fields
        }
        regular_allocation_fields = {
            str(field).lower() for field in regular_allocation_candidate_fields
        }
        canonical_group_fields = {
            "subindustry",
            "industry",
            "sector",
            "exchange",
            "market",
            "country",
        }
        allowed_context_fields = (
            raw_prompt_field_set
            | regular_prompt_contract_fields
            | regular_required_intent_fields
            | regular_allocation_fields
            | (canonical_group_fields & set(self.compiler.catalog.field_names))
        )
        if not field_intent_map and not allocation_contract_data and not sim_keywords:
            canonical_market_fields = {
                "close",
                "open",
                "volume",
                "returns",
                "vwap",
                "high",
                "low",
            }
            allowed_context_fields |= canonical_market_fields & set(
                self.compiler.catalog.field_names
            )
        intent_contract_lines: list[str] = []
        for binding in intent_bindings:
            intent = getattr(binding, "intent", None)
            selected = getattr(binding, "selected_fields", None)
            mapping_kind = getattr(binding, "mapping_kind", None)
            if isinstance(binding, dict):
                intent = binding.get("intent")
                selected = binding.get("selected_fields", [])
                mapping_kind = binding.get("mapping_kind")
            if (
                str(getattr(mapping_kind, "value", mapping_kind) or "").upper()
                == "UNSUPPORTED"
            ):
                continue
            resolved, _ = _resolve_catalog_fields(self.compiler.catalog, selected or [])
            prompt_field_set = {str(f).lower() for f in prompt_fields}
            resolved_regular = [
                name
                for name in resolved
                if _is_regular_catalog_field(name)
                and (not allowed_context_fields or name in allowed_context_fields)
                and (not prompt_fields or str(name).lower() in prompt_field_set)
            ]
            if intent and resolved_regular:
                intent_contract_lines.append(
                    f"- {intent}: {', '.join(resolved_regular)}"
                )
        if incompatible_required_intent_fields:
            compatibility["incompatible_required_intent_fields"] = list(
                incompatible_required_intent_fields
            )
        intent_contract_section = ""
        if intent_contract_lines:
            intent_contract_instruction = (
                "Construct FASTEXPR candidate expressions incorporating the target economic intents listed below using catalog-supported fields. "
                "Combine complementary factors where appropriate. Keep AST depth <= 8.\n"
                "RECOMMENDED INTENT GUIDANCE:\n"
                "The economic hypothesis suggests focusing on concepts related to the mapped intents below.\n"
                "Use these fields if they directly express the anomaly, but you are free to combine any allowed fields from the catalog.\n"
            )
            intent_contract_section = (
                "SEMANTIC INTENT CONTRACT:\n"
                + intent_contract_instruction
                + "\n".join(intent_contract_lines)
            )
        category_inferred = topic
        if (
            not category_inferred
            and cartography is not None
            and hasattr(cartography, "infer_category")
        ):
            category_inferred = str(cartography.infer_category(" ".join(prompt_fields)))

        parent_telemetry_section = ""
        if is_exploitation:
            parent_item = (
                parent_candidate
                or kwargs.get("parent_experiment")
                or kwargs.get("parent_alpha")
                or (prior_experiments[-1] if prior_experiments else None)
            )
            if parent_item is not None:
                parent_telemetry_section = self._build_parent_telemetry(
                    parent_candidate=parent_item,
                    policy=policy,
                    mutation_targets=mutation_targets,
                )

        feedback_section = ""
        exhaustion_map_section = ""
        # Every post-simulation generation must see compact outcome telemetry.
        # Keep the payload bounded through _build_prior_feedback (top 2 items)
        # instead of dropping feedback once the history grows beyond one
        # experiment.  Without this, Band 1 can keep emitting fresh formulas
        # while being blind to the failures it is supposed to improve on.
        if prior_experiments:
            feedback_section = _build_prior_feedback(
                prior_experiments=list(prior_experiments),
                policy=policy,
                current_hypothesis=actual_packet.hypothesis,
                target_fields=prompt_fields,
                category=category_inferred,
                memory=memory,
                catalog_version=getattr(self.compiler.catalog, "catalog_version", None),
                settings=getattr(self.compiler.catalog, "settings", None),
                regime=regime,
            )
            if feedback_section:
                feedback_section = (
                    "Prior Simulation Results & Metric Feedback:\nPrior Simulation Telemetry:\n"
                    + feedback_section
                )

            # ADR-177: Compute empirical field-pair exhaustion and saturation map
            exhaustion_analysis = analyze_field_cluster_exhaustion(
                prior_experiments=prior_experiments,
                active_fields=prompt_fields,
            )
            exhaustion_map_section = build_field_exhaustion_feedback(
                exhaustion_analysis
            )

        corr_data = known_correlations
        if corr_data is None and memory is not None:
            corr_data = getattr(memory, "known_correlations", None)
        if corr_data is None and hasattr(cartography, "known_correlations"):
            corr_data = getattr(cartography, "known_correlations", None)
        if corr_data is None and hasattr(cartography, "memory"):
            corr_data = getattr(
                getattr(cartography, "memory"), "known_correlations", None
            )

        cartography_section = _build_cartography_feedback(
            cartography, known_correlations=None
        )
        correlation_section = _build_correlation_feedback(corr_data)

        abstract_grammar_section = build_abstract_operator_grammar_and_intuition()

        failure_context_section = ""
        fc = (
            failure_context
            if failure_context is not None
            else kwargs.get("failure_context")
        )
        if fc:
            if isinstance(fc, dict):
                fc_code = fc.get("failure_code")
                fc_obs = fc.get("observed_metric")
                fc_thresh = fc.get("active_threshold")
                fc_delta = fc.get("signed_delta")
                fc_obs_dict = fc.get("observed_metrics") or {}
                fc_deltas_dict = fc.get("signed_deltas") or {}
            else:
                fc_code = getattr(fc, "failure_code", None)
                fc_obs = getattr(fc, "observed_metric", None)
                fc_thresh = getattr(fc, "active_threshold", None)
                fc_delta = getattr(fc, "signed_delta", None)
                fc_obs_dict = getattr(fc, "observed_metrics", {}) or {}
                fc_deltas_dict = getattr(fc, "signed_deltas", {}) or {}

            fc_lines = ["OBSERVED FAILURE CONTEXT & METRIC DELTAS:"]
            if fc_code:
                fc_lines.append(f"- Failure Code: {fc_code}")
            if fc_obs is not None and fc_thresh is not None:
                fc_lines.append(
                    f"- Metric Diagnostic: Observed={fc_obs:.4f}, Threshold={fc_thresh:.4f}, Signed Delta={fc_delta if fc_delta is not None else 0.0:.4f}"
                )
            if fc_deltas_dict:
                delta_items = [
                    f"{k}: delta={v:.4f}"
                    for k, v in fc_deltas_dict.items()
                    if isinstance(v, (int, float))
                ]
                if delta_items:
                    fc_lines.append(f"- Metric Deltas: {', '.join(delta_items)}")
            if fc_obs_dict and not (fc_obs is not None and fc_thresh is not None):
                obs_items = [
                    f"{k}={v:.4f}"
                    for k, v in fc_obs_dict.items()
                    if isinstance(v, (int, float))
                ]
                if obs_items:
                    fc_lines.append(f"- Observed Metrics: {', '.join(obs_items)}")

            if len(fc_lines) > 1:
                failure_context_section = "\n".join(fc_lines)

        # Extract catalog metadata dynamically
        cat_op_categories = sorted(
            {op.category for op in self.compiler.catalog.operators if op.category}
        )
        cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.compiler.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        catalog_meta_parts: list[str] = []
        if cat_op_categories:
            catalog_meta_parts.append(
                f"- Available Operator Categories: {', '.join(cat_op_categories)}"
            )
        if cat_field_categories:
            catalog_meta_parts.append(
                f"- Available Field Categories: {', '.join(cat_field_categories)}"
            )
        catalog_meta_section = "\n".join(catalog_meta_parts)
        if catalog_meta_section:
            catalog_meta_section = f"\n\nCATALOG METADATA:\n{catalog_meta_section}"

        allocation_contract_section = ""
        if allocation_contract_data:
            raw_keywords = allocation_contract_data.get("target_keywords", []) or []
            unresolved_lower = {name.lower() for name in unresolved_allocation_fields}
            safe_keywords = [
                str(value)
                for value in raw_keywords
                if str(value).strip().lower() not in unresolved_lower
            ]
            prompt_field_set_lower = {str(f).lower() for f in prompt_fields}
            visible_allocation_candidate_fields = [
                f
                for f in regular_allocation_candidate_fields
                if str(f).lower() in prompt_field_set_lower
                and (
                    not short_horizon
                    or not is_field_incompatible_with_short_horizon(
                        f,
                        next(
                            (
                                item
                                for item in self.compiler.catalog.fields
                                if item.name == f
                            ),
                            None,
                        ),
                    )
                )
            ] or [
                str(f)
                for f in prompt_fields
                if str(f).lower()
                not in {
                    "subindustry",
                    "industry",
                    "sector",
                    "market",
                    "exchange",
                    "country",
                    "currency",
                }
                and (
                    not short_horizon
                    or not is_field_incompatible_with_short_horizon(
                        str(f),
                        next(
                            (
                                item
                                for item in self.compiler.catalog.fields
                                if item.name == str(f)
                            ),
                            None,
                        ),
                    )
                )
            ][:6]
            allocation_contract_section = (
                "IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT:\n"
                f"- Categories: {', '.join(str(value) for value in allocation_contract_data.get('target_categories', []))}\n"
                f"- Keywords: {', '.join(safe_keywords)}\n"
                f"- Candidate fields: {', '.join(visible_allocation_candidate_fields)}\n"
                "Preserve this contract in the generated context; use only catalog-supported fields."
            )

        objective_hierarchy_section = build_objective_hierarchy()
        dynamic_exploration_section = build_dynamic_exploration_guidance(
            self.compiler.catalog, prompt_fields
        )

        active_policy = policy if policy is not None else kwargs.get("policy")
        min_sh = float(getattr(active_policy, "min_sharpe", 1.25) or 1.25)
        min_fit = float(getattr(active_policy, "min_fitness", 1.00) or 1.00)
        max_to = float(getattr(active_policy, "max_turnover", 0.70) or 0.70)

        metric_optimization_guidance = (
            "METRIC OPTIMIZATION & FORMULATION DIRECTIVES:\n"
            f"- Evaluation Policy Requirements: Target Sharpe >= {min_sh:.2f}, Fitness >= {min_fit:.2f}, Turnover <= {max_to:.2f}.\n\n"
            "FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING:\n"
            "- Fitness Mechanics: Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, 0.125)). Balance return magnitude with holding horizon.\n"
            "- Horizon Alignment: Choose temporal scales using the research horizon and verified field update frequencies.\n"
            "- Preserve dimensional consistency and account for coverage and concentration without imposing a mathematical template.\n"
        )

        system_prompt = (
            "You are a WorldQuant BRAIN quantitative alpha researcher generating "
            "FASTEXPR expressions. Return only the requested JSON schema matching GeneratedAlphaBatch "
            "(keys: 'hypothesis' and 'expressions').\n"
            "Use only catalog-resolved fields and operators explicitly provided in the allowed lists.\n"
            "Optimize against the evaluation policy and research objective; do not assume fixed metric thresholds.\n\n"
            f"{metric_optimization_guidance}\n"
            f"{catalog_meta_section}\n\n"
            f"{objective_hierarchy_section}\n\n"
            f"{ABSTRACT_MATH_PRIMITIVES}\n\n"
            f"{EXPLORATION_DIVERSITY_GUIDANCE}\n\n"
            "FASTEXPR SYNTAX AND SCHEMA CONSTRAINTS:\n"
            f"- Return 1 to {self.max_candidates} valid, distinct FASTEXPR expressions.\n"
            "- AST Depth Limit: Maximum AST depth is 8. Construct mathematically cohesive expressions with appropriate depth matching the hypothesis mechanism.\n"
            "- Functional Formulation: Use explicit functional operators (multiply, divide, add, subtract) instead of infix operators (+, -, *, /) or comparisons (>, <).\n"
            "- Grouping Fields: Group operators (group_rank, group_neutralize) require a valid categorical field (subindustry, industry, sector).\n"
            "- Time-Series Operators: Lookback window must be an integer >= 1 matching data frequency.\n"
            "- Operator Arity & Signature Guard: Strictly respect catalog bounds for all multi-argument operators (verify required lookback horizons, conditional predicates, and valid group classification fields matching operator signatures).\n"
            "- MANDATORY SAFE DENOMINATOR PROTECTION: Every division ratio must explicitly bound its denominator away from zero using dynamic scale metrics, cross-sectional normalization, or protective non-zero lower bounds. Bare unconstrained denominators violate preflight execution rules.\n"
            "- Numeric Constant & Additive Limits: Numeric literals must stay within [-100000, 100000] (never use constants > 100000). Use at most 2 'add' operators per expression (< 3 raw accumulated additions).\n"
            "- Dimensionless Consistency: Never mix dimensionless constants directly with raw dimensional matrix fields in add/subtract.\n"
            "- Homogeneous Metric Space: When combining multi-factor signals, ensure terms share a compatible normalized scale space (such as rank or z-score transforms).\n"
            "- SIMULATOR PORTFOLIO EXECUTION & POLARITY CONVENTION: The backtest simulator universally allocates Long capital (positive weights) to equities with the HIGHEST algebraic signal scores, and Short capital (negative weights) to equities with the LOWEST algebraic signal scores. When a hypothesis asserts that equities with high factor X underperform, structure the expression such that high factor X produces a LOW numerical score. Maintain consistent trade polarity without redundant compounding inversions.\n\n"
            "DYNAMIC SAFETY AND HYGIENE CONSTRAINTS:\n"
            "- Scale Normalization & Financial Ratio Consistency: When formulating accounting ratios, always normalize by a scale denominator like assets, equity, sales, or cap before ranking. Never divide dollar metrics by volume shares without price; sales divided by adv20 is prohibited.\n"
            "- Ensure signal persistence and turnover align with the economic horizon. Rely on structural persistence, regime triggers, long-window statistics, or simulation-level portfolio decay rather than forcing redundant time-series smoothing.\n"
            "- Weight Concentration Guard: Bound factors using catalog transforms to maintain balanced cross-sectional capital distribution.\n"
            "- Data Suitability: Select measurements based on the economic mechanism and verified catalog metadata.\n"
            "- Units Consistency Guard: Avoid dimensional mismatches. Ensure ratio denominators maintain dimensional homogeneity by bounding fields with rolling statistics of the same metric, or mapping inputs into rank space.\n"
            "Ensure each candidate expression has a distinct mathematical formulation and economic rationale across the batch."
        )

        horizon_guidance = (
            "LOOKBACK HORIZON ALIGNMENT GUIDELINES: Select temporal lookback parameters dynamically to align with research horizon and catalog operator contracts; "
            "do not assume static lookback recipes."
        )

        curated_groups = (
            getattr(self.compiler.catalog, "curated_grouping_fields", None)
            or [
                g
                for g in getattr(
                    self.compiler.catalog,
                    "grouping_fields",
                    ["subindustry", "industry", "sector"],
                )
                if not str(g).lower().startswith("pv13_")
            ][:8]
            or ["subindustry", "industry", "sector"]
        )

        user_prompt_parts = [
            f"Prompt version: {self.prompt_version}",
            f"Research hypothesis: {actual_packet.hypothesis}",
            evidence_section,
            _format_prompt_fields(self.compiler.catalog, prompt_fields),
            _format_prompt_operators(
                self.compiler.catalog,
                sorted(self.compiler.catalog.operator_map),
            ),
            f"Allowed Grouping Fields for group operators (group_neutralize, group_rank, group_scale): {', '.join(curated_groups)}",
            dynamic_exploration_section,
            horizon_guidance,
        ]

        target_univ = str(kwargs.get("universe") or "TOP3000")
        target_del = str(sim_delay if sim_delay is not None else 1)
        target_reg = str(kwargs.get("region") or "USA")
        raw_sim_settings = kwargs.get("simulation_settings")
        sim_settings_dict: dict[str, Any] = (
            raw_sim_settings if isinstance(raw_sim_settings, dict) else {}
        )
        decay_val = str(sim_settings_dict.get("decay", "10"))
        truncation_val = str(sim_settings_dict.get("truncation", "0.08"))

        runtime_env_section = (
            "SIMULATION RUNTIME ENVIRONMENT (Platform Backtest Parameters):\n"
            f"- Target Universe: {target_univ} (Region: {target_reg})\n"
            f"- Execution Latency: Delay = {target_del} trading day(s)\n"
            f"- Capital Position Bound: Truncation = {truncation_val}\n"
            f"- Execution Engine Decay: Portfolio-level linear smoothing of {decay_val} trading days is automatically applied by the simulator."
        )
        user_prompt_parts.append(runtime_env_section)

        # Determine normalized trade polarity (ADR-202)
        raw_direction = kwargs.get("expected_direction")
        if raw_direction is None and actual_packet is not None:
            raw_direction = getattr(actual_packet, "expected_direction", None)
        if raw_direction is None and kwargs.get("canonical_hypothesis_card"):
            raw_direction = getattr(
                kwargs["canonical_hypothesis_card"], "expected_direction", None
            )

        effective_direction: Literal["POSITIVE", "NEGATIVE", "NEUTRAL"] = "POSITIVE"
        if raw_direction is not None:
            dir_str = (
                getattr(raw_direction, "value", str(raw_direction)).strip().lower()
            )
            if dir_str == "negative":
                effective_direction = "NEGATIVE"
            elif dir_str in ("neutral", "null"):
                effective_direction = "NEUTRAL"
            else:
                effective_direction = "POSITIVE"

        if effective_direction == "NEGATIVE":
            polarity_directive = (
                "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:\n"
                "- Expected Direction: NEGATIVE (Short / Inverse Return Target).\n"
                "- Formula Requirement: Assets with HIGHER calculated factor values or positive anomalies must receive LOWER algebraic output scores (rank reversal, negative scale, or subtract from benchmark). High values imply underperformance."
            )
        elif effective_direction == "NEUTRAL":
            polarity_directive = (
                "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:\n"
                "- Expected Direction: NEUTRAL (Dispersion / Relative Dislocation Target).\n"
                "- Formula Requirement: Model relative deviation from group mean, distance from rolling median, or symmetric dislocation rather than directional trend."
            )
        else:
            polarity_directive = (
                "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:\n"
                "- Expected Direction: POSITIVE (Long / Direct Return Target).\n"
                "- Formula Requirement: Assets with HIGHER calculated factor values must receive HIGHER algebraic output scores (Long priority). High values imply outperformance."
            )
        user_prompt_parts.append(polarity_directive)

        # Concept-to-Datafield Interaction Mapping (ADR-202)
        raw_concept_mappings = kwargs.get("concept_mappings")
        concept_mappings: dict[str, list[str]] = (
            dict(raw_concept_mappings) if isinstance(raw_concept_mappings, dict) else {}
        )
        if not concept_mappings and cartography is not None:
            mapped = getattr(cartography, "mapped_concepts", None)
            if isinstance(mapped, list):
                concept_mappings = {
                    str(getattr(m, "concept_name", f"concept_{i}")): [
                        str(f) for f in getattr(m, "selected_fields", [])
                    ]
                    for i, m in enumerate(mapped)
                    if getattr(m, "concept_name", None)
                    and getattr(m, "selected_fields", None)
                }

        if concept_mappings:
            mapping_lines = [
                f"  - Concept '{c_name}': {', '.join(fields)}"
                for c_name, fields in concept_mappings.items()
            ]
            concept_mapping_section = (
                "CONCEPT-TO-DATAFIELD INTERACTION MAP [GUARD:CONCEPT_MAPPINGS]:\n"
                "The following semantic concepts were mapped by the Data Cartographer to represent the core economic intuition:\n"
                + "\n".join(mapping_lines)
                + "\n- Mathematical Guidance: Express the interaction, ratio, or relative spread between distinct concepts "
                "(e.g., Concept A relative to Concept B) rather than grouping unrelated fields or isolating a single variable."
            )
            user_prompt_parts.append(concept_mapping_section)

        # Cross-Sectional Sparsity & Concentration Guard (ADR-202)
        sparse_fields: list[str] = []
        raw_specs = (
            getattr(cartography, "field_specifications", {})
            if cartography is not None
            else {}
        )
        for f in prompt_fields:
            spec = raw_specs.get(f) if isinstance(raw_specs, dict) else None
            is_f_sparse = False
            if spec is not None:
                is_f_sparse = bool(getattr(spec, "is_sparse", False))
                cov = getattr(spec, "coverage", 1.0)
                if cov is not None and float(cov) < 0.70:
                    is_f_sparse = True
            elif self.compiler and self.compiler.catalog:
                cat_field = next(
                    (
                        item
                        for item in self.compiler.catalog.fields
                        if item.name == f
                    ),
                    None,
                )
                if cat_field:
                    cov = float(getattr(cat_field, "coverage", 1.0) or 1.0)
                    is_evt = bool(getattr(cat_field, "is_event", False))
                    if cov < 0.70 or is_evt:
                        is_f_sparse = True
            if is_f_sparse:
                sparse_fields.append(f)

        if len(sparse_fields) >= 2:
            concentration_guard_section = (
                "CROSS-SECTIONAL SPARSITY & CONCENTRATION GUARD [GUARD:CONCENTRATION]:\n"
                f"- The following fields exhibit sparse cross-sectional coverage (<70% or event-driven): {', '.join(sparse_fields)}.\n"
                "- MANDATORY ANTI-CONCENTRATION CONSTRAINT: Do NOT cross-multiply raw ranks or scores of multiple sparse fields "
                "(e.g. avoid 'rank(sparse_a) * rank(sparse_b)'), which collapses active portfolio breadth and causes CONCENTRATED_WEIGHT failures.\n"
                "- Required Formulation: Combine sparse fields additively (e.g. 'rank(sparse_a) + rank(sparse_b)') or use conditional gating / ts_backfill "
                "to maintain portfolio stock breadth >= 300 stocks across the active universe."
            )
            user_prompt_parts.append(concentration_guard_section)
        if allocation_contract_section:
            user_prompt_parts.append(allocation_contract_section)
        if intent_contract_section:
            user_prompt_parts.append(intent_contract_section)
        contract_fields = list(prompt_contract_fields)
        remediation_section = build_remediation_feedback(
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            contract_fields=contract_fields,
        )
        has_options_risk, options_risk_fields = check_options_coverage_sparsity(
            prompt_fields, self.compiler.catalog
        )
        if has_options_risk:
            options_safeguard_section = build_options_sparsity_safeguard_directive(
                has_options_risk=True, options_fields=options_risk_fields
            )
            if options_safeguard_section:
                user_prompt_parts.append(options_safeguard_section)

        if parent_telemetry_section:
            user_prompt_parts.append(parent_telemetry_section)
        if feedback_section:
            user_prompt_parts.append(feedback_section)
        if exhaustion_map_section:
            user_prompt_parts.append(exhaustion_map_section)
        if remediation_section:
            user_prompt_parts.append(remediation_section)
        if cartography_section:
            user_prompt_parts.append(cartography_section)
        if correlation_section:
            user_prompt_parts.append(correlation_section)
        if abstract_grammar_section:
            user_prompt_parts.append(abstract_grammar_section)
        if failure_context_section:
            user_prompt_parts.append(failure_context_section)
        # Incorporate negative constraints and subspace forcing directives
        neg_directives: list[str] = []
        if negative_constraints:
            if isinstance(negative_constraints, list):
                neg_directives.extend(
                    str(c).strip() for c in negative_constraints if str(c).strip()
                )
            else:
                neg_directives.append(str(negative_constraints).strip())
        elif excluded_expressions:
            clean_excluded = [
                str(e).strip() for e in excluded_expressions if str(e).strip()
            ]
            if clean_excluded:
                neg_directives.append(
                    "CREATIVE FACTOR SYNTHESIS DIRECTIVE:\n"
                    "Focus on novel orthogonal factor synthesis and clear economic causation derived directly from the provided hypothesis and catalog metadata. "
                    "Combine required economic intents across mapped fields dynamically."
                )

        if neg_directives:
            user_prompt_parts.append("\n\n".join(neg_directives))

        user_prompt_parts.append(
            f"Produce a concise, testable hypothesis and 1 to {self.max_candidates} distinct expressions. "
            "Vary the mathematical formulation across the batch to cover different economic intuitions "
            "without requiring any named semantic archetype or predefined factor family. "
            "Use only Allowed fields/operators and ensure every expression is syntactically valid FASTEXPR. "
            "The expressions array must not be empty."
        )

        user_prompt = "\n\n".join(user_prompt_parts)

        prompt_hash = hashlib.sha256(
            json.dumps(
                {"system": system_prompt, "user": user_prompt},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()

        if temperature is not None:
            effective_temperature = max(0.0, min(float(temperature), 2.0))
        elif is_exploitation:
            effective_temperature = max(
                0.30, min(self.temperature if self.temperature <= 0.50 else 0.35, 0.50)
            )
        else:
            effective_temperature = max(
                0.70, min(self.temperature if self.temperature >= 0.70 else 0.75, 0.80)
            )
        # The selector/compiler is the sole compatibility authority. Never
        # recompute from selected fields here: doing so can erase mandatory
        # driver failures (for example an unsupported SHORT_INTEREST category).
        compat_dict = dict(getattr(prompt_fields, "compatibility", {}) or {})
        compat_score = getattr(prompt_fields, "compatibility_score", None)
        is_supported = getattr(prompt_fields, "is_supported", None)
        if compat_score is None:
            compat_score = compat_dict.get("compatibility_score", 0.0)
        if is_supported is None:
            is_supported = compat_dict.get("is_supported", False)
        # Plain lists are an explicitly tolerated legacy seam. They carry no
        # semantic gate evidence, so fail closed rather than recomputing it.
        is_catalog_supported = bool(
            compat_dict.get("catalog_supported", False)
            or compat_dict.get("is_supported", False)
        )
        compat_dict.setdefault("compatibility_score", compat_score)
        compat_dict.setdefault("is_supported", bool(is_supported))
        compat_dict.setdefault("catalog_supported", is_catalog_supported)
        compat_dict.setdefault("mandatory_status", {})
        compat_dict.setdefault("matched_proxies", [])
        compat_dict.setdefault("unmatched_proxies", [])

        mandatory = compat_dict.get("mandatory_status", {})
        has_missing_mandatory = bool(mandatory) and not all(mandatory.values())
        if has_missing_mandatory or (
            allocation_contract_data and not is_catalog_supported
        ):
            missing = ", ".join(name for name, ok in mandatory.items() if not ok)
            suffix = f"; missing mandatory drivers: {missing}" if missing else ""
            raise CatalogContextUnsupportedError(
                "CATALOG_CONTEXT_UNSUPPORTED: the scoped catalog cannot support "
                f"the requested hypothesis{suffix}"
            )

        # ADR-205: Execute via typed AlphaGenerationTask with reprompting
        prompt_meta = {
            "packet_id": actual_packet.packet_id,
            "hypothesis_id": hypothesis_id,
            "lineage_id": lineage_id,
            "context_snapshot_hash": context_snapshot_hash,
            "selected_prompt_fields": raw_selected_prompt_fields,
            "prompt_fields_count": len(prompt_fields),
            "mode": mode,
            "compatibility_score": compat_score,
            "is_supported": is_supported,
            "catalog_supported": compat_dict.get("catalog_supported", False),
            "catalog_support_basis": compat_dict.get("catalog_support_basis"),
            "field_intent_map_status": intent_map_status
            or compat_dict.get("field_intent_map_status"),
            "mandatory_status": compat_dict.get("mandatory_status", {}),
            "matched_proxies": compat_dict.get("matched_proxies", []),
            "unmatched_proxies": compat_dict.get("unmatched_proxies", []),
            "required_intent_fields": list(required_intent_fields),
            "incompatible_required_intent_fields": list(
                incompatible_required_intent_fields
            ),
            "allocation_candidate_fields": list(regular_allocation_candidate_fields),
            "unresolved_allocation_fields": list(unresolved_allocation_fields),
            "allocation_diagnostics": list(allocation_diagnostics),
            "authoritative_scope_fields": list(
                dict.fromkeys(
                    [*required_intent_fields, *regular_allocation_candidate_fields]
                )
            ),
            "allocation_contract": {
                **allocation_contract_data,
                "candidate_fields": list(regular_allocation_candidate_fields),
            },
        }
        field_specs_data = {}
        raw_field_specs = (
            getattr(cartography, "field_specifications", None)
            if cartography is not None
            else None
        )
        if isinstance(raw_field_specs, dict) and raw_field_specs:
            field_specs_data = {
                name: spec.model_dump(mode="json")
                if hasattr(spec, "model_dump")
                else spec
                for name, spec in raw_field_specs.items()
            }
        raw_packet_id = getattr(actual_packet, "packet_id", None)
        safe_packet_id = raw_packet_id if isinstance(raw_packet_id, str) else None
        safe_hyp_id = hypothesis_id if isinstance(hypothesis_id, str) else None
        safe_lin_id = lineage_id if isinstance(lineage_id, str) else None
        safe_ctx_hash = (
            context_snapshot_hash if isinstance(context_snapshot_hash, str) else None
        )
        safe_refl_directives = (
            [str(d) for d in reflection_directives]
            if isinstance(reflection_directives, (list, tuple, set))
            else ([str(reflection_directives)] if reflection_directives else [])
        )
        gen_input = AlphaGenerationInput(
            hypothesis_statement=str(actual_packet.hypothesis or ""),
            hypothesis_id=safe_hyp_id,
            expected_direction=effective_direction,
            lineage_id=safe_lin_id,
            context_snapshot_hash=safe_ctx_hash,
            packet_id=safe_packet_id,
            candidate_fields=list(prompt_fields),
            concept_mappings=concept_mappings,
            allowed_operators=sorted(self.compiler.catalog.operator_map.keys()),
            grouping_fields=["subindustry", "industry", "sector"],
            field_specifications=field_specs_data,
            target_universe=str(sim_universe or "TOP3000"),
            target_region=str(sim_region or "USA"),
            market_delay=int(sim_delay if sim_delay is not None else 1),
            prior_experiments=list(prior_experiments or [])[:3],
            reflection_directives=safe_refl_directives,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            prompt_metadata=prompt_meta,
            effective_temperature=effective_temperature,
        )
        task = AlphaGenerationTask()
        prompt_hash = hashlib.sha256(
            json.dumps(
                {
                    "system": task.build_system_prompt(gen_input),
                    "user": task.build_user_prompt(gen_input),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        response = task.execute_with_reprompt(
            self.client,
            gen_input,
            compiler=self.compiler,
            max_reprompt_attempts=2,
        )

        # Legacy/duck-typed clients often expose missing fields as MagicMock attributes.
        # Enforce lineage only for explicit structured string identifiers.
        response_lineage = getattr(response, "lineage_id", None)
        if (
            isinstance(response_lineage, str)
            and response_lineage
            and response_lineage != lineage_id
        ):
            raise ValueError(
                "LINEAGE_MISMATCH: generated batch lineage does not match research context"
            )
        response_hypothesis_id = getattr(response, "hypothesis_id", None)
        if (
            isinstance(response_hypothesis_id, str)
            and response_hypothesis_id
            and response_hypothesis_id != hypothesis_id
        ):
            raise ValueError(
                "LINEAGE_MISMATCH: generated batch hypothesis does not match research context"
            )
        candidates: list[AlphaCandidate] = []
        rejected: list[str] = []
        rejection_reasons: dict[str, int] = {}
        rejection_diagnostics: list[dict[str, str]] = []
        diagnostic_sample_limit = 8

        def _record_rejection(
            expression: str | None,
            reason: str,
            detail: str | None = None,
        ) -> None:
            rejection_reasons[reason] = rejection_reasons.get(reason, 0) + 1
            if expression is not None:
                rejected.append(expression)
            if len(rejection_diagnostics) >= diagnostic_sample_limit:
                return
            item = {"reason": reason}
            if expression is not None:
                item["expression"] = str(expression)[:600]
            if detail:
                item["detail"] = str(detail)[:512]
            rejection_diagnostics.append(item)

        def _record_reason(reason: str, detail: str | None = None) -> None:
            _record_rejection(None, reason, detail)

        seen: set[str] = set()
        raw_expressions = (
            [str(expr) for expr in response.expressions] if response is not None else []
        )

        # Deterministic topology priors must obey the same historical
        # exclusions as provider-generated expressions. Otherwise every new
        # hypothesis can reinsert the same fallback motif and consume the
        # live experiment budget before exploring a new structure.
        historical_expressions: list[str] = list(
            dict.fromkeys(
                str(expression)
                for expression in (excluded_expressions or [])
                if str(expression).strip()
            )
        )
        for prior in prior_experiments or []:
            if isinstance(prior, dict):
                prior_candidate = prior.get("candidate") or {}
                prior_expression = prior_candidate.get("expression") or prior.get(
                    "expression"
                )
            else:
                prior_candidate = getattr(prior, "candidate", None)
                prior_expression = getattr(prior, "expression", None) or getattr(
                    prior_candidate, "expression", None
                )
            if prior_expression:
                prior_expression = str(prior_expression)
                if (
                    prior_expression.strip()
                    and prior_expression not in historical_expressions
                ):
                    historical_expressions.append(prior_expression)
        historical_fingerprints: set[str] = set()
        for historical_expression in historical_expressions:
            historical_validation = self.compiler.validate(historical_expression)
            if historical_validation.valid:
                historical_fingerprints.add(
                    hashlib.sha256(
                        historical_validation.normalized_expression.encode("utf-8")
                    ).hexdigest()
                )

        # Historical structural fingerprints (topology skeletons) should only track
        # prior experiments belonging to the active hypothesis scope.
        # Global excluded_expressions from unrelated historical packets/categories must not ban
        # standard group_neutralize/decay wrappers for a brand new hypothesis exploring fresh datafields!
        active_card = kwargs.get("canonical_hypothesis_card")
        active_hyp_id = (
            getattr(active_card, "hypothesis_id", None)
            or getattr(active_card, "lineage_id", None)
            or hypothesis_id
        )
        historical_structural_fingerprints: set[str] = set()
        for prior in prior_experiments or []:
            if isinstance(prior, dict):
                prior_cand = prior.get("candidate") or {}
                p_hyp = prior.get("hypothesis_id") or prior_cand.get("hypothesis_id")
                p_expr = prior_cand.get("expression") or prior.get("expression")
            else:
                prior_cand = getattr(prior, "candidate", None)
                p_hyp = getattr(prior, "hypothesis_id", None) or (
                    getattr(prior_cand, "hypothesis_id", None) if prior_cand else None
                )
                p_expr = getattr(prior, "expression", None) or (
                    getattr(prior_cand, "expression", None) if prior_cand else None
                )
            if not p_expr:
                continue
            is_matching_scope = True
            if active_hyp_id:
                if p_hyp and p_hyp not in (None, "", "default-hypothesis"):
                    is_matching_scope = p_hyp == active_hyp_id
                elif prior_cand:
                    cand_hyp = (
                        getattr(prior_cand, "hypothesis_id", None)
                        if hasattr(prior_cand, "hypothesis_id")
                        else prior_cand.get("hypothesis_id")
                    )
                    if (
                        cand_hyp
                        and cand_hyp not in (None, "", "default-hypothesis")
                        and not str(cand_hyp).startswith("default")
                    ):
                        is_matching_scope = cand_hyp == active_hyp_id
            if is_matching_scope:
                historical_validation = self.compiler.validate(str(p_expr).strip())
                if historical_validation.valid:
                    structural_fingerprint = extract_signal_structural_fingerprint(
                        historical_validation.normalized_expression
                    )
                    if structural_fingerprint:
                        historical_structural_fingerprints.add(structural_fingerprint)

        def _is_historical_expression(expression: str) -> bool:
            validation = self.compiler.validate(expression)
            if not validation.valid:
                return False
            fingerprint = hashlib.sha256(
                validation.normalized_expression.encode("utf-8")
            ).hexdigest()
            return fingerprint in historical_fingerprints

        # The live model can satisfy the semantic contract with an unstable

        # Derive catalog operator families/categories
        catalog_op_families: dict[str, set[str]] = {}
        for op in self.compiler.catalog.operators:
            cat_key = (op.category or "").lower().replace(" ", "_")
            if cat_key:
                catalog_op_families.setdefault(cat_key, set()).add(op.name.lower())
        # Catalog metadata is authoritative; do not backfill categories from a fixed operator list.

        # Derive catalog field categories
        catalog_field_categories: dict[str, set[str]] = {}
        for f in self.compiler.catalog.fields:
            if f.category:
                catalog_field_categories.setdefault(f.category, set()).add(
                    f.name.lower()
                )

        valid_unique_exprs: list[str] = []
        seen_raw_fingerprints: set[str] = set()
        # The LLM is allowed to use only fields actually present in its
        # context.  The compiler validates catalog membership, but that is
        # insufficient: a catalog-valid field from another semantic family
        # can silently replace the research hypothesis (as seen in traces
        # where profitability/news hypotheses became price/options formulas).
        enforce_context_fields = bool(
            sim_keywords
            or sim_categories
            or field_intent_map is not None
            or allocation_contract_data
        )

        catalog_group_fields = {
            f.name.lower()
            for f in self.compiler.catalog.fields
            if str(getattr(f, "category", "")).lower() in ("group", "classification")
            or f.name in ("subindustry", "sector", "industry", "market")
        }

        def _is_in_expression_context(expression: str) -> bool:
            validation = self.compiler.validate(expression)
            if not validation.valid:
                return False
            referenced_fields = {
                str(field).lower() for field in validation.referenced_fields
            } - catalog_group_fields
            return not enforce_context_fields or not (
                referenced_fields - allowed_context_fields
            )

        for raw_expr in raw_expressions:
            validation = self.compiler.validate(raw_expr)
            if not validation.valid:
                _record_rejection(
                    raw_expr,
                    "invalid_syntax",
                    "; ".join(str(error) for error in validation.errors[:3]),
                )
                continue
            if not _is_in_expression_context(raw_expr):
                _record_rejection(
                    raw_expr,
                    "out_of_context",
                    "referenced field is outside the active prompt/intent/allocation scope",
                )
                continue
            # Pure LLM formula sovereignty (ADR-176): preserve LLM expression as validated without code mutation
            norm_expr = validation.normalized_expression
            fp = hashlib.sha256(norm_expr.encode("utf-8")).hexdigest()
            if fp in seen_raw_fingerprints:
                _record_rejection(
                    raw_expr,
                    "duplicate_raw",
                    "duplicate normalized expression in provider batch",
                )
                continue
            seen_raw_fingerprints.add(fp)
            valid_unique_exprs.append(norm_expr)

        # Preserve LLM candidate ranking order for hygienic expressions
        hygienic_valid_exprs: list[str] = []
        for norm_expr in valid_unique_exprs:
            nesting_depth, parallel_count = compute_rank_topology(norm_expr)
            if nesting_depth > 2:
                _record_rejection(
                    norm_expr,
                    "hygiene",
                    f"excessive nested rank depth (depth {nesting_depth} > 2 distorting signal distribution)",
                )
                continue
            if parallel_count > 5:
                _record_rejection(
                    norm_expr,
                    "hygiene",
                    f"excessive parallel rank count ({parallel_count} > 5 distinct rank transforms)",
                )
                continue
            if "subtract(close,open)" in norm_expr or "close-open" in norm_expr:
                _record_rejection(
                    norm_expr,
                    "hygiene",
                    "unstable close/open spread topology",
                )
                continue
            hygienic_valid_exprs.append(norm_expr)

        selected_exprs = _select_diverse_expressions(
            hygienic_valid_exprs, self.max_candidates
        )

        fallback_exclusions = list(excluded_expressions or [])
        for prior in prior_experiments or []:
            if isinstance(prior, dict):
                prior_candidate = prior.get("candidate") or {}
                prior_expression = prior_candidate.get("expression") or prior.get(
                    "expression"
                )
            else:
                prior_expression = getattr(prior, "expression", None)
                if not prior_expression:
                    prior_candidate = getattr(prior, "candidate", None)
                    prior_expression = getattr(prior_candidate, "expression", None)
            if prior_expression:
                fallback_exclusions.append(str(prior_expression))

        # In real rollout modes, semantic admission is evaluated across the
        # whole LLM batch before the first candidate is exposed downstream.
        # This prevents a syntactically valid but partial first expression
        # from hiding a later compliant expression, and gives the fallback a
        # chance to preserve every mapped intent when the provider batch is
        # entirely partial.
        canonical_card = kwargs.get("canonical_hypothesis_card")
        external_simulation = bool(kwargs.get("external_simulation")) or (
            kwargs.get("simulation_settings") is not None
        )
        # A caller that supplies a hypothesis card but omits rollout mode is
        # entering the live-capable generation path.  Keep explicit shadow
        # calls available for fixture/observability tests, while making the
        # implicit path fail closed.
        gate_mode = normalize_pipeline_mode(
            kwargs.get("pipeline_v2_mode"),
            default="enforced" if canonical_card is not None else "shadow",
        )
        if external_simulation and gate_mode == "shadow":
            gate_mode = "enforced"
        fallback_selection_seed: str | None = None
        fallback_telemetry: dict[str, Any] = {}
        fallback_candidates_override: list[str] | None = None
        if gate_mode == "enforced":
            fallback_selection_seed = kwargs.get("fallback_selection_seed")
            if fallback_selection_seed is None and not external_simulation:
                fallback_selection_seed = "|".join(
                    [
                        str(getattr(canonical_card, "card_hash", "") or ""),
                        str(hypothesis_id or ""),
                        str(context_snapshot_hash or ""),
                        str(
                            getattr(self.compiler.catalog, "catalog_version", "") or ""
                        ),
                    ]
                )
        intent_map = kwargs.get("field_intent_map")
        semantic_gate: ExpressionFeasibilityGate | None = None
        if isinstance(canonical_card, CanonicalHypothesisCard) and gate_mode in {
            "canary",
            "enforced",
        }:
            semantic_gate = feasibility_gate_cls(self.compiler.catalog, mode=gate_mode)
            semantically_admitted: list[str] = []
            for expression in selected_exprs:
                result = semantic_gate.check(
                    canonical_card,
                    expression,
                    field_intent_map=intent_map,
                    packet=actual_packet,
                    prior_experiments=prior_experiments,
                )
                if result.passed or (
                    getattr(result, "blocking_gate", None) == "REQUIRED_INTENT_COVERAGE"
                    and getattr(result, "coverage", None)
                    and getattr(result.coverage, "covered_intents", None)
                ):
                    semantically_admitted.append(expression)
                else:
                    _record_rejection(
                        expression,
                        "semantic_rejection",
                        "; ".join(result.reasons[:4]),
                    )
            if semantically_admitted:
                novel_provider_exprs: list[str] = []
                for expression in semantically_admitted:
                    if (
                        extract_signal_structural_fingerprint(expression)
                        in historical_structural_fingerprints
                    ):
                        _record_rejection(
                            expression,
                            "structural_repeat",
                            "provider expression matches a historical structural fingerprint",
                        )
                    else:
                        novel_provider_exprs.append(expression)
                if novel_provider_exprs:
                    selected_exprs = novel_provider_exprs
                elif fallback_selection_seed is not None:
                    fallback_candidates = catalog_fallback_fn(
                        self.compiler.catalog,
                        self.max_candidates,
                        required_fields=required_intent_fields,
                        excluded_expressions=fallback_exclusions,
                        allowed_field_scope=allowed_context_fields,
                        selection_seed=fallback_selection_seed,
                        telemetry=fallback_telemetry,
                    )
                    novel_fallbacks: list[str] = []
                    for expression in fallback_candidates:
                        if (
                            extract_signal_structural_fingerprint(expression)
                            in historical_structural_fingerprints
                        ):
                            _record_rejection(
                                expression,
                                "structural_repeat",
                                "catalog fallback matches a historical structural fingerprint",
                            )
                            continue
                        if not _is_in_expression_context(expression):
                            _record_rejection(
                                expression,
                                "out_of_context",
                                "catalog fallback referenced a field outside the active scope",
                            )
                            continue
                        fallback_result = semantic_gate.check(
                            canonical_card,
                            expression,
                            field_intent_map=intent_map,
                            packet=actual_packet,
                            prior_experiments=prior_experiments,
                        )
                        if fallback_result.passed:
                            novel_fallbacks.append(expression)
                        else:
                            _record_rejection(
                                expression,
                                "semantic_fallback_rejection",
                                "; ".join(fallback_result.reasons[:4]),
                            )
                    if novel_fallbacks:
                        selected_exprs = novel_fallbacks
                    else:
                        selected_exprs = semantically_admitted
                else:
                    _record_reason(
                        "structural_repeat_exhausted",
                        "all provider expressions match historical structural fingerprints",
                    )
                    selected_exprs = []
            elif fallback_selection_seed is not None:
                fallback_candidates = catalog_fallback_fn(
                    self.compiler.catalog,
                    self.max_candidates,
                    required_fields=required_intent_fields,
                    excluded_expressions=fallback_exclusions,
                    allowed_field_scope=allowed_context_fields,
                    selection_seed=fallback_selection_seed,
                    telemetry=fallback_telemetry,
                )
                if not fallback_candidates:
                    _record_reason(
                        "fallback_unavailable",
                        "catalog fallback returned no expressions after historical exclusions",
                    )
                selected_exprs = []
                for expression in fallback_candidates:
                    if not _is_in_expression_context(expression):
                        _record_rejection(
                            expression,
                            "out_of_context",
                            "catalog fallback referenced a field outside the active scope",
                        )
                        continue
                    fallback_result = semantic_gate.check(
                        canonical_card,
                        expression,
                        field_intent_map=intent_map,
                        packet=actual_packet,
                        prior_experiments=prior_experiments,
                    )
                    if fallback_result.passed:
                        selected_exprs.append(expression)
                    else:
                        _record_rejection(
                            expression,
                            "semantic_fallback_rejection",
                            "; ".join(fallback_result.reasons[:4]),
                        )
            else:
                _record_reason(
                    "semantic_admission_failed",
                    "no provider expressions passed semantic feasibility admission",
                )
                selected_exprs = []

        for index, expression in enumerate(selected_exprs):
            # ADR-212: Pure LLM formula sovereignty (never mechanically mutate LLM expression)
            val = self.compiler.validate(expression)
            if val.valid:
                expression = val.normalized_expression

            entropy = uuid.uuid4().hex[:6]
            clean_pkt = re.sub(r"[^a-zA-Z0-9_-]", "", actual_packet.packet_id)[:24]
            cand_id = f"candidate-{clean_pkt}-{index + 1}-{entropy}"
            if len(cand_id) > 48:
                cand_id = cand_id[:48]
            candidate = self.compiler.compile(
                candidate_id=cand_id,
                expression=expression,
                lineage=[actual_packet.packet_id, lineage_id, self.prompt_version],
                hypothesis_id=hypothesis_id,
            )
            seen.add(candidate.fingerprint)
            candidates.append(candidate)

        if not candidates and not external_simulation:
            fallbacks = fallback_candidates_override
            if fallbacks is None:
                fallbacks = catalog_fallback_fn(
                    self.compiler.catalog,
                    self.max_candidates,
                    required_fields=required_intent_fields,
                    excluded_expressions=fallback_exclusions,
                    allowed_field_scope=allowed_context_fields,
                    selection_seed=fallback_selection_seed,
                    telemetry=fallback_telemetry,
                )
            context_fallbacks: list[str] = []
            for expression in fallbacks:
                if _is_in_expression_context(expression):
                    context_fallbacks.append(expression)
                else:
                    _record_rejection(
                        expression,
                        "out_of_context",
                        "catalog fallback referenced a field outside the active scope",
                    )
            fallbacks = context_fallbacks
            if semantic_gate is not None and isinstance(
                canonical_card, CanonicalHypothesisCard
            ):
                admitted_fallbacks: list[str] = []
                for expression in fallbacks:
                    fallback_result = semantic_gate.check(
                        canonical_card,
                        expression,
                        field_intent_map=intent_map,
                        packet=actual_packet,
                        prior_experiments=prior_experiments,
                    )
                    if fallback_result.passed:
                        admitted_fallbacks.append(expression)
                    else:
                        _record_rejection(
                            expression,
                            "semantic_fallback_rejection",
                            "; ".join(fallback_result.reasons[:4]),
                        )
                fallbacks = admitted_fallbacks
            if not fallbacks:
                _record_reason(
                    "fallback_unavailable",
                    "catalog fallback returned no expressions after scope and semantic filtering",
                )

            for fb_idx, expression in enumerate(fallbacks):
                if len(candidates) >= self.max_candidates:
                    break
                entropy = uuid.uuid4().hex[:6]
                clean_pkt = re.sub(r"[^a-zA-Z0-9_-]", "", actual_packet.packet_id)[:20]
                cand_id = f"candidate-{clean_pkt}-fb-{fb_idx + 1}-{entropy}"
                if len(cand_id) > 48:
                    cand_id = cand_id[:48]
                candidate = self.compiler.compile(
                    candidate_id=cand_id,
                    expression=expression,
                    lineage=[actual_packet.packet_id, self.prompt_version],
                )
                if candidate.fingerprint not in seen:
                    seen.add(candidate.fingerprint)
                    candidates.append(candidate)

        usage_data = dict(getattr(self.client, "last_usage", {}) or {})
        total_prompt_str = f"{system_prompt}\n\n{user_prompt}"
        usage_data["prompt_tokens_est"] = float(len(total_prompt_str.split()) * 1.3)
        usage_data["prompt_fields_count"] = float(len(prompt_fields))
        usage_data["regular_inputs_only"] = 1.0
        usage_data["event_fields_excluded_count"] = float(
            len(compatibility.get("event_fields_excluded", []) or [])
        )
        usage_data["incompatible_required_intent_fields_count"] = float(
            len(incompatible_required_intent_fields)
        )
        if compat_score is not None:
            usage_data["compatibility_score"] = float(compat_score)
        if is_supported is not None:
            usage_data["is_supported"] = 1.0 if is_supported else 0.0
        if fallback_telemetry:
            usage_data["fallback_pool_size"] = float(
                fallback_telemetry.get("pool_size", 0)
            )
            usage_data["fallback_selected_count"] = float(
                fallback_telemetry.get("selected_count", 0)
            )
            usage_data["fallback_required_field_preservation"] = (
                1.0
                if fallback_telemetry.get("required_field_preservation") is True
                else 0.0
            )

        expression_coverage: ExpressionCoverage | None = None
        card = kwargs.get("canonical_hypothesis_card")
        if isinstance(card, CanonicalHypothesisCard) and candidates:
            gate = feasibility_gate_cls(self.compiler.catalog, mode=gate_mode).check(
                card,
                candidates[0].expression,
                field_intent_map=kwargs.get("field_intent_map"),
                packet=actual_packet,
                prior_experiments=prior_experiments,
            )
            expression_coverage = gate.coverage

        return GenerationResult(
            prompt_version=self.prompt_version,
            prompt_hash=prompt_hash,
            model_name=str(
                getattr(self.client, "current_model_name", "openai-compatible-model")
            )
            if isinstance(getattr(self.client, "current_model_name", None), str)
            else "openai-compatible-model",
            generated_at=datetime.now(timezone.utc),
            candidates=candidates,
            rejected_expressions=rejected,
            usage=usage_data,
            fallback_telemetry=dict(fallback_telemetry),
            selected_prompt_fields=raw_selected_prompt_fields,
            required_intent_fields=list(required_intent_fields),
            allocation_candidate_fields=list(regular_allocation_candidate_fields),
            unresolved_allocation_fields=list(unresolved_allocation_fields),
            allocation_diagnostics=list(allocation_diagnostics[:8]),
            authoritative_scope_fields=list(
                dict.fromkeys(
                    [*required_intent_fields, *regular_allocation_candidate_fields]
                )
            ),
            regular_inputs_only=True,
            excluded_field_names=list(sim_excluded_fields or []),
            incompatible_required_intent_fields=list(
                incompatible_required_intent_fields
            ),
            rejection_reasons=dict(rejection_reasons),
            rejection_diagnostics=list(rejection_diagnostics),
            historical_exclusion_count=len(historical_expressions),
            compatibility_score=compat_score,
            is_supported=is_supported,
            expression_coverage=expression_coverage,
        )
