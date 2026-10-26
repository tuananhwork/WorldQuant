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
    build_options_sparsity_safeguard_directive,
    check_options_coverage_sparsity,
    compress_research_evidence,
    extract_academic_math_context,
    extract_signal_structural_fingerprint,
    is_field_incompatible_with_short_horizon,
    is_short_horizon_context,
)
from brain_research.application.generation.diversity import (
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
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_contracts import (
    ExpressionFeasibilityGate,
    normalize_pipeline_mode,
)
from brain_research.config import load_settings
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
)
from brain_research.domain.expression_limits import SPARSE_COVERAGE_THRESHOLD
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CanonicalHypothesisCard,
    ExpressionCoverage,
    ResearchPacket,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.generation import (
    AlphaGenerationInput,
    AlphaGenerationTask,
)

logger = logging.getLogger(__name__)


class _GenerationPass:
    """Phase state for one AlphaGenerator.generate pass (method-object form of the former method)."""

    def __init__(self, gen: "AlphaGenerator") -> None:
        self.gen = gen
        self.prompt_fields: Any
        self.prior: Any
        self.prior_cand: Any
        self.prior_candidate: Any
        self.prior_expression: Any
        self.p_hyp: Any
        self.p_expr: Any

    def run(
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
        self.packet = packet
        self.mode = mode
        self.parent_candidate = parent_candidate
        self.mutation_targets = mutation_targets
        self.ast_distance_constraints = ast_distance_constraints
        self.prior_experiments = prior_experiments
        self.cartography = cartography
        self.known_correlations = known_correlations
        self.memory = memory
        self.topic = topic
        self.regime = regime
        self.policy = policy
        self.excluded_expressions = excluded_expressions
        self.temperature = temperature
        self.reflection_directives = reflection_directives
        self.diagnostic_culprits = diagnostic_culprits
        self.negative_constraints = negative_constraints
        self.excluded_field_names = excluded_field_names
        self.failure_context = failure_context
        self.kwargs = kwargs
        self.actual_packet: ResearchPacket
        self._unpack_request()

        self._init_generation_context()

        self._resolve_allocation_fields()
        # ADR-131: Enforce hard minimum coverage (0.65 for TOP3000 / standard universes)
        # to eliminate low-coverage datafields that cause NaN dropping on large cross-sections.
        self._resolve_field_scope()

        self._select_prompt_fields()
        self._read_intent_bindings()

        self._apply_intent_compatibility()
        self._derive_allowed_context_fields()
        self._build_intent_contract_section()

        self._build_feedback_sections()

        self._build_failure_and_catalog_sections()

        self._build_allocation_section()

        self._assemble_runtime_prompt()

        # Determine normalized trade polarity (ADR-202)
        self._append_polarity_directive()

        # Concept-to-Datafield Interaction Mapping (ADR-202)
        self._append_concept_sections()

        self._append_feedback_sections()

        self._finalize_prompt()
        # The selector/compiler is the sole compatibility authority. Never
        # recompute from selected fields here: doing so can erase mandatory
        # driver failures (for example an unsupported SHORT_INTEREST category).
        self._normalize_compatibility()

        # ADR-205: Execute via typed AlphaGenerationTask with reprompting
        self._build_prompt_metadata()
        self._run_generation_task()
        self._collect_historical_expressions()

        # Historical structural fingerprints (topology skeletons) should only track
        # prior experiments belonging to the active hypothesis scope.
        # Global excluded_expressions from unrelated historical packets/categories must not ban
        # standard group_neutralize/decay wrappers for a brand new hypothesis exploring fresh datafields!
        self._collect_structural_fingerprints()

        # The live model can satisfy the semantic contract with an unstable

        # Derive catalog operator families/categories
        self._validate_response_expressions()

        # Preserve LLM candidate ranking order for hygienic expressions
        self._filter_hygienic_expressions()

        # In real rollout modes, semantic admission is evaluated across the
        # whole LLM batch before the first candidate is exposed downstream.
        # This prevents a syntactically valid but partial first expression
        # from hiding a later compliant expression.
        self._apply_semantic_gate()

        self._compile_candidates()

        return self._build_result()

    def _is_regular_catalog_field(self, field_name: str) -> bool:
        field = next(
            (
                item
                for item in self.gen.compiler.catalog.fields
                if item.name == field_name
            ),
            None,
        )
        return field is None or getattr(field, "is_event", False) is not True

    def _record_rejection(
        self,
        expression: str | None,
        reason: str,
        detail: str | None = None,
    ) -> None:
        self.rejection_reasons[reason] = self.rejection_reasons.get(reason, 0) + 1
        if expression is not None:
            self.rejected.append(expression)
        if len(self.rejection_diagnostics) >= self.diagnostic_sample_limit:
            return
        item = {"reason": reason}
        if expression is not None:
            item["expression"] = str(expression)[:600]
        if detail:
            item["detail"] = str(detail)[:512]
        self.rejection_diagnostics.append(item)

    def _record_reason(self, reason: str, detail: str | None = None) -> None:
        self._record_rejection(None, reason, detail)

    def _is_historical_expression(self, expression: str) -> bool:
        validation = self.gen.compiler.validate(expression)
        if not validation.valid:
            return False
        fingerprint = hashlib.sha256(
            validation.normalized_expression.encode("utf-8")
        ).hexdigest()
        return fingerprint in self.historical_fingerprints

    def _is_in_expression_context(self, expression: str) -> bool:
        validation = self.gen.compiler.validate(expression)
        if not validation.valid:
            return False
        referenced_fields = {
            str(field).lower() for field in validation.referenced_fields
        } - self.catalog_group_fields
        return not self.enforce_context_fields or not (
            referenced_fields - self.allowed_context_fields
        )

    def _unpack_request(self) -> None:
        """Unpack a GenerationRequest into the pass parameters."""
        if isinstance(self.packet, GenerationRequest):
            self.req = self.packet
            self.actual_packet = self.req.packet
            self.mode = self.req.mode
            self.parent_candidate = self.req.parent_candidate
            self.mutation_targets = self.req.mutation_targets
            self.prior_experiments = self.req.prior_experiments
            self.cartography = self.req.cartography
            self.known_correlations = self.req.known_correlations
            self.memory = self.req.memory
            self.topic = self.req.topic
            self.regime = self.req.regime
            self.policy = self.req.policy
            self.excluded_expressions = self.req.excluded_expressions
            self.temperature = self.req.temperature
            self.reflection_directives = self.req.reflection_directives
            self.diagnostic_culprits = self.req.diagnostic_culprits
            self.negative_constraints = self.req.negative_constraints
            self.excluded_field_names = self.req.excluded_field_names
            self.failure_context = self.req.failure_context
            self.kwargs = {
                "region": self.req.region,
                "delay": self.req.delay,
                "universe": self.req.universe,
                "target_keywords": self.req.target_keywords,
                "target_categories": self.req.target_categories,
                "allocation_contract": self.req.allocation_contract,
                "simulation_settings": self.req.simulation_settings,
                "canonical_hypothesis_card": self.req.canonical_hypothesis_card,
                "field_intent_map": self.req.field_intent_map,
                "pipeline_v2_mode": self.req.pipeline_v2_mode,
                "quarantined_fields": self.req.quarantined_fields,
                "selected_prompt_fields": self.req.selected_prompt_fields,
                "force_subspace": self.req.force_subspace,
                "expected_direction": self.req.expected_direction,
                "concept_mappings": self.req.concept_mappings,
                **self.kwargs,
            }
        else:
            self.actual_packet = self.packet

    def _init_generation_context(self) -> None:
        """Resolve hooks, lineage, simulation targets, horizon and topic flags."""
        import brain_research.application.generation as _pkg

        self.raw_select = self.kwargs.get("select_prompt_fields_fn") or getattr(
            _pkg, "_select_prompt_fields", _select_prompt_fields
        )
        self.select_prompt_fields_fn: Callable[..., Any] = (
            self.raw_select if callable(self.raw_select) else _select_prompt_fields
        )
        self.feasibility_gate_cls = getattr(
            _pkg, "ExpressionFeasibilityGate", ExpressionFeasibilityGate
        )

        self.is_exploitation = self.mode == "exploitation"
        self.evidence_section = compress_research_evidence(self.actual_packet)
        self.hypothesis_id = getattr(self.actual_packet, "hypothesis_id", None)
        self.lineage_id = (
            getattr(self.actual_packet, "lineage_id", None)
            or self.actual_packet.packet_id
        )
        self.context_snapshot_hash = getattr(
            self.actual_packet, "context_snapshot_hash", None
        )
        if self.context_snapshot_hash is None:
            self.context_snapshot_hash = hashlib.sha256(
                json.dumps(
                    self.actual_packet.model_dump(mode="json"),
                    sort_keys=True,
                    separators=(",", ":"),
                ).encode()
            ).hexdigest()
        self.sim_region = (
            self.kwargs.get("region")
            or (getattr(self.policy, "target_region", None) if self.policy else None)
            or "USA"
        )
        self.sim_delay = self.kwargs.get("delay")
        if self.sim_delay is None and self.policy is not None:
            self.raw_d = getattr(self.policy, "target_delay", None)
            self.sim_delay = (
                int(self.raw_d)
                if self.raw_d is not None and str(self.raw_d).isdigit()
                else 1
            )
        elif self.sim_delay is None:
            self.sim_delay = 1
        self.sim_universe = (
            self.kwargs.get("universe")
            or (getattr(self.policy, "target_universe", None) if self.policy else None)
            or "TOP3000"
        )
        self._init_horizon_context()

    def _resolve_allocation_fields(self) -> None:
        """Resolve allocation candidate fields and split regular/event fields."""
        self.allocation_candidate_fields, self.unresolved_allocation_fields = (
            _resolve_catalog_fields(
                self.gen.compiler.catalog,
                self.allocation_contract_data.get("candidate_fields", []),
            )
        )
        if self.short_horizon:
            self.cleaned_alloc: list[str] = []
            for name in self.allocation_candidate_fields:
                self.meta = next(
                    (
                        item
                        for item in self.gen.compiler.catalog.fields
                        if item.name == name
                    ),
                    None,
                )
                if is_field_incompatible_with_short_horizon(
                    name, self.meta, is_pure_liquidity_topic=self.is_pure_liq
                ):
                    if name not in self.unresolved_allocation_fields:
                        self.unresolved_allocation_fields.append(name)
                else:
                    self.cleaned_alloc.append(name)
            self.allocation_candidate_fields = self.cleaned_alloc

        self.allocation_diagnostics: list[dict[str, str]] = [
            {"field": name, "reason": "unresolved_catalog_field"}
            for name in self.unresolved_allocation_fields
        ]

        self.regular_allocation_candidate_fields = [
            name
            for name in self.allocation_candidate_fields
            if self._is_regular_catalog_field(name)
        ]
        self.event_allocation_fields = [
            name
            for name in self.allocation_candidate_fields
            if not self._is_regular_catalog_field(name)
        ]
        for name in self.event_allocation_fields:
            if name not in self.unresolved_allocation_fields:
                self.unresolved_allocation_fields.append(name)
            self.allocation_diagnostics.append(
                {"field": name, "reason": "event_field_excluded"}
            )

    def _resolve_field_scope(self) -> None:
        """Resolve coverage floor, exclusions and the custom prompt-field selection."""
        self.default_min_cov = (
            0.65
            if str(self.sim_universe).upper()
            in ("TOP3000", "TOP2000", "TOP1000", "TOP500", "")
            else 0.50
        )
        self.sim_min_cov = self.kwargs.get("min_coverage", self.default_min_cov)
        self.sim_excluded_fields = (
            self.excluded_field_names
            if self.excluded_field_names is not None
            else self.kwargs.get("excluded_field_names")
        )
        self.quarantined_fields = self.kwargs.get("quarantined_fields")
        if self.negative_constraints is None:
            self.negative_constraints = self.kwargs.get("negative_constraints")

        self.pre_field_intent_map = self.kwargs.get("field_intent_map")
        self.pre_req_fields: list[str] = []
        if self.pre_field_intent_map is not None:
            self.bindings = getattr(self.pre_field_intent_map, "bindings", None)
            if self.bindings is None and isinstance(self.pre_field_intent_map, dict):
                self.bindings = self.pre_field_intent_map.get("bindings", [])
            for self.b in self.bindings or []:
                self.selected = (
                    getattr(self.b, "selected_fields", None)
                    if not isinstance(self.b, dict)
                    else self.b.get("selected_fields")
                )
                for f in self.selected or []:
                    self.pre_req_fields.append(str(f))

        if self.sim_excluded_fields and self.pre_req_fields:
            self.sim_excluded_fields = [
                f
                for f in self.sim_excluded_fields
                if str(f).lower() not in {p.lower() for p in self.pre_req_fields}
            ]

        self.effective_excluded = list(
            set(
                (list(self.sim_excluded_fields) if self.sim_excluded_fields else [])
                + (list(self.quarantined_fields) if self.quarantined_fields else [])
            )
        )

        self.raw_custom = self.kwargs.get("selected_prompt_fields")
        if self.raw_custom is None and hasattr(
            self.actual_packet, "selected_prompt_fields"
        ):
            self.val = getattr(self.actual_packet, "selected_prompt_fields", None)
            if isinstance(self.val, (list, tuple, set)) and self.val:
                self.raw_custom = self.val
        self.filtered_custom: list[str] | None = None
        if isinstance(self.raw_custom, (list, tuple, set)) and self.raw_custom:
            # [GUARD:QUARANTINE] Purge effective exclusions including quarantined fields
            self.effective_lower = {
                str(f).strip().lower() for f in self.effective_excluded
            }
            self.filtered_custom = [
                str(f)
                for f in self.raw_custom
                if str(f).strip().lower() not in self.effective_lower
            ]

    def _select_prompt_fields(self) -> None:
        """Choose the prompt fields from the custom selection or the field selector."""
        if self.filtered_custom:
            # Sovereign DataCartographer Primacy (ADR-182):
            # Directly consume verified fields from DataCartographyContract after purging exclusions.
            self.prompt_fields = CompatibleFieldList(
                self.filtered_custom[:20],
                compatibility={
                    "catalog_supported": True,
                    "is_supported": True,
                    "catalog_support_basis": "DATACARTOGRAPHER_CONTRACT",
                },
            )
        else:
            self.prompt_fields = self.select_prompt_fields_fn(
                self.gen.compiler.catalog,
                self.actual_packet,
                topic=self.topic,
                max_fields=20,
                region=str(self.sim_region) if self.sim_region else None,
                delay=self.sim_delay,
                universe=str(self.sim_universe) if self.sim_universe else None,
                min_coverage=self.sim_min_cov,
                target_keywords=self.sim_keywords,
                target_categories=self.sim_categories,
                excluded_field_names=self.effective_excluded,
                quarantined_fields=self.quarantined_fields,
                expected_lineage_id=getattr(self.actual_packet, "lineage_id", None),
                expected_context_snapshot_hash=getattr(
                    self.actual_packet, "context_snapshot_hash", None
                ),
                regular_inputs_only=True,
            )

    def _read_intent_bindings(self) -> None:
        """Read the field-intent map and resolve required/contract fields."""
        self.field_intent_map = self.kwargs.get("field_intent_map")
        self.intent_map_status = ""
        self.intent_bindings: list[Any] = []
        if self.field_intent_map is not None:
            self.bindings = getattr(self.field_intent_map, "bindings", None)
            if self.bindings is None and isinstance(self.field_intent_map, dict):
                self.bindings = self.field_intent_map.get("bindings", [])
            self.intent_bindings = list(self.bindings or [])
            self.raw_status = getattr(self.field_intent_map, "status", None)
            if isinstance(self.field_intent_map, dict):
                self.raw_status = self.field_intent_map.get("status", self.raw_status)
            self.intent_map_status = str(
                getattr(self.raw_status, "value", self.raw_status) or ""
            ).upper()

        # A SUPPORTED map is the only authoritative intent binding.  Partial or
        # unsupported mappings may still be rendered when their names resolve,
        # but they cannot expand the required semantic scope.
        self.required_intent_fields: list[str] = []
        self.prompt_contract_fields: list[str] = []
        self.incompatible_required_intent_fields: list[str] = []
        for self.binding in self.intent_bindings:
            self.selected = getattr(self.binding, "selected_fields", None)
            self.intent = getattr(self.binding, "intent", None)
            self.mapping_kind = getattr(self.binding, "mapping_kind", None)
            if isinstance(self.binding, dict):
                self.selected = self.binding.get("selected_fields", [])
                self.intent = self.binding.get("intent")
                self.mapping_kind = self.binding.get("mapping_kind")
            self.binding_is_supported = (
                str(
                    getattr(self.mapping_kind, "value", self.mapping_kind) or ""
                ).upper()
                != "UNSUPPORTED"
            )
            self.resolved, self._ = _resolve_catalog_fields(
                self.gen.compiler.catalog, self.selected or []
            )
            if self.binding_is_supported:
                for name in self.resolved:
                    if not self._is_regular_catalog_field(name):
                        if name not in self.incompatible_required_intent_fields:
                            self.incompatible_required_intent_fields.append(name)
                        continue
                    self.meta = next(
                        (
                            item
                            for item in self.gen.compiler.catalog.fields
                            if item.name == name
                        ),
                        None,
                    )
                    if self.short_horizon and is_field_incompatible_with_short_horizon(
                        name, self.meta
                    ):
                        continue
                    if name not in self.prompt_contract_fields:
                        self.prompt_contract_fields.append(name)
                    if (
                        self.intent_map_status == "SUPPORTED"
                        and name not in self.required_intent_fields
                    ):
                        self.required_intent_fields.append(name)

    def _apply_intent_compatibility(self) -> None:
        """Apply intent-map authority to the prompt-field compatibility."""
        self.compatibility = dict(
            getattr(self.prompt_fields, "compatibility", {}) or {}
        )
        self.intent_map_is_authoritative = (
            self.intent_map_status == "SUPPORTED"
            and bool(self.required_intent_fields)
            and all(
                name in self.gen.compiler.catalog.field_names
                for name in self.required_intent_fields
            )
        )
        if self.intent_map_is_authoritative:
            # The raw research keywords are discovery hints, not the
            # authoritative semantic contract.  FieldIntentMapper has
            # already resolved them to catalog-backed direct/proxy fields;
            # carrying that decision across this boundary prevents a
            # second lexical gate from rejecting valid proxy mappings.
            self.compatibility.update(
                {
                    "catalog_supported": True,
                    "is_supported": True,
                    "catalog_support_basis": "SUPPORTED_FIELD_INTENT_MAP",
                    "field_intent_map_status": self.intent_map_status,
                }
            )
        if (
            self.intent_map_status == "SUPPORTED"
            and self.incompatible_required_intent_fields
        ):
            self.incompatible_names = ", ".join(
                self.incompatible_required_intent_fields
            )
            raise GenerationScopeUnsupportedError(
                "REGULAR_INPUT_SCOPE_UNSUPPORTED: SUPPORTED field intent map resolves "
                "one or more required intents to event-only fields; regular expression "
                f"generation cannot use them; incompatible_required_intent_fields={self.incompatible_names}",
                incompatible_required_intent_fields=self.incompatible_required_intent_fields,
                unresolved_allocation_fields=self.unresolved_allocation_fields,
                allocation_diagnostics=self.allocation_diagnostics,
            )
        self.compatibility.update(
            {
                "regular_inputs_only": True,
                "incompatible_required_intent_fields": list(
                    self.incompatible_required_intent_fields
                ),
                "event_fields_excluded": list(
                    self.compatibility.get("event_fields_excluded", []) or []
                ),
            }
        )

    def _derive_allowed_context_fields(self) -> None:
        """Cap the prompt fields and derive the allowed expression context fields."""
        self.raw_selected_prompt_fields = list(self.prompt_fields)
        # ADR-175 Pure VFR Architecture: 100% Vector RAG Primacy.
        # Completely eliminate legacy regex contract fields (FieldIntentMapper) from prompt_fields.
        # The fields presented to the LLM are exclusively the semantic fields retrieved by VFR
        # matching the research hypothesis target_data_descriptions.
        self.max_prompt_cap = 20
        self.vfr_field_list = list(self.prompt_fields)[: self.max_prompt_cap]

        self.prompt_fields = CompatibleFieldList(
            self.vfr_field_list, compatibility=self.compatibility
        )
        self.raw_prompt_field_set = {
            str(field).lower() for field in self.raw_selected_prompt_fields
        }
        self.regular_prompt_contract_fields = {
            str(field).lower() for field in self.prompt_contract_fields
        }
        self.regular_required_intent_fields = {
            str(field).lower() for field in self.required_intent_fields
        }
        self.regular_allocation_fields = {
            str(field).lower() for field in self.regular_allocation_candidate_fields
        }
        self.canonical_group_fields = {
            "subindustry",
            "industry",
            "sector",
            "exchange",
            "market",
            "country",
        }
        self.allowed_context_fields = (
            self.raw_prompt_field_set
            | self.regular_prompt_contract_fields
            | self.regular_required_intent_fields
            | self.regular_allocation_fields
            | (self.canonical_group_fields & set(self.gen.compiler.catalog.field_names))
        )
        if (
            not self.field_intent_map
            and not self.allocation_contract_data
            and not self.sim_keywords
        ):
            self.canonical_market_fields = {
                "close",
                "open",
                "volume",
                "returns",
                "vwap",
                "high",
                "low",
            }
            self.allowed_context_fields |= self.canonical_market_fields & set(
                self.gen.compiler.catalog.field_names
            )

    def _build_intent_contract_section(self) -> None:
        """Build the intent contract prompt section and infer the category."""
        self.intent_contract_lines: list[str] = []
        for self.binding in self.intent_bindings:
            self.intent = getattr(self.binding, "intent", None)
            self.selected = getattr(self.binding, "selected_fields", None)
            self.mapping_kind = getattr(self.binding, "mapping_kind", None)
            if isinstance(self.binding, dict):
                self.intent = self.binding.get("intent")
                self.selected = self.binding.get("selected_fields", [])
                self.mapping_kind = self.binding.get("mapping_kind")
            if (
                str(
                    getattr(self.mapping_kind, "value", self.mapping_kind) or ""
                ).upper()
                == "UNSUPPORTED"
            ):
                continue
            self.resolved, self._ = _resolve_catalog_fields(
                self.gen.compiler.catalog, self.selected or []
            )
            self.prompt_field_set = {str(f).lower() for f in self.prompt_fields}
            self.resolved_regular = [
                name
                for name in self.resolved
                if self._is_regular_catalog_field(name)
                and (
                    not self.allowed_context_fields
                    or name in self.allowed_context_fields
                )
                and (
                    not self.prompt_fields or str(name).lower() in self.prompt_field_set
                )
            ]
            if self.intent and self.resolved_regular:
                self.intent_contract_lines.append(
                    f"- {self.intent}: {', '.join(self.resolved_regular)}"
                )
        if self.incompatible_required_intent_fields:
            self.compatibility["incompatible_required_intent_fields"] = list(
                self.incompatible_required_intent_fields
            )
        self.intent_contract_section = ""
        if self.intent_contract_lines:
            self.intent_contract_instruction = (
                "Construct FASTEXPR candidate expressions incorporating the target economic intents listed below using catalog-supported fields. "
                "Combine complementary factors where appropriate. Keep AST depth <= 8.\n"
                "RECOMMENDED INTENT GUIDANCE:\n"
                "The economic hypothesis suggests focusing on concepts related to the mapped intents below.\n"
                "Use these fields if they directly express the anomaly, but you are free to combine any allowed fields from the catalog.\n"
            )
            self.intent_contract_section = (
                "SEMANTIC INTENT CONTRACT:\n"
                + self.intent_contract_instruction
                + "\n".join(self.intent_contract_lines)
            )
        self.category_inferred = self.topic
        if (
            not self.category_inferred
            and self.cartography is not None
            and hasattr(self.cartography, "infer_category")
        ):
            self.category_inferred = str(
                self.cartography.infer_category(" ".join(self.prompt_fields))
            )

    def _build_feedback_sections(self) -> None:
        """Build exploitation, prior-experiment, correlation and cartography sections."""
        self.parent_telemetry_section = ""
        if self.is_exploitation:
            self.parent_item = (
                self.parent_candidate
                or self.kwargs.get("parent_experiment")
                or self.kwargs.get("parent_alpha")
                or (self.prior_experiments[-1] if self.prior_experiments else None)
            )
            if self.parent_item is not None:
                self.parent_telemetry_section = self.gen._build_parent_telemetry(
                    parent_candidate=self.parent_item,
                    policy=self.policy,
                    mutation_targets=self.mutation_targets,
                )

        self.feedback_section = ""
        self.exhaustion_map_section = ""
        # Every post-simulation generation must see compact outcome telemetry.
        # Keep the payload bounded through _build_prior_feedback (top 2 items)
        # instead of dropping feedback once the history grows beyond one
        # experiment.  Without this, Band 1 can keep emitting fresh formulas
        # while being blind to the failures it is supposed to improve on.
        if self.prior_experiments:
            self.feedback_section = _build_prior_feedback(
                prior_experiments=list(self.prior_experiments),
                policy=self.policy,
                current_hypothesis=self.actual_packet.hypothesis,
                target_fields=self.prompt_fields,
                category=self.category_inferred,
                memory=self.memory,
                catalog_version=getattr(
                    self.gen.compiler.catalog, "catalog_version", None
                ),
                settings=getattr(self.gen.compiler.catalog, "settings", None),
                regime=self.regime,
            )
            if self.feedback_section:
                self.feedback_section = (
                    "Prior Simulation Results & Metric Feedback:\nPrior Simulation Telemetry:\n"
                    + self.feedback_section
                )

            # ADR-177: Compute empirical field-pair exhaustion and saturation map
            self.exhaustion_analysis = analyze_field_cluster_exhaustion(
                prior_experiments=self.prior_experiments,
                active_fields=self.prompt_fields,
            )
            self.exhaustion_map_section = build_field_exhaustion_feedback(
                self.exhaustion_analysis
            )

        self.corr_data = self.known_correlations
        if self.corr_data is None and self.memory is not None:
            self.corr_data = getattr(self.memory, "known_correlations", None)
        if self.corr_data is None and hasattr(self.cartography, "known_correlations"):
            self.corr_data = getattr(self.cartography, "known_correlations", None)
        if self.corr_data is None and hasattr(self.cartography, "memory"):
            self.corr_data = getattr(
                getattr(self.cartography, "memory"), "known_correlations", None
            )

        self.cartography_section = _build_cartography_feedback(
            self.cartography, known_correlations=None
        )
        self.correlation_section = _build_correlation_feedback(self.corr_data)

        self.abstract_grammar_section = build_abstract_operator_grammar_and_intuition()

    def _build_failure_and_catalog_sections(self) -> None:
        """Build the failure-context and catalog metadata sections."""
        self.failure_context_section = ""
        self.fc = (
            self.failure_context
            if self.failure_context is not None
            else self.kwargs.get("failure_context")
        )
        if self.fc:
            if isinstance(self.fc, dict):
                self.fc_code = self.fc.get("failure_code")
                self.fc_obs = self.fc.get("observed_metric")
                self.fc_thresh = self.fc.get("active_threshold")
                self.fc_delta = self.fc.get("signed_delta")
                self.fc_obs_dict = self.fc.get("observed_metrics") or {}
                self.fc_deltas_dict = self.fc.get("signed_deltas") or {}
            else:
                self.fc_code = getattr(self.fc, "failure_code", None)
                self.fc_obs = getattr(self.fc, "observed_metric", None)
                self.fc_thresh = getattr(self.fc, "active_threshold", None)
                self.fc_delta = getattr(self.fc, "signed_delta", None)
                self.fc_obs_dict = getattr(self.fc, "observed_metrics", {}) or {}
                self.fc_deltas_dict = getattr(self.fc, "signed_deltas", {}) or {}

            self.fc_lines = ["OBSERVED FAILURE CONTEXT & METRIC DELTAS:"]
            if self.fc_code:
                self.fc_lines.append(f"- Failure Code: {self.fc_code}")
            if self.fc_obs is not None and self.fc_thresh is not None:
                self.fc_lines.append(
                    f"- Metric Diagnostic: Observed={self.fc_obs:.4f}, Threshold={self.fc_thresh:.4f}, Signed Delta={self.fc_delta if self.fc_delta is not None else 0.0:.4f}"
                )
            if self.fc_deltas_dict:
                self.delta_items = [
                    f"{k}: delta={v:.4f}"
                    for k, v in self.fc_deltas_dict.items()
                    if isinstance(v, (int, float))
                ]
                if self.delta_items:
                    self.fc_lines.append(
                        f"- Metric Deltas: {', '.join(self.delta_items)}"
                    )
            if self.fc_obs_dict and not (
                self.fc_obs is not None and self.fc_thresh is not None
            ):
                self.obs_items = [
                    f"{k}={v:.4f}"
                    for k, v in self.fc_obs_dict.items()
                    if isinstance(v, (int, float))
                ]
                if self.obs_items:
                    self.fc_lines.append(
                        f"- Observed Metrics: {', '.join(self.obs_items)}"
                    )

            if len(self.fc_lines) > 1:
                self.failure_context_section = "\n".join(self.fc_lines)

        # Extract catalog metadata dynamically
        self.cat_op_categories = sorted(
            {op.category for op in self.gen.compiler.catalog.operators if op.category}
        )
        self.cat_field_categories = sorted(
            {
                f.category.upper()
                for f in self.gen.compiler.catalog.fields
                if f.category
                and str(f.category).lower() not in ("unknown", "other", "")
            }
        )
        self.catalog_meta_parts: list[str] = []
        if self.cat_op_categories:
            self.catalog_meta_parts.append(
                f"- Available Operator Categories: {', '.join(self.cat_op_categories)}"
            )
        if self.cat_field_categories:
            self.catalog_meta_parts.append(
                f"- Available Field Categories: {', '.join(self.cat_field_categories)}"
            )
        self.catalog_meta_section = "\n".join(self.catalog_meta_parts)
        if self.catalog_meta_section:
            self.catalog_meta_section = (
                f"\n\nCATALOG METADATA:\n{self.catalog_meta_section}"
            )

    def _build_allocation_section(self) -> None:
        """Build the immutable allocation contract section."""
        self.allocation_contract_section = ""
        if self.allocation_contract_data:
            self.raw_keywords = (
                self.allocation_contract_data.get("target_keywords", []) or []
            )
            self.unresolved_lower = {
                name.lower() for name in self.unresolved_allocation_fields
            }
            self.safe_keywords = [
                str(value)
                for value in self.raw_keywords
                if str(value).strip().lower() not in self.unresolved_lower
            ]
            self.prompt_field_set_lower = {str(f).lower() for f in self.prompt_fields}
            self.visible_allocation_candidate_fields = [
                f
                for f in self.regular_allocation_candidate_fields
                if str(f).lower() in self.prompt_field_set_lower
                and (
                    not self.short_horizon
                    or not is_field_incompatible_with_short_horizon(
                        f,
                        next(
                            (
                                item
                                for item in self.gen.compiler.catalog.fields
                                if item.name == f
                            ),
                            None,
                        ),
                    )
                )
            ] or [
                str(f)
                for f in self.prompt_fields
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
                    not self.short_horizon
                    or not is_field_incompatible_with_short_horizon(
                        str(f),
                        next(
                            (
                                item
                                for item in self.gen.compiler.catalog.fields
                                if item.name == str(f)
                            ),
                            None,
                        ),
                    )
                )
            ][:6]
            self.allocation_contract_section = (
                "IMMUTABLE OPPORTUNITY ALLOCATION CONTRACT:\n"
                f"- Categories: {', '.join(str(value) for value in self.allocation_contract_data.get('target_categories', []))}\n"
                f"- Keywords: {', '.join(self.safe_keywords)}\n"
                f"- Candidate fields: {', '.join(self.visible_allocation_candidate_fields)}\n"
                "Preserve this contract in the generated context; use only catalog-supported fields."
            )

    def _assemble_runtime_prompt(self) -> None:
        """Assemble the base user prompt parts and the simulation runtime section."""
        self.dynamic_exploration_section = build_dynamic_exploration_guidance(
            self.gen.compiler.catalog, self.prompt_fields
        )

        self.active_policy = (
            self.policy if self.policy is not None else self.kwargs.get("policy")
        )
        self.system_inputs = self.gen._system_prompt_inputs(
            self.actual_packet, self.active_policy
        )

        self.horizon_guidance = (
            "LOOKBACK HORIZON ALIGNMENT GUIDELINES: Select temporal lookback parameters dynamically to align with research horizon and catalog operator contracts; "
            "do not assume static lookback recipes."
        )

        self.curated_groups = (
            getattr(self.gen.compiler.catalog, "curated_grouping_fields", None)
            or [
                g
                for g in getattr(
                    self.gen.compiler.catalog,
                    "grouping_fields",
                    ["subindustry", "industry", "sector"],
                )
                if not str(g).lower().startswith("pv13_")
            ][:8]
            or ["subindustry", "industry", "sector"]
        )

        self.user_prompt_parts = [
            f"Prompt version: {self.gen.prompt_version}",
            f"Research hypothesis: {self.actual_packet.hypothesis}",
            self.evidence_section,
            _format_prompt_fields(self.gen.compiler.catalog, self.prompt_fields),
            _format_prompt_operators(
                self.gen.compiler.catalog,
                sorted(self.gen.compiler.catalog.operator_map),
            ),
            f"Allowed Grouping Fields for group operators: {', '.join(self.curated_groups)}",
            self.dynamic_exploration_section,
            self.horizon_guidance,
        ]

        self.target_univ = str(self.kwargs.get("universe") or "TOP3000")
        self.target_del = str(self.sim_delay if self.sim_delay is not None else 1)
        self.target_reg = str(self.kwargs.get("region") or "USA")
        self.raw_sim_settings = self.kwargs.get("simulation_settings")
        self.sim_settings_dict: dict[str, Any] = (
            self.raw_sim_settings if isinstance(self.raw_sim_settings, dict) else {}
        )
        self.decay_val = str(self.sim_settings_dict.get("decay", "10"))
        self.truncation_val = str(self.sim_settings_dict.get("truncation", "0.08"))

        self.runtime_env_section = (
            "SIMULATION RUNTIME ENVIRONMENT (Platform Backtest Parameters):\n"
            f"- Target Universe: {self.target_univ} (Region: {self.target_reg})\n"
            f"- Execution Latency: Delay = {self.target_del} trading day(s)\n"
            f"- Capital Position Bound: Truncation = {self.truncation_val}\n"
            f"- Execution Engine Decay: Portfolio-level linear smoothing of {self.decay_val} trading days is automatically applied by the simulator."
        )
        self.user_prompt_parts.append(self.runtime_env_section)

    def _append_polarity_directive(self) -> None:
        """Append the trade-polarity directive for the expected direction."""
        self.raw_direction = self.kwargs.get("expected_direction")
        if self.raw_direction is None and self.actual_packet is not None:
            self.raw_direction = getattr(self.actual_packet, "expected_direction", None)
        if self.raw_direction is None and self.kwargs.get("canonical_hypothesis_card"):
            self.raw_direction = getattr(
                self.kwargs["canonical_hypothesis_card"], "expected_direction", None
            )

        self.effective_direction: Literal["POSITIVE", "NEGATIVE", "NEUTRAL"] = (
            "POSITIVE"
        )
        if self.raw_direction is not None:
            self.dir_str = (
                getattr(self.raw_direction, "value", str(self.raw_direction))
                .strip()
                .lower()
            )
            if self.dir_str == "negative":
                self.effective_direction = "NEGATIVE"
            elif self.dir_str in ("neutral", "null"):
                self.effective_direction = "NEUTRAL"
            else:
                self.effective_direction = "POSITIVE"

        if self.effective_direction == "NEGATIVE":
            self.polarity_directive = (
                "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:\n"
                "- Expected Direction: NEGATIVE (Short / Inverse Return Target).\n"
                "- Formula Requirement: Assets with HIGHER calculated factor values or positive anomalies must receive LOWER algebraic output scores (rank reversal, negative scale, or subtract from benchmark). High values imply underperformance."
            )
        elif self.effective_direction == "NEUTRAL":
            self.polarity_directive = (
                "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:\n"
                "- Expected Direction: NEUTRAL (Dispersion / Relative Dislocation Target).\n"
                "- Formula Requirement: Model relative deviation from group mean, distance from rolling median, or symmetric dislocation rather than directional trend."
            )
        else:
            self.polarity_directive = (
                "TRADE POLARITY DIRECTIVE [GUARD:TRADE_POLARITY]:\n"
                "- Expected Direction: POSITIVE (Long / Direct Return Target).\n"
                "- Formula Requirement: Assets with HIGHER calculated factor values must receive HIGHER algebraic output scores (Long priority). High values imply outperformance."
            )
        self.user_prompt_parts.append(self.polarity_directive)

    def _append_concept_sections(self) -> None:
        """Append concept mappings, sparse-field and contract sections."""
        self.raw_concept_mappings = self.kwargs.get("concept_mappings")
        self.concept_mappings: dict[str, list[str]] = (
            dict(self.raw_concept_mappings)
            if isinstance(self.raw_concept_mappings, dict)
            else {}
        )
        if not self.concept_mappings and self.cartography is not None:
            self.mapped = getattr(self.cartography, "mapped_concepts", None)
            if isinstance(self.mapped, list):
                self.concept_mappings = {
                    str(getattr(m, "concept_name", f"concept_{i}")): [
                        str(f) for f in getattr(m, "selected_fields", [])
                    ]
                    for i, m in enumerate(self.mapped)
                    if getattr(m, "concept_name", None)
                    and getattr(m, "selected_fields", None)
                }

        if self.concept_mappings:
            self.mapping_lines = [
                f"  - Concept '{c_name}': {', '.join(fields)}"
                for c_name, fields in self.concept_mappings.items()
            ]
            self.concept_mapping_section = (
                "CONCEPT-TO-DATAFIELD INTERACTION MAP [GUARD:CONCEPT_MAPPINGS]:\n"
                "The following semantic concepts were mapped by the Data Cartographer to represent the core economic intuition:\n"
                + "\n".join(self.mapping_lines)
                + "\n- Mathematical Guidance: Express the interaction, ratio, or relative spread between distinct concepts "
                "(e.g., Concept A relative to Concept B) rather than grouping unrelated fields or isolating a single variable."
            )
            self.user_prompt_parts.append(self.concept_mapping_section)

        # Cross-Sectional Sparsity & Concentration Guard (ADR-202)
        self.sparse_fields: list[str] = []
        self.raw_specs = (
            getattr(self.cartography, "field_specifications", {})
            if self.cartography is not None
            else {}
        )
        for f in self.prompt_fields:
            spec = self.raw_specs.get(f) if isinstance(self.raw_specs, dict) else None
            self.is_f_sparse = False
            if spec is not None:
                self.is_f_sparse = bool(getattr(spec, "is_sparse", False))
                self.cov = getattr(spec, "coverage", 1.0)
                if self.cov is not None and float(self.cov) < SPARSE_COVERAGE_THRESHOLD:
                    self.is_f_sparse = True
            elif self.gen.compiler and self.gen.compiler.catalog:
                self.cat_field = next(
                    (
                        item
                        for item in self.gen.compiler.catalog.fields
                        if item.name == f
                    ),
                    None,
                )
                if self.cat_field:
                    self.cov = float(getattr(self.cat_field, "coverage", 1.0) or 1.0)
                    self.is_evt = bool(getattr(self.cat_field, "is_event", False))
                    if self.cov < SPARSE_COVERAGE_THRESHOLD or self.is_evt:
                        self.is_f_sparse = True
            if self.is_f_sparse:
                self.sparse_fields.append(f)

        if len(self.sparse_fields) >= 2:
            self.concentration_guard_section = (
                "CROSS-SECTIONAL SPARSITY & CONCENTRATION GUARD [GUARD:CONCENTRATION]:\n"
                f"- Sparse or event-driven fields (coverage below {SPARSE_COVERAGE_THRESHOLD:.0%}): {', '.join(self.sparse_fields)}.\n"
                "- Multiplying normalized scores of several sparse fields collapses active portfolio "
                "breadth and has produced CONCENTRATED_WEIGHT failures; choose the combination "
                "method that keeps breadth across the universe."
            )
            self.user_prompt_parts.append(self.concentration_guard_section)
        if self.allocation_contract_section:
            self.user_prompt_parts.append(self.allocation_contract_section)
        if self.intent_contract_section:
            self.user_prompt_parts.append(self.intent_contract_section)
        self.contract_fields = list(self.prompt_contract_fields)
        self.remediation_section = build_remediation_feedback(
            reflection_directives=self.reflection_directives,
            diagnostic_culprits=self.diagnostic_culprits,
            contract_fields=self.contract_fields,
        )
        self.has_options_risk, self.options_risk_fields = (
            check_options_coverage_sparsity(
                self.prompt_fields, self.gen.compiler.catalog
            )
        )
        if self.has_options_risk:
            self.options_safeguard_section = build_options_sparsity_safeguard_directive(
                has_options_risk=True, options_fields=self.options_risk_fields
            )
            if self.options_safeguard_section:
                self.user_prompt_parts.append(self.options_safeguard_section)

    def _append_feedback_sections(self) -> None:
        """Append feedback sections and negative constraints to the prompt."""
        if self.parent_telemetry_section:
            self.user_prompt_parts.append(self.parent_telemetry_section)
        if self.feedback_section:
            self.user_prompt_parts.append(self.feedback_section)
        if self.exhaustion_map_section:
            self.user_prompt_parts.append(self.exhaustion_map_section)
        if self.remediation_section:
            self.user_prompt_parts.append(self.remediation_section)
        if self.cartography_section:
            self.user_prompt_parts.append(self.cartography_section)
        if self.correlation_section:
            self.user_prompt_parts.append(self.correlation_section)
        if self.abstract_grammar_section:
            self.user_prompt_parts.append(self.abstract_grammar_section)
        if self.failure_context_section:
            self.user_prompt_parts.append(self.failure_context_section)
        # Incorporate negative constraints and subspace forcing directives
        self.neg_directives: list[str] = []
        if self.negative_constraints:
            if isinstance(self.negative_constraints, list):
                self.neg_directives.extend(
                    str(c).strip() for c in self.negative_constraints if str(c).strip()
                )
            else:
                self.neg_directives.append(str(self.negative_constraints).strip())
        elif self.excluded_expressions:
            self.clean_excluded = [
                str(e).strip() for e in self.excluded_expressions if str(e).strip()
            ]
            if self.clean_excluded:
                self.neg_directives.append(
                    "CREATIVE FACTOR SYNTHESIS DIRECTIVE:\n"
                    "Focus on novel orthogonal factor synthesis and clear economic causation derived directly from the provided hypothesis and catalog metadata. "
                    "Combine required economic intents across mapped fields dynamically."
                )

        if self.neg_directives:
            self.user_prompt_parts.append("\n\n".join(self.neg_directives))

        self.user_prompt_parts.append(
            f"Produce a concise, testable hypothesis and 1 to {self.gen.max_candidates} distinct expressions. "
            "Vary the mathematical structure across the batch without requiring any named archetype "
            "or predefined factor family. Use only the allowed fields and operators. "
            "The candidates array must not be empty."
        )

    def _finalize_prompt(self) -> None:
        """Join the prompt parts and resolve the sampling temperature."""
        self.user_prompt = "\n\n".join(self.user_prompt_parts)

        if self.temperature is not None:
            self.effective_temperature = max(0.0, min(float(self.temperature), 2.0))
        elif self.is_exploitation:
            self.effective_temperature = max(
                0.30,
                min(
                    self.gen.temperature if self.gen.temperature <= 0.50 else 0.35, 0.50
                ),
            )
        else:
            self.effective_temperature = max(
                0.70,
                min(
                    self.gen.temperature if self.gen.temperature >= 0.70 else 0.75, 0.80
                ),
            )

    def _normalize_compatibility(self) -> None:
        """Normalize compatibility telemetry and detect missing mandatory fields."""
        self.compat_dict = dict(getattr(self.prompt_fields, "compatibility", {}) or {})
        self.compat_score = getattr(self.prompt_fields, "compatibility_score", None)
        self.is_supported = getattr(self.prompt_fields, "is_supported", None)
        if self.compat_score is None:
            self.compat_score = self.compat_dict.get("compatibility_score", 0.0)
        if self.is_supported is None:
            self.is_supported = self.compat_dict.get("is_supported", False)
        # Plain lists are an explicitly tolerated legacy seam. They carry no
        # semantic gate evidence, so fail closed rather than recomputing it.
        self.is_catalog_supported = bool(
            self.compat_dict.get("catalog_supported", False)
            or self.compat_dict.get("is_supported", False)
        )
        self.compat_dict.setdefault("compatibility_score", self.compat_score)
        self.compat_dict.setdefault("is_supported", bool(self.is_supported))
        self.compat_dict.setdefault("catalog_supported", self.is_catalog_supported)
        self.compat_dict.setdefault("mandatory_status", {})
        self.compat_dict.setdefault("matched_proxies", [])
        self.compat_dict.setdefault("unmatched_proxies", [])

        self.mandatory = self.compat_dict.get("mandatory_status", {})
        self.has_missing_mandatory = bool(self.mandatory) and not all(
            self.mandatory.values()
        )
        if self.has_missing_mandatory or (
            self.allocation_contract_data and not self.is_catalog_supported
        ):
            self.missing = ", ".join(
                name for name, ok in self.mandatory.items() if not ok
            )
            self.suffix = (
                f"; missing mandatory drivers: {self.missing}" if self.missing else ""
            )
            raise CatalogContextUnsupportedError(
                "CATALOG_CONTEXT_UNSUPPORTED: the scoped catalog cannot support "
                f"the requested hypothesis{self.suffix}"
            )

    def _build_prompt_metadata(self) -> None:
        """Build prompt metadata, field specs and safe lineage identifiers."""
        self.prompt_meta = {
            "packet_id": self.actual_packet.packet_id,
            "hypothesis_id": self.hypothesis_id,
            "lineage_id": self.lineage_id,
            "context_snapshot_hash": self.context_snapshot_hash,
            "selected_prompt_fields": self.raw_selected_prompt_fields,
            "prompt_fields_count": len(self.prompt_fields),
            "mode": self.mode,
            "compatibility_score": self.compat_score,
            "is_supported": self.is_supported,
            "catalog_supported": self.compat_dict.get("catalog_supported", False),
            "catalog_support_basis": self.compat_dict.get("catalog_support_basis"),
            "field_intent_map_status": self.intent_map_status
            or self.compat_dict.get("field_intent_map_status"),
            "mandatory_status": self.compat_dict.get("mandatory_status", {}),
            "matched_proxies": self.compat_dict.get("matched_proxies", []),
            "unmatched_proxies": self.compat_dict.get("unmatched_proxies", []),
            "required_intent_fields": list(self.required_intent_fields),
            "incompatible_required_intent_fields": list(
                self.incompatible_required_intent_fields
            ),
            "allocation_candidate_fields": list(
                self.regular_allocation_candidate_fields
            ),
            "unresolved_allocation_fields": list(self.unresolved_allocation_fields),
            "allocation_diagnostics": list(self.allocation_diagnostics),
            "authoritative_scope_fields": list(
                dict.fromkeys(
                    [
                        *self.required_intent_fields,
                        *self.regular_allocation_candidate_fields,
                    ]
                )
            ),
            "allocation_contract": {
                **self.allocation_contract_data,
                "candidate_fields": list(self.regular_allocation_candidate_fields),
            },
        }
        self.field_specs_data = {}
        self.raw_field_specs = (
            getattr(self.cartography, "field_specifications", None)
            if self.cartography is not None
            else None
        )
        if isinstance(self.raw_field_specs, dict) and self.raw_field_specs:
            self.field_specs_data = {
                name: spec.model_dump(mode="json")
                if hasattr(spec, "model_dump")
                else spec
                for name, spec in self.raw_field_specs.items()
            }
        self.raw_packet_id = getattr(self.actual_packet, "packet_id", None)
        self.safe_packet_id = (
            self.raw_packet_id if isinstance(self.raw_packet_id, str) else None
        )
        self.safe_hyp_id = (
            self.hypothesis_id if isinstance(self.hypothesis_id, str) else None
        )
        self.safe_lin_id = self.lineage_id if isinstance(self.lineage_id, str) else None
        self.safe_ctx_hash = (
            self.context_snapshot_hash
            if isinstance(self.context_snapshot_hash, str)
            else None
        )
        self.safe_refl_directives = (
            [str(d) for d in self.reflection_directives]
            if isinstance(self.reflection_directives, (list, tuple, set))
            else (
                [str(self.reflection_directives)] if self.reflection_directives else []
            )
        )

    def _run_generation_task(self) -> None:
        """Run the generation task and reconcile response lineage ids."""
        self.gen_input = AlphaGenerationInput(
            hypothesis_statement=str(self.actual_packet.hypothesis or ""),
            hypothesis_id=self.safe_hyp_id,
            expected_direction=self.effective_direction,
            lineage_id=self.safe_lin_id,
            context_snapshot_hash=self.safe_ctx_hash,
            packet_id=self.safe_packet_id,
            candidate_fields=list(self.prompt_fields),
            concept_mappings=self.concept_mappings,
            allowed_operators=sorted(self.gen.compiler.catalog.operator_map.keys()),
            grouping_fields=[str(g) for g in self.curated_groups],
            field_specifications=self.field_specs_data,
            target_universe=str(self.sim_universe or "TOP3000"),
            target_region=str(self.sim_region or "USA"),
            market_delay=int(self.sim_delay if self.sim_delay is not None else 1),
            prior_experiments=list(self.prior_experiments or [])[:3],
            reflection_directives=self.safe_refl_directives,
            **self.system_inputs,
            user_prompt=self.user_prompt,
            prompt_metadata=self.prompt_meta,
            effective_temperature=self.effective_temperature,
        )
        self.task = AlphaGenerationTask()
        self.system_prompt = self.task.build_system_prompt(self.gen_input)
        self.prompt_hash = hashlib.sha256(
            json.dumps(
                {
                    "system": self.system_prompt,
                    "user": self.task.build_user_prompt(self.gen_input),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        self.response = self.task.execute_with_reprompt(
            self.gen.client,
            self.gen_input,
            compiler=self.gen.compiler,
            max_reprompt_attempts=2,
        )

        # Legacy/duck-typed clients often expose missing fields as MagicMock attributes.
        # Enforce lineage only for explicit structured string identifiers.
        self.response_lineage = getattr(self.response, "lineage_id", None)
        if (
            isinstance(self.response_lineage, str)
            and self.response_lineage
            and self.response_lineage != self.lineage_id
        ):
            raise ValueError(
                "LINEAGE_MISMATCH: generated batch lineage does not match research context"
            )
        self.response_hypothesis_id = getattr(self.response, "hypothesis_id", None)
        if (
            isinstance(self.response_hypothesis_id, str)
            and self.response_hypothesis_id
            and self.response_hypothesis_id != self.hypothesis_id
        ):
            raise ValueError(
                "LINEAGE_MISMATCH: generated batch hypothesis does not match research context"
            )

    def _collect_historical_expressions(self) -> None:
        """Collect historical expressions and their fingerprints."""
        self.candidates: list[AlphaCandidate] = []
        self.rejected: list[str] = []
        self.rejection_reasons: dict[str, int] = {}
        self.rejection_diagnostics: list[dict[str, str]] = []
        self.diagnostic_sample_limit = 8

        self.seen: set[str] = set()
        self.raw_expressions = (
            [str(expr) for expr in self.response.expressions]
            if self.response is not None
            else []
        )

        # Deterministic topology priors must obey the same historical
        # exclusions as provider-generated expressions. Otherwise every new
        # hypothesis can reinsert the same fallback motif and consume the
        # live experiment budget before exploring a new structure.
        self.historical_expressions: list[str] = list(
            dict.fromkeys(
                str(expression)
                for expression in (self.excluded_expressions or [])
                if str(expression).strip()
            )
        )
        for self.prior in self.prior_experiments or []:
            if isinstance(self.prior, dict):
                self.prior_candidate = self.prior.get("candidate") or {}
                self.prior_expression = self.prior_candidate.get(
                    "expression"
                ) or self.prior.get("expression")
            else:
                self.prior_candidate = getattr(self.prior, "candidate", None)
                self.prior_expression = getattr(
                    self.prior, "expression", None
                ) or getattr(self.prior_candidate, "expression", None)
            if self.prior_expression:
                self.prior_expression = str(self.prior_expression)
                if (
                    self.prior_expression.strip()
                    and self.prior_expression not in self.historical_expressions
                ):
                    self.historical_expressions.append(self.prior_expression)
        self.historical_fingerprints: set[str] = set()
        for self.historical_expression in self.historical_expressions:
            self.historical_validation = self.gen.compiler.validate(
                self.historical_expression
            )
            if self.historical_validation.valid:
                self.historical_fingerprints.add(
                    hashlib.sha256(
                        self.historical_validation.normalized_expression.encode("utf-8")
                    ).hexdigest()
                )

    def _collect_structural_fingerprints(self) -> None:
        """Collect structural fingerprints of in-scope historical experiments."""
        self.active_card = self.kwargs.get("canonical_hypothesis_card")
        self.active_hyp_id = (
            getattr(self.active_card, "hypothesis_id", None)
            or getattr(self.active_card, "lineage_id", None)
            or self.hypothesis_id
        )
        self.historical_structural_fingerprints: set[str] = set()
        for self.prior in self.prior_experiments or []:
            if isinstance(self.prior, dict):
                self.prior_cand = self.prior.get("candidate") or {}
                self.p_hyp = self.prior.get("hypothesis_id") or self.prior_cand.get(
                    "hypothesis_id"
                )
                self.p_expr = self.prior_cand.get("expression") or self.prior.get(
                    "expression"
                )
            else:
                self.prior_cand = getattr(self.prior, "candidate", None)
                self.p_hyp = getattr(self.prior, "hypothesis_id", None) or (
                    getattr(self.prior_cand, "hypothesis_id", None)
                    if self.prior_cand
                    else None
                )
                self.p_expr = getattr(self.prior, "expression", None) or (
                    getattr(self.prior_cand, "expression", None)
                    if self.prior_cand
                    else None
                )
            if not self.p_expr:
                continue
            self.is_matching_scope = True
            if self.active_hyp_id:
                if self.p_hyp and self.p_hyp not in (None, "", "default-hypothesis"):
                    self.is_matching_scope = self.p_hyp == self.active_hyp_id
                elif self.prior_cand:
                    self.cand_hyp = (
                        getattr(self.prior_cand, "hypothesis_id", None)
                        if hasattr(self.prior_cand, "hypothesis_id")
                        else self.prior_cand.get("hypothesis_id")
                    )
                    if (
                        self.cand_hyp
                        and self.cand_hyp not in (None, "", "default-hypothesis")
                        and not str(self.cand_hyp).startswith("default")
                    ):
                        self.is_matching_scope = self.cand_hyp == self.active_hyp_id
            if self.is_matching_scope:
                self.historical_validation = self.gen.compiler.validate(
                    str(self.p_expr).strip()
                )
                if self.historical_validation.valid:
                    self.structural_fingerprint = extract_signal_structural_fingerprint(
                        self.historical_validation.normalized_expression
                    )
                    if self.structural_fingerprint:
                        self.historical_structural_fingerprints.add(
                            self.structural_fingerprint
                        )

    def _validate_response_expressions(self) -> None:
        """Validate response expressions, dedupe and enforce the expression context."""
        self.catalog_op_families: dict[str, set[str]] = {}
        for op in self.gen.compiler.catalog.operators:
            self.cat_key = (op.category or "").lower().replace(" ", "_")
            if self.cat_key:
                self.catalog_op_families.setdefault(self.cat_key, set()).add(
                    op.name.lower()
                )
        # Catalog metadata is authoritative; do not backfill categories from a fixed operator list.

        # Derive catalog field categories
        self.catalog_field_categories: dict[str, set[str]] = {}
        for f in self.gen.compiler.catalog.fields:
            if f.category:
                self.catalog_field_categories.setdefault(f.category, set()).add(
                    f.name.lower()
                )

        self.valid_unique_exprs: list[str] = []
        self.seen_raw_fingerprints: set[str] = set()
        # The LLM is allowed to use only fields actually present in its
        # context.  The compiler validates catalog membership, but that is
        # insufficient: a catalog-valid field from another semantic family
        # can silently replace the research hypothesis (as seen in traces
        # where profitability/news hypotheses became price/options formulas).
        self.enforce_context_fields = bool(
            self.sim_keywords
            or self.sim_categories
            or self.field_intent_map is not None
            or self.allocation_contract_data
        )

        self.catalog_group_fields = {
            f.name.lower()
            for f in self.gen.compiler.catalog.fields
            if str(getattr(f, "category", "")).lower() in ("group", "classification")
            or f.name in ("subindustry", "sector", "industry", "market")
        }

        for self.raw_expr in self.raw_expressions:
            self.validation = self.gen.compiler.validate(self.raw_expr)
            if not self.validation.valid:
                self._record_rejection(
                    self.raw_expr,
                    "invalid_syntax",
                    "; ".join(str(error) for error in self.validation.errors[:3]),
                )
                continue
            if not self._is_in_expression_context(self.raw_expr):
                self._record_rejection(
                    self.raw_expr,
                    "out_of_context",
                    "referenced field is outside the active prompt/intent/allocation scope",
                )
                continue
            # Pure LLM formula sovereignty (ADR-176): preserve LLM expression as validated without code mutation
            self.norm_expr = self.validation.normalized_expression
            self.fp = hashlib.sha256(self.norm_expr.encode("utf-8")).hexdigest()
            if self.fp in self.seen_raw_fingerprints:
                self._record_rejection(
                    self.raw_expr,
                    "duplicate_raw",
                    "duplicate normalized expression in provider batch",
                )
                continue
            self.seen_raw_fingerprints.add(self.fp)
            self.valid_unique_exprs.append(self.norm_expr)

    def _filter_hygienic_expressions(self) -> None:
        """Drop expressions failing topology hygiene and select a diverse subset."""
        self.hygienic_valid_exprs: list[str] = []
        for self.norm_expr in self.valid_unique_exprs:
            self.nesting_depth, self.parallel_count = compute_rank_topology(
                self.norm_expr
            )
            if self.nesting_depth > 2:
                self._record_rejection(
                    self.norm_expr,
                    "hygiene",
                    f"excessive nested rank depth (depth {self.nesting_depth} > 2 distorting signal distribution)",
                )
                continue
            if self.parallel_count > 5:
                self._record_rejection(
                    self.norm_expr,
                    "hygiene",
                    f"excessive parallel rank count ({self.parallel_count} > 5 distinct rank transforms)",
                )
                continue
            if (
                "subtract(close,open)" in self.norm_expr
                or "close-open" in self.norm_expr
            ):
                self._record_rejection(
                    self.norm_expr,
                    "hygiene",
                    "unstable close/open spread topology",
                )
                continue
            self.hygienic_valid_exprs.append(self.norm_expr)

        self.selected_exprs = _select_diverse_expressions(
            self.hygienic_valid_exprs, self.gen.max_candidates
        )

    def _apply_semantic_gate(self) -> None:
        """Apply the semantic feasibility gate and structural-repeat filtering."""
        self.canonical_card = self.kwargs.get("canonical_hypothesis_card")
        self.external_simulation = bool(self.kwargs.get("external_simulation")) or (
            self.kwargs.get("simulation_settings") is not None
        )
        # A caller that supplies a hypothesis card but omits rollout mode is
        # entering the live-capable generation path.  Keep explicit shadow
        # calls available for fixture/observability tests, while making the
        # implicit path fail closed.
        self.gate_mode = normalize_pipeline_mode(
            self.kwargs.get("pipeline_v2_mode"),
            default="enforced" if self.canonical_card is not None else "shadow",
        )
        if self.external_simulation and self.gate_mode == "shadow":
            self.gate_mode = "enforced"
        self.intent_map = self.kwargs.get("field_intent_map")
        self.semantic_gate: ExpressionFeasibilityGate | None = None
        if isinstance(
            self.canonical_card, CanonicalHypothesisCard
        ) and self.gate_mode in {
            "canary",
            "enforced",
        }:
            self.semantic_gate = self.feasibility_gate_cls(
                self.gen.compiler.catalog, mode=self.gate_mode
            )
            self.semantically_admitted: list[str] = []
            for expression in self.selected_exprs:
                self.result = self.semantic_gate.check(
                    self.canonical_card,
                    expression,
                    field_intent_map=self.intent_map,
                    packet=self.actual_packet,
                    prior_experiments=self.prior_experiments,
                )
                if self.result.passed or (
                    getattr(self.result, "blocking_gate", None)
                    == "REQUIRED_INTENT_COVERAGE"
                    and getattr(self.result, "coverage", None)
                    and getattr(self.result.coverage, "covered_intents", None)
                ):
                    self.semantically_admitted.append(expression)
                else:
                    self._record_rejection(
                        expression,
                        "semantic_rejection",
                        "; ".join(self.result.reasons[:4]),
                    )
            if self.semantically_admitted:
                self.novel_provider_exprs: list[str] = []
                for expression in self.semantically_admitted:
                    if (
                        extract_signal_structural_fingerprint(expression)
                        in self.historical_structural_fingerprints
                    ):
                        self._record_rejection(
                            expression,
                            "structural_repeat",
                            "provider expression matches a historical structural fingerprint",
                        )
                    else:
                        self.novel_provider_exprs.append(expression)
                if self.novel_provider_exprs:
                    self.selected_exprs = self.novel_provider_exprs
                else:
                    self._record_reason(
                        "structural_repeat_exhausted",
                        "all provider expressions match historical structural fingerprints",
                    )
                    self.selected_exprs = []
            else:
                self._record_reason(
                    "semantic_admission_failed",
                    "no provider expressions passed semantic feasibility admission",
                )
                self.selected_exprs = []

    def _compile_candidates(self) -> None:
        """Compile the admitted expressions into candidates."""
        for self.index, expression in enumerate(self.selected_exprs):
            # ADR-212: Pure LLM formula sovereignty (never mechanically mutate LLM expression)
            self.val = self.gen.compiler.validate(expression)
            if self.val.valid:
                expression = self.val.normalized_expression

            self.entropy = uuid.uuid4().hex[:6]
            self.clean_pkt = re.sub(
                r"[^a-zA-Z0-9_-]", "", self.actual_packet.packet_id
            )[:24]
            self.cand_id = f"candidate-{self.clean_pkt}-{self.index + 1}-{self.entropy}"
            if len(self.cand_id) > 48:
                self.cand_id = self.cand_id[:48]
            self.candidate = self.gen.compiler.compile(
                candidate_id=self.cand_id,
                expression=expression,
                lineage=[
                    self.actual_packet.packet_id,
                    self.lineage_id,
                    self.gen.prompt_version,
                ],
                hypothesis_id=self.hypothesis_id,
            )
            self.seen.add(self.candidate.fingerprint)
            self.candidates.append(self.candidate)

    def _build_result(self) -> GenerationResult:
        """Assemble usage telemetry, expression coverage and the GenerationResult."""
        self.usage_data = dict(getattr(self.gen.client, "last_usage", {}) or {})
        self.total_prompt_str = f"{self.system_prompt}\n\n{self.user_prompt}"
        self.usage_data["prompt_tokens_est"] = float(
            len(self.total_prompt_str.split()) * 1.3
        )
        self.usage_data["prompt_fields_count"] = float(len(self.prompt_fields))
        self.usage_data["regular_inputs_only"] = 1.0
        self.usage_data["event_fields_excluded_count"] = float(
            len(self.compatibility.get("event_fields_excluded", []) or [])
        )
        self.usage_data["incompatible_required_intent_fields_count"] = float(
            len(self.incompatible_required_intent_fields)
        )
        if self.compat_score is not None:
            self.usage_data["compatibility_score"] = float(self.compat_score)
        if self.is_supported is not None:
            self.usage_data["is_supported"] = 1.0 if self.is_supported else 0.0
        self.expression_coverage: ExpressionCoverage | None = None
        self.card = self.kwargs.get("canonical_hypothesis_card")
        if isinstance(self.card, CanonicalHypothesisCard) and self.candidates:
            self.gate = self.feasibility_gate_cls(
                self.gen.compiler.catalog, mode=self.gate_mode
            ).check(
                self.card,
                self.candidates[0].expression,
                field_intent_map=self.kwargs.get("field_intent_map"),
                packet=self.actual_packet,
                prior_experiments=self.prior_experiments,
            )
            self.expression_coverage = self.gate.coverage

        return GenerationResult(
            prompt_version=self.gen.prompt_version,
            prompt_hash=self.prompt_hash,
            model_name=str(
                getattr(
                    self.gen.client, "current_model_name", "openai-compatible-model"
                )
            )
            if isinstance(getattr(self.gen.client, "current_model_name", None), str)
            else "openai-compatible-model",
            generated_at=datetime.now(timezone.utc),
            candidates=self.candidates,
            rejected_expressions=self.rejected,
            usage=self.usage_data,
            selected_prompt_fields=self.raw_selected_prompt_fields,
            required_intent_fields=list(self.required_intent_fields),
            allocation_candidate_fields=list(self.regular_allocation_candidate_fields),
            unresolved_allocation_fields=list(self.unresolved_allocation_fields),
            allocation_diagnostics=list(self.allocation_diagnostics[:8]),
            authoritative_scope_fields=list(
                dict.fromkeys(
                    [
                        *self.required_intent_fields,
                        *self.regular_allocation_candidate_fields,
                    ]
                )
            ),
            regular_inputs_only=True,
            excluded_field_names=list(self.sim_excluded_fields or []),
            incompatible_required_intent_fields=list(
                self.incompatible_required_intent_fields
            ),
            rejection_reasons=dict(self.rejection_reasons),
            rejection_diagnostics=list(self.rejection_diagnostics),
            historical_exclusion_count=len(self.historical_expressions),
            compatibility_score=self.compat_score,
            is_supported=self.is_supported,
            expression_coverage=self.expression_coverage,
        )

    def _init_horizon_context(self) -> None:
        """Second half of _init_generation_context."""
        self.sim_keywords = self.kwargs.get("target_keywords") or getattr(
            self.actual_packet, "target_field_keywords", None
        )
        self.sim_categories = self.kwargs.get("target_categories") or getattr(
            self.actual_packet, "target_categories", None
        )
        self.allocation_contract = self.kwargs.get("allocation_contract") or {}
        if isinstance(self.allocation_contract, dict):
            self.allocation_contract_data = dict(self.allocation_contract)
        elif hasattr(self.allocation_contract, "model_dump"):
            self.allocation_contract_data = self.allocation_contract.model_dump(
                mode="json"
            )
        else:
            self.allocation_contract_data = {}

        self.target_h_days: int | None = None
        if hasattr(self.actual_packet, "horizon") and self.actual_packet.horizon:
            self.val = getattr(self.actual_packet.horizon, "value", None)
            if isinstance(self.val, int):
                self.target_h_days = self.val
        if self.target_h_days is None:
            self.target_h_days = getattr(
                self.actual_packet, "target_horizon_days", None
            )

        self.short_horizon = is_short_horizon_context(
            topic=self.topic,
            target_horizon_days=self.target_h_days,
            packet=self.actual_packet,
        )
        # ADR-185: Determine if topic is strictly pure liquidity without fundamental/valuation dimensions
        self.topic_str = str(self.topic or "").lower()
        self.cats_str = " ".join(
            str(c).lower()
            for c in getattr(self.actual_packet, "target_categories", []) or []
        )
        self.combined_topic = f"{self.topic_str} {self.cats_str}"
        self.is_pure_liq = any(
            k in self.combined_topic for k in ("liquidity", "turnover", "order_flow")
        ) and not any(
            k in self.combined_topic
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
            "- Directed Mutation Directives: Formulate orthogonal structural parameter adjustments, multi-scale smoothing, or outlier demotion while strictly preserving the core economic mechanism without copying exact formula syntax.",
        ]
        if 0.80 <= parent_sharpe < 1.0:
            parent_telemetry_lines.append(
                "- Non-Linear Interaction & Structural Transformation Guidance: Candidate Sharpe is approaching the hurdle threshold. Experiment with non-linear scale transformations (such as ratio scaling or time-series standardization) or temporal smoothing to optimize Fitness while preserving core economic intuition."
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
