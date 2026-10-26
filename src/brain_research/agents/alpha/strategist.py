"""The Strategist: High-level synthesis reflection, failure diagnosis, and strategic research directives."""

from __future__ import annotations

import logging
from typing import Any, Sequence

from brain_research.agents.alpha.fields import (
    _curate_grouping_fields,
    _resolve_thematic_fields,
)
from brain_research.agents.alpha.modeler_prompt import (
    _compute_differential_lineage_contrast,
)
from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import load_settings
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.alpha_diagnostics import _extract_failed_checks_and_cues
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateExperiment,
    CandidateSimulation,
)
from brain_research.domain.models_research import ResearchHypothesis, ResearchPacket
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.strategist import (
    StrategicDecisionType,
    StrategicDirective,
    StrategistDecisionTask,
    StrategistInput,
    SynthesisReflectionDecision,
)

logger = logging.getLogger(__name__)


def _is_timeout_error(exc: BaseException) -> bool:
    name = exc.__class__.__name__
    msg = str(exc).lower()
    return "timeout" in name.lower() or "timed out" in msg or "timeout" in msg


class _StrategyReflection:
    """Method-object form of `AlphaStrategist.reflect_and_decide_strategy`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaStrategist") -> None:
        self.owner = owner

    def _resolve_candidate_identity(self) -> None:
        """Resolve candidate id, expression, lineage, version and hypothesis id."""
        self.cand_id = (
            self.candidate.candidate_id
            if isinstance(self.candidate, AlphaCandidate)
            else (
                str(self.candidate.get("candidate_id", ""))
                if isinstance(self.candidate, dict)
                else ""
            )
        )
        self.cand_expr = (
            self.candidate.expression
            if isinstance(self.candidate, AlphaCandidate)
            else (
                str(self.candidate.get("expression", ""))
                if isinstance(self.candidate, dict)
                else ""
            )
        )
        self.cand_lineage = (
            list(getattr(self.candidate, "lineage", []))
            if isinstance(self.candidate, AlphaCandidate)
            else (
                list(self.candidate.get("lineage", []))
                if isinstance(self.candidate, dict)
                else []
            )
        )
        self.cand_version = (
            getattr(self.candidate, "version", 1)
            if isinstance(self.candidate, AlphaCandidate)
            else (
                int(self.candidate.get("version", 1))
                if isinstance(self.candidate, dict)
                else 1
            )
        )
        self.cand_hyp_id = (
            self.candidate.hypothesis_id
            if isinstance(self.candidate, AlphaCandidate)
            else (
                self.candidate.get("hypothesis_id")
                if isinstance(self.candidate, dict)
                else None
            )
        )

    def _read_simulation_metrics(self) -> None:
        """Read headline in-sample metrics from the simulation."""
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
        self.is_sharpe = float(self.sim_metrics.get("sharpe", 0.0) or 0.0)
        self.is_fitness = float(self.sim_metrics.get("fitness", 0.0) or 0.0)
        self.is_turnover = float(self.sim_metrics.get("turnover", 0.0) or 0.0)
        self.is_pnl = float(self.sim_metrics.get("pnl", 0.0) or 0.0)
        self.is_returns = float(self.sim_metrics.get("returns", 0.0) or 0.0)
        self.is_drawdown = float(self.sim_metrics.get("drawdown", 0.0) or 0.0)
        self.is_margin = float(self.sim_metrics.get("margin", 0.0) or 0.0)
        self.long_count = int(
            self.sim_metrics.get("longCount", self.sim_metrics.get("long_count", 0))
            or 0
        )
        self.short_count = int(
            self.sim_metrics.get("shortCount", self.sim_metrics.get("short_count", 0))
            or 0
        )

    def _collect_failed_checks(self) -> None:
        """Collect failed checks and rejection reasons into the scorecard cues."""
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

        self.scorecard_lookup = {
            "is_sharpe": self.is_sharpe,
            "is_fitness": self.is_fitness,
            "is_turnover": self.is_turnover,
            "is_pnl": self.is_pnl,
            "is_returns": self.is_returns,
            "is_drawdown": self.is_drawdown,
            "is_margin": self.is_margin,
            "long_count": self.long_count,
            "short_count": self.short_count,
        }
        self.formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=self.scorecard_lookup,
            rejection_reasons=self.eval_reasons,
            failed_checks_raw=self.failed_checks_raw,
        )

    def _scope_experiments(self) -> None:
        """Scope historical experiments to the active hypothesis."""
        self.active_hyp_id = self.cand_hyp_id or (
            getattr(self.hypothesis, "hypothesis_id", None)
            if self.hypothesis and not isinstance(self.hypothesis, dict)
            else (
                self.hypothesis.get("hypothesis_id")
                if isinstance(self.hypothesis, dict)
                else None
            )
        )
        self.scoped_experiments: list[Any] = []
        for self.exp in self.experiments or []:
            self.exp_hid = (
                getattr(self.exp, "hypothesis_id", None)
                if not isinstance(self.exp, dict)
                else self.exp.get("hypothesis_id")
            )
            if not self.exp_hid:
                self.exp_cand = (
                    getattr(self.exp, "candidate", None)
                    if not isinstance(self.exp, dict)
                    else self.exp.get("candidate")
                )
                if self.exp_cand is not None:
                    self.exp_hid = (
                        getattr(self.exp_cand, "hypothesis_id", None)
                        if not isinstance(self.exp_cand, dict)
                        else self.exp_cand.get("hypothesis_id")
                    )
            if (
                not self.active_hyp_id
                or not self.exp_hid
                or str(self.exp_hid) == str(self.active_hyp_id)
            ):
                self.scoped_experiments.append(self.exp)

        self.formatted_experiments: list[dict[str, Any]] = (
            compact_historical_experiments(
                self.scoped_experiments, top_k_sharpe=5, top_k_failures=3
            )
            if self.scoped_experiments
            else []
        )

    def _resolve_catalog_context(self) -> None:
        """Resolve catalog operators, excluded fields and thematic fields."""
        self.active_catalog = self.catalog or (
            self.owner.compiler.catalog if self.owner.compiler else default_catalog()
        )
        self.allowed_operators = sorted(self.active_catalog.operator_map.keys())

        self.all_excluded_fields = set(
            str(f).lower() for f in (self.excluded_field_names or [])
        )
        if self.quarantined_fields:
            self.all_excluded_fields.update(
                str(f).lower() for f in self.quarantined_fields
            )
        if self.diagnostic_culprits:
            for self.c in self.diagnostic_culprits:
                if self.c and self.c.isidentifier():
                    self.all_excluded_fields.add(self.c.lower())

        self.thematic_fields = _resolve_thematic_fields(
            self.active_catalog,
            hypothesis=self.hypothesis,
            packet=self.packet,
            max_fields=50,
            excluded_field_names=self.all_excluded_fields,
            reflection_directives=self.reflection_directives,
            candidate_expression=self.cand_expr,
        )
        self.grouping_fields = _curate_grouping_fields(
            self.active_catalog, max_fields=8
        )
        self.hyp_statement = (
            getattr(self.hypothesis, "statement", None)
            if self.hypothesis
            else (
                self.hypothesis.get("statement")
                if isinstance(self.hypothesis, dict)
                else None
            )
        )
        self.hyp_category = (
            getattr(self.hypothesis, "anomaly_name", None)
            or getattr(self.hypothesis, "category", None)
            if self.hypothesis
            else (
                self.hypothesis.get("anomaly_name") or self.hypothesis.get("category")
                if isinstance(self.hypothesis, dict)
                else None
            )
        )

    def _summarize_recent_findings(self) -> None:
        """Summarize the latest findings for the payload."""
        self.recent_findings_summary: list[dict[str, Any]] = []
        if self.findings:
            for f in self.findings[-3:]:
                if hasattr(f, "model_dump"):
                    self.f_dict = f.model_dump(mode="json")
                elif isinstance(f, dict):
                    self.f_dict = f
                else:
                    self.f_dict = {"insight": str(f)}

                self.summary_item = {
                    "finding_id": self.f_dict.get("finding_id")
                    or self.f_dict.get("id"),
                    "insight": self.f_dict.get("insight")
                    or self.f_dict.get("statement")
                    or self.f_dict.get("description")
                    or str(self.f_dict),
                    "finding_type": self.f_dict.get("finding_type")
                    or self.f_dict.get("type"),
                    "falsified_mechanism": self.f_dict.get("falsified_mechanism"),
                }
                self.recent_findings_summary.append(
                    {k: v for k, v in self.summary_item.items() if v is not None}
                )

    def _summarize_batch(self) -> None:
        """Summarize every batch candidate with its simulation metrics."""
        self.batch_summary_list: list[dict[str, Any]] = []
        if self.candidate_batch:
            self.sim_batch_map = {}
            if self.simulation_batch:
                for self.sb in self.simulation_batch:
                    self.cid = (
                        self.sb.candidate_id
                        if hasattr(self.sb, "candidate_id")
                        else self.sb.get("candidate_id")
                    )
                    if self.cid:
                        self.sim_batch_map[self.cid] = self.sb
            for self.bc in self.candidate_batch:
                self.bc_id = (
                    self.bc.candidate_id
                    if hasattr(self.bc, "candidate_id")
                    else self.bc.get("candidate_id", "N/A")
                )
                self.bc_expr = (
                    self.bc.expression
                    if hasattr(self.bc, "expression")
                    else self.bc.get("expression", "N/A")
                )
                self.bc_sim = self.sim_batch_map.get(self.bc_id) or (
                    self.simulation if self.bc_id == self.cand_id else None
                )
                self.bc_m = (
                    self.bc_sim.metrics
                    if self.bc_sim is not None and hasattr(self.bc_sim, "metrics")
                    else (
                        self.bc_sim.get("metrics")
                        if isinstance(self.bc_sim, dict)
                        else {}
                    )
                ) or {}
                self.batch_summary_list.append(
                    {
                        "candidate_id": self.bc_id,
                        "expression": self.bc_expr,
                        "metrics": {
                            "sharpe": self.bc_m.get("sharpe"),
                            "fitness": self.bc_m.get("fitness"),
                            "turnover": self.bc_m.get("turnover"),
                            "margin": self.bc_m.get("margin"),
                            "returns": self.bc_m.get("returns"),
                            "drawdown": self.bc_m.get("drawdown"),
                            "pnl": self.bc_m.get("pnl"),
                        },
                    }
                )

    def _build_user_payload(self) -> None:
        """Build the strategist user payload and promotion guidance."""
        self.user_payload: dict[str, Any] = {
            "current_batch_candidates": self.batch_summary_list
            if self.batch_summary_list
            else [
                {
                    "candidate_id": self.cand_id or "N/A",
                    "expression": self.cand_expr or "N/A",
                    "metrics": {
                        "sharpe": self.is_sharpe,
                        "fitness": self.is_fitness,
                        "turnover": self.is_turnover,
                        "margin": self.is_margin,
                        "returns": self.is_returns,
                        "drawdown": self.is_drawdown,
                        "pnl": self.is_pnl,
                    },
                }
            ],
            "primary_candidate": {
                "candidate_id": self.cand_id or "N/A",
                "expression": self.cand_expr or "N/A",
                "lineage": self.cand_lineage,
                "version": self.cand_version,
                "hypothesis_id": self.cand_hyp_id
                or (
                    getattr(self.hypothesis, "hypothesis_id", "N/A")
                    if self.hypothesis
                    else "N/A"
                ),
            },
            "simulation_scorecard": {
                "is_sharpe": self.is_sharpe,
                "is_fitness": self.is_fitness,
                "is_turnover": self.is_turnover,
                "is_pnl": self.is_pnl,
                "is_returns": self.is_returns,
                "is_drawdown": self.is_drawdown,
                "is_margin": self.is_margin,
                "long_count": self.long_count,
                "short_count": self.short_count,
            },
            "failed_checks_and_cues": self.formatted_failed_checks,
            "lineage_experiment_history": self.formatted_experiments,
            "differential_lineage_contrast": _compute_differential_lineage_contrast(
                self.cand_id,
                self.scorecard_lookup,
                self.scoped_experiments or self.formatted_experiments,
            ),
            "recent_research_findings": self.recent_findings_summary,
            "current_hypothesis": {
                "hypothesis_id": self.cand_hyp_id
                or (
                    getattr(self.hypothesis, "hypothesis_id", "N/A")
                    if self.hypothesis
                    else "N/A"
                ),
                "statement": self.hyp_statement or "N/A",
                "category": self.hyp_category or "N/A",
            },
            "available_catalog_context": {
                "allowed_operators": self.allowed_operators,
                "thematic_fields": [
                    f
                    for f in self.thematic_fields
                    if f.lower() not in self.all_excluded_fields
                ],
                "grouping_fields": self.grouping_fields,
            },
        }

        self.eval_passed_flag = bool(
            self.evaluation.passed
            if isinstance(self.evaluation, CandidateEvaluation)
            else (
                self.evaluation.get("passed")
                if isinstance(self.evaluation, dict)
                else False
            )
        )
        if self.eval_passed_flag and not self.formatted_failed_checks:
            self.user_payload["all_policy_checks_passed"] = True
            self.user_payload["promotion_guidance"] = (
                f"ALL POLICY & SIMULATION CHECKS PASSED: Candidate achieved In-Sample Sharpe of {self.is_sharpe:.2f} "
                f"and Fitness of {self.is_fitness:.2f} with zero failing checks. "
                "The Strategist should select PROMOTE to proceed with official submission."
            )

    def _build_strategist_input(self) -> None:
        """Build the typed strategist task input."""
        self.strategist_input = StrategistInput(
            candidate_id=self.cand_id,
            expression=self.cand_expr,
            hypothesis_id=self.cand_hyp_id
            or (
                getattr(self.hypothesis, "hypothesis_id", "N/A")
                if self.hypothesis
                else "N/A"
            ),
            hypothesis_statement=self.hyp_statement or "N/A",
            factor_category=self.hyp_category or "N/A",
            simulation_scorecard=self.user_payload.get("simulation_scorecard", {}),
            failed_checks_and_cues=self.formatted_failed_checks,
            lineage_experiment_history=self.formatted_experiments,
            differential_lineage_contrast=_compute_differential_lineage_contrast(
                self.cand_id,
                self.scorecard_lookup,
                self.scoped_experiments or self.formatted_experiments,
            ),
            current_batch_candidates=self.user_payload.get(
                "current_batch_candidates", []
            ),
            recent_research_findings=self.recent_findings_summary,
            allowed_operators=self.allowed_operators,
            thematic_fields=[
                f
                for f in self.thematic_fields
                if f.lower() not in self.all_excluded_fields
            ],
            grouping_fields=self.grouping_fields,
            all_policy_checks_passed=self.user_payload.get(
                "all_policy_checks_passed", False
            ),
            promotion_guidance=self.user_payload.get("promotion_guidance"),
            policy=PolicyRequirements.resolve(self.policy, load_settings()),
        )

    def _query_strategist(self) -> SynthesisReflectionDecision | None:
        """Ask the LLM strategist; return its decision when usable."""
        self.client = self.owner.client
        if (
            self.client is None
            and getattr(self.owner, "generator", None) is not None
            and hasattr(self.owner.generator, "client")
        ):
            self.client = getattr(self.owner.generator, "client")

        if self.client is not None and hasattr(self.client, "complete_json"):
            try:
                self.response = StrategistDecisionTask().execute(
                    self.client,
                    self.strategist_input,
                    temperature=self.temperature,
                )
                if isinstance(self.response, SynthesisReflectionDecision):
                    # Momentum Preservation Guard for Near-Pass / High-Performance candidates:
                    # Dynamically read thresholds from policy/settings to prevent magic numbers
                    self.settings = load_settings()
                    self.min_sh = resolve_policy_thresholds(
                        self.policy, self.settings
                    ).min_sharpe
                    self.near_pass_sharpe = self.min_sh * 0.95
                    if (self.is_sharpe >= self.near_pass_sharpe) or (
                        self.is_pnl >= self.settings.elite_alpha_pnl_threshold
                        and self.is_sharpe >= self.min_sh * 0.7
                    ):
                        self.core_operators = {
                            "multiply",
                            "divide",
                            "group_rank",
                            "rank",
                            "ts_decay_linear",
                            "signed_power",
                            "ts_zscore",
                            "zscore",
                        }
                        self.filtered_forbidden = [
                            m
                            for m in self.response.forbidden_motifs
                            if not any(op in m.lower() for op in self.core_operators)
                        ]
                        self.response = self.response.model_copy(
                            update={"forbidden_motifs": self.filtered_forbidden}
                        )
                    # [GUARD:PROMOTE_UNPASSED] PROMOTE is only valid for a passed evaluation.
                    if (
                        self.response.chosen_decision == StrategicDecisionType.PROMOTE
                        and not self.eval_passed_flag
                    ):
                        self.response = self.response.model_copy(
                            update={
                                "chosen_decision": StrategicDecisionType.DEEP_REFINE
                            }
                        )
                    return self.response
            except Exception as exc:
                if _is_timeout_error(exc):
                    raise
                pass
        return None

    def _fallback_decision(self) -> SynthesisReflectionDecision:
        """Fail closed with a diagnostic decision when the LLM gave none."""
        self.eval_passed = (
            (
                self.evaluation.passed
                if isinstance(self.evaluation, CandidateEvaluation)
                else (
                    bool(self.evaluation.get("passed"))
                    if isinstance(self.evaluation, dict)
                    else False
                )
            )
            if self.evaluation
            else False
        )

        if self.eval_passed:
            return SynthesisReflectionDecision(
                economic_diagnosis="Candidate satisfies all policy evaluation criteria and performance thresholds.",
                chosen_decision=StrategicDecisionType.PROMOTE,
                target_candidate_id=self.cand_id or None,
                confidence_score=0.95,
                strategic_directives=[
                    StrategicDirective(
                        action="Promote candidate to optimizer / submission pipeline",
                        intended_improvement="Production Submission",
                    )
                ],
            )
        elif self.cand_id or self.cand_expr:
            return SynthesisReflectionDecision(
                economic_diagnosis="Simulation did not pass all criteria. Initiating strategic refinement.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                target_candidate_id=self.cand_id or None,
                confidence_score=0.80,
                strategic_directives=[
                    StrategicDirective(
                        action="Refine mathematical formulation to resolve failed checks and optimize risk-adjusted returns",
                        intended_improvement="Sharpe / Fitness / Turnover",
                    )
                ],
                forbidden_motifs=[],
                suggested_operator_pool=self.allowed_operators[:10],
            )
        else:
            return SynthesisReflectionDecision(
                economic_diagnosis="No active candidate available. Proceeding with new hypothesis.",
                chosen_decision=StrategicDecisionType.NEW_HYPOTHESIS,
                confidence_score=0.70,
                strategic_directives=[
                    StrategicDirective(
                        action="Formulate new research hypothesis from catalog",
                        intended_improvement="Alpha Discovery",
                    )
                ],
            )

    def run(
        self,
        candidate: AlphaCandidate | dict[str, Any] | None = None,
        *,
        candidate_batch: Sequence[AlphaCandidate | dict[str, Any]] | None = None,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        simulation_batch: Sequence[CandidateSimulation | dict[str, Any]] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        hypotheses: Sequence[ResearchHypothesis | dict[str, Any]] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        catalog: BrainCatalog | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        temperature: float = 0.5,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
        findings: Sequence[Any] | None = None,
    ) -> SynthesisReflectionDecision:
        self.candidate = candidate
        self.candidate_batch = candidate_batch
        self.simulation = simulation
        self.simulation_batch = simulation_batch
        self.evaluation = evaluation
        self.failed_checks = failed_checks
        self.rejection_reasons = rejection_reasons
        self.experiments = experiments
        self.hypothesis = hypothesis
        self.hypotheses = hypotheses
        self.packet = packet
        self.policy = policy
        self.catalog = catalog
        self.negative_memory_prior_variants = negative_memory_prior_variants
        self.temperature = temperature
        self.excluded_field_names = excluded_field_names
        self.reflection_directives = reflection_directives
        self.diagnostic_culprits = diagnostic_culprits
        self.quarantined_fields = quarantined_fields
        self.findings = findings
        self._resolve_candidate_identity()

        self._read_simulation_metrics()

        self._collect_failed_checks()

        self._scope_experiments()

        self._resolve_catalog_context()

        # System prompt and guidance rules are encapsulated inside StrategistDecisionTask (ADR-197)

        self._summarize_recent_findings()

        # Build current_batch_candidates telemetry
        self._summarize_batch()

        self._build_user_payload()

        self._build_strategist_input()

        early = self._query_strategist()
        if early is not None:
            return early

        # Safe fallback when client is None or fails
        return self._fallback_decision()


class AlphaStrategist:
    def __init__(
        self,
        *,
        catalog: BrainCatalog | None = None,
        client: OpenAICompatibleClient | None = None,
        generator: Any | None = None,
    ) -> None:
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.client = client
        self.generator = generator

    def reflect_and_decide_strategy(
        self,
        candidate: AlphaCandidate | dict[str, Any] | None = None,
        *,
        candidate_batch: Sequence[AlphaCandidate | dict[str, Any]] | None = None,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        simulation_batch: Sequence[CandidateSimulation | dict[str, Any]] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        experiments: Sequence[CandidateExperiment | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        hypotheses: Sequence[ResearchHypothesis | dict[str, Any]] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        catalog: BrainCatalog | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        temperature: float = 0.5,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
        findings: Sequence[Any] | None = None,
    ) -> SynthesisReflectionDecision:
        return _StrategyReflection(self).run(
            candidate=candidate,
            candidate_batch=candidate_batch,
            simulation=simulation,
            simulation_batch=simulation_batch,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            experiments=experiments,
            hypothesis=hypothesis,
            hypotheses=hypotheses,
            packet=packet,
            policy=policy,
            catalog=catalog,
            negative_memory_prior_variants=negative_memory_prior_variants,
            temperature=temperature,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
            findings=findings,
        )
