"""Strategic refinement: rebuild a failed candidate from its checks, scorecard and lineage."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, Sequence

from brain_research.agents.alpha.fields import (
    _curate_grouping_fields,
    _resolve_curated_fields,
)
from brain_research.agents.alpha.modeler_prompt import (
    _compute_differential_lineage_contrast,
)
from brain_research.agents.alpha.modeler_refinement_loop import (
    _RefinementLoop,
    _settings_policy_requirements,
)
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_diagnostics import _extract_failed_checks_and_cues
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_research import ResearchHypothesis, ResearchPacket
from brain_research.domain.operator_prompt_view import operator_reference
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision

if TYPE_CHECKING:
    pass

logger = logging.getLogger(__name__)


class _StrategicRefinement(_RefinementLoop):
    """Method-object form of `AlphaModeler.refine_with_strategic_directive`: locals become attributes, phases become methods."""

    def _read_checks_and_reasons(self) -> None:
        """Read simulation metrics, failed checks and rejection reasons."""
        self.sim_metrics = (
            (
                self.simulation.metrics
                if isinstance(self.simulation, CandidateSimulation)
                else (
                    self.simulation.get("metrics")
                    if isinstance(self.simulation, dict)
                    else {}
                )
            )
            if self.simulation
            else {}
        ) or {}

        self.checks_raw: list[dict[str, Any]] = (
            (
                self.simulation.checks
                if isinstance(self.simulation, CandidateSimulation)
                else (
                    self.simulation.get("checks")
                    if isinstance(self.simulation, dict)
                    else []
                )
            )
            if self.simulation
            else []
        ) or []
        self.failed_checks_raw = [
            chk
            for chk in self.checks_raw
            if isinstance(chk, dict)
            and (
                str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                or chk.get("passed") is False
            )
        ]
        if self.failed_checks:
            for self.fc in self.failed_checks:
                if (
                    isinstance(self.fc, dict)
                    and (
                        str(self.fc.get("result", "")).upper()
                        in ("FAIL", "FAILED", "ERROR")
                        or self.fc.get("passed") is False
                    )
                    and self.fc not in self.failed_checks_raw
                ):
                    self.failed_checks_raw.append(self.fc)

        self.eval_reasons = (
            (
                self.evaluation.rejection_reasons
                if isinstance(self.evaluation, CandidateEvaluation)
                else (
                    self.evaluation.get("rejection_reasons")
                    if isinstance(self.evaluation, dict)
                    else []
                )
            )
            if self.evaluation
            else []
        ) or []
        if self.rejection_reasons:
            for self.rr in self.rejection_reasons:
                if self.rr not in self.eval_reasons:
                    self.eval_reasons.append(self.rr)

    def _format_scorecard_cues(self) -> None:
        """Format the scorecard failures and the units-warning cue."""
        self.scorecard_lookup = {
            "is_sharpe": self.sim_metrics.get("sharpe")
            or self.sim_metrics.get("Sharpe"),
            "is_fitness": self.sim_metrics.get("fitness")
            or self.sim_metrics.get("Fitness"),
            "is_turnover": self.sim_metrics.get("turnover")
            or self.sim_metrics.get("Turnover"),
            "is_pnl": self.sim_metrics.get("pnl") or self.sim_metrics.get("PnL"),
            "is_returns": self.sim_metrics.get("returns")
            or self.sim_metrics.get("Returns"),
            "is_drawdown": self.sim_metrics.get("drawdown")
            or self.sim_metrics.get("Drawdown"),
            "is_margin": self.sim_metrics.get("margin")
            or self.sim_metrics.get("Margin"),
            "long_count": self.sim_metrics.get("longCount")
            or self.sim_metrics.get("long_count"),
            "short_count": self.sim_metrics.get("shortCount")
            or self.sim_metrics.get("short_count"),
        }
        self.formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=self.scorecard_lookup,
            rejection_reasons=self.eval_reasons,
            failed_checks_raw=self.failed_checks_raw,
        )
        self.u_warn = self.sim_metrics.get("units_warning") or self.sim_metrics.get(
            "unitsWarning"
        )
        if self.u_warn and self.u_warn not in ("CLEAR", "PASS"):
            if not any(
                "UNIT" in str(c.get("check_name", "")).upper()
                for c in self.formatted_failed_checks
            ):
                self.formatted_failed_checks.append(
                    {
                        "check_name": "UNITS_DIMENSIONAL_INCOMPATIBILITY",
                        "observed_value": self.u_warn,
                        "required_threshold": "PASS",
                        "severity": "WARNING",
                        "economic_diagnostic": (
                            f"WorldQuant Brain reported unit incompatibility: '{self.u_warn}'. "
                            "Never perform direct arithmetic (add/subtract) between per-share metrics (e.g. cash flow per share, eps, price) "
                            "and aggregate financial totals (e.g. gross capex, total assets, debt, market cap). "
                            "Either evaluate both as dimensionless cross-sectional ratios or harmonize them to the same dimensional basis before combining."
                        ),
                    }
                )

    def _collect_failure_scorecard(self) -> None:
        """Collect metrics, failed checks and cues from simulation and evaluation."""
        self._read_checks_and_reasons()

        self._format_scorecard_cues()

    def _format_prior_variants(self) -> None:
        """Format negative-memory prior variants for the payload."""
        self.formatted_prior_variants: list[dict[str, Any]] = []
        if self.negative_memory_prior_variants:
            for self.pv in self.negative_memory_prior_variants:
                if isinstance(self.pv, dict):
                    self.formatted_prior_variants.append(
                        {
                            "expression": str(self.pv.get("expression", "")),
                            "outcome": str(
                                self.pv.get(
                                    "outcome", self.pv.get("status", "REJECTED")
                                )
                            ),
                        }
                    )
                elif isinstance(self.pv, str) and self.pv.strip():
                    self.formatted_prior_variants.append(
                        {
                            "expression": self.pv.strip(),
                            "outcome": "REJECTED_PRIOR_VARIANT",
                        }
                    )

    def _resolve_catalog_context(self) -> None:
        """Resolve catalog operators, excluded fields, directives and the system prompt."""
        self.catalog = (
            self.owner.compiler.catalog if self.owner.compiler else default_catalog()
        )
        self.allowed_operators = sorted(self.catalog.operator_map.keys())

        self.all_excluded_fields = set(
            str(f).lower() for f in (self.excluded_field_names or [])
        )
        if self.quarantined_fields:
            self.all_excluded_fields.update(
                str(f).lower() for f in self.quarantined_fields
            )
        if self.diagnostic_culprits:
            for c in self.diagnostic_culprits:
                if c and c.isidentifier():
                    self.all_excluded_fields.add(c.lower())

        self.directives_to_pass = list(self.reflection_directives or [])
        if (
            hasattr(self.decision, "strategic_directives")
            and self.decision.strategic_directives
        ):
            for self.sd in self.decision.strategic_directives:
                self.act = (
                    getattr(self.sd, "action", "")
                    if not isinstance(self.sd, dict)
                    else self.sd.get("action", "")
                )
                if self.act:
                    self.directives_to_pass.append(self.act)

        self.curated_fields = _resolve_curated_fields(
            self.catalog,
            hypothesis=self.hypothesis,
            packet=self.packet,
            max_fields=50,
            excluded_field_names=self.all_excluded_fields,
            reflection_directives=self.directives_to_pass,
            economic_diagnosis=getattr(self.decision, "economic_diagnosis", None)
            if hasattr(self.decision, "economic_diagnosis")
            else None,
            candidate_expression=self.cand_expr,
        )
        self.grouping_fields = _curate_grouping_fields(self.catalog, max_fields=8)
        self.sys_prompt = self.owner._build_system_prompt(
            _settings_policy_requirements(), "refine"
        )

    def _build_user_payload(self) -> None:
        """Build the refinement user prompt payload."""
        self.user_payload: dict[str, Any] = {
            "strategist_reflection": {
                "chosen_decision": (
                    self.decision.chosen_decision.value
                    if hasattr(self.decision.chosen_decision, "value")
                    else str(self.decision.chosen_decision)
                ),
                "economic_diagnosis": self.decision.economic_diagnosis,
                "confidence_score": self.decision.confidence_score,
                "strategic_directives": [
                    d.model_dump(mode="json") if hasattr(d, "model_dump") else d
                    for d in self.decision.strategic_directives
                ],
                "forbidden_motifs": self.decision.forbidden_motifs,
                "suggested_operator_pool": self.decision.suggested_operator_pool,
            },
            "target_candidate": {
                "candidate_id": self.cand_id,
                "expression": self.cand_expr,
                "hypothesis_id": self.cand_hyp_id
                or (
                    getattr(self.hypothesis, "hypothesis_id", "N/A")
                    if self.hypothesis
                    else "N/A"
                ),
                "hypothesis_statement": (
                    getattr(self.hypothesis, "statement", None)
                    if self.hypothesis
                    else None
                )
                or "N/A",
            },
            "simulation_settings": (
                dict(self.simulation.settings)
                if self.simulation
                and hasattr(self.simulation, "settings")
                and self.simulation.settings
                else (
                    self.simulation.get("settings")
                    if isinstance(self.simulation, dict)
                    and self.simulation.get("settings")
                    else (
                        getattr(self.target_candidate, "simulation_settings", {}) or {}
                        if isinstance(self.target_candidate, AlphaCandidate)
                        else {}
                    )
                )
            ),
            "simulation_scorecard": self.sim_metrics,
            "failed_checks_and_cues": self.formatted_failed_checks,
            "negative_memory_prior_variants": self.formatted_prior_variants,
            "available_catalog_context": {
                "allowed_operators": self.decision.suggested_operator_pool
                or self.allowed_operators,
                "operator_signatures": operator_reference(
                    self.catalog,
                    list(
                        self.decision.suggested_operator_pool or self.allowed_operators
                    ),
                ),
                "curated_fields": self.curated_fields,
                "grouping_fields": self.grouping_fields,
            },
        }
        if self.prior_generation_batch_outcomes:
            self.user_payload["prior_generation_batch_outcomes"] = list(
                self.prior_generation_batch_outcomes
            )
        # ADR-195: Inject differential lineage contrast against peak historical performer
        self.contrast = _compute_differential_lineage_contrast(
            self.cand_id,
            self.sim_metrics,
            self.prior_generation_batch_outcomes or self.negative_memory_prior_variants,
        )
        if self.contrast is not None:
            self.user_payload["differential_lineage_contrast"] = self.contrast

        self.user_prompt = json.dumps(self.user_payload, indent=2)

    def run(
        self,
        decision: SynthesisReflectionDecision,
        target_candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 6,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        self.decision = decision
        self.target_candidate = target_candidate
        self.simulation = simulation
        self.evaluation = evaluation
        self.failed_checks = failed_checks
        self.rejection_reasons = rejection_reasons
        self.negative_memory_prior_variants = negative_memory_prior_variants
        self.hypothesis = hypothesis
        self.packet = packet
        self.policy = policy
        self.excluded_expressions = excluded_expressions
        self.limit = limit
        self.temperature = temperature
        self.max_repair_attempts = max_repair_attempts
        self.prior_generation_batch_outcomes = prior_generation_batch_outcomes
        self.excluded_field_names = excluded_field_names
        self.reflection_directives = reflection_directives
        self.diagnostic_culprits = diagnostic_culprits
        self.quarantined_fields = quarantined_fields
        if self.owner.compiler is None:
            self.owner.compiler = ExpressionCompiler(default_catalog())
        self.compiler = self.owner.compiler

        self._resolve_candidate_context()

        early = self._resolve_client()
        if early is not None:
            return early

        self._collect_failure_scorecard()

        self._format_prior_variants()

        self._resolve_catalog_context()

        self._build_user_payload()

        early = self._request_refinements()
        if early is not None:
            return early

        return self._refine_candidates()
