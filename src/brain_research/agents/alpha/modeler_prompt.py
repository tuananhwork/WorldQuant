"""Modeler prompt: _compute_differential_lineage_contrast, _RefinementPrompt."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any, Sequence

from brain_research.agents.alpha.fields import (
    _curate_grouping_fields,
    _resolve_curated_fields,
)
from brain_research.config import load_settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_diagnostics import _extract_failed_checks_and_cues
from brain_research.domain.diagnostics import (
    FitnessBottleneckType,
    compute_fitness_mathematical_diagnostic,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_research import ResearchHypothesis, ResearchPacket
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.llm_contracts.constraints import PolicyRequirements

if TYPE_CHECKING:
    from brain_research.agents.alpha.modeler import AlphaModeler

logger = logging.getLogger(__name__)


def _compute_differential_lineage_contrast(
    curr_cid: str | None,
    curr_m: dict[str, Any],
    prior_exps: Sequence[Any] | None,
) -> dict[str, Any] | None:
    """ADR-195: Compute mathematical delta contrast between peak historical candidate and current candidate."""
    if not prior_exps:
        return None

    peak_cand_id = None
    peak_expr = None
    peak_sh = -999.0
    peak_m: dict[str, Any] = {}

    for exp in prior_exps:
        if isinstance(exp, dict):
            c_raw = exp.get("candidate")
            c_obj: dict[str, Any] = c_raw if isinstance(c_raw, dict) else {}
            cid = exp.get("candidate_id") or c_obj.get("candidate_id")
            expr = exp.get("expression") or c_obj.get("expression")
            sim_m = (
                exp.get("metrics")
                or (
                    (exp.get("simulation") or {}).get("metrics")
                    if isinstance(exp.get("simulation"), dict)
                    else {}
                )
                or {}
            )
        else:
            c_obj_cand = getattr(exp, "candidate", None)
            cid = (
                getattr(c_obj_cand, "candidate_id", None)
                if c_obj_cand
                else getattr(exp, "candidate_id", None)
            )
            expr = (
                getattr(c_obj_cand, "expression", None)
                if c_obj_cand
                else getattr(exp, "expression", None)
            )
            sim_obj = getattr(exp, "simulation", None)
            sim_m = (
                getattr(exp, "metrics", {})
                or (getattr(sim_obj, "metrics", {}) if sim_obj else {})
                or {}
            )

        try:
            sh = float(sim_m.get("sharpe", -999.0) or -999.0)
        except ValueError, TypeError:
            sh = -999.0

        if cid and cid != curr_cid and sh > peak_sh:
            peak_sh = sh
            peak_cand_id = cid
            peak_expr = expr
            peak_m = sim_m

    if not peak_cand_id or peak_sh <= 0.0:
        return None

    def _get_f(m: dict[str, Any], *keys: str) -> float:
        for k in keys:
            v = m.get(k)
            if v is not None:
                try:
                    return float(v)
                except ValueError, TypeError:
                    pass
        return 0.0

    c_sh = _get_f(curr_m, "sharpe", "is_sharpe")
    c_fit = _get_f(curr_m, "fitness", "is_fitness")
    c_ret = _get_f(curr_m, "returns", "is_returns")
    c_to = _get_f(curr_m, "turnover", "is_turnover")

    p_sh = _get_f(peak_m, "sharpe", "is_sharpe")
    p_fit = _get_f(peak_m, "fitness", "is_fitness")
    p_ret = _get_f(peak_m, "returns", "is_returns")
    p_to = _get_f(peak_m, "turnover", "is_turnover")

    return {
        "peak_candidate_id": peak_cand_id,
        "peak_expression": peak_expr,
        "peak_metrics": {
            "sharpe": p_sh,
            "fitness": p_fit,
            "returns": p_ret,
            "turnover": p_to,
        },
        "delta_sharpe": round(c_sh - p_sh, 4),
        "delta_fitness": round(c_fit - p_fit, 4),
        "delta_returns": round(c_ret - p_ret, 4),
        "delta_turnover": round(c_to - p_to, 4),
    }


# [POLICY:RETURN_DEFICIT_GUIDANCE] A/B switch (refinement_return_deficit_guidance). Below the
# 0.125 turnover floor Fitness rewards only returns; extra smoothing layers coincided with
# Fitness >= 1 in 10% of strong alphas versus 25% without (runs 31-60).
RETURN_DEFICIT_STRUCTURE_GUIDANCE = (
    "STRUCTURE NOTE: Turnover is already at or below the floor where Fitness stops "
    "rewarding lower turnover. Additional temporal smoothing or another stacked layer of "
    "cross-sectional normalization narrows the dispersion of positions and lowers returns "
    "without raising Fitness. Keep the core signal and let its cross-sectional dispersion "
    "carry the returns."
)


class _RefinementPrompt:
    """Method-object form of `AlphaModeler._build_refinement_prompt`: locals become attributes, phases become methods."""

    def __init__(self, owner: "AlphaModeler") -> None:
        self.owner = owner

    def _resolve_candidate_context(self) -> None:
        """Resolve candidate identity, policy thresholds and hypothesis statement."""
        self.cand_id = (
            self.candidate.candidate_id
            if isinstance(self.candidate, AlphaCandidate)
            else str(self.candidate.get("candidate_id", "cand-unknown"))
        )
        self.cand_expr = (
            self.candidate.expression
            if isinstance(self.candidate, AlphaCandidate)
            else str(self.candidate.get("expression", ""))
        )
        self.target_thresholds = resolve_policy_thresholds(self.policy, self.settings)
        self.target_min_fit = self.target_thresholds.min_fitness
        self.target_min_sh = self.target_thresholds.min_sharpe
        self.cand_hyp_id = (
            self.candidate.hypothesis_id
            if isinstance(self.candidate, AlphaCandidate)
            else self.candidate.get("hypothesis_id")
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

    def _read_simulation_metrics(self) -> None:
        """Read headline and robustness metrics from the simulation."""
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
        self.sub_universe_sharpe = float(
            self.sim_metrics.get("sub_universe_sharpe")
            or self.sim_metrics.get("subUniverseSharpe")
            or (
                self.evaluation.scorecard.get("sub_universe_sharpe")
                if self.evaluation
                and hasattr(self.evaluation, "scorecard")
                and self.evaluation.scorecard
                else 0.0
            )
            or 0.0
        )
        self.max_weight = float(
            self.sim_metrics.get("max_weight")
            or self.sim_metrics.get("maxWeight")
            or (
                self.evaluation.scorecard.get("max_weight")
                if self.evaluation
                and hasattr(self.evaluation, "scorecard")
                and self.evaluation.scorecard
                else 0.0
            )
            or 0.0
        )

    def _collect_failures_and_settings(self) -> None:
        """Collect failed checks, rejection reasons and simulation settings."""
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

        self.units_warning = (
            self.sim_metrics.get("units_warning")
            or self.sim_metrics.get("unitsWarning")
            or (
                "WARNING"
                if any(
                    "UNIT" in str(c.get("name", "")).upper() for c in self.checks_raw
                )
                or any("UNIT" in str(r).upper() for r in self.eval_reasons)
                else "CLEAR"
            )
        )

        self.sim_settings: dict[str, Any] = {}
        if self.simulation is not None:
            if hasattr(self.simulation, "settings") and self.simulation.settings:
                self.sim_settings = dict(self.simulation.settings)
            elif isinstance(self.simulation, dict) and self.simulation.get("settings"):
                self.sim_settings = dict(self.simulation["settings"])
        if not self.sim_settings and isinstance(self.candidate, AlphaCandidate):
            self.sim_settings = getattr(self.candidate, "simulation_settings", {}) or {}

        # The platform reports sub-universe Sharpe only inside its check, not in metrics.
        self.sub_universe_limit: float | None = None
        for chk in self.failed_checks_raw:
            if "SUB_UNIVERSE" not in str(chk.get("name", "")).upper():
                continue
            value, limit = chk.get("value"), chk.get("limit")
            if isinstance(value, (int, float)) and not self.sub_universe_sharpe:
                self.sub_universe_sharpe = float(value)
            if isinstance(limit, (int, float)):
                self.sub_universe_limit = float(limit)

    def _format_scorecard_cues(self) -> None:
        """Format the scorecard failures and the units-warning cue."""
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
            "sub_universe_sharpe": self.sub_universe_sharpe,
            "max_weight": self.max_weight,
            "units_warning": self.units_warning,
        }
        self.formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=self.scorecard_lookup,
            rejection_reasons=self.eval_reasons,
            failed_checks_raw=self.failed_checks_raw,
        )
        if self.units_warning and self.units_warning not in ("CLEAR", "PASS"):
            if not any(
                "UNIT" in str(c.get("check_name", "")).upper()
                for c in self.formatted_failed_checks
            ):
                self.formatted_failed_checks.append(
                    {
                        "check_name": "UNITS_DIMENSIONAL_INCOMPATIBILITY",
                        "observed_value": self.units_warning,
                        "required_threshold": "PASS",
                        "severity": "WARNING",
                        "economic_diagnostic": (
                            f"WorldQuant Brain reported unit incompatibility: '{self.units_warning}'. "
                            "Never perform direct arithmetic (add/subtract) between per-share metrics (e.g. cash flow per share, eps, price) "
                            "and aggregate financial totals (e.g. gross capex, total assets, debt, market cap). "
                            "Either evaluate both as dimensionless cross-sectional ratios or harmonize them to the same dimensional basis before combining."
                        ),
                    }
                )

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
        """Resolve catalog operators, excluded fields and thematic fields."""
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

        self.curated_fields = _resolve_curated_fields(
            self.catalog,
            hypothesis=self.hypothesis,
            packet=self.packet,
            max_fields=50,
            excluded_field_names=self.all_excluded_fields,
            reflection_directives=self.reflection_directives,
            candidate_expression=self.cand_expr,
        )
        self.grouping_fields = _curate_grouping_fields(self.catalog, max_fields=8)

    def _classify_alpha_quality(self) -> None:
        """Classify the alpha against policy and platform thresholds."""
        self.settings = load_settings()

        self.policy_thresholds = resolve_policy_thresholds(self.policy, self.settings)
        self.min_sh_thresh = self.policy_thresholds.min_sharpe
        self.min_fit_thresh = self.policy_thresholds.min_fitness

        self.is_elite_alpha = (
            (
                self.is_pnl >= self.settings.elite_alpha_pnl_threshold
                and self.is_sharpe >= self.min_sh_thresh
            )
            or (
                self.is_sharpe >= self.min_sh_thresh
                and self.is_fitness >= self.min_fit_thresh
            )
            or (self.is_sharpe >= self.min_sh_thresh)
        )
        self.is_promising_alpha = (
            (
                self.is_pnl >= self.settings.promising_alpha_pnl_threshold
                and self.is_sharpe >= self.min_sh_thresh * 0.8
            )
            or (
                self.is_sharpe >= self.min_sh_thresh * 0.8
                and self.is_fitness >= self.min_fit_thresh * 0.6
            )
            or (self.is_sharpe >= self.min_sh_thresh * 0.8)
        )
        self.is_elite_or_promising = self.is_elite_alpha or self.is_promising_alpha
        self.has_conc_failure = any(
            "CONCENTRATED_WEIGHT" in str(item).upper()
            or "WEIGHT_CONCENTRATION" in str(item).upper()
            for item in list(self.eval_reasons)
            + [chk.get("name", "") for chk in self.failed_checks_raw]
        )

        self.math_diag = compute_fitness_mathematical_diagnostic(
            sharpe=self.is_sharpe,
            fitness=self.is_fitness,
            turnover=self.is_turnover,
            returns=self.is_returns,
            target_fitness=self.target_min_fit,
            target_sharpe=self.target_min_sh,
        )

    def _prepare_system_prompt(self) -> None:
        """Build the refinement system prompt and failure-class flags."""
        self.generation_info: dict[str, Any] | None = None
        self.specific_bottleneck_directive: str | None = (
            self.math_diag.mathematical_directive
        )

        self.policy_requirements = PolicyRequirements(
            min_sharpe=self.min_sh_thresh,
            min_fitness=self.min_fit_thresh,
            max_turnover=self.policy_thresholds.max_turnover,
        )
        self.sys_prompt = self.owner._build_system_prompt(
            self.policy_requirements, "restructure"
        )

        self.has_sub_universe_failure = any(
            "SUB_UNIVERSE" in str(item).upper() or "SUBUNIVERSE" in str(item).upper()
            for item in list(self.eval_reasons)
            + [chk.get("name", "") for chk in self.failed_checks_raw]
        )
        self.has_units_failure = any(
            "UNIT" in str(item).upper()
            for item in list(self.eval_reasons)
            + [chk.get("name", "") for chk in self.failed_checks_raw]
        )

    def _derive_bottleneck_directive(self) -> None:
        """Derive the refinement directive from the observed bottleneck."""
        if (
            self.is_sharpe is not None
            and self.is_sharpe <= self.settings.inverse_predictability_sharpe_threshold
        ):
            self.directive_str = "INVERSE_PREDICTABILITY_POLARITY_INVERSION"
            self.specific_bottleneck_directive = (
                f"STRONG_INVERSE_PREDICTABILITY: Observed In-Sample Sharpe is strongly negative "
                f"({self.is_sharpe:.2f}), which indicates the driver is predictive with the opposite "
                "sign to the one implemented. Reassess the polarity implied by the hypothesis."
            )
        elif self.math_diag.bottleneck == FitnessBottleneckType.RETURN_DEFICIT:
            self.directive_str = "RETURN_DEFICIT_AMPLIFY_CONVICTION"
            self.specific_bottleneck_directive = self.math_diag.mathematical_directive
            if (
                getattr(self.settings, "refinement_return_deficit_guidance", False)
                is True
            ):
                self.specific_bottleneck_directive = f"{self.specific_bottleneck_directive}\n{RETURN_DEFICIT_STRUCTURE_GUIDANCE}"
        elif self.math_diag.bottleneck == FitnessBottleneckType.TURNOVER_CHURN:
            self.directive_str = "EXCESS_TURNOVER_COMPRESSION_SMOOTHING"
            self.specific_bottleneck_directive = self.math_diag.mathematical_directive
        elif (
            self.is_sharpe is not None
            and self.is_sharpe >= self.min_sh_thresh
            and self.is_fitness is not None
            and self.settings.near_miss_fitness_min
            <= self.is_fitness
            <= self.settings.near_miss_fitness_max
        ):
            self.directive_str = "NEAR_MISS_MATHEMATICAL_CALIBRATION"
            self.specific_bottleneck_directive = self.math_diag.mathematical_directive
        elif self.mode == "exploration_jump":
            self.directive_str = "INJECT_ORTHOGONAL_FACTOR_TO_ESCAPE_STAGNATION"
            self.sys_prompt = self.owner._build_system_prompt(
                self.policy_requirements, "exploration_jump"
            )
        elif (
            self.generation_depth >= 2
            and self.is_elite_or_promising
            and self.has_conc_failure
        ):
            self.directive_str = "MULTI_TURN_ELITE_REFINEMENT"
            self.max_gens = 6 if self.is_elite_alpha else 4
            self.generation_info = {
                "current_generation": self.generation_depth,
                "max_generations": self.max_gens,
                "parent_sharpe": self.is_sharpe,
                "parent_pnl": self.is_pnl,
            }
            self.specific_bottleneck_directive = (
                f"Observed profitability is high (PnL {self.is_pnl:,.0f}, Sharpe {self.is_sharpe:.2f}) "
                "and the candidate fails weight-concentration checks. Preserve the signal "
                "interaction that produces this profile while changing how portfolio weights "
                "are distributed."
            )
            self.sys_prompt = self.owner._build_system_prompt(
                self.policy_requirements, "elite"
            )
        else:
            self.directive_str = "RESTRUCTURE_CORE_EXPRESSION_TO_RESOLVE_FAILURES"

        if self.has_sub_universe_failure:
            self.sub_uni_directive = self._sub_universe_directive()
            self.specific_bottleneck_directive = (
                f"{self.specific_bottleneck_directive}\n{self.sub_uni_directive}"
                if self.specific_bottleneck_directive
                else self.sub_uni_directive
            )
        if self.has_units_failure:
            self.units_directive = (
                "DIMENSIONAL_UNITS_WARNING: the platform flagged dimensional inconsistency or "
                "unscaled constants in arithmetic operations."
            )
            self.specific_bottleneck_directive = (
                f"{self.specific_bottleneck_directive}\n{self.units_directive}"
                if self.specific_bottleneck_directive
                else self.units_directive
            )
        if self.has_conc_failure:
            self.conc_directive = (
                "WEIGHT_CONCENTRATION_BOTTLENECK: the platform flagged portfolio weight "
                "concentration (CONCENTRATED_WEIGHT failed"
                + (
                    f"; observed max weight {self.max_weight}"
                    if self.max_weight is not None
                    else ""
                )
                + "). Capital is concentrated in few instruments."
            )
            self.specific_bottleneck_directive = (
                f"{self.specific_bottleneck_directive}\n{self.conc_directive}"
                if self.specific_bottleneck_directive
                else self.conc_directive
            )

    def _sub_universe_directive(self) -> str:
        """Describe a failed sub-universe check with the platform's own figures."""
        universe = str(self.sim_settings.get("universe") or "the simulated universe")
        observed = f"{self.sub_universe_sharpe:.2f}"
        if self.sub_universe_limit is not None:
            observed += f" against a required {self.sub_universe_limit:.2f}"
        return (
            f"SUB_UNIVERSE_BOTTLENECK: the Sub-Universe Sharpe check failed (observed "
            f"{observed}). The sub-universe is the most liquid, largest-capitalization "
            f"subset of {universe}: the signal earns its Sharpe mainly in the less liquid "
            "names and is weak among the most liquid ones. Keep the economic driver and "
            "make it hold among the most liquid names; gates or thresholds that leave most "
            "of the cross-section with zero weight push exposure into a narrow, less "
            "liquid tail."
        )

    def _build_user_payload(self) -> None:
        """Assemble the refinement user payload."""
        self.user_payload: dict[str, Any] = {
            "refinement_directive": self.directive_str,
            "current_candidate": {
                "candidate_id": self.cand_id,
                "expression": self.cand_expr,
                "hypothesis_id": self.cand_hyp_id
                or (
                    getattr(self.hypothesis, "hypothesis_id", "N/A")
                    if self.hypothesis
                    else "N/A"
                ),
                "hypothesis_statement": self.hyp_statement or "N/A",
            },
            "simulation_settings": self.sim_settings,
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
                "sub_universe_sharpe": self.sub_universe_sharpe,
                "max_weight": self.max_weight,
                "units_warning": self.units_warning,
            },
            "failed_checks_and_cues": self.formatted_failed_checks,
            "negative_memory_prior_variants": self.formatted_prior_variants,
            "mathematical_fitness_diagnostic": self.math_diag.model_dump(),
            "available_catalog_context": {
                "allowed_operators": self.allowed_operators,
                "curated_fields": [
                    f
                    for f in self.curated_fields
                    if f.lower() not in self.all_excluded_fields
                ],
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

        if self.generation_info is not None:
            self.user_payload["generation_info"] = self.generation_info
        if self.specific_bottleneck_directive is not None:
            self.user_payload["specific_bottleneck_directive"] = (
                self.specific_bottleneck_directive
            )

    def run(
        self,
        candidate: AlphaCandidate | dict[str, Any],
        *,
        simulation: CandidateSimulation | dict[str, Any] | None = None,
        evaluation: CandidateEvaluation | dict[str, Any] | None = None,
        failed_checks: Sequence[dict[str, Any]] | None = None,
        rejection_reasons: Sequence[str] | None = None,
        negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = None,
        hypothesis: ResearchHypothesis | dict[str, Any] | None = None,
        packet: ResearchPacket | dict[str, Any] | None = None,
        policy: Any | None = None,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> tuple[str, str]:
        self.candidate = candidate
        self.simulation = simulation
        self.evaluation = evaluation
        self.failed_checks = failed_checks
        self.rejection_reasons = rejection_reasons
        self.negative_memory_prior_variants = negative_memory_prior_variants
        self.hypothesis = hypothesis
        self.packet = packet
        self.policy = policy
        self.mode = mode
        self.generation_depth = generation_depth
        self.max_depth = max_depth
        self.prior_generation_batch_outcomes = prior_generation_batch_outcomes
        self.excluded_field_names = excluded_field_names
        self.reflection_directives = reflection_directives
        self.diagnostic_culprits = diagnostic_culprits
        self.quarantined_fields = quarantined_fields
        self.settings = getattr(self.owner, "settings", None) or load_settings()

        self._resolve_candidate_context()

        self._read_simulation_metrics()

        self._collect_failures_and_settings()

        self._format_scorecard_cues()

        self._format_prior_variants()

        self._resolve_catalog_context()

        self._classify_alpha_quality()

        self._prepare_system_prompt()

        self._derive_bottleneck_directive()

        self._build_user_payload()

        self.user_prompt = json.dumps(self.user_payload, indent=2)
        return self.sys_prompt, self.user_prompt
