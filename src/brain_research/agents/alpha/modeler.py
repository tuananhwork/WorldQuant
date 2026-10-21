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
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    _extract_failed_checks_and_cues,
    default_catalog,
)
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
from brain_research.domain.transformations import (
    has_unconstrained_divide,
)
from brain_research.llm_contracts.refinement import (
    AlphaRefinementTask,
    RefinementInput,
    SyntaxRepairInput,
    SyntaxRepairTask,
)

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


class RefinementService:
    """Deep module for executing alpha refinement through strict contract and AST stabilization (ADR-210, codebase-design)."""

    def __init__(
        self,
        *,
        client: Any | None = None,
        catalog: BrainCatalog | None = None,
        stabilizer: Any | None = None,
    ) -> None:
        from brain_research.domain.ast.stabilizers import ExpressionStabilizer

        self.client = client
        self.catalog = catalog or default_catalog()
        self.compiler = ExpressionCompiler(self.catalog)
        self.stabilizer = stabilizer or ExpressionStabilizer(self.catalog)
        self.task = AlphaRefinementTask()

    def refine(
        self,
        payload: RefinementInput,
        *,
        temperature: float = 0.5,
    ) -> list[AlphaCandidate]:
        """Execute refinement task, apply stabilization, and return validated AlphaCandidates."""
        if self.client is None:
            return []

        response: AlphaRefinementResponse = self.task.execute(
            self.client,
            payload,
            temperature=temperature,
        )

        output_candidates: list[AlphaCandidate] = []
        for idx, refined in enumerate(response.refined_candidates):
            raw_expr = refined.expression.strip()
            # [GUARD:PURE_LLM] Inspect expression invariants without mechanical AST mutation (ADR-176, ADR-212)
            diag_res = self.stabilizer.validate_and_diagnose(raw_expr)
            if not diag_res.is_valid:
                continue
            final_expr = diag_res.expression

            # Validate with compiler
            val = self.compiler.validate(final_expr)
            if not val.valid:
                continue

            cand_id = f"{payload.candidate_id}-ref-{idx + 1}"
            candidate = self.compiler.compile(
                candidate_id=cand_id,
                expression=final_expr,
                hypothesis_id=payload.hypothesis_id,
                lineage=[payload.candidate_id, "refinement"],
            )
            output_candidates.append(candidate)

        return output_candidates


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
    def _build_system_prompt(cls) -> str:
        return (
            "You are a Senior Quantitative Alpha Research Specialist and Mathematical Modeler at WorldQuant BRAIN.\n"
            "Your mission is to formulate sharp, novel, high-conviction mathematical Alpha expressions in WorldQuant BRAIN FASTEXPR syntax, "
            "faithfully implementing the high-level Strategic Directives and Economic Diagnosis provided by the Principal Strategist.\n\n"
            "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
            "1. Strategic Directive Execution: Strictly adhere to the economic diagnosis and strategic directives provided by the Strategist. "
            "Translate strategic concepts into concise, elegant mathematical formulas.\n"
            "2. Anti-Dilution, High Conviction & Fitness Mechanics: Avoid redundant defensive nesting, over-stacked ranking, or superficial template wrappers that flatten signal distributions. "
            "FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING: "
            "Fitness is mathematically driven by Sharpe scaled by the root return-to-turnover ratio: Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
            "To maximize Fitness, balance signal strength with transaction efficiency. Ultra-short lookbacks on accounting or forecast estimate metrics spike turnover needlessly; "
            "prefer medium lookback windows (10-30 days) and controlled decay (10-20 days) for fundamental and analyst estimates to achieve lower turnover (5% - 15%) and elevate Fitness >= 1.00.\n"
            "   - Price-Volume & High-Frequency Turnover Mechanics: For short-term price-volume signals where alpha horizons are tight (1-5 days), indiscriminately extending temporal decay lookbacks risks decaying signal predictive power and depressing annualized returns faster than turnover compresses. "
            "To effectively reduce turnover without eroding Sharpe and Returns, concentrate conviction onto extreme distributional tails (e.g. non-linear continuous power transformations or selective rank thresholds) to eliminate noisy micro-churn in low-conviction regimes while maintaining high exposure during acute dislocation events.\n"
            "3. Scale Normalization & Ratio Stability: For fundamental and analyst metrics, ensure signals are scale-normalized across market-cap tiers using market cap, price, volume, or dimensionless transformations from the catalog. Avoid placing raw dimensional accounting fields in denominators with arbitrary constants.\n"
            "4. Anti-Magic Weights & Continuous Formulation:\n"
            "   - STRICTLY FORBIDDEN: Arbitrary magic weights. Multi-factor combining weights must be derived organically through catalog uniformization, volatility scaling, or unweighted additive ranking, never ungrounded floating-point constants.\n"
            "   - STRICTLY FORBIDDEN: Piecewise step-function signals with multiple or nested conditional clauses on returns. Piecewise thresholding destroys cross-sectional ranking continuity and creates noisy zero-variance partitions. Formulate continuous monotonic relationships using catalog operators; avoid piecewise step functions and floating-point arbitrary weights.\n"
            "5. Mandatory Parsimony & Robustness: Prefer concise, parsimonious formulas (<= 4 core operators). Combine factors additively or as a controlled ratio before applying temporal decay smoothing and final group neutralization from the catalog.\n"
            "6. Forbidden Motifs Compliance: Strictly avoid any mathematical motifs, operators, or structures listed in the Strategist's forbidden motifs.\n"
            "7. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid operator arity, correct operand types, "
            "and valid positive time-series lookback windows. All function arguments MUST be positional: NEVER use keyword arguments with '='. "
            "All arithmetic operands must be dimensionally compatible. Cross-sectional rank operators produce normalized scores; to invert ranking polarity, use operator 'reverse(x)'.\n"
            "   - CRITICAL GROUP OPERATOR NESTING LIMIT (MAX DEPTH <= 2): Group operators (group_rank, group_neutralize, group_zscore, group_scale) must NEVER be nested more than 2 levels deep! Stacking group_rank inside another group_rank destroys variance and triggers hard validation errors. Use simple rank() or ts_rank() for inner components and reserve group_neutralize strictly for the outer portfolio wrapper.\n"
            "   - Functional Formulation: Prefer explicit functional prefix operators matching catalog signatures "
            "over ambiguous parenthesized infix arithmetic to guarantee valid AST compilation.\n"
            "   - Grouping Field Arity: Group operators strictly require a valid categorical grouping field identifier from the provided allowed grouping fields list as their classification parameter. "
            "Never pass continuous transformation expressions as the group classification parameter.\n"
            "   - Quantile Homogeneity: When combining factors via arithmetic add or subtract, ensure both operands share the same distribution space (e.g. both rank-normalized via group_rank/rank, or both standardized via group_zscore). Never subtract or add an unranked continuous product or variable directly with a bounded group_rank [0, 1].\n"
            "   - Dimensional Consistency: Never subtract or add a per-share metric (e.g. cash flow per share, EPS, price) directly with an aggregate financial total (e.g. gross capex, total assets, debt, market cap). Normalize them to dimensionless ratios or scale to the same basis before combining.\n"
            "8. Mandatory Safe Denominator Protection: Every division operation divide(num, denom) or ratio MUST strictly protect its denominator "
            "against zero division. Ensure scale denominators are bounded away from zero using dynamic scale metrics or valid non-zero lower bounds conforming to field dimension: wrap denominator in max(abs(denom), 1e-4) or ensure the denominator is bounded away from zero. "
            "Bare unconstrained denominators fail preflight validation and are never simulated.\n"
            "9. Diversity & Pure Formulations: Provide 3 to 4 distinct, highly creative mathematical candidate expressions directly resolving the quantitative bottlenecks in pure FASTEXPR syntax without narrative commentary.\n"
            "10. JSON Schema: Respond strictly with a valid JSON object matching the requested schema."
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
        from brain_research.config import load_settings
        from brain_research.domain.diagnostics import (
            FitnessBottleneckType,
            compute_fitness_mathematical_diagnostic,
        )

        settings = getattr(self, "settings", None) or load_settings()

        cand_id = (
            candidate.candidate_id
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("candidate_id", "cand-unknown"))
        )
        cand_expr = (
            candidate.expression
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("expression", ""))
        )
        raw_min_fit = (
            getattr(policy, "min_fitness", None)
            or getattr(settings, "evaluation_min_fitness", 1.0)
            or 1.0
        )
        target_min_fit = float(raw_min_fit)
        raw_min_sh = (
            getattr(policy, "min_sharpe", None)
            or getattr(settings, "evaluation_min_sharpe", 1.25)
            or 1.25
        )
        target_min_sh = float(raw_min_sh)
        cand_hyp_id = (
            candidate.hypothesis_id
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("hypothesis_id")
        )
        hyp_statement = (
            getattr(hypothesis, "statement", None)
            if hypothesis
            else (hypothesis.get("statement") if isinstance(hypothesis, dict) else None)
        )

        sim_metrics = (
            (
                simulation.metrics
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("metrics") if isinstance(simulation, dict) else {})
            )
            if simulation
            else {}
        ) or {}
        is_sharpe = float(sim_metrics.get("sharpe", 0.0) or 0.0)
        is_fitness = float(sim_metrics.get("fitness", 0.0) or 0.0)
        is_turnover = float(sim_metrics.get("turnover", 0.0) or 0.0)
        is_pnl = float(sim_metrics.get("pnl", 0.0) or 0.0)
        is_returns = float(sim_metrics.get("returns", 0.0) or 0.0)
        is_drawdown = float(sim_metrics.get("drawdown", 0.0) or 0.0)
        is_margin = float(sim_metrics.get("margin", 0.0) or 0.0)
        long_count = int(
            sim_metrics.get("longCount", sim_metrics.get("long_count", 0)) or 0
        )
        short_count = int(
            sim_metrics.get("shortCount", sim_metrics.get("short_count", 0)) or 0
        )
        sub_universe_sharpe = float(
            sim_metrics.get("sub_universe_sharpe")
            or sim_metrics.get("subUniverseSharpe")
            or (
                evaluation.scorecard.get("sub_universe_sharpe")
                if evaluation
                and hasattr(evaluation, "scorecard")
                and evaluation.scorecard
                else 0.0
            )
            or 0.0
        )
        max_weight = float(
            sim_metrics.get("max_weight")
            or sim_metrics.get("maxWeight")
            or (
                evaluation.scorecard.get("max_weight")
                if evaluation
                and hasattr(evaluation, "scorecard")
                and evaluation.scorecard
                else 0.0
            )
            or 0.0
        )

        checks_raw: list[dict[str, Any]] = (
            (
                simulation.checks
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("checks") if isinstance(simulation, dict) else [])
            )
            if simulation
            else []
        ) or []
        failed_checks_raw = [
            chk
            for chk in checks_raw
            if isinstance(chk, dict)
            and (
                str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                or chk.get("passed") is False
            )
        ]
        if failed_checks:
            for fc in failed_checks:
                if (
                    isinstance(fc, dict)
                    and (
                        str(fc.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                        or fc.get("passed") is False
                    )
                    and fc not in failed_checks_raw
                ):
                    failed_checks_raw.append(fc)

        eval_reasons = (
            (
                evaluation.rejection_reasons
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    evaluation.get("rejection_reasons")
                    if isinstance(evaluation, dict)
                    else []
                )
            )
            if evaluation
            else []
        ) or []
        if rejection_reasons:
            for rr in rejection_reasons:
                if rr not in eval_reasons:
                    eval_reasons.append(rr)

        units_warning = (
            sim_metrics.get("units_warning")
            or sim_metrics.get("unitsWarning")
            or (
                "WARNING"
                if any("UNIT" in str(c.get("name", "")).upper() for c in checks_raw)
                or any("UNIT" in str(r).upper() for r in eval_reasons)
                else "CLEAR"
            )
        )

        sim_settings: dict[str, Any] = {}
        if simulation is not None:
            if hasattr(simulation, "settings") and simulation.settings:
                sim_settings = dict(simulation.settings)
            elif isinstance(simulation, dict) and simulation.get("settings"):
                sim_settings = dict(simulation["settings"])
        if not sim_settings and isinstance(candidate, AlphaCandidate):
            sim_settings = getattr(candidate, "simulation_settings", {}) or {}

        scorecard_lookup = {
            "is_sharpe": is_sharpe,
            "is_fitness": is_fitness,
            "is_turnover": is_turnover,
            "is_pnl": is_pnl,
            "is_returns": is_returns,
            "is_drawdown": is_drawdown,
            "is_margin": is_margin,
            "long_count": long_count,
            "short_count": short_count,
            "sub_universe_sharpe": sub_universe_sharpe,
            "max_weight": max_weight,
            "units_warning": units_warning,
        }
        formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=scorecard_lookup,
            rejection_reasons=eval_reasons,
            failed_checks_raw=failed_checks_raw,
        )
        if units_warning and units_warning not in ("CLEAR", "PASS"):
            if not any(
                "UNIT" in str(c.get("check_name", "")).upper()
                for c in formatted_failed_checks
            ):
                formatted_failed_checks.append(
                    {
                        "check_name": "UNITS_DIMENSIONAL_INCOMPATIBILITY",
                        "observed_value": units_warning,
                        "required_threshold": "PASS",
                        "severity": "WARNING",
                        "economic_diagnostic": (
                            f"WorldQuant Brain reported unit incompatibility: '{units_warning}'. "
                            "Never perform direct arithmetic (add/subtract) between per-share metrics (e.g. cash flow per share, eps, price) "
                            "and aggregate financial totals (e.g. gross capex, total assets, debt, market cap). "
                            "Either evaluate both as dimensionless cross-sectional ratios or harmonize them to the same dimensional basis before combining."
                        ),
                    }
                )

        formatted_prior_variants: list[dict[str, Any]] = []
        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                if isinstance(pv, dict):
                    formatted_prior_variants.append(
                        {
                            "expression": str(pv.get("expression", "")),
                            "outcome": str(
                                pv.get("outcome", pv.get("status", "REJECTED"))
                            ),
                        }
                    )
                elif isinstance(pv, str) and pv.strip():
                    formatted_prior_variants.append(
                        {
                            "expression": pv.strip(),
                            "outcome": "REJECTED_PRIOR_VARIANT",
                        }
                    )

        catalog = self.compiler.catalog if self.compiler else default_catalog()
        allowed_operators = sorted(catalog.operator_map.keys())

        all_excluded_fields = set(str(f).lower() for f in (excluded_field_names or []))
        if quarantined_fields:
            all_excluded_fields.update(str(f).lower() for f in quarantined_fields)
        if diagnostic_culprits:
            for c in diagnostic_culprits:
                if c and c.isidentifier():
                    all_excluded_fields.add(c.lower())

        thematic_fields = _resolve_thematic_fields(
            catalog,
            hypothesis=hypothesis,
            packet=packet,
            max_fields=50,
            excluded_field_names=all_excluded_fields,
            reflection_directives=reflection_directives,
            candidate_expression=cand_expr,
        )
        grouping_fields = _curate_grouping_fields(catalog, max_fields=8)

        from brain_research.config import load_settings

        settings = load_settings()

        min_sh_thresh = float(
            getattr(policy, "min_sharpe", settings.evaluation_min_sharpe) or 1.25
        )
        min_fit_thresh = float(
            getattr(policy, "min_fitness", settings.evaluation_min_fitness) or 0.70
        )

        is_elite_alpha = (
            (
                is_pnl >= settings.elite_alpha_pnl_threshold
                and is_sharpe >= min_sh_thresh
            )
            or (is_sharpe >= min_sh_thresh and is_fitness >= min_fit_thresh)
            or (is_sharpe >= min_sh_thresh)
        )
        is_promising_alpha = (
            (
                is_pnl >= settings.promising_alpha_pnl_threshold
                and is_sharpe >= min_sh_thresh * 0.8
            )
            or (is_sharpe >= min_sh_thresh * 0.8 and is_fitness >= min_fit_thresh * 0.6)
            or (is_sharpe >= min_sh_thresh * 0.8)
        )
        is_elite_or_promising = is_elite_alpha or is_promising_alpha
        has_conc_failure = any(
            "CONCENTRATED_WEIGHT" in str(item).upper()
            or "WEIGHT_CONCENTRATION" in str(item).upper()
            for item in list(eval_reasons)
            + [chk.get("name", "") for chk in failed_checks_raw]
        )

        math_diag = compute_fitness_mathematical_diagnostic(
            sharpe=is_sharpe,
            fitness=is_fitness,
            turnover=is_turnover,
            returns=is_returns,
            target_fitness=target_min_fit,
            target_sharpe=target_min_sh,
        )

        generation_info: dict[str, Any] | None = None
        specific_bottleneck_directive: str | None = math_diag.mathematical_directive

        sys_prompt = (
            "You are a Senior Quantitative Alpha Research Specialist and Mathematician at WorldQuant BRAIN.\n"
            "Your mission is to perform diagnostic-guided mathematical restructuring of Alpha candidate expressions, "
            "maximizing predictive power, Sharpe ratio, and capital efficiency.\n\n"
            "STRICT POSITIONAL-ONLY & PREFIX SYNTAX RULES (MANDATORY):\n"
            "1. POSITIONAL ARGUMENTS ONLY: NEVER use '=' keyword arguments (e.g. NEVER group=subindustry; use group_rank(x, subindustry)).\n"
            "2. STRICT FUNCTIONAL PREFIX OPERATORS: NEVER use infix arithmetic (+, -, *, /). Always use explicit functional prefix operators: "
            "add(a, b), subtract(a, b), multiply(a, b), divide(a, b).\n"
            "3. MAX GROUP OPERATOR DEPTH <= 2: Do NOT nest group operators (group_rank, group_neutralize, group_zscore) more than 2 layers deep.\n"
            "4. QUANTILE HOMOGENEITY: Never combine a bounded cross-sectional rank [0, 1] with an unranked continuous product or variable via add/subtract. Align both terms into homogeneous quantile space using group_rank/rank before combining, or combine raw factors before ranking.\n"
            "5. SAFE DENOMINATOR PROTECTION: Every division divide(num, denom) MUST strictly protect its denominator against zero division: wrap denominator in max(abs(denom), 1e-4) or ensure the denominator is bounded away from zero. Bare unconstrained denominators fail preflight validation and are never simulated.\n"
            "6. DIMENSIONAL UNIT CONSISTENCY: Never subtract or add per-share metrics (e.g. cash flow per share, EPS, price) directly with aggregate financial totals (e.g. gross capex, total assets, debt, market cap). Normalize them to dimensionless ratios or scale to the same basis before combining.\n\n"
            "CORE QUANTITATIVE PRINCIPLES:\n"
            "1. Signal-to-Noise Maximization: Address the root quantitative bottleneck identified in the mathematical diagnostic directive.\n"
            "2. Anti-Dilution Guard: Do NOT wrap expressions in superficial redundant templates or excessive nested rank layers.\n"
            "3. Nonlinear Factor Interactions: Exploit cross-sectional disparities using multiplicative, ratio, or power transformations.\n"
            f"4. Analytical Fitness Tradeoff: {math_diag.directive_title}. "
            f"Required Annualized Return: {math_diag.required_returns * 100:.1f}%, Max Tolerable Turnover: {math_diag.max_tolerable_turnover * 100:.1f}%.\n"
            "5. Diversity: Provide 4 to 6 distinct mathematical candidate expressions directly resolving the quantitative bottlenecks in pure FASTEXPR JSON syntax.\n"
            "6. JSON Response: Respond strictly with a valid JSON object matching the requested schema."
        )

        has_sub_universe_failure = any(
            "SUB_UNIVERSE" in str(item).upper() or "SUBUNIVERSE" in str(item).upper()
            for item in list(eval_reasons)
            + [chk.get("name", "") for chk in failed_checks_raw]
        )
        has_units_failure = any(
            "UNIT" in str(item).upper()
            for item in list(eval_reasons)
            + [chk.get("name", "") for chk in failed_checks_raw]
        )

        if (
            is_sharpe is not None
            and is_sharpe <= settings.inverse_predictability_sharpe_threshold
        ):
            directive_str = "INVERSE_PREDICTABILITY_POLARITY_INVERSION"
            specific_bottleneck_directive = (
                f"STRONG_INVERSE_PREDICTABILITY: Observed In-Sample Sharpe is deeply negative ({is_sharpe:.2f}). "
                "The underlying economic driver has strong predictive power with inverted polarity. "
                "Apply mathematical polarity inversion by inverting operand order, sign, or ranking direction to capture positive alpha."
            )
        elif math_diag.bottleneck == FitnessBottleneckType.RETURN_DEFICIT:
            directive_str = "RETURN_DEFICIT_AMPLIFY_CONVICTION"
            specific_bottleneck_directive = math_diag.mathematical_directive
        elif math_diag.bottleneck == FitnessBottleneckType.TURNOVER_CHURN:
            directive_str = "EXCESS_TURNOVER_COMPRESSION_SMOOTHING"
            specific_bottleneck_directive = math_diag.mathematical_directive
        elif (
            is_sharpe is not None
            and is_sharpe >= min_sh_thresh
            and is_fitness is not None
            and settings.near_miss_fitness_min
            <= is_fitness
            <= settings.near_miss_fitness_max
        ):
            directive_str = "NEAR_MISS_MATHEMATICAL_CALIBRATION"
            specific_bottleneck_directive = math_diag.mathematical_directive
        elif mode == "exploration_jump":
            directive_str = "INJECT_ORTHOGONAL_FACTOR_TO_ESCAPE_STAGNATION"
            sys_prompt = (
                "You are a Senior Quantitative Alpha Research Specialist and Mathematician at WorldQuant BRAIN.\n"
                "Your mission is to perform an Exploration Jump: inject an orthogonal, complementary factor dimension "
                "(such as Fundamental quality, Earnings revisions, Cash flow efficiency, or Price-Volume momentum) "
                "into the core Alpha expression to escape local optima stagnation.\n\n"
                "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
                "1. Orthogonal Factor Integration: Intelligently integrate a complementary factor dimension from the catalog "
                "into the mathematical formula via interaction terms, relative ranking, or conditioning without crude string additions.\n"
                "2. Zero Formula Templates: Restructure the inner mathematical operators and fields directly.\n"
                "3. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid arity and operand types.\n"
                "4. Lineage & Negative Memory: Avoid reproducing mathematical motifs that failed in prior attempts on this lineage.\n"
                "5. Diversity & Pure Formulations: Provide distinct mathematical candidate expressions directly resolving the quantitative bottlenecks in pure FASTEXPR syntax without narrative commentary.\n"
                "6. JSON Response: Respond strictly with a valid JSON object matching the requested schema."
            )
        elif generation_depth >= 2 and is_elite_or_promising and has_conc_failure:
            directive_str = "MULTI_TURN_ELITE_REFINEMENT"
            max_gens = 6 if is_elite_alpha else 4
            generation_info = {
                "current_generation": generation_depth,
                "max_generations": max_gens,
                "parent_sharpe": is_sharpe,
                "parent_pnl": is_pnl,
            }
            specific_bottleneck_directive = (
                f"The Alpha generates exceptional profitability (${is_pnl:,.0f} PnL, Sharpe {is_sharpe:.2f}), "
                "confirming the underlying economic anomaly is highly viable. "
                "To resolve cross-sectional weight concentration while maximizing information ratio and Fitness: "
                "1. PRESERVE the core orthogonal factor interaction. "
                "2. AVOID redundant defensive operator nesting that flattens distribution tails and dilutes alpha into noise. "
                "3. AMPLIFY conviction by allocating aggressively to high-conviction catalysts while remaining neutral during low-conviction noise regimes."
            )
            sys_prompt = (
                "You are a Senior Quantitative Alpha Research Specialist and Mathematician at WorldQuant BRAIN.\n"
                "Your mission is to perform multi-turn deep refinement on an Elite Alpha candidate, "
                "maximizing signal-to-noise ratio, Sharpe ratio, and capital efficiency without diluting signal power.\n\n"
                "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
                "1. Signal Conviction Amplification: Maximize the separation between high-conviction long vs short assets. "
                "Do NOT dilute the signal with redundant nested rank, scale, or clipping wrappers.\n"
                "2. Anti-Dilution Guard: Stacking multiple ranking or scaling layers flattens the distribution tail and destroys alpha. "
                "Maintain concise, high-impact mathematical formulations.\n"
                "3. Nonlinear Factor Interactions: Exploit cross-sectional disparities using multiplicative, ratio, or conditional "
                "interactions across orthogonal factor dimensions (such as volume/liquidity shocks, price momentum, and fundamental quality).\n"
                "4. Capital Efficiency & Fitness: Elevate Fitness and Sharpe by filtering out marginal, low-conviction transactions "
                "that generate unnecessary turnover churn.\n"
                "5. Strict FASTEXPR Compliance: Use ONLY allowed operators from the catalog. Ensure valid operator arity, correct operand types, "
                "and valid positive lookback windows.\n"
                "6. Lineage & Negative Memory: Avoid reproducing mathematical motifs that failed in prior attempts on this lineage.\n"
                "7. Diversity: Provide distinct mathematical formulations addressing risk bottlenecks while actively boosting Sharpe ratio.\n"
                "8. JSON Response: Respond strictly with a valid JSON object matching the requested schema."
            )
        else:
            directive_str = "RESTRUCTURE_CORE_EXPRESSION_TO_RESOLVE_FAILURES"

        if has_sub_universe_failure:
            sub_uni_directive = (
                f"SUB_UNIVERSE_BOTTLENECK: Alpha fails Sub-Universe Sharpe test (observed: {sub_universe_sharpe:.2f} < 1.00), "
                "indicating severe data sparsity or alpha decay outside large-cap stocks. "
                "Replace sparse metrics with dense market fields (e.g. trading volume, volatility, price momentum) "
                "or apply liquidity conditioning to avoid allocating noise in thin sub-universes."
            )
            specific_bottleneck_directive = (
                f"{specific_bottleneck_directive}\n{sub_uni_directive}"
                if specific_bottleneck_directive
                else sub_uni_directive
            )
        if has_units_failure:
            units_directive = (
                "DIMENSIONAL_UNITS_WARNING: The platform flagged dimensional inconsistency or unscaled constants in arithmetic operations. "
                "Ensure all operands are dimensionally homogeneous by converting variables to dimensionless ranks, z-scores, or ratios before arithmetic combination."
            )
            specific_bottleneck_directive = (
                f"{specific_bottleneck_directive}\n{units_directive}"
                if specific_bottleneck_directive
                else units_directive
            )

        user_payload: dict[str, Any] = {
            "refinement_directive": directive_str,
            "current_candidate": {
                "candidate_id": cand_id,
                "expression": cand_expr,
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "hypothesis_statement": hyp_statement or "N/A",
            },
            "simulation_settings": sim_settings,
            "simulation_scorecard": {
                "is_sharpe": is_sharpe,
                "is_fitness": is_fitness,
                "is_turnover": is_turnover,
                "is_pnl": is_pnl,
                "is_returns": is_returns,
                "is_drawdown": is_drawdown,
                "is_margin": is_margin,
                "long_count": long_count,
                "short_count": short_count,
                "sub_universe_sharpe": sub_universe_sharpe,
                "max_weight": max_weight,
                "units_warning": units_warning,
            },
            "failed_checks_and_cues": formatted_failed_checks,
            "negative_memory_prior_variants": formatted_prior_variants,
            "mathematical_fitness_diagnostic": math_diag.model_dump(),
            "available_catalog_context": {
                "allowed_operators": allowed_operators,
                "thematic_fields": [
                    f for f in thematic_fields if f.lower() not in all_excluded_fields
                ],
                "grouping_fields": grouping_fields,
            },
        }
        if prior_generation_batch_outcomes:
            user_payload["prior_generation_batch_outcomes"] = list(
                prior_generation_batch_outcomes
            )
        # ADR-195: Inject differential lineage contrast against peak historical performer
        contrast = _compute_differential_lineage_contrast(
            cand_id,
            sim_metrics,
            prior_generation_batch_outcomes or negative_memory_prior_variants,
        )
        if contrast is not None:
            user_payload["differential_lineage_contrast"] = contrast

        if generation_info is not None:
            user_payload["generation_info"] = generation_info
        if specific_bottleneck_directive is not None:
            user_payload["specific_bottleneck_directive"] = (
                specific_bottleneck_directive
            )

        user_prompt = json.dumps(user_payload, indent=2)
        return sys_prompt, user_prompt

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
        if self.compiler is None:
            self.compiler = ExpressionCompiler(default_catalog())
        compiler = self.compiler

        cand_id = (
            candidate.candidate_id
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("candidate_id", "cand-unknown"))
        )
        cand_expr = (
            candidate.expression
            if isinstance(candidate, AlphaCandidate)
            else str(candidate.get("expression", ""))
        )
        cand_lineage = list(
            getattr(candidate, "lineage", [])
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("lineage", [])
        )
        cand_hyp_id = (
            candidate.hypothesis_id
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("hypothesis_id")
        )
        cand_version = (
            getattr(candidate, "version", 1)
            if isinstance(candidate, AlphaCandidate)
            else int(candidate.get("version", 1))
        )
        cand_intents = list(
            getattr(candidate, "field_intents", [])
            if isinstance(candidate, AlphaCandidate)
            else candidate.get("field_intents", [])
        )

        excluded_set: set[str] = set()
        if excluded_expressions:
            excluded_set.update(
                e.strip() for e in excluded_expressions if e and e.strip()
            )
        if cand_expr:
            excluded_set.add(cand_expr.strip())
            v_parent = compiler.validate(cand_expr)
            if v_parent.valid:
                excluded_set.add(v_parent.normalized_expression)

        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                expr_str = pv.get("expression") if isinstance(pv, dict) else str(pv)
                if expr_str and expr_str.strip():
                    excluded_set.add(expr_str.strip())

        client = self.client
        if (
            client is None
            and getattr(self, "generator", None) is not None
            and hasattr(self.generator, "client")
        ):
            client = getattr(self.generator, "client")

        if client is None or not hasattr(client, "complete_json"):
            return []

        sys_prompt, user_prompt = self._build_refinement_prompt(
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

        try:
            import inspect

            sig_params = inspect.signature(client.complete_json).parameters
            call_kwargs: dict[str, Any] = {
                "system": sys_prompt,
                "user": user_prompt,
                "response_model": AlphaRefinementResponse,
                "temperature": temperature,
            }
            if (
                any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
                )
                or "name" in sig_params
            ):
                call_kwargs["name"] = "llm:AlphaRefinementResponse"
            response = client.complete_json(**call_kwargs)
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            return []

        if not isinstance(response, AlphaRefinementResponse):
            return []

        refined_candidates: list[AlphaCandidate] = []
        seen_normalized: set[str] = set()
        preflight_validator = StrictAstPreflightValidator(compiler.catalog)

        for item in response.refined_candidates:
            raw_expr = str(item.expression).strip()
            if not raw_expr:
                continue

            # [GUARD:PURE_LLM] Preserve 100% LLM formula sovereignty (ADR-176, ADR-212).
            # Do NOT mechanically mutate AST; validate and use SyntaxRepairTask if needed.
            is_strict_valid, strict_errors = preflight_validator.validate_expression(
                raw_expr
            )
            val = compiler.validate(raw_expr)
            if not is_strict_valid:
                val.valid = False
                for err in strict_errors:
                    if err not in val.errors:
                        val.errors.append(err)

            attempts = 0
            while (
                not val.valid
                and attempts < max_repair_attempts
                and hasattr(client, "complete_json")
            ):
                attempts += 1
                hints: list[str] = []
                if "=" in raw_expr:
                    hints.append(
                        "FASTEXPR does not support keyword arguments with '='. All operator arguments must be positional."
                    )
                if any("EVENT" in str(e) for e in val.errors):
                    hints.append(
                        "EVENT data type cannot be passed to continuous matrix or time-series operators such as ts_backfill. Select a continuous matrix field from the catalog instead."
                    )
                if has_unconstrained_divide(raw_expr) or any(
                    "UNCONSTRAINED" in str(e) for e in val.errors
                ):
                    hints.append(
                        "UNCONSTRAINED DENOMINATOR DETECTED: Division operator contains raw unconstrained denominator. "
                        "On WorldQuant Brain, denominators near zero cause simulation crashes and extreme weight concentration. "
                        "Safeguard the denominator against zero division using non-zero offset bounds, magnitude constraints, "
                        "cross-sectional percentile normalization, or reformulating as a difference/spread."
                    )
                if any("ARITY_MISMATCH" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "ARITY_MISMATCH"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
                        "Ensure single-argument operators do not receive secondary threshold parameters."
                    )
                    if "winsorize" in raw_expr.lower():
                        hints.append(
                            "SINGLE-ARITY 'winsorize': 'winsorize' strictly accepts only 1 argument in WorldQuant Brain FASTEXPR: winsorize(x). "
                            "Strip the second threshold argument (e.g. replace 'winsorize(expr, 0.02)' with 'winsorize(expr)')."
                        )
                if any("STATIC_DIVISION_BY_ZERO" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "STATIC_DIVISION_BY_ZERO"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
                    )
                if any(
                    "exceeds limit" in str(e).lower() or "depth" in str(e).lower()
                    for e in val.errors
                ):
                    hints.append(
                        "AST DEPTH EXCEEDED: Flatten redundant outer wrappers and simplify nested scaling wrappers while strictly preserving denominator protection on all divide() calls."
                    )
                if any(
                    "HETEROGENEOUS_QUANTILE_ALIGNMENT" in str(e) for e in val.errors
                ):
                    hints.append(
                        "QUANTILE HOMOGENEITY VIOLATION: An arithmetic operator (add/subtract) is combining a uniform "
                        "quantile rank [0, 1] with an unranked continuous product or variable. Ensure both operands are "
                        "placed in the same metric space: either apply group_rank/rank to both sides before combining, "
                        "or combine raw factors before final ranking."
                    )
                if any(
                    "INCOMPATIBLE_UNIT" in str(e) or "UNIT" in str(e).upper()
                    for e in val.errors
                ):
                    hints.append(
                        "DIMENSIONAL UNIT MISMATCH: Operands have incompatible financial units. "
                        "Do not add or subtract per-share metrics with aggregate balance sheet totals. "
                        "Normalize both terms into dimensionless ratios or scale to the same basis."
                    )

                try:
                    repair_task = SyntaxRepairTask()
                    repair_input = SyntaxRepairInput(
                        broken_expression=raw_expr,
                        syntax_error_message="; ".join(val.errors),
                        repair_hints=hints or [],
                        allowed_operators=sorted(compiler.catalog.operator_map.keys()),
                    )
                    repaired_resp = repair_task.execute(
                        client,
                        repair_input,
                        temperature=0.2,
                    )
                    if (
                        isinstance(repaired_resp, SyntaxRepairResponse)
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    elif (
                        isinstance(repaired_resp, AlphaRefinementResponse)
                        and repaired_resp.refined_candidates
                    ):
                        raw_expr = str(
                            repaired_resp.refined_candidates[0].expression
                        ).strip()
                    elif (
                        hasattr(repaired_resp, "expression")
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    else:
                        break

                    is_strict_valid, strict_errors = (
                        preflight_validator.validate_expression(raw_expr)
                    )
                    val = compiler.validate(raw_expr)
                    if not is_strict_valid:
                        val.valid = False
                        for err in strict_errors:
                            if err not in val.errors:
                                val.errors.append(err)
                except Exception as exc:
                    if _is_timeout_error(exc):
                        raise
                    break

            # [GUARD:FAIL_CLOSED] Do not mechanically patch denominators if LLM repair failed (ADR-212)
            if not val.valid:
                continue

            norm_expr = val.normalized_expression
            if (
                norm_expr in excluded_set
                or norm_expr in seen_normalized
                or raw_expr in excluded_set
            ):
                continue

            # Soft Lineage Anchor: Grouping fields (subindustry, industry, sector),
            # decay operators, and risk-conditioning fields can be freely substituted or added,
            # but refined candidate must preserve at least one core feature/signal field from parent
            # or match parent's declared field_intents.
            parent_fields = set(compiler.validate(cand_expr).referenced_fields)
            group_fields = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "country",
                "exchange",
            }
            parent_feature_fields = {
                f.lower()
                for f in parent_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            child_feature_fields = {
                f.lower()
                for f in val.referenced_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            if parent_feature_fields and child_feature_fields:
                has_feature_overlap = bool(parent_feature_fields & child_feature_fields)
                has_intent_overlap = bool(
                    cand_intents
                    and any(
                        str(intent).lower() in child_feature_fields
                        for intent in cand_intents
                    )
                )
                if not has_feature_overlap and not has_intent_overlap:
                    continue
            seen_normalized.add(norm_expr)
            compiled_cand = compiler.compile(
                candidate_id=_safe_candidate_id(
                    base_id=cand_id,
                    action="refine",
                    extra=norm_expr,
                ),
                expression=norm_expr,
                lineage=[*cand_lineage, cand_id, "llm_refinement"],
                hypothesis_id=(
                    cand_hyp_id
                    or (
                        getattr(hypothesis, "hypothesis_id", "hyp-1")
                        if hypothesis
                        else "hyp-1"
                    )
                ),
                version=cand_version + 1,
            )
            if cand_intents:
                compiled_cand = compiled_cand.model_copy(
                    update={
                        "field_intents": list(
                            dict.fromkeys(
                                (compiled_cand.field_intents or []) + cand_intents
                            )
                        )
                    }
                )
            refined_candidates.append(compiled_cand)
            if len(refined_candidates) >= limit:
                break

        return refined_candidates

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
        if self.compiler is None:
            self.compiler = ExpressionCompiler(default_catalog())
        compiler = self.compiler

        cand_id = (
            target_candidate.candidate_id
            if isinstance(target_candidate, AlphaCandidate)
            else str(target_candidate.get("candidate_id", "cand-unknown"))
        )
        cand_expr = (
            target_candidate.expression
            if isinstance(target_candidate, AlphaCandidate)
            else str(target_candidate.get("expression", ""))
        )
        cand_lineage = list(
            getattr(target_candidate, "lineage", [])
            if isinstance(target_candidate, AlphaCandidate)
            else target_candidate.get("lineage", [])
        )
        cand_hyp_id = (
            target_candidate.hypothesis_id
            if isinstance(target_candidate, AlphaCandidate)
            else target_candidate.get("hypothesis_id")
        )
        cand_version = (
            getattr(target_candidate, "version", 1)
            if isinstance(target_candidate, AlphaCandidate)
            else int(target_candidate.get("version", 1))
        )
        cand_intents = list(
            getattr(target_candidate, "field_intents", [])
            if isinstance(target_candidate, AlphaCandidate)
            else target_candidate.get("field_intents", [])
        )

        excluded_set: set[str] = set()
        if excluded_expressions:
            excluded_set.update(
                e.strip() for e in excluded_expressions if e and e.strip()
            )
        if cand_expr:
            excluded_set.add(cand_expr.strip())
            v_parent = compiler.validate(cand_expr)
            if v_parent.valid:
                excluded_set.add(v_parent.normalized_expression)

        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                expr_str = pv.get("expression") if isinstance(pv, dict) else str(pv)
                if expr_str and expr_str.strip():
                    excluded_set.add(expr_str.strip())

        client = self.client
        if (
            client is None
            and getattr(self, "generator", None) is not None
            and hasattr(self.generator, "client")
        ):
            client = getattr(self.generator, "client")

        if client is None or not hasattr(client, "complete_json"):
            return []

        sim_metrics = (
            (
                simulation.metrics
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("metrics") if isinstance(simulation, dict) else {})
            )
            if simulation
            else {}
        ) or {}

        checks_raw: list[dict[str, Any]] = (
            (
                simulation.checks
                if isinstance(simulation, CandidateSimulation)
                else (simulation.get("checks") if isinstance(simulation, dict) else [])
            )
            if simulation
            else []
        ) or []
        failed_checks_raw = [
            chk
            for chk in checks_raw
            if isinstance(chk, dict)
            and (
                str(chk.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                or chk.get("passed") is False
            )
        ]
        if failed_checks:
            for fc in failed_checks:
                if (
                    isinstance(fc, dict)
                    and (
                        str(fc.get("result", "")).upper() in ("FAIL", "FAILED", "ERROR")
                        or fc.get("passed") is False
                    )
                    and fc not in failed_checks_raw
                ):
                    failed_checks_raw.append(fc)

        eval_reasons = (
            (
                evaluation.rejection_reasons
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    evaluation.get("rejection_reasons")
                    if isinstance(evaluation, dict)
                    else []
                )
            )
            if evaluation
            else []
        ) or []
        if rejection_reasons:
            for rr in rejection_reasons:
                if rr not in eval_reasons:
                    eval_reasons.append(rr)

        scorecard_lookup = {
            "is_sharpe": sim_metrics.get("sharpe") or sim_metrics.get("Sharpe"),
            "is_fitness": sim_metrics.get("fitness") or sim_metrics.get("Fitness"),
            "is_turnover": sim_metrics.get("turnover") or sim_metrics.get("Turnover"),
            "is_pnl": sim_metrics.get("pnl") or sim_metrics.get("PnL"),
            "is_returns": sim_metrics.get("returns") or sim_metrics.get("Returns"),
            "is_drawdown": sim_metrics.get("drawdown") or sim_metrics.get("Drawdown"),
            "is_margin": sim_metrics.get("margin") or sim_metrics.get("Margin"),
            "long_count": sim_metrics.get("longCount") or sim_metrics.get("long_count"),
            "short_count": sim_metrics.get("shortCount")
            or sim_metrics.get("short_count"),
        }
        formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=scorecard_lookup,
            rejection_reasons=eval_reasons,
            failed_checks_raw=failed_checks_raw,
        )
        u_warn = sim_metrics.get("units_warning") or sim_metrics.get("unitsWarning")
        if u_warn and u_warn not in ("CLEAR", "PASS"):
            if not any(
                "UNIT" in str(c.get("check_name", "")).upper()
                for c in formatted_failed_checks
            ):
                formatted_failed_checks.append(
                    {
                        "check_name": "UNITS_DIMENSIONAL_INCOMPATIBILITY",
                        "observed_value": u_warn,
                        "required_threshold": "PASS",
                        "severity": "WARNING",
                        "economic_diagnostic": (
                            f"WorldQuant Brain reported unit incompatibility: '{u_warn}'. "
                            "Never perform direct arithmetic (add/subtract) between per-share metrics (e.g. cash flow per share, eps, price) "
                            "and aggregate financial totals (e.g. gross capex, total assets, debt, market cap). "
                            "Either evaluate both as dimensionless cross-sectional ratios or harmonize them to the same dimensional basis before combining."
                        ),
                    }
                )

        formatted_prior_variants: list[dict[str, Any]] = []
        if negative_memory_prior_variants:
            for pv in negative_memory_prior_variants:
                if isinstance(pv, dict):
                    formatted_prior_variants.append(
                        {
                            "expression": str(pv.get("expression", "")),
                            "outcome": str(
                                pv.get("outcome", pv.get("status", "REJECTED"))
                            ),
                        }
                    )
                elif isinstance(pv, str) and pv.strip():
                    formatted_prior_variants.append(
                        {
                            "expression": pv.strip(),
                            "outcome": "REJECTED_PRIOR_VARIANT",
                        }
                    )

        catalog = self.compiler.catalog if self.compiler else default_catalog()
        allowed_operators = sorted(catalog.operator_map.keys())

        all_excluded_fields = set(str(f).lower() for f in (excluded_field_names or []))
        if quarantined_fields:
            all_excluded_fields.update(str(f).lower() for f in quarantined_fields)
        if diagnostic_culprits:
            for c in diagnostic_culprits:
                if c and c.isidentifier():
                    all_excluded_fields.add(c.lower())

        directives_to_pass = list(reflection_directives or [])
        if hasattr(decision, "strategic_directives") and decision.strategic_directives:
            for sd in decision.strategic_directives:
                act = (
                    getattr(sd, "action", "")
                    if not isinstance(sd, dict)
                    else sd.get("action", "")
                )
                if act:
                    directives_to_pass.append(act)

        thematic_fields = _resolve_thematic_fields(
            catalog,
            hypothesis=hypothesis,
            packet=packet,
            max_fields=50,
            excluded_field_names=all_excluded_fields,
            reflection_directives=directives_to_pass,
            economic_diagnosis=getattr(decision, "economic_diagnosis", None)
            if hasattr(decision, "economic_diagnosis")
            else None,
            candidate_expression=cand_expr,
        )
        grouping_fields = _curate_grouping_fields(catalog, max_fields=8)
        sys_prompt = self._build_system_prompt()

        user_payload: dict[str, Any] = {
            "strategist_reflection": {
                "chosen_decision": (
                    decision.chosen_decision.value
                    if hasattr(decision.chosen_decision, "value")
                    else str(decision.chosen_decision)
                ),
                "economic_diagnosis": decision.economic_diagnosis,
                "confidence_score": decision.confidence_score,
                "strategic_directives": [
                    d.model_dump(mode="json") if hasattr(d, "model_dump") else d
                    for d in decision.strategic_directives
                ],
                "forbidden_motifs": decision.forbidden_motifs,
                "suggested_operator_pool": decision.suggested_operator_pool,
            },
            "target_candidate": {
                "candidate_id": cand_id,
                "expression": cand_expr,
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "hypothesis_statement": (
                    getattr(hypothesis, "statement", None) if hypothesis else None
                )
                or "N/A",
            },
            "simulation_settings": (
                dict(simulation.settings)
                if simulation
                and hasattr(simulation, "settings")
                and simulation.settings
                else (
                    simulation.get("settings")
                    if isinstance(simulation, dict) and simulation.get("settings")
                    else (
                        getattr(target_candidate, "simulation_settings", {}) or {}
                        if isinstance(target_candidate, AlphaCandidate)
                        else {}
                    )
                )
            ),
            "simulation_scorecard": sim_metrics,
            "failed_checks_and_cues": formatted_failed_checks,
            "negative_memory_prior_variants": formatted_prior_variants,
            "available_catalog_context": {
                "allowed_operators": decision.suggested_operator_pool
                or allowed_operators,
                "thematic_fields": thematic_fields,
                "grouping_fields": grouping_fields,
            },
        }
        if prior_generation_batch_outcomes:
            user_payload["prior_generation_batch_outcomes"] = list(
                prior_generation_batch_outcomes
            )
        # ADR-195: Inject differential lineage contrast against peak historical performer
        contrast = _compute_differential_lineage_contrast(
            cand_id,
            sim_metrics,
            prior_generation_batch_outcomes or negative_memory_prior_variants,
        )
        if contrast is not None:
            user_payload["differential_lineage_contrast"] = contrast

        user_prompt = json.dumps(user_payload, indent=2)

        try:
            import inspect

            sig_params = inspect.signature(client.complete_json).parameters
            call_kwargs: dict[str, Any] = {
                "system": sys_prompt,
                "user": user_prompt,
                "response_model": AlphaRefinementResponse,
                "temperature": temperature,
            }
            if (
                any(
                    p.kind == inspect.Parameter.VAR_KEYWORD for p in sig_params.values()
                )
                or "name" in sig_params
            ):
                call_kwargs["name"] = "llm:AlphaRefinementResponse"
            response = client.complete_json(**call_kwargs)
        except Exception as exc:
            if _is_timeout_error(exc):
                raise
            return []

        if not isinstance(response, AlphaRefinementResponse):
            return []

        refined_candidates: list[AlphaCandidate] = []
        seen_normalized: set[str] = set()

        preflight_validator = StrictAstPreflightValidator(catalog)
        for item in response.refined_candidates:
            raw_expr = str(item.expression).strip()
            if not raw_expr:
                continue

            # [GUARD:PURE_LLM] Preserve 100% LLM formula sovereignty (ADR-176, ADR-212).
            # Do NOT mechanically mutate AST; validate and use SyntaxRepairTask if needed.
            is_strict_valid, strict_errors = preflight_validator.validate_expression(
                raw_expr
            )
            val = compiler.validate(raw_expr)
            if not is_strict_valid:
                val.valid = False
                for err in strict_errors:
                    if err not in val.errors:
                        val.errors.append(err)

            attempts = 0
            while (
                not val.valid
                and attempts < max_repair_attempts
                and hasattr(client, "complete_json")
            ):
                attempts += 1
                hints: list[str] = []
                if "=" in raw_expr:
                    hints.append(
                        "FASTEXPR does not support keyword arguments with '='. All operator arguments must be positional."
                    )
                if any("EVENT" in str(e) for e in val.errors):
                    hints.append(
                        "EVENT data type cannot be passed to continuous matrix or time-series operators such as ts_backfill. Select a continuous matrix field from the catalog instead."
                    )
                if has_unconstrained_divide(raw_expr) or any(
                    "UNCONSTRAINED" in str(e) for e in val.errors
                ):
                    hints.append(
                        "UNCONSTRAINED DENOMINATOR DETECTED: Division operator contains raw unconstrained denominator. "
                        "On WorldQuant Brain, denominators near zero cause simulation crashes and extreme weight concentration. "
                        "Safeguard the denominator against zero division using non-zero offset bounds, magnitude constraints, "
                        "cross-sectional percentile normalization, or reformulating as a difference/spread."
                    )
                if any("ARITY_MISMATCH" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "ARITY_MISMATCH"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "OPERATOR ARITY MISMATCH: Verify operator signatures against allowed catalog. "
                        "Ensure single-argument operators do not receive secondary threshold parameters."
                    )
                    if "winsorize" in raw_expr.lower():
                        hints.append(
                            "SINGLE-ARITY 'winsorize': 'winsorize' strictly accepts only 1 argument in WorldQuant Brain FASTEXPR: winsorize(x). "
                            "Strip the second threshold argument (e.g. replace 'winsorize(expr, 0.02)' with 'winsorize(expr)')."
                        )
                if any("STATIC_DIVISION_BY_ZERO" in str(e) for e in val.errors) or any(
                    getattr(d, "rule_code", "") == "STATIC_DIVISION_BY_ZERO"
                    for d in getattr(val, "error_details", [])
                ):
                    hints.append(
                        "STATIC DIVISION BY ZERO: Denominator is evaluated to constant zero. Provide a non-zero denominator."
                    )
                if any(
                    "exceeds limit" in str(e).lower() or "depth" in str(e).lower()
                    for e in val.errors
                ):
                    hints.append(
                        "AST DEPTH EXCEEDED: Flatten redundant outer wrappers and simplify nested scaling wrappers while strictly preserving denominator protection on all divide() calls."
                    )
                if any(
                    "HETEROGENEOUS_QUANTILE_ALIGNMENT" in str(e) for e in val.errors
                ):
                    hints.append(
                        "QUANTILE HOMOGENEITY VIOLATION: An arithmetic operator (add/subtract) is combining a uniform "
                        "quantile rank [0, 1] with an unranked continuous product or variable. Ensure both operands are "
                        "placed in the same metric space: either apply group_rank/rank to both sides before combining, "
                        "or combine raw factors before final ranking."
                    )
                if any(
                    "INCOMPATIBLE_UNIT" in str(e) or "UNIT" in str(e).upper()
                    for e in val.errors
                ):
                    hints.append(
                        "DIMENSIONAL UNIT MISMATCH: Operands have incompatible financial units. "
                        "Do not add or subtract per-share metrics with aggregate balance sheet totals. "
                        "Normalize both terms into dimensionless ratios or scale to the same basis."
                    )

                try:
                    repair_task = SyntaxRepairTask()
                    repair_input = SyntaxRepairInput(
                        broken_expression=raw_expr,
                        syntax_error_message="; ".join(val.errors),
                        repair_hints=hints or [],
                        allowed_operators=sorted(compiler.catalog.operator_map.keys()),
                    )
                    repaired_resp = repair_task.execute(
                        client,
                        repair_input,
                        temperature=0.2,
                    )
                    if (
                        isinstance(repaired_resp, SyntaxRepairResponse)
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    elif (
                        isinstance(repaired_resp, AlphaRefinementResponse)
                        and repaired_resp.refined_candidates
                    ):
                        raw_expr = str(
                            repaired_resp.refined_candidates[0].expression
                        ).strip()
                    elif (
                        hasattr(repaired_resp, "expression")
                        and repaired_resp.expression
                    ):
                        raw_expr = str(repaired_resp.expression).strip()
                    else:
                        break

                    is_strict_valid, strict_errors = (
                        preflight_validator.validate_expression(raw_expr)
                    )
                    val = compiler.validate(raw_expr)
                    if not is_strict_valid:
                        val.valid = False
                        for err in strict_errors:
                            if err not in val.errors:
                                val.errors.append(err)
                except Exception as exc:
                    if _is_timeout_error(exc):
                        raise
                    break

            # [GUARD:FAIL_CLOSED] Do not mechanically patch denominators if LLM repair failed (ADR-212)
            if not val.valid:
                continue

            norm_expr = val.normalized_expression
            if (
                norm_expr in excluded_set
                or norm_expr in seen_normalized
                or raw_expr in excluded_set
            ):
                continue

            # Soft Lineage Anchor: Grouping fields (subindustry, industry, sector),
            # decay operators, and risk-conditioning fields can be freely substituted or added,
            # but refined candidate must preserve at least one core feature/signal field from parent
            # or match parent's declared field_intents.
            parent_fields = set(compiler.validate(cand_expr).referenced_fields)
            group_fields = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "country",
                "exchange",
            }
            parent_feature_fields = {
                f.lower()
                for f in parent_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            child_feature_fields = {
                f.lower()
                for f in val.referenced_fields
                if f.lower() not in group_fields and not f.lower().startswith("pv13_")
            }
            if parent_feature_fields and child_feature_fields:
                has_feature_overlap = bool(parent_feature_fields & child_feature_fields)
                has_intent_overlap = bool(
                    cand_intents
                    and any(
                        str(intent).lower() in child_feature_fields
                        for intent in cand_intents
                    )
                )
                if not has_feature_overlap and not has_intent_overlap:
                    continue
            seen_normalized.add(norm_expr)
            compiled_cand = compiler.compile(
                candidate_id=_safe_candidate_id(
                    base_id=cand_id,
                    action="refine",
                    extra=norm_expr,
                ),
                expression=norm_expr,
                lineage=[*cand_lineage, cand_id, "llm_refinement"],
                hypothesis_id=(
                    cand_hyp_id
                    or (
                        getattr(hypothesis, "hypothesis_id", "hyp-1")
                        if hypothesis
                        else "hyp-1"
                    )
                ),
                version=cand_version + 1,
            )
            if cand_intents:
                compiled_cand = compiled_cand.model_copy(
                    update={
                        "field_intents": list(
                            dict.fromkeys(
                                (compiled_cand.field_intents or []) + cand_intents
                            )
                        )
                    }
                )
            refined_candidates.append(compiled_cand)
            if len(refined_candidates) >= limit:
                break

        return refined_candidates
