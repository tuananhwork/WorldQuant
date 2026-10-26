"""The Strategist: High-level synthesis reflection, failure diagnosis, and strategic research directives."""

from __future__ import annotations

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
)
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

        active_hyp_id = cand_hyp_id or (
            getattr(hypothesis, "hypothesis_id", None)
            if hypothesis and not isinstance(hypothesis, dict)
            else (hypothesis.get("hypothesis_id") if isinstance(hypothesis, dict) else None)
        )
        scoped_experiments: list[Any] = []
        for exp in experiments or []:
            exp_hid = (
                getattr(exp, "hypothesis_id", None)
                if not isinstance(exp, dict)
                else exp.get("hypothesis_id")
            )
            if not exp_hid:
                exp_cand = (
                    getattr(exp, "candidate", None)
                    if not isinstance(exp, dict)
                    else exp.get("candidate")
                )
                if exp_cand is not None:
                    exp_hid = (
                        getattr(exp_cand, "hypothesis_id", None)
                        if not isinstance(exp_cand, dict)
                        else exp_cand.get("hypothesis_id")
                    )
            if not active_hyp_id or not exp_hid or str(exp_hid) == str(active_hyp_id):
                scoped_experiments.append(exp)

        formatted_experiments: list[dict[str, Any]] = (
            compact_historical_experiments(
                scoped_experiments, top_k_sharpe=5, top_k_failures=3
            )
            if scoped_experiments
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
        hyp_category = (
            getattr(hypothesis, "anomaly_name", None)
            or getattr(hypothesis, "category", None)
            if hypothesis
            else (
                hypothesis.get("anomaly_name") or hypothesis.get("category")
                if isinstance(hypothesis, dict)
                else None
            )
        )

        # System prompt and guidance rules are encapsulated inside StrategistDecisionTask (ADR-197)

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
                    if bc_sim is not None and hasattr(bc_sim, "metrics")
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
                scoped_experiments or formatted_experiments,
            ),
            "recent_research_findings": recent_findings_summary,
            "current_hypothesis": {
                "hypothesis_id": cand_hyp_id
                or (
                    getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"
                ),
                "statement": hyp_statement or "N/A",
                "category": hyp_category or "N/A",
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

        strategist_input = StrategistInput(
            candidate_id=cand_id,
            expression=cand_expr,
            hypothesis_id=cand_hyp_id
            or (getattr(hypothesis, "hypothesis_id", "N/A") if hypothesis else "N/A"),
            hypothesis_statement=hyp_statement or "N/A",
            factor_category=hyp_category or "N/A",
            simulation_scorecard=user_payload.get("simulation_scorecard", {}),
            failed_checks_and_cues=formatted_failed_checks,
            lineage_experiment_history=formatted_experiments,
            differential_lineage_contrast=_compute_differential_lineage_contrast(
                cand_id,
                scorecard_lookup,
                scoped_experiments or formatted_experiments,
            ),
            current_batch_candidates=user_payload.get("current_batch_candidates", []),
            recent_research_findings=recent_findings_summary,
            allowed_operators=allowed_operators,
            thematic_fields=[
                f for f in thematic_fields if f.lower() not in all_excluded_fields
            ],
            grouping_fields=grouping_fields,
            all_policy_checks_passed=user_payload.get(
                "all_policy_checks_passed", False
            ),
            promotion_guidance=user_payload.get("promotion_guidance"),
        )

        client = self.client
        if (
            client is None
            and getattr(self, "generator", None) is not None
            and hasattr(self.generator, "client")
        ):
            client = getattr(self.generator, "client")

        if client is not None and hasattr(client, "complete_json"):
            try:
                response = StrategistDecisionTask().execute(
                    client,
                    strategist_input,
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
