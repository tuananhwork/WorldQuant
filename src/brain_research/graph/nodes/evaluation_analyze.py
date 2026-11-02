"""Evaluation analyze: _AnalyzeStage."""

from __future__ import annotations

import logging
import re
from typing import Any, cast

from brain_research.application.analysis import ExperimentAnalyzer
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.field_roles import (
    PROTECTED_STRUCTURAL_FIELDS,
    UNNORMALIZED_ACCOUNTING_FIELDS,
)
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_research import ResearchFinding
from brain_research.domain.run_state import (
    GraphState,
    GraphStateModel,
    bound_errors,
)
from brain_research.domain.transformations import (
    has_division_operator,
)
from brain_research.graph.nodes.common import (
    _with_event,
)
from brain_research.graph.operation_keys import _run_budget_expired

logger = logging.getLogger(__name__)


class _AnalyzeStage:
    """Phase state for one _analyze pass (method-object form of the former function)."""

    def __init__(self, generator: Any = None) -> None:
        self.generator = generator

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)
        if _run_budget_expired(self.current):
            self.output = _with_event(
                self.current,
                "analyze",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            self.output["errors"] = bound_errors(
                [*self.current.errors, "run duration budget exceeded during analysis"]
            )
            return self.output
        if not self.current.experiments:
            return _with_event(
                self.current, "analyze", "ANALYSIS_SKIPPED", reason="NO_EXPERIMENTS"
            )

        self._analyze_latest_experiment()

        self._synthesize_findings()

        self._collect_reflection_directives()

        self._merge_directives_and_culprits()

        # Evaluation failure and offending unnormalized fields identification
        self._assess_evaluation_failure()

        if self.evaluation_failed:
            self._collect_reflection_offenders()
            self._collect_culprit_offender()

            # 3. From current candidate expression tokens if expression contains raw unnormalized fields
            self._collect_expression_offenders()

            self._apply_offenders()

        self._build_analysis_output()

        self._narrow_cartography_contract()

        if self.eval_passed and not self.evaluation_failed:
            self.output["workflow_mode"] = "exploitation"
            self.parent_cand = self.latest_exp.candidate or self.current.candidate
            if self.parent_cand:
                self.output["parent_candidate"] = (
                    self.parent_cand.model_dump(mode="json")
                    if hasattr(self.parent_cand, "model_dump")
                    else cast(dict[str, Any], self.parent_cand)
                )
        return self.output

    def _analyze_latest_experiment(self) -> None:
        """Select the latest experiment and run the experiment analyzer."""
        self.target_exp = None
        if self.current.current_experiment is not None:
            self.target_exp = self.current.current_experiment
        elif self.current.candidate is not None:
            self.matching_exps = [
                e
                for e in self.current.experiments
                if e.candidate
                and e.candidate.candidate_id == self.current.candidate.candidate_id
            ]
            if self.matching_exps:
                self.target_exp = self.matching_exps[-1]
        if self.target_exp is None:
            self.target_exp = self.current.experiments[-1]

        self.latest_exp = self.target_exp
        self.prior_exps = [
            e
            for e in self.current.experiments
            if e.experiment_id != self.latest_exp.experiment_id
        ]
        self.analyzer = ExperimentAnalyzer()
        self.analysis_res = self.analyzer.analyze(
            self.latest_exp,
            prior_experiments=self.prior_exps,
            hypothesis=self.current.current_hypothesis,
            policy=self.current.evaluation_policy,
        )

    def _synthesize_findings(self) -> None:
        """Synthesize a research finding for the current hypothesis."""
        self.findings = list(self.current.findings)
        self.synthesizer: FindingSynthesizer | None = None
        self.new_finding: ResearchFinding | None = None
        if self.current.current_hypothesis:
            self.active_policy = getattr(self.current, "policy", None) or getattr(
                self.current, "evaluation_policy", None
            )
            self.synthesizer = FindingSynthesizer(
                generator=self.generator, policy=self.active_policy
            )
            self.new_finding = self.synthesizer.synthesize(
                hypothesis=self.current.current_hypothesis,
                experiments=self.current.experiments,
                prior_findings=self.findings,
                policy=self.active_policy,
                trace_metadata={
                    "run_id": self.current.run_id,
                    "iteration_id": self.current.iteration_id,
                },
            )
            if self.new_finding:
                self.existing_idx = next(
                    (
                        i
                        for i, f in enumerate(self.findings)
                        if f.hypothesis_id == self.new_finding.hypothesis_id
                    ),
                    None,
                )
                if self.existing_idx is not None:
                    self.findings[self.existing_idx] = self.new_finding
                else:
                    self.findings.append(self.new_finding)

        # Extract reflection directives and diagnostic culprits to close the feedback loop
        self.curr_hyp_id = (
            self.current.current_hypothesis.hypothesis_id
            if self.current.current_hypothesis
            else None
        )
        self.exp_hyp_id = getattr(self.latest_exp, "hypothesis_id", None)
        if self.curr_hyp_id and self.exp_hyp_id and self.curr_hyp_id != self.exp_hyp_id:
            self.updated_directives = []
            self.updated_culprits = []
        else:
            self.updated_directives = list(self.current.reflection_directives)
            self.updated_culprits = list(self.current.diagnostic_culprits)

    def _collect_reflection_directives(self) -> None:
        """Collect next-step directives from the reflection or finding."""
        self.extracted_directives: list[str] = []
        if (
            self.synthesizer is not None
            and self.synthesizer.last_reflection is not None
        ):
            self.extracted_directives = list(
                self.synthesizer.last_reflection.next_actions
            )
            self.is_empty_or_fallback = not self.extracted_directives
            if self.is_empty_or_fallback:
                self.conclusion_directives: list[str] = []
                for self.text_source in (
                    self.synthesizer.last_reflection.conclusion,
                    self.synthesizer.last_reflection.evidence_summary,
                ):
                    if not self.text_source:
                        continue
                    self.sentences = re.split(
                        r"(?<=[.!?])\s+|\n+", str(self.text_source).strip()
                    )
                    for self.s in self.sentences:
                        self.clean = self.s.strip("- *•\t\r\n")
                        if (
                            len(self.clean) > 10
                            and self.clean not in self.conclusion_directives
                        ):
                            self.conclusion_directives.append(self.clean)
                if self.conclusion_directives:
                    self.extracted_directives = self.conclusion_directives
                elif (
                    not self.extracted_directives
                    and self.new_finding is not None
                    and self.new_finding.recommended_next_actions
                ):
                    self.extracted_directives = list(
                        self.new_finding.recommended_next_actions
                    )
        elif self.new_finding is not None and self.new_finding.recommended_next_actions:
            self.extracted_directives = list(self.new_finding.recommended_next_actions)

    def _merge_directives_and_culprits(self) -> None:
        """Merge new directives and fault culprits into the rolling lists."""
        for self.directive in self.extracted_directives:
            self.d_clean = str(self.directive).strip()
            if self.d_clean and self.d_clean not in self.updated_directives:
                self.updated_directives.append(self.d_clean)
        if len(self.updated_directives) > 4:
            self.updated_directives = self.updated_directives[-4:]

        self.extracted_culprit: str | None = None
        if (
            self.analysis_res.diagnostic_report is not None
            and self.analysis_res.diagnostic_report.fault_culprit
        ):
            self.extracted_culprit = self.analysis_res.diagnostic_report.fault_culprit
        elif (
            self.synthesizer is not None
            and self.synthesizer.last_diagnostic_report is not None
            and self.synthesizer.last_diagnostic_report.fault_culprit
        ):
            self.extracted_culprit = (
                self.synthesizer.last_diagnostic_report.fault_culprit
            )

        if self.extracted_culprit:
            self.c_clean = str(self.extracted_culprit).strip()
            if self.c_clean and self.c_clean not in self.updated_culprits:
                self.updated_culprits.append(self.c_clean)

    def _assess_evaluation_failure(self) -> None:
        """Derive failure indicators and metric flags from the evaluation."""
        self.eval_passed: bool = True
        if self.current.evaluation is not None:
            self.eval_passed = bool(self.current.evaluation.passed)
        elif self.latest_exp.passed is not None:
            self.eval_passed = bool(self.latest_exp.passed)
        elif self.analysis_res.passed is not None:
            self.eval_passed = bool(self.analysis_res.passed)

        self.failure_indicators: list[str] = []
        if self.current.evaluation and self.current.evaluation.rejection_reasons:
            self.failure_indicators.extend(self.current.evaluation.rejection_reasons)
        if self.latest_exp.rejection_reasons:
            self.failure_indicators.extend(self.latest_exp.rejection_reasons)
        if self.analysis_res.failure_modes:
            self.failure_indicators.extend(self.analysis_res.failure_modes)
        if self.analysis_res.diagnostic_report is not None:
            if self.analysis_res.diagnostic_report.stability_flag:
                self.failure_indicators.append(
                    self.analysis_res.diagnostic_report.stability_flag
                )
            if self.analysis_res.diagnostic_report.root_cause_attribution:
                self.failure_indicators.append(
                    self.analysis_res.diagnostic_report.root_cause_attribution
                )

        self.has_concentrated_weight = any(
            "CONCENTRATED_WEIGHT" in str(r).upper() for r in self.failure_indicators
        )

        self.eval_metrics: dict[str, float] = {}
        if self.latest_exp.metrics:
            self.eval_metrics.update(self.latest_exp.metrics)
        elif self.analysis_res.metrics:
            self.eval_metrics.update(self.analysis_res.metrics)
        if self.current.simulation and self.current.simulation.metrics:
            self.eval_metrics.update(self.current.simulation.metrics)
        if self.current.evaluation and getattr(
            self.current.evaluation, "scorecard", None
        ):
            self.eval_metrics.update(self.current.evaluation.scorecard)

        self.sharpe_metric = self.eval_metrics.get(
            "sharpe",
            self.eval_metrics.get("test_sharpe", self.eval_metrics.get("train_sharpe")),
        )
        self.has_severe_negative = False
        if self.sharpe_metric is not None:
            try:
                self.has_severe_negative = float(self.sharpe_metric) <= -0.50
            except TypeError, ValueError:
                pass

        self.evaluation_failed = (
            (not self.eval_passed)
            or self.has_concentrated_weight
            or self.has_severe_negative
        )

        self.updated_excluded_fields = list(
            getattr(self.current, "excluded_field_names", []) or []
        )
        self.offending_fields: list[str] = []

    def _collect_reflection_offenders(self) -> None:
        """Gather offending fields from reflection tags."""
        self.active_catalog = self.current.catalog or default_catalog()
        self.catalog_field_names_lower = (
            {f.name.lower(): f.name for f in self.active_catalog.fields}
            if self.active_catalog
            else {}
        )
        self.unnormalized_accounting_fields = UNNORMALIZED_ACCOUNTING_FIELDS
        self.all_target_field_names = (
            set(self.catalog_field_names_lower.keys())
            | self.unnormalized_accounting_fields
        )

        self.offending_fields = []

        # 1. From synthesizer.last_reflection.tags
        if (
            self.synthesizer is not None
            and self.synthesizer.last_reflection is not None
        ):
            for self.tag in self.synthesizer.last_reflection.tags:
                self.tag_clean = str(self.tag).strip().lower()
                if self.tag_clean in self.all_target_field_names:
                    self.canonical_name = self.catalog_field_names_lower.get(
                        self.tag_clean, self.tag_clean
                    )
                    if self.canonical_name not in self.offending_fields:
                        self.offending_fields.append(self.canonical_name)

        # 2. From analysis_res.diagnostic_report.fault_culprit
        self.fault_culprit = (
            self.analysis_res.diagnostic_report.fault_culprit
            if self.analysis_res.diagnostic_report
            else (
                self.synthesizer.last_diagnostic_report.fault_culprit
                if self.synthesizer and self.synthesizer.last_diagnostic_report
                else None
            )
        )

    def _collect_culprit_offender(self) -> None:
        """Resolve the diagnostic fault culprit into offending catalog fields."""
        if self.fault_culprit:
            self.culprit_str = str(self.fault_culprit).strip()
            self.culprit_lower = self.culprit_str.lower()
            if self.culprit_lower in self.all_target_field_names:
                self.canonical_name = self.catalog_field_names_lower.get(
                    self.culprit_lower, self.culprit_lower
                )
                if self.canonical_name not in self.offending_fields:
                    self.offending_fields.append(self.canonical_name)
            else:
                self._protected_group_and_market_fields = PROTECTED_STRUCTURAL_FIELDS
                self.culprit_tokens = re.findall(
                    r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", self.culprit_str
                )
                for self.tok in self.culprit_tokens:
                    self.tok_lower = self.tok.lower()
                    if (
                        self.tok_lower in self.all_target_field_names
                        and self.tok_lower
                        not in self._protected_group_and_market_fields
                    ):
                        self.canonical_name = self.catalog_field_names_lower.get(
                            self.tok_lower, self.tok_lower
                        )
                        if self.canonical_name not in self.offending_fields:
                            self.offending_fields.append(self.canonical_name)

    def _collect_expression_offenders(self) -> None:
        """Gather offending fields from the candidate expression tokens."""
        self.cand_expr = (
            self.current.candidate.expression
            if self.current.candidate and self.current.candidate.expression
            else (
                self.latest_exp.candidate.expression
                if self.latest_exp.candidate
                else ""
            )
        )
        # A strongly negative Sharpe is a signal with the wrong sign (polarity inversion,
        # ADR-219), not evidence against its fields; only concentration implicates them.
        if self.cand_expr and self.has_concentrated_weight:
            self._protected_group_and_market_fields = PROTECTED_STRUCTURAL_FIELDS
            self.is_scale_normalized = has_division_operator(self.cand_expr)
            self.tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", self.cand_expr)
            for self.tok in self.tokens:
                self.tok_lower = self.tok.lower()
                if (
                    self.tok_lower in self.unnormalized_accounting_fields
                    or (
                        not self.is_scale_normalized
                        and self.tok_lower in self.all_target_field_names
                    )
                ) and self.tok_lower not in self._protected_group_and_market_fields:
                    self.canonical_name = self.catalog_field_names_lower.get(
                        self.tok_lower, self.tok_lower
                    )
                    if self.canonical_name not in self.offending_fields:
                        self.offending_fields.append(self.canonical_name)

    def _apply_offenders(self) -> None:
        """Record offending fields as culprits (a soft prompt hint).

        [POLICY:SOFT_CULPRITS] A failed experiment is not evidence that a field is unusable:
        about 97% of experiments fail a threshold, and hard-excluding their fields removed
        one to two of each hypothesis's own core fields within a few experiments (run52).
        Hard exclusion stays reserved for fields that cannot be simulated.
        """
        for f in self.offending_fields:
            self.f_clean = str(f).strip()
            if self.f_clean and self.f_clean not in self.updated_culprits:
                self.updated_culprits.append(self.f_clean)

    def _build_analysis_output(self) -> None:
        """Build the analysis output with experiments, findings and quarantine."""
        self.output = _with_event(
            self.current,
            "analyze",
            "EXPERIMENT_ANALYZED",
            experiment_id=self.latest_exp.experiment_id,
            analysis=self.analysis_res.analysis_summary,
            trend=self.analysis_res.trend_vs_parent,
            fault_culprit=self.analysis_res.diagnostic_report.fault_culprit
            if self.analysis_res.diagnostic_report
            else None,
            stability_flag=self.analysis_res.diagnostic_report.stability_flag
            if self.analysis_res.diagnostic_report
            else None,
        )
        self.updated_exp = self.latest_exp.model_copy(
            update={"analysis": self.analysis_res.analysis_summary}
        )
        self.output["experiments"] = [
            (
                self.updated_exp.model_dump(mode="json")
                if e.experiment_id == self.latest_exp.experiment_id
                else e.model_dump(mode="json")
            )
            for e in self.current.experiments
        ]
        self.output["candidate"] = (
            self.current.candidate.model_dump(mode="json")
            if self.current.candidate
            else None
        )
        if self.current.evaluation is not None:
            self.output["evaluation"] = self.current.evaluation.model_dump(mode="json")
        self.output["current_experiment"] = self.updated_exp.model_dump(mode="json")
        self.output["findings"] = [f.model_dump(mode="json") for f in self.findings]
        if self.analysis_res.diagnostic_report is not None:
            self.output["diagnostic_report"] = (
                self.analysis_res.diagnostic_report.model_dump(mode="json")
            )
        self.output["reflection_directives"] = self.updated_directives
        self.output["diagnostic_culprits"] = self.updated_culprits
        self.output["excluded_field_names"] = self.updated_excluded_fields

        self.suspect_quarantine = [
            f
            for f in self.offending_fields
            if any(
                pat in f.lower()
                for pat in (
                    "_derivative",
                    "_diff",
                    "_change",
                    "revision_rank",
                    "sparse",
                )
            )
        ]
        if self.suspect_quarantine:
            self.output["quarantined_fields"] = list(
                dict.fromkeys(
                    (self.current.quarantined_fields or []) + self.suspect_quarantine
                )
            )
        else:
            self.output["quarantined_fields"] = list(
                self.current.quarantined_fields or []
            )

    def _narrow_cartography_contract(self) -> None:
        """Remove restricted fields from the data cartography contract."""
        if (
            self.current.data_cartography_contract is not None
            and self.current.current_hypothesis is not None
        ):
            from brain_research.application.cartography_context import (
                cartography_context_identity,
            )
            from brain_research.domain.alpha import resolve_active_catalog

            self.active_cat = resolve_active_catalog(self.current.catalog)
            self.all_restricted = [
                *self.updated_excluded_fields,
                *self.output["quarantined_fields"],
            ]
            self.restricted_lower = {
                str(f).casefold() for f in self.all_restricted if f
            }
            self.rem_fields = [
                f
                for f in self.current.data_cartography_contract.final_selected_fields
                if f in self.active_cat.field_names
                and f.casefold() not in self.restricted_lower
            ]
            self.updated_mappings = [
                m.model_copy(
                    update={
                        "selected_fields": [
                            f for f in m.selected_fields if f in self.rem_fields
                        ]
                    }
                )
                for m in self.current.data_cartography_contract.mapped_concepts
            ]
            if self.rem_fields and all(
                m.selected_fields for m in self.updated_mappings
            ):
                self.updated_contract = self.current.data_cartography_contract.model_copy(
                    update={
                        "final_selected_fields": self.rem_fields,
                        "mapped_concepts": self.updated_mappings,
                        "field_specifications": {
                            k: v
                            for k, v in self.current.data_cartography_contract.field_specifications.items()
                            if k in self.rem_fields
                        },
                    }
                )
                self.output["data_cartography_contract"] = (
                    self.updated_contract.model_dump(mode="json")
                )
                self.output["selected_prompt_fields"] = list(self.rem_fields)
                self.output["cartography_context_hash"] = cartography_context_identity(
                    self.current.current_hypothesis,
                    self.current.hypothesis_card,
                    self.active_cat,
                    self.current.simulation_settings,
                    self.all_restricted,
                )
