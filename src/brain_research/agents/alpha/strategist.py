"""The Strategist: High-level synthesis reflection, failure diagnosis, and strategic research directives."""

from __future__ import annotations

import json
import logging
from typing import Any, Sequence

from brain_research.agents.alpha.fields import (
    _curate_grouping_fields,
    _resolve_thematic_fields,
)
from brain_research.agents.alpha.modeler import _compute_differential_lineage_contrast
from brain_research.application.hypothesis_planning import (
    compact_historical_experiments,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    _extract_failed_checks_and_cues,
    default_catalog,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateExperiment,
    CandidateSimulation,
    ResearchHypothesis,
    ResearchPacket,
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)

logger = logging.getLogger(__name__)

def _is_timeout_error(exc: BaseException) -> bool:
    name = exc.__class__.__name__
    msg = str(exc).lower()
    return "timeout" in name.lower() or "timed out" in msg or "timeout" in msg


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
        cand_id = (
            candidate.candidate_id
            if isinstance(candidate, AlphaCandidate)
            else (
                str(candidate.get("candidate_id", ""))
                if isinstance(candidate, dict)
                else ""
            )
        )
        cand_expr = (
            candidate.expression
            if isinstance(candidate, AlphaCandidate)
            else (
                str(candidate.get("expression", ""))
                if isinstance(candidate, dict)
                else ""
            )
        )
        cand_lineage = (
            list(getattr(candidate, "lineage", []))
            if isinstance(candidate, AlphaCandidate)
            else (
                list(candidate.get("lineage", []))
                if isinstance(candidate, dict)
                else []
            )
        )
        cand_version = (
            getattr(candidate, "version", 1)
            if isinstance(candidate, AlphaCandidate)
            else (
                int(candidate.get("version", 1)) if isinstance(candidate, dict) else 1
            )
        )
        cand_hyp_id = (
            candidate.hypothesis_id
            if isinstance(candidate, AlphaCandidate)
            else (
                candidate.get("hypothesis_id") if isinstance(candidate, dict) else None
            )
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
            "is_sharpe": is_sharpe,
            "is_fitness": is_fitness,
            "is_turnover": is_turnover,
            "is_pnl": is_pnl,
            "is_returns": is_returns,
            "is_drawdown": is_drawdown,
            "is_margin": is_margin,
            "long_count": long_count,
            "short_count": short_count,
        }
        formatted_failed_checks = _extract_failed_checks_and_cues(
            scorecard=scorecard_lookup,
            rejection_reasons=eval_reasons,
            failed_checks_raw=failed_checks_raw,
        )

        formatted_experiments: list[dict[str, Any]] = (
            compact_historical_experiments(
                experiments, top_k_sharpe=5, top_k_failures=3
            )
            if experiments
            else []
        )

        active_catalog = catalog or (
            self.compiler.catalog if self.compiler else default_catalog()
        )
        allowed_operators = sorted(active_catalog.operator_map.keys())

        all_excluded_fields = set(str(f).lower() for f in (excluded_field_names or []))
        if quarantined_fields:
            all_excluded_fields.update(str(f).lower() for f in quarantined_fields)
        if diagnostic_culprits:
            for c in diagnostic_culprits:
                if c and c.isidentifier():
                    all_excluded_fields.add(c.lower())

        thematic_fields = _resolve_thematic_fields(
            active_catalog,
            hypothesis=hypothesis,
            packet=packet,
            max_fields=50,
            excluded_field_names=all_excluded_fields,
            reflection_directives=reflection_directives,
            candidate_expression=cand_expr,
        )
        grouping_fields = _curate_grouping_fields(active_catalog, max_fields=8)
        hyp_statement = (
            getattr(hypothesis, "statement", None)
            if hypothesis
            else (hypothesis.get("statement") if isinstance(hypothesis, dict) else None)
        )
        hyp_theme = (
            getattr(hypothesis, "anomaly_name", None)
            or getattr(hypothesis, "theme", None)
            if hypothesis
            else (
                hypothesis.get("anomaly_name") or hypothesis.get("theme")
                if isinstance(hypothesis, dict)
                else None
            )
        )

        sys_prompt = (
            "You are a Principal Quantitative Strategist and Research Director at WorldQuant BRAIN.\n"
            "Your mission is to perform high-level synthesis reflection on Alpha simulation outcomes, scorecard metrics, "
            "failed checks, and lineage experiment history, and decide the optimal strategic research direction.\n\n"
            "CORE PRINCIPLES (100% PURE STANDARD ENGLISH & UNBIASED EXPLORATION):\n"
            "1. Deep Economic & Quantitative Diagnosis: Analyze root causes of failure (turnover churn, correlation decay, "
            "sub-universe Sharpe divergence, weight concentration, drawdown). Distinguish structural anomalies from random noise.\n"
            "2. WorldQuant Brain Fitness Mechanics: Fitness = Sharpe * sqrt(|Annualized Returns| / max(Turnover, 0.125)). "
            "When Turnover < 12.5% (0.125), the turnover denominator is floored at 0.125, meaning low turnover below 12.5% is NEVER penalized. "
            "Therefore, reducing turnover below 12.5% provides no marginal fitness gain, and artificially inflating turnover destroys fundamental signals. "
            "The model must focus on elevating annualized returns and conviction to achieve required Fitness and Sharpe policy hurdles.\n"
            "3. Strategic Path Selection: Choose exactly one strategic action:\n"
            "   - DEEP_REFINE: If the core economic anomaly is viable and high-performing, drill down into fine-grained signal enhancements, "
            "lookback adjustments, or factor conditioning to resolve bottleneck checks.\n"
            "   - ORTHOGONAL_PIVOT: If the candidate captures a real economic signal but is limited by risk/turnover, preserve the economic thesis "
            "while pivoting to an orthogonal interaction factor or complementary factor dimension.\n"
            "   - EXPLORATION_JUMP: If multiple refinement attempts stagnate or fail to improve, execute a creative exploration jump by introducing "
            "orthogonal datasets or novel factor groupings.\n"
            "   - CONTINUE_HYPOTHESIS: If the current candidate is not viable but the broader economic hypothesis still has unexplored potential, "
            "formulate fresh candidates under the same hypothesis.\n"
            "   - NEW_HYPOTHESIS: If the current hypothesis has been thoroughly explored or falsified, transition to a new economic hypothesis.\n"
            "   - PROMOTE: If the Alpha candidate satisfies all policy thresholds and simulation checks, promote it for submission.\n"
            "   - ABANDON: If all viable hypothesis avenues are exhausted or budget limits are reached, terminate cleanly.\n"
            "4. Lineage Target Selection & Peak Rollback: You may designate any past candidate ID from the experiment lineage as target_candidate_id "
            "if an earlier iteration exhibited superior risk-adjusted profile (PnL, Sharpe, Fitness) compared to recent variants.\n"
            "5. Strategic Directives for Mathematical Modeler: Provide clear, actionable, non-prescriptive mathematical instructions to guide the Modeler. "
            "Specify which metrics to improve and what economic mechanisms to exploit without prescribing literal formula text.\n"
            "6. Forbidden Motifs: Explicitly list mathematical patterns, redundant wrappers, or toxic operator combinations to avoid based on past failures. "
            "Preserve the mathematical strengths of high-performing candidates and focus refinement on fine-tuning lookbacks or factor conditioning "
            "rather than banning their primary economic mechanisms.\n"
            "7. Batch Candidate Disposition: Inspect all candidates in 'current_batch_candidates'. For each candidate, provide a disposition in 'batch_dispositions':\n"
            "   - PROMOTE: If the candidate passes all quality/policy gates and is ready for submission (you may promote multiple candidates in a batch!).\n"
            "   - REFINE: If the candidate shows genuine economic promise but has minor bottlenecks, keeping it in the refinement queue.\n"
            "   - DISCARD: If the candidate exhibits weak predictive power, unresolvable instability, or poor economics, dropping it from the queue.\n"
            "8. Multi-Horizon Signal Dynamics & Anti-Frankenstein Rule: Low-frequency fundamental disclosures (such as quarterly earnings, sales, book value, capital expenditure) "
            "provide structural quality moats and low turnover. Do NOT directly subtract or add low-frequency fundamental metrics with high-frequency sparse step-function derivatives "
            "without independent smoothing and cross-sectional normalization. To elevate daily Sharpe and information ratio, interact structural fundamental anchors with dynamic market flow, "
            "price momentum, or volume liquidity shocks, ensuring each factor dimension is independently normalized and smoothed.\n"
            "9. Grouping Field Semantics: Guide the Modeler to utilize valid categorical grouping fields from the provided allowed grouping fields list. "
            "Avoid broad groupings like exchange in US equities which fail to diversify intra-sector risks and cause extreme single-stock weight concentration.\n"
            "10. Recent Research Findings & Data Sparsity Warnings: Review 'recent_research_findings'. "
            "If past findings indicate sparse guidance fields (discrete step functions) or falsified economic mechanisms, "
            "direct the Modeler to avoid repetitive exploration of sparse fields and focus on dense, high-frequency signals or interaction pairs.\n"
            "11. JSON Schema: Respond strictly with a valid JSON object matching the requested schema."
        )

        # Build recent_research_findings telemetry (2-3 most recent findings)
        recent_findings_summary: list[dict[str, Any]] = []
        if findings:
            for f in findings[-3:]:
                if hasattr(f, "model_dump"):
                    f_dict = f.model_dump(mode="json")
                elif isinstance(f, dict):
                    f_dict = f
                else:
                    f_dict = {"insight": str(f)}

                summary_item = {
                    "finding_id": f_dict.get("finding_id") or f_dict.get("id"),
                    "insight": f_dict.get("insight")
                    or f_dict.get("statement")
                    or f_dict.get("description")
                    or str(f_dict),
                    "finding_type": f_dict.get("finding_type") or f_dict.get("type"),
                    "falsified_mechanism": f_dict.get("falsified_mechanism"),
                }
                recent_findings_summary.append(
                    {k: v for k, v in summary_item.items() if v is not None}
                )

        # Build current_batch_candidates telemetry
        batch_summary_list: list[dict[str, Any]] = []
        if candidate_batch:
            sim_batch_map = {}
            if simulation_batch:
                for sb in simulation_batch:
                    cid = (
                        sb.candidate_id
                        if hasattr(sb, "candidate_id")
                        else sb.get("candidate_id")
                    )
                    if cid:
                        sim_batch_map[cid] = sb
            for bc in candidate_batch:
                bc_id = (
                    bc.candidate_id
                    if hasattr(bc, "candidate_id")
                    else bc.get("candidate_id", "N/A")
                )
                bc_expr = (
                    bc.expression
                    if hasattr(bc, "expression")
                    else bc.get("expression", "N/A")
                )
                bc_sim = sim_batch_map.get(bc_id) or (
                    simulation if bc_id == cand_id else None
                )
                bc_m = (
                    bc_sim.metrics
                    if hasattr(bc_sim, "metrics")
                    else (bc_sim.get("metrics") if isinstance(bc_sim, dict) else {})
                ) or {}
                batch_summary_list.append(
                    {
                        "candidate_id": bc_id,
                        "expression": bc_expr,
                        "metrics": {
                            "sharpe": bc_m.get("sharpe"),
                            "fitness": bc_m.get("fitness"),
                            "turnover": bc_m.get("turnover"),
                            "margin": bc_m.get("margin"),
                            "returns": bc_m.get("returns"),
                            "drawdown": bc_m.get("drawdown"),
                            "pnl": bc_m.get("pnl"),
                        },
                    }
                )

        user_payload: dict[str, Any] = {
            "current_batch_candidates": batch_summary_list
            if batch_summary_list
            else [
                {
                    "candidate_id": cand_id or "N/A",
                    "expression": cand_expr or "N/A",
                    "metrics": {
                        "sharpe": is_sharpe,
                        "fitness": is_fitness,
                        "turnover": is_turnover,
                        "margin": is_margin,
                        "returns": is_returns,
                        "drawdown": is_drawdown,
                        "pnl": is_pnl,
                    },
                }
            ],
            "primary_candidate": {
                "candidate_id": cand_id or "N/A",
                "expression": cand_expr or "N/A",
                "lineage": cand_lineage,
                "version": cand_version,
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
            },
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
            },
            "failed_checks_and_cues": formatted_failed_checks,
            "lineage_experiment_history": formatted_experiments,
            "differential_lineage_contrast": _compute_differential_lineage_contrast(
                cand_id,
                scorecard_lookup,
                experiments or formatted_experiments,
            ),
            "recent_research_findings": recent_findings_summary,
            "current_hypothesis": {
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "statement": hyp_statement or "N/A",
                "theme": hyp_theme or "N/A",
            },
            "available_catalog_context": {
                "allowed_operators": allowed_operators,
                "thematic_fields": [
                    f for f in thematic_fields if f.lower() not in all_excluded_fields
                ],
                "grouping_fields": grouping_fields,
            },
        }

        eval_passed_flag = bool(
            evaluation.passed
            if isinstance(evaluation, CandidateEvaluation)
            else (evaluation.get("passed") if isinstance(evaluation, dict) else False)
        )
        if eval_passed_flag and not formatted_failed_checks:
            user_payload["all_policy_checks_passed"] = True
            user_payload["promotion_guidance"] = (
                f"ALL POLICY & SIMULATION CHECKS PASSED: Candidate achieved In-Sample Sharpe of {is_sharpe:.2f} "
                f"and Fitness of {is_fitness:.2f} with zero failing checks. "
                "The Strategist should select PROMOTE to proceed with official submission."
            )

        user_prompt = json.dumps(user_payload, indent=2)

        client = self.client
        if client is None and getattr(self, "generator", None) is not None and hasattr(self.generator, "client"):
            client = getattr(self.generator, "client")

        if client is not None and hasattr(client, "complete_json"):
            try:
                response = client.complete_json(
                    system=sys_prompt,
                    user=user_prompt,
                    response_model=SynthesisReflectionDecision,
                    temperature=temperature,
                )
                if isinstance(response, SynthesisReflectionDecision):
                    # Momentum Preservation Guard for Near-Pass / High-Performance candidates:
                    # Dynamically read thresholds from policy/settings to prevent magic numbers
                    from brain_research.config import load_settings

                    settings = load_settings()
                    min_sh = float(
                        getattr(policy, "min_sharpe", settings.evaluation_min_sharpe)
                        or 1.25
                    )
                    near_pass_sharpe = min_sh * 0.95
                    if (is_sharpe >= near_pass_sharpe) or (
                        is_pnl >= settings.elite_alpha_pnl_threshold
                        and is_sharpe >= min_sh * 0.7
                    ):
                        core_operators = {
                            "multiply",
                            "divide",
                            "group_rank",
                            "rank",
                            "ts_decay_linear",
                            "signed_power",
                            "ts_zscore",
                            "zscore",
                        }
                        filtered_forbidden = [
                            m
                            for m in response.forbidden_motifs
                            if not any(op in m.lower() for op in core_operators)
                        ]
                        response = response.model_copy(
                            update={"forbidden_motifs": filtered_forbidden}
                        )
                    return response
            except Exception as exc:
                if _is_timeout_error(exc):
                    raise
                pass

        # Safe fallback when client is None or fails
        eval_passed = (
            (
                evaluation.passed
                if isinstance(evaluation, CandidateEvaluation)
                else (
                    bool(evaluation.get("passed"))
                    if isinstance(evaluation, dict)
                    else False
                )
            )
            if evaluation
            else False
        )

        has_subuniverse_failure = bool(
            evaluation
            and any(
                "SUB_UNIVERSE" in str(r).upper()
                for r in (
                    (
                        evaluation.rejection_reasons
                        if isinstance(evaluation, CandidateEvaluation)
                        else evaluation.get("rejection_reasons", [])
                    )
                    or []
                )
            )
        )
        is_elite_sharpe = (
            is_sharpe >= 1.20 and is_pnl >= 500000.0 and not has_subuniverse_failure
        )

        if eval_passed or is_elite_sharpe:
            economic_diagnosis = (
                "Candidate satisfies all policy evaluation criteria and performance thresholds."
                if eval_passed
                else f"Candidate achieved Elite performance (Sharpe {is_sharpe:.2f}, PnL ${is_pnl:,.0f}); promoting to optimizer / submission pipeline."
            )
            return SynthesisReflectionDecision(
                economic_diagnosis=economic_diagnosis,
                chosen_decision=StrategicDecisionType.PROMOTE,
                target_candidate_id=cand_id or None,
                confidence_score=0.95,
                strategic_directives=[
                    StrategicDirective(
                        action="Promote candidate to optimizer / submission pipeline",
                        intended_improvement="Production Submission",
                    )
                ],
            )
        elif cand_id or cand_expr:
            return SynthesisReflectionDecision(
                economic_diagnosis="Simulation did not pass all criteria. Initiating strategic refinement.",
                chosen_decision=StrategicDecisionType.DEEP_REFINE,
                target_candidate_id=cand_id or None,
                confidence_score=0.80,
                strategic_directives=[
                    StrategicDirective(
                        action="Refine mathematical formulation to resolve failed checks and optimize risk-adjusted returns",
                        intended_improvement="Sharpe / Fitness / Turnover",
                    )
                ],
                forbidden_motifs=[],
                suggested_operator_pool=allowed_operators[:10],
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

