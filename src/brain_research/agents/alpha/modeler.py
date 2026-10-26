"""The Modeler: Translates strategic directives into concrete FASTEXPR expressions with AST self-repair."""

from __future__ import annotations

import json
import logging
from typing import Any, Sequence

from brain_research.agents.alpha.fields import (
    _curate_grouping_fields,
    _resolve_thematic_fields,
)
from brain_research.agents.alpha.utils import _is_timeout_error, _safe_candidate_id
from brain_research.application.ast_validator import StrictAstPreflightValidator
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import load_settings
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    _extract_failed_checks_and_cues,
    default_catalog,
)
from brain_research.domain.diagnostics import (
    FitnessBottleneckType,
    compute_fitness_mathematical_diagnostic,
)
from brain_research.domain.expression_limits import MAX_GROUP_OPERATOR_NESTING
from brain_research.domain.field_roles import GROUP_FIELDS
from brain_research.domain.models import (
    AlphaCandidate,
    AlphaRefinementResponse,
    CandidateEvaluation,
    CandidateSimulation,
    ResearchHypothesis,
    ResearchPacket,
    SyntaxRepairResponse,
    SynthesisReflectionDecision,
)
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.transformations import (
    has_unconstrained_divide,
)
from brain_research.llm_contracts.constraints import PolicyRequirements
from brain_research.llm_contracts.refinement import (
    SyntaxRepairInput,
    SyntaxRepairTask,
)
from brain_research.llm_contracts.refinement.prompts import (
    build_refinement_system_prompt,
)

logger = logging.getLogger(__name__)


def _build_syntax_repair_hints(raw_expr: str, val: Any) -> list[str]:
    """Build targeted FASTEXPR syntax and semantic repair hints for LLM repair."""
    hints: list[str] = []
    if "=" in raw_expr:
        hints.append(
            "FASTEXPR does not support keyword arguments with '='. All operator arguments must be positional."
        )
    errors_str = [str(e) for e in getattr(val, "errors", [])]
    error_details = getattr(val, "error_details", [])
    if any("EVENT" in s for s in errors_str):
        hints.append(
            "EVENT data type cannot be passed to continuous matrix or time-series operators such as ts_backfill. Select a continuous matrix field from the catalog instead."
        )
    if has_unconstrained_divide(raw_expr) or any(
        "UNCONSTRAINED" in s for s in errors_str
    ):
        hints.append(
            "UNCONSTRAINED DENOMINATOR DETECTED: Division operator contains raw unconstrained denominator. "
            "On WorldQuant Brain, denominators near zero cause simulation crashes and extreme weight concentration. "
            "Safeguard the denominator against zero division using non-zero offset bounds, magnitude constraints, "
            "cross-sectional percentile normalization, or reformulating as a difference/spread."
        )
    if any("ARITY_MISMATCH" in s for s in errors_str) or any(
        getattr(d, "rule_code", "") == "ARITY_MISMATCH" for d in error_details
    ):
        hints.append(
            "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
            "Ensure single-argument operators do not receive secondary threshold parameters."
        )
        if "winsorize" in raw_expr.lower():
            hints.append(
                "SINGLE-ARITY 'winsorize': the catalog signature accepts exactly one argument. "
                "Remove the extra threshold argument."
            )
    if any("STATIC_DIVISION_BY_ZERO" in s for s in errors_str) or any(
        getattr(d, "rule_code", "") == "STATIC_DIVISION_BY_ZERO" for d in error_details
    ):
        hints.append(
            "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
        )
    if any(
        "EXCESSIVE_GROUP_OPERATOR_NESTING" in s or "group operator nesting" in s.lower()
        for s in errors_str
    ):
        hints.append(
            "EXCESSIVE GROUP OPERATOR NESTING: group operators "
            f"must not be nested more than {MAX_GROUP_OPERATOR_NESTING} levels deep. "
            "Reduce the nesting by removing redundant group wrappers or using non-group normalization."
        )
    if any(
        "expression depth" in s.lower()
        or "ast depth" in s.lower()
        or (
            ("exceeds limit" in s.lower() or "depth" in s.lower())
            and "group" not in s.lower()
        )
        for s in errors_str
    ):
        hints.append(
            "AST DEPTH EXCEEDED: Flatten redundant outer wrappers and simplify nested scaling wrappers while strictly preserving denominator protection on all divide() calls."
        )
    if any("HETEROGENEOUS_QUANTILE_ALIGNMENT" in s for s in errors_str):
        hints.append(
            "QUANTILE HOMOGENEITY VIOLATION: An arithmetic operator (add/subtract) is combining a uniform "
            "quantile rank [0, 1] with an unranked continuous product or variable. Both operands must "
            "be in the same metric space (both ranked or both unranked) before they are combined."
        )
    if any("INCOMPATIBLE_UNIT" in s or "UNIT" in s.upper() for s in errors_str):
        hints.append(
            "DIMENSIONAL UNIT MISMATCH: Operands have incompatible financial units. "
            "Do not add or subtract per-share metrics with aggregate balance sheet totals. "
            "Normalize both terms into dimensionless ratios or scale to the same basis."
        )
    return hints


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


