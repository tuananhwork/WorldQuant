"""Generator prompt assembly: _GenerationPassPromptAssembly."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from datetime import datetime, timezone

from brain_research.application.ast_validator import (
    compute_rank_topology,
)
from brain_research.application.context_compiler import (
    build_abstract_operator_grammar_and_intuition,
)
from brain_research.application.context_compiler_compression import (
    extract_signal_structural_fingerprint,
)
from brain_research.application.context_compiler_vector import is_short_horizon_context
from brain_research.application.generation.diversity import (
    _select_diverse_expressions,
)
from brain_research.application.generation.feedback import (
    _build_cartography_feedback,
    _build_correlation_feedback,
    _build_prior_feedback,
    analyze_field_cluster_exhaustion,
    build_field_exhaustion_feedback,
)
from brain_research.application.generation.formatting import (
    _resolve_catalog_fields,
)
from brain_research.application.generation.generator_prompt_sections import (
    _GenerationPassPromptSections,
)
from brain_research.application.generation.models import (
    CompatibleFieldList,
    GenerationResult,
)
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpressionCoverage,
)

logger = logging.getLogger(__name__)


class _GenerationPassPromptAssembly(_GenerationPassPromptSections):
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
        self.canonical_group_fields = GROUP_FIELDS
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
