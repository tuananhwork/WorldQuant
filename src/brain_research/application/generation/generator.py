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
from typing import Any, Callable, Literal, Sequence

from brain_research.application.context_compiler import compress_research_evidence
from brain_research.application.context_compiler_compression import (
    extract_academic_math_context,
)
from brain_research.application.context_compiler_support import (
    is_field_incompatible_with_short_horizon,
)
from brain_research.application.generation.formatting import (
    _resolve_catalog_fields,
    _select_prompt_fields,
)
from brain_research.application.generation.generator_prompt_assembly import (
    _GenerationPassPromptAssembly,
)
from brain_research.application.generation.models import (
    CatalogContextUnsupportedError,
    CompatibleFieldList,
    GenerationRequest,
    GenerationResult,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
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


class _GenerationPass(_GenerationPassPromptAssembly):
    """Phase state for one AlphaGenerator.generate pass (method-object form of the former method)."""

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
        for phase in (
            self._unpack_request,
            self._init_generation_context,
            self._resolve_allocation_fields,
            # ADR-131: hard minimum field coverage keeps low-coverage datafields
            # from causing NaN dropping on large cross-sections.
            self._resolve_field_scope,
            self._select_prompt_fields,
            self._read_intent_bindings,
            self._apply_intent_compatibility,
            self._derive_allowed_context_fields,
            self._build_intent_contract_section,
            self._build_feedback_sections,
            self._build_failure_and_catalog_sections,
            self._build_allocation_section,
            self._assemble_runtime_prompt,
            # ADR-202: normalized trade polarity and concept-to-datafield mapping.
            self._append_polarity_directive,
            self._append_concept_sections,
            self._append_feedback_sections,
            self._finalize_prompt,
            # The selector/compiler is the sole compatibility authority; never
            # recompute from selected fields here (it can erase mandatory driver
            # failures such as an unsupported SHORT_INTEREST category).
            self._normalize_compatibility,
            # ADR-205: typed AlphaGenerationTask with reprompting.
            self._build_prompt_metadata,
            self._run_generation_task,
            self._collect_historical_expressions,
            # Structural fingerprints track only the active hypothesis scope;
            # unrelated excluded expressions must not ban standard wrappers.
            self._collect_structural_fingerprints,
            self._validate_response_expressions,
            self._filter_hygienic_expressions,
            # Semantic admission is evaluated across the whole LLM batch before
            # the first candidate is exposed downstream.
            self._apply_semantic_gate,
            self._compile_candidates,
        ):
            phase()

        return self._build_result()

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