_TASK_MODE_STATEMENTS: dict[str, str] = {
    "refine": "Refine the candidate to resolve the observed failures.",
    "restructure": (
        "Restructure the candidate expression to resolve the diagnosed bottleneck while "
        "keeping the hypothesis mechanism."
    ),
    "exploration_jump": (
        "Exploration jump: the lineage has stagnated; integrate a complementary factor "
        "dimension available in the catalog into the core expression."
    ),
    "elite": (
        "Multi-turn refinement of a high-performing candidate: resolve the failing checks "
        "without diluting the signal that produces the observed performance."
    ),
}


def _settings_policy_requirements() -> PolicyRequirements:
    """Policy thresholds from active settings for call sites without an explicit policy."""
    return PolicyRequirements.resolve(None, load_settings())


class _RefinementLoop:
    """Shared LLM-refinement pipeline: candidate context, client, request, validate/repair/compile."""

    def __init__(self, owner: "AlphaModeler") -> None:
        self.owner = owner
        self.compiler: ExpressionCompiler
        self.target_candidate: AlphaCandidate | dict[str, Any]
        self.hypothesis: ResearchHypothesis | dict[str, Any] | None = None
        self.excluded_expressions: Sequence[str] | None = None
        self.negative_memory_prior_variants: Sequence[str | dict[str, Any]] | None = (
            None
        )
        self.limit = 6
        self.temperature = 0.7
        self.max_repair_attempts = 2
        self.sys_prompt = ""
        self.user_prompt = ""

    def _preflight_item(self) -> bool | None:
        """Strictly validate the refined expression before any repair."""
        self.raw_expr = str(self.item.expression).strip()
        if not self.raw_expr:
            return False

        # [GUARD:PURE_LLM] Preserve 100% LLM formula sovereignty (ADR-176, ADR-212).
        # Do NOT mechanically mutate AST; validate and use SyntaxRepairTask if needed.
        self.is_strict_valid, self.strict_errors = (
            self.preflight_validator.validate_expression(self.raw_expr)
        )
        self.val = self.compiler.validate(self.raw_expr)
        if not self.is_strict_valid:
            self.val.valid = False
            for self.err in self.strict_errors:
                if self.err not in self.val.errors:
                    self.val.errors.append(self.err)

        return None

    def _repair_expression(self) -> None:
        """Ask the syntax-repair task to fix an invalid expression."""
        self.is_unrepairable_constant_or_add = any(
            "numeric literal is outside the safe bound" in str(e)
            or "ADDITIVE_ACCUMULATION_TRAP" in str(e)
            for e in self.val.errors
        )
        self.attempts = 0
        while (
            not self.val.valid
            and not self.is_unrepairable_constant_or_add
            and self.attempts < self.max_repair_attempts
            and hasattr(self.client, "complete_json")
        ):
            self.attempts += 1
            self.hints = _build_syntax_repair_hints(self.raw_expr, self.val)

            try:
                self.repair_task = SyntaxRepairTask()
                self.repair_input = SyntaxRepairInput(
                    broken_expression=self.raw_expr,
                    syntax_error_message="; ".join(self.val.errors),
                    repair_hints=self.hints or [],
                    allowed_operators=sorted(self.compiler.catalog.operator_map.keys()),
                )
                self.repaired_resp = self.repair_task.execute(
                    self.llm,
                    self.repair_input,
                    temperature=0.2,
                )
                if (
                    isinstance(self.repaired_resp, SyntaxRepairResponse)
                    and self.repaired_resp.expression
                ):
                    self.raw_expr = str(self.repaired_resp.expression).strip()
                elif (
                    isinstance(self.repaired_resp, AlphaRefinementResponse)
                    and self.repaired_resp.refined_candidates
                ):
                    self.raw_expr = str(
                        self.repaired_resp.refined_candidates[0].expression
                    ).strip()
                elif (
                    hasattr(self.repaired_resp, "expression")
                    and self.repaired_resp.expression
                ):
                    self.raw_expr = str(self.repaired_resp.expression).strip()
                else:
                    break

                self.is_strict_valid, self.strict_errors = (
                    self.preflight_validator.validate_expression(self.raw_expr)
                )
                self.val = self.compiler.validate(self.raw_expr)
                if not self.is_strict_valid:
                    self.val.valid = False
                    for self.err in self.strict_errors:
                        if self.err not in self.val.errors:
                            self.val.errors.append(self.err)
            except Exception as exc:
                if _is_timeout_error(exc):
                    raise
                break

    def _reject_invalid_or_duplicate(self) -> bool | None:
        """Drop invalid, excluded or already-seen expressions."""
        # [GUARD:FAIL_CLOSED] Do not mechanically patch denominators if LLM repair failed (ADR-212)
        if not self.val.valid:
            return False

        self.norm_expr = self.val.normalized_expression
        if (
            self.norm_expr in self.excluded_set
            or self.norm_expr in self.seen_normalized
            or self.raw_expr in self.excluded_set
        ):
            return False

        return None

    def _lacks_lineage_anchor(self) -> bool | None:
        """Reject children sharing no core field or intent with the parent."""
        # Soft Lineage Anchor: Grouping fields (subindustry, industry, sector),
        # decay operators, and risk-conditioning fields can be freely substituted or added,
        # but refined candidate must preserve at least one core feature/signal field from parent
        # or match parent's declared field_intents.
        self.parent_fields = set(
            self.compiler.validate(self.cand_expr).referenced_fields
        )
        self.group_fields = GROUP_FIELDS
        self.parent_feature_fields = {
            f.lower()
            for f in self.parent_fields
            if f.lower() not in self.group_fields and not f.lower().startswith("pv13_")
        }
        self.child_feature_fields = {
            f.lower()
            for f in self.val.referenced_fields
            if f.lower() not in self.group_fields and not f.lower().startswith("pv13_")
        }
        if self.parent_feature_fields and self.child_feature_fields:
            self.has_feature_overlap = bool(
                self.parent_feature_fields & self.child_feature_fields
            )
            self.has_intent_overlap = bool(
                self.cand_intents
                and any(
                    str(intent).lower() in self.child_feature_fields
                    for intent in self.cand_intents
                )
            )
            if not self.has_feature_overlap and not self.has_intent_overlap:
                return False
        return None

    def _compile_refined(self) -> None:
        """Compile the accepted expression into a refined candidate."""
        self.seen_normalized.add(self.norm_expr)
        self.compiled_cand = self.compiler.compile(
            candidate_id=_safe_candidate_id(
                base_id=self.cand_id,
                action="refine",
                extra=self.norm_expr,
            ),
            expression=self.norm_expr,
            lineage=[*self.cand_lineage, self.cand_id, "llm_refinement"],
            hypothesis_id=(
                self.cand_hyp_id
                or (
                    getattr(self.hypothesis, "hypothesis_id", "hyp-1")
                    if self.hypothesis
                    else "hyp-1"
                )
            ),
            version=self.cand_version + 1,
        )
        if self.cand_intents:
            self.compiled_cand = self.compiled_cand.model_copy(
                update={
                    "field_intents": list(
                        dict.fromkeys(
                            (self.compiled_cand.field_intents or []) + self.cand_intents
                        )
                    )
                }
            )

    def _refine_item(self) -> bool:
        """Run one loop iteration; True stops the loop (former ``break``)."""
        early = self._preflight_item()
        if early is not None:
            return early
        self._repair_expression()
        early = self._reject_invalid_or_duplicate()
        if early is not None:
            return early
        early = self._lacks_lineage_anchor()
        if early is not None:
            return early
        self._compile_refined()
        self.refined_candidates.append(self.compiled_cand)
        if len(self.refined_candidates) >= self.limit:
            return True
        return False

    def _resolve_candidate_context(self) -> None:
        """Resolve the target candidate identity and the excluded expressions."""
        self.cand_id = (
            self.target_candidate.candidate_id
            if isinstance(self.target_candidate, AlphaCandidate)
            else str(self.target_candidate.get("candidate_id", "cand-unknown"))
        )
        self.cand_expr = (
            self.target_candidate.expression
            if isinstance(self.target_candidate, AlphaCandidate)
            else str(self.target_candidate.get("expression", ""))
        )
        self.cand_lineage = list(
            getattr(self.target_candidate, "lineage", [])
            if isinstance(self.target_candidate, AlphaCandidate)
            else self.target_candidate.get("lineage", [])
        )
        self.cand_hyp_id = (
            self.target_candidate.hypothesis_id
            if isinstance(self.target_candidate, AlphaCandidate)
            else self.target_candidate.get("hypothesis_id")
        )
        self.cand_version = (
            getattr(self.target_candidate, "version", 1)
            if isinstance(self.target_candidate, AlphaCandidate)
            else int(self.target_candidate.get("version", 1))
        )
        self.cand_intents = list(
            getattr(self.target_candidate, "field_intents", [])
            if isinstance(self.target_candidate, AlphaCandidate)
            else self.target_candidate.get("field_intents", [])
        )

        self.excluded_set: set[str] = set()
        if self.excluded_expressions:
            self.excluded_set.update(
                e.strip() for e in self.excluded_expressions if e and e.strip()
            )
        if self.cand_expr:
            self.excluded_set.add(self.cand_expr.strip())
            self.v_parent = self.compiler.validate(self.cand_expr)
            if self.v_parent.valid:
                self.excluded_set.add(self.v_parent.normalized_expression)

        if self.negative_memory_prior_variants:
            for self.pv in self.negative_memory_prior_variants:
                self.expr_str = (
                    self.pv.get("expression")
                    if isinstance(self.pv, dict)
                    else str(self.pv)
                )
                if self.expr_str and self.expr_str.strip():
                    self.excluded_set.add(self.expr_str.strip())

    def _resolve_client(self) -> list[AlphaCandidate] | None:
        """Resolve the LLM client; refine nothing when none is available."""
        self.client = self.owner.client
        if (
            self.client is None
            and getattr(self.owner, "generator", None) is not None
            and hasattr(self.owner.generator, "client")
        ):
            self.client = getattr(self.owner.generator, "client")

        if self.client is None or not hasattr(self.client, "complete_json"):
            return []
        self.llm = self.client
        return None

    def _request_refinements(self) -> list[AlphaCandidate] | None:
        """Ask the LLM for refined candidates; none on timeout or bad shape."""
        try:
            self.response = self.llm.complete_json(
                system=self.sys_prompt,
                user=self.user_prompt,
                response_model=AlphaRefinementResponse,
                temperature=self.temperature,
                name="llm:AlphaRefinementResponse",
            )
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            return []

        if not isinstance(self.response, AlphaRefinementResponse):
            return []
        return None

    def _refine_candidates(self) -> list[AlphaCandidate]:
        """Validate, repair and compile every LLM-refined candidate up to the limit."""
        self.refined_candidates: list[AlphaCandidate] = []
        self.seen_normalized: set[str] = set()
        self.preflight_validator = StrictAstPreflightValidator(self.compiler.catalog)
        for self.item in self.response.refined_candidates:
            if self._refine_item():
                break
        return self.refined_candidates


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

        self.thematic_fields = _resolve_thematic_fields(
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
                "thematic_fields": self.thematic_fields,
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

        self.thematic_fields = _resolve_thematic_fields(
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
            self.sub_uni_directive = (
                f"SUB_UNIVERSE_BOTTLENECK: the Sub-Universe Sharpe check failed (observed "
                f"{self.sub_universe_sharpe:.2f}); this indicates data sparsity or alpha decay "
                "outside the most liquid stocks."
            )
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
                "thematic_fields": [
                    f
                    for f in self.thematic_fields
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


class _LlmRefinement(_RefinementLoop):
    """Method-object form of `AlphaModeler.refine_candidate_with_llm`: locals become attributes, phases become methods."""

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
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 6,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        self.target_candidate = candidate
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
        self.mode = mode
        self.generation_depth = generation_depth
        self.max_depth = max_depth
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

        self.sys_prompt, self.user_prompt = self.owner._build_refinement_prompt(
            candidate=self.target_candidate,
            simulation=self.simulation,
            evaluation=self.evaluation,
            failed_checks=self.failed_checks,
            rejection_reasons=self.rejection_reasons,
            negative_memory_prior_variants=self.negative_memory_prior_variants,
            hypothesis=self.hypothesis,
            packet=self.packet,
            policy=self.policy,
            mode=self.mode,
            generation_depth=self.generation_depth,
            max_depth=self.max_depth,
            prior_generation_batch_outcomes=self.prior_generation_batch_outcomes,
            excluded_field_names=self.excluded_field_names,
            reflection_directives=self.reflection_directives,
            diagnostic_culprits=self.diagnostic_culprits,
            quarantined_fields=self.quarantined_fields,
        )

        early = self._request_refinements()
        if early is not None:
            return early

        return self._refine_candidates()


class AlphaModeler:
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

    @classmethod
    def _build_system_prompt(
        cls,
        policy: PolicyRequirements | None = None,
        task_mode: str = "refine",
    ) -> str:
        """Shared refinement system prompt plus a one-line task-mode statement."""
        return (
            f"{build_refinement_system_prompt(policy)}\n\n"
            f"TASK MODE: {_TASK_MODE_STATEMENTS.get(task_mode, _TASK_MODE_STATEMENTS['refine'])}"
        )

    def _build_refinement_prompt(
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
        return _RefinementPrompt(self).run(
            candidate=candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            mode=mode,
            generation_depth=generation_depth,
            max_depth=max_depth,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )

    def refine_candidate_with_llm(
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
        excluded_expressions: Sequence[str] | None = None,
        limit: int = 6,
        temperature: float = 0.7,
        max_repair_attempts: int = 2,
        mode: str = "refine",
        generation_depth: int = 1,
        max_depth: int = 10,
        prior_generation_batch_outcomes: Sequence[dict[str, Any]] | None = None,
        excluded_field_names: Sequence[str] | set[str] | None = None,
        reflection_directives: Sequence[str] | None = None,
        diagnostic_culprits: Sequence[str] | None = None,
        quarantined_fields: Sequence[str] | None = None,
    ) -> list[AlphaCandidate]:
        return _LlmRefinement(self).run(
            candidate=candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            excluded_expressions=excluded_expressions,
            limit=limit,
            temperature=temperature,
            max_repair_attempts=max_repair_attempts,
            mode=mode,
            generation_depth=generation_depth,
            max_depth=max_depth,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )

    def refine_with_strategic_directive(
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
        return _StrategicRefinement(self).run(
            decision=decision,
            target_candidate=target_candidate,
            simulation=simulation,
            evaluation=evaluation,
            failed_checks=failed_checks,
            rejection_reasons=rejection_reasons,
            negative_memory_prior_variants=negative_memory_prior_variants,
            hypothesis=hypothesis,
            packet=packet,
            policy=policy,
            excluded_expressions=excluded_expressions,
            limit=limit,
            temperature=temperature,
            max_repair_attempts=max_repair_attempts,
            prior_generation_batch_outcomes=prior_generation_batch_outcomes,
            excluded_field_names=excluded_field_names,
            reflection_directives=reflection_directives,
            diagnostic_culprits=diagnostic_culprits,
            quarantined_fields=quarantined_fields,
        )
