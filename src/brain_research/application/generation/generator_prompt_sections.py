"""Generator prompt sections: _GenerationPassPromptSections."""

from __future__ import annotations

import logging
from typing import Any, Literal

from brain_research.application.context_compiler import (
    build_dynamic_exploration_guidance,
    build_options_sparsity_safeguard_directive,
)
from brain_research.application.context_compiler_compression import (
    extract_signal_structural_fingerprint,
)
from brain_research.application.context_compiler_support import (
    check_options_coverage_sparsity,
    is_field_incompatible_with_short_horizon,
)
from brain_research.application.generation.feedback import (
    build_remediation_feedback,
)
from brain_research.application.generation.formatting import (
    _format_prompt_fields,
    _format_prompt_operators,
)
from brain_research.application.generation.generator_base import _GenerationPassBase
from brain_research.application.generation.models import (
    GenerationScopeUnsupportedError,
)
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.expression_limits import SPARSE_COVERAGE_THRESHOLD
from brain_research.domain.field_roles import GROUP_FIELDS_WITH_CURRENCY
from brain_research.domain.models_research import CanonicalHypothesisCard
from brain_research.domain.pipeline_mode import normalize_pipeline_mode

logger = logging.getLogger(__name__)


COMPACT_SIGNAL_DIRECTIVE = (
    "COMPACT SIGNAL DIRECTIVE:\n"
    "Build each expression around one or two core data fields that carry the economic signal; "
    "any further field may only condition, scale or normalize that core signal. "
    "An expression does not need to express every intent of the hypothesis: spread the intents "
    "across the batch instead of stacking them into one formula."
)


class _GenerationPassPromptSections(_GenerationPassBase):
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
                if str(f).lower() not in GROUP_FIELDS_WITH_CURRENCY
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

        # [POLICY:COMPACT_SIGNALS] opt-in A/B switch; MagicMock clients must not enable it.
        if (
            getattr(
                getattr(self.gen.client, "settings", None),
                "generation_compact_signals",
                False,
            )
            is True
        ):
            self.user_prompt_parts.append(COMPACT_SIGNAL_DIRECTIVE)
        self.user_prompt_parts.append(
            f"Produce a concise, testable hypothesis and 1 to {self.gen.max_candidates} distinct expressions. "
            "Vary the mathematical structure across the batch without requiring any named archetype "
            "or predefined factor family. Use only the allowed fields and operators. "
            "The candidates array must not be empty."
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
