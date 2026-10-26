"""Analysis finding synthesis helpers split from analysis_synthesis."""

from __future__ import annotations

import hashlib
import logging
from typing import TYPE_CHECKING, Any

from brain_research.application.analysis_diagnostics import (
    AlphaDiagnosticEngine,
)
from brain_research.application.experiment_controller import ExperimentController
from brain_research.application.planner import detect_stagnation as detect_stagnation
from brain_research.domain.models import Experiment
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import ResearchFinding, ResearchHypothesis
from brain_research.llm_contracts.synthesis import (
    SynthesisReflection as SynthesisReflection,
)

if TYPE_CHECKING:
    from brain_research.application.analysis_synthesis import FindingSynthesizer

logger = logging.getLogger(__name__)


class _FindingSynthesis:
    """Method-object form of `FindingSynthesizer.synthesize`: locals become attributes, phases become methods."""

    def __init__(self, owner: "FindingSynthesizer") -> None:
        self.owner = owner

    def run(
        self,
        hypothesis: ResearchHypothesis,
        experiments: list[Experiment],
        *,
        prior_findings: list[ResearchFinding] | None = None,
        policy: Any | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> ResearchFinding | None:
        self.hypothesis = hypothesis
        self.experiments = experiments
        self.prior_findings = prior_findings
        self.policy = policy
        self.trace_metadata = trace_metadata
        self.hyp_exps = [
            e
            for e in self.experiments
            if e.hypothesis_id == self.hypothesis.hypothesis_id
        ]
        if not self.hyp_exps:
            return None

        self._tally_experiments()
        # Collect diagnostic report from key experiment
        self._diagnose_best_experiment()
        self._reflect()
        self._resolve_finding_text()

        self._derive_directive_and_category()

        return ResearchFinding(
            finding_id=f"finding-{self.finding_id_hash}",
            hypothesis_id=self.hypothesis.hypothesis_id,
            hypothesis_statement=self.hypothesis.statement,
            conclusion=self.conclusion,
            confidence=round(max(0.0, min(1.0, self.confidence)), 2),
            evidence_summary=self.evidence_summary,
            supporting_experiments=self.supporting,
            contradicting_experiments=self.contradicting,
            failure_patterns=self.all_failures,
            recommended_next_actions=self.next_actions,
            tags=self.tags,
            category=self.finding_category,
            parent_experiment_id=self.best_exp.experiment_id if self.best_exp else None,
            root_cause_code=self.root_cause_code,
            evidence_experiment_ids=self.evidence_experiment_ids,
            target_fields=self.owner._catalogued_fields_for_expression(
                self.best_exp.expression if self.best_exp else None
            ),
            branch_directives=self.directive.branches,
            stop_rule=(
                "close_failure_basin_after_two_non_improving_rounds"
                if self.directive.stop
                else None
            ),
            history_count=len(self.hyp_exps),
            created_at=utc_now(),
        )

    def _tally_experiments(self) -> None:
        """Tally supporting/contradicting experiments, failures and the best Sharpe."""
        self.active_policy = self.policy or self.owner.policy

        self.supporting: list[str] = []
        self.contradicting: list[str] = []
        self.all_failures: list[str] = []

        self.max_sharpe: float = float("-inf")
        self.best_exp: Experiment | None = None
        self.has_passed = False

        for self.exp in self.hyp_exps:
            self.metrics = self.exp.metrics or {}
            self.sharpe = self.metrics.get("sharpe", float("-inf"))
            self.passed = self.exp.evaluation.passed if self.exp.evaluation else False

            if self.passed:
                self.supporting.append(self.exp.experiment_id)
                self.has_passed = True
            elif (
                self.sharpe < 0.8
                or "THRESHOLD_FAILED:sharpe" in self.exp.rejection_reasons
                or any("SHARPE" in r for r in self.exp.rejection_reasons)
            ):
                self.contradicting.append(self.exp.experiment_id)

            if self.sharpe > self.max_sharpe or self.best_exp is None:
                self.max_sharpe = self.sharpe
                self.best_exp = self.exp

            for self.reason in self.exp.rejection_reasons:
                if self.reason not in self.all_failures:
                    self.all_failures.append(self.reason)

        if self.max_sharpe == float("-inf"):
            self.max_sharpe = 0.0
            self.best_exp = self.hyp_exps[0] if self.hyp_exps else None

    def _diagnose_best_experiment(self) -> None:
        """Diagnose the best experiment and gather peak metrics."""
        self.target_exp = self.best_exp or self.hyp_exps[-1]
        self.catalog_operators = self.owner._get_catalog_operators()
        self.diag_engine = AlphaDiagnosticEngine(
            catalog_operators=self.catalog_operators
        )
        self.diag_report = self.diag_engine.diagnose(self.target_exp)
        self.owner.last_diagnostic_report = self.diag_report

        self.best_metrics = (self.best_exp.metrics or {}) if self.best_exp else {}
        self.peak_metrics: dict[str, Any] = {
            "max_sharpe": round(self.max_sharpe, 4),
            "best_turnover": round(self.best_metrics.get("turnover", 0.0), 4),
            "best_fitness": round(self.best_metrics.get("fitness", 0.0), 4),
            "total_experiments": len(self.hyp_exps),
            "supporting_count": len(self.supporting),
            "contradicting_count": len(self.contradicting),
            "has_passed": self.has_passed,
        }

        self.active_unresolved_failures = self.owner._get_unresolved_failure_reasons(
            self.hyp_exps
        )

    def _reflect(self) -> None:
        """Reflect through the generator; flag unverified mechanism claims."""
        self.reflection: SynthesisReflection | None = None
        self.unverified_claim_detected = False
        if self.owner.generator is not None:
            try:
                self.reflection = self.owner._reflect_with_generator(
                    hypothesis=self.hypothesis,
                    experiments=self.hyp_exps,
                    peak_metrics=self.peak_metrics,
                    failure_reasons=self.active_unresolved_failures,
                    diag_report=self.diag_report,
                    prior_findings=self.prior_findings,
                    policy=self.active_policy,
                    trace_metadata=self.trace_metadata,
                )
                if any(
                    self.owner._contains_formula_recipe(
                        value, self.hyp_exps, self.diag_report, self.catalog_operators
                    )
                    for value in (
                        self.reflection.conclusion,
                        self.reflection.evidence_summary,
                    )
                ):
                    self.reflection = None
                elif self.owner._contains_unverified_or_invalid_claims(
                    self.reflection, self.has_passed, len(self.hyp_exps)
                ):
                    self.reflection = None
                    self.unverified_claim_detected = True
            except Exception as exc:
                logger.warning(
                    "Dynamic reflection failed for hypothesis '%s', falling back to heuristic: %s",
                    self.hypothesis.hypothesis_id,
                    exc,
                )
                self.reflection = None

        self.owner.last_reflection = self.reflection

    def _resolve_finding_text(self) -> None:
        """Resolve the conclusion, confidence, evidence summary and tags."""
        if self.reflection is not None:
            self.conclusion = self.reflection.conclusion
            self.confidence = self.reflection.confidence
            self.evidence_summary = self.reflection.evidence_summary
            if not self.evidence_summary:
                self.evidence_summary = (
                    f"Evaluated {len(self.hyp_exps)} experiment(s). "
                    f"Supporting: {len(self.supporting)}, Contradicting: {len(self.contradicting)}. "
                    f"Observed failure modes: {', '.join(self.all_failures) or 'None'}."
                )
            self.tags = (
                list(self.reflection.tags)
                if self.reflection.tags
                else ["synthesized_finding", "dynamic_reflection"]
            )
            self.next_actions = self.owner._fallback_next_actions(self.all_failures)
        else:
            (
                self.conclusion,
                self.confidence,
                self.evidence_summary,
                self.tags,
                self.next_actions,
            ) = self.owner._heuristic_synthesize(
                hyp_exps=self.hyp_exps,
                supporting=self.supporting,
                contradicting=self.contradicting,
                all_failures=self.all_failures,
                max_sharpe=self.max_sharpe,
                best_exp=self.best_exp,
                has_passed=self.has_passed,
                diag_report=self.diag_report,
            )
            if (
                self.unverified_claim_detected
                and "mechanism_unverified" not in self.tags
            ):
                self.tags.append("mechanism_unverified")

    def _derive_directive_and_category(self) -> None:
        """Derive the experiment directive, evidence ids and finding category."""
        self.finding_id_hash = hashlib.sha256(
            f"{self.hypothesis.hypothesis_id}:{len(self.hyp_exps)}:{self.conclusion[:40]}".encode()
        ).hexdigest()[:16]

        self.root_cause_code = (
            self.all_failures[0].upper() if self.all_failures else None
        )
        self.controller = ExperimentController()
        self.directive = self.controller.decide(
            root_cause_code=self.root_cause_code,
            history=self.hyp_exps,
            prior_experiment_ids=[
                experiment.experiment_id for experiment in self.hyp_exps
            ],
            current_expression=self.best_exp.expression if self.best_exp else None,
            metrics=self.best_metrics,
            metrics_complete=bool(
                self.best_exp and self.best_exp.simulation and self.best_exp.evaluation
            ),
            branch_directives=self.next_actions,
        )
        self.evidence_experiment_ids = list(
            dict.fromkeys([*self.supporting, *self.contradicting])
        )

        self.finding_category: str | None = None
        if getattr(self.hypothesis, "category", None):
            self.finding_category = str(self.hypothesis.category)
        elif getattr(self.hypothesis, "target_categories", None):
            self.finding_category = str(self.hypothesis.target_categories[0])
        elif self.hypothesis.tags:
            self.finding_category = str(self.hypothesis.tags[0])
