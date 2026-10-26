"""Evaluation and performance analysis nodes."""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from collections.abc import Callable
from typing import Any, cast

from brain_research.agents.evaluation_agent import EvaluationAgent
from brain_research.application.analysis import ExperimentAnalyzer, FindingSynthesizer
from brain_research.application.dynamic_diagnostic import (
    build_simulation_diagnostics,
)
from brain_research.application.generation import (
    AlphaGenerator,
)
from brain_research.application.policy_thresholds import resolve_policy_thresholds
from brain_research.domain.alpha import (
    default_catalog,
)
from brain_research.domain.evaluation import (
    ScreeningEvaluationPolicy,
    evaluate_simulation,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    EvaluationDecision,
    ExperimentType,
    ExternalOperationStatus,
    ResearchFinding,
    RunStatus,
    SimulationResult,
)
from brain_research.domain.transformations import (
    has_division_operator,
)
from brain_research.graph.nodes.common import (
    _with_event,
    extract_quarantine_culprits,
    is_quarantine_trigger_failure,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
)

logger = logging.getLogger(__name__)


def compute_candidate_composite_score(
    metrics: dict[str, Any],
    checks: list[dict[str, Any]] | None = None,
    passed: bool = False,
) -> float:
    """Compute a multi-objective composite score for selecting the best candidate in a batch.

    Prioritizes:
    - High Sharpe (40% weight, bounded)
    - High Fitness (30% weight, bounded)
    - Positive Margin (15% weight, up to 50 bps)
    - Low Turnover (penalty for turnover > 50%, severe penalty above policy max_turnover)
    - Passed checks bonus (10.0 for passing all platform gates)
    - PnL bonus for profitable signals
    """
    try:
        sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    except ValueError, TypeError:
        sharpe = 0.0
    try:
        fitness = float(metrics.get("fitness", 0.0) or 0.0)
    except ValueError, TypeError:
        fitness = 0.0
    try:
        turnover = float(metrics.get("turnover", 0.5) or 0.5)
    except ValueError, TypeError:
        turnover = 0.5
    try:
        margin = float(metrics.get("margin", 0.0) or 0.0)
    except ValueError, TypeError:
        margin = 0.0
    try:
        pnl = float(metrics.get("pnl", 0.0) or 0.0)
    except ValueError, TypeError:
        pnl = 0.0

    sharpe_score = max(-3.0, min(sharpe, 5.0)) * 0.40
    fitness_score = max(-2.0, min(fitness, 5.0)) * 0.30
    margin_score = min(max(0.0, margin * 200.0), 1.0) * 0.15

    # Turnover penalty: penalize turnover > 50%, severe penalty above the policy limit
    max_turnover = resolve_policy_thresholds().max_turnover
    turnover_penalty = 0.0
    if turnover > max_turnover:
        turnover_penalty = (turnover - max_turnover) * 1.5 + 0.10
    elif turnover > 0.50:
        turnover_penalty = (turnover - 0.50) * 0.50

    failed_checks = [
        c
        for c in (checks or [])
        if isinstance(c, dict)
        and str(c.get("result", "")).upper() in ("FAIL", "FAILED")
    ]
    check_penalty = len(failed_checks) * 0.20
    pass_bonus = 10.0 if passed else 0.0
    pnl_bonus = 0.5 if pnl > 1000000.0 else (0.2 if pnl > 0 else 0.0)

    return (
        pass_bonus
        + sharpe_score
        + fitness_score
        + margin_score
        + pnl_bonus
        - turnover_penalty
        - check_penalty
    )


def _screening_evaluate(
    screening_policy: ScreeningEvaluationPolicy | None = None,
) -> Callable[[GraphState], GraphState]:
    """Stage 1: Evaluate fast screening simulation with relaxed thresholds."""
    policy = screening_policy or ScreeningEvaluationPolicy()

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.candidate is None:
            output = _with_event(
                current,
                "screening_evaluate",
                "SCREENING_EVALUATION_FAILED",
                reason="MISSING_CANDIDATE",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        active_candidate = current.candidate
        sim_data = state.get("screening_simulation")
        if not sim_data:
            output = _with_event(
                current,
                "screening_evaluate",
                "SCREENING_EVALUATION_FAILED",
                reason="NO_SCREENING_RESULT",
            )
            fc = make_failure_context(current, "NO_SCREENING_RESULT")
            output["failure_context"] = fc.model_dump(mode="json")
            directives = list(current.reflection_directives)
            if "NO_SCREENING_RESULT" not in directives:
                directives.append("NO_SCREENING_RESULT")
            output["reflection_directives"] = directives
            output["candidate"] = active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            ).model_dump(mode="json")
            return output

        sim_res = SimulationResult.model_validate(sim_data)
        if sim_res.status != ExternalOperationStatus.SUCCEEDED:
            output = _with_event(
                current,
                "screening_evaluate",
                "SCREENING_EVALUATION_FAILED",
                reason=f"SIMULATION_{sim_res.status.value}",
            )
            fc = make_failure_context(current, f"SIMULATION_{sim_res.status.value}")
            output["failure_context"] = fc.model_dump(mode="json")
            directives = list(current.reflection_directives)
            reason_str = f"SIMULATION_{sim_res.status.value}"
            if reason_str not in directives:
                directives.append(reason_str)
            output["reflection_directives"] = directives
            output["candidate"] = active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            ).model_dump(mode="json")
            return output

        decision = evaluate_simulation(
            candidate_id=active_candidate.candidate_id,
            metrics=sim_res.metrics,
            metric_sets=sim_res.metric_sets,
            policy=policy,
            metrics_source=sim_res.metrics_source,
            quality_grade=sim_res.quality_grade,
            checks=sim_res.checks,
        )

        output = _with_event(
            current,
            "screening_evaluate",
            "SCREENING_EVALUATED",
            passed=decision.passed,
            rejection_reasons=decision.rejection_reasons,
        )
        output["screening_evaluation"] = decision.model_dump(mode="json")

        if not decision.passed:
            rej_candidate = active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            )
            output["candidate"] = rej_candidate.model_dump(mode="json")
            if not current.candidate_queue and not current.hypothesis_queue:
                output["status"] = RunStatus.BLOCKED.value

            fc = decision.failure_context or make_failure_context(
                current, "SCREENING_REJECTED"
            )
            output["failure_context"] = fc.model_dump(mode="json")

            directives = list(current.reflection_directives)
            for r in decision.rejection_reasons:
                r_clean = str(r).strip()
                if r_clean and r_clean not in directives:
                    directives.append(r_clean)
            if not directives and fc and fc.failure_code:
                directives.append(f"Screening rejected: {fc.failure_code}")
            output["reflection_directives"] = directives

        return output

    return node


def build_evaluation_reflection_feedback(
    candidate_expr: str,
    metrics: dict[str, float] | None = None,
    rejection_reasons: list[str] | None = None,
    policy: Any = None,
) -> str:
    """Construct actionable, objective reflection guidance for candidate evaluation failures.

    Return objective metrics and trade-offs without copying the candidate
    expression or prescribing specific operators to the LLM.
    """
    metrics = metrics or {}
    rejection_reasons = rejection_reasons or []
    reasons_upper = [r.upper() for r in rejection_reasons]

    # Extract dynamic threshold parameters from policy or metrics without hardcoding constants
    min_sharpe = getattr(policy, "min_sharpe", None) if policy else None
    min_fitness = getattr(policy, "min_fitness", None) if policy else None
    max_turnover = getattr(policy, "max_turnover", None) if policy else None
    max_concentration = getattr(policy, "max_concentration", None) if policy else None

    if isinstance(policy, dict):
        min_sharpe = policy.get("min_sharpe", min_sharpe)
        min_fitness = policy.get("min_fitness", min_fitness)
        max_turnover = policy.get("max_turnover", max_turnover)
        max_concentration = policy.get("max_concentration", max_concentration)

    if min_sharpe is None:
        min_sharpe = metrics.get("min_sharpe", metrics.get("target_sharpe"))
    if min_fitness is None:
        min_fitness = metrics.get("min_fitness")
    if max_turnover is None:
        max_turnover = metrics.get("max_turnover")

    sharpe_val = metrics.get("sharpe", 0.0)
    fitness_val = metrics.get("fitness", 0.0)
    pnl_val = metrics.get("pnl", 0.0)
    turnover_val = metrics.get("turnover", 0.0)

    has_turnover = any("TURNOVER" in r for r in reasons_upper) or (
        max_turnover is not None and turnover_val > max_turnover
    )
    has_concentrated = any(
        term in r
        for r in reasons_upper
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION")
    ) or (
        max_concentration is not None
        and metrics.get("concentration", 0.0) > max_concentration
    )
    has_low_sharpe = any("SHARPE" in r for r in reasons_upper) or (
        min_sharpe is not None and sharpe_val < min_sharpe
    )
    has_low_fitness = any("FITNESS" in r for r in reasons_upper) or (
        min_fitness is not None and fitness_val < min_fitness
    )

    parts: list[str] = []

    if any("SUB_UNIVERSE" in reason for reason in reasons_upper):
        parts.append(
            "Sub-universe Sharpe failed its configured threshold. This does not establish "
            "weight concentration or a sparsity cause; measure coverage and compare controlled ablations."
        )

    if has_concentrated:
        long_cnt = (
            metrics.get("long_count")
            if metrics.get("long_count") is not None
            else metrics.get("longCount")
        )
        short_cnt = (
            metrics.get("short_count")
            if metrics.get("short_count") is not None
            else metrics.get("shortCount")
        )
        weight_metric = (
            metrics.get("max_weight")
            or metrics.get("maxWeight")
            or metrics.get("weight")
        )
        con_details: list[str] = []
        if long_cnt is not None and short_cnt is not None:
            active_cnt = int(long_cnt) + int(short_cnt)
            con_details.append(
                f"Active stock holdings: {active_cnt} instruments (long: {int(long_cnt)}, short: {int(short_cnt)})"
            )
        if weight_metric is not None:
            try:
                con_details.append(
                    f"Max single asset weight: {float(weight_metric):.2%}"
                )
            except ValueError, TypeError:
                pass

        detail_str = f" ({', '.join(con_details)})." if con_details else "."
        con_msg = (
            f"Candidate evaluation identified portfolio weight concentration (CONCENTRATED_WEIGHT){detail_str} "
            "Extreme capital allocation on a narrow subset of assets breaches universe risk thresholds."
        )
        if pnl_val != 0.0:
            con_msg += f" Observed PnL: ${pnl_val:,.0f}."
        con_msg += (
            " [MATHEMATICAL DIVERSITY TRADE-OFF]: Unconditioned signals or signals derived from sparse or "
            "fat-tailed inputs concentrate capital into a narrow subset of assets. Broad cross-sectional distribution "
            "bounding, ranking, or liquidity-weighted normalization distributes capital uniformly across the active "
            "investment universe to mitigate concentrated positions."
        )
        parts.append(con_msg)

    if (
        (has_low_sharpe or has_low_fitness)
        and not has_turnover
        and not has_concentrated
    ):
        sharpe_str = f"Sharpe={sharpe_val:.2f}"
        if min_sharpe is not None:
            gap = min_sharpe - sharpe_val
            sharpe_str += f" (policy hurdle: {min_sharpe:.2f}, deficit: {gap:.2f})"

        fitness_str = f"Fitness={fitness_val:.2f}"
        if min_fitness is not None:
            gap_fit = min_fitness - fitness_val
            fitness_str += (
                f" (policy hurdle: {min_fitness:.2f}, deficit: {gap_fit:.2f})"
            )

        reasons_str = f" ({', '.join(rejection_reasons)})" if rejection_reasons else ""
        parts.append(
            f"Candidate evaluation failed with sub-threshold {sharpe_str} or {fitness_str}{reasons_str}."
        )

    if has_turnover:
        to_str = f"turnover={turnover_val:.4f}"
        if max_turnover is not None:
            excess = turnover_val - max_turnover
            to_str += f" (policy max: {max_turnover:.4f}, excess: +{excess:.4f})"

        parts.append(f"Candidate evaluation failed with HIGH_TURNOVER ({to_str}).")

    if any("SELF_CORRELATION" in r or "CORRELATION" in r for r in reasons_upper):
        parts.append("Candidate evaluation failed with SELF_CORRELATION.")

    if not parts:
        parts.append(
            f"Candidate evaluation failed with reason codes: {', '.join(rejection_reasons)}."
        )

    return " ".join(parts)


def _metric_quality_issue(simulation: SimulationResult) -> str | None:
    """Flag successful results whose payload is not metric-complete."""
    numeric_metrics = [
        value
        for value in simulation.metrics.values()
        if isinstance(value, (int, float))
    ]
    if (
        simulation.status == ExternalOperationStatus.SUCCEEDED
        and simulation.metrics.get("fitness") is None
        and numeric_metrics
        and all(value == 0 for value in numeric_metrics)
    ):
        return "METRICS_EXTRACTION_SUSPECT:fitness_missing_all_numeric_metrics_zero"
    return None


def _build_evaluation_failure_context(
    current: GraphStateModel,
    rejection_reasons: list[str],
    metrics: dict[str, Any] | None,
    checks: list[dict[str, Any]] | None,
) -> Any:
    failure_code = rejection_reasons[0] if rejection_reasons else "EVALUATION_FAILED"
    sim_metrics = dict(metrics or {})
    pol_thresholds: dict[str, float] = {}
    if current.evaluation_policy:
        ep = current.evaluation_policy
        for field in ("min_sharpe", "max_turnover", "min_fitness", "min_margin"):
            val = getattr(ep, field, None)
            if val is not None:
                key = field.replace("min_", "").replace("max_", "")
                try:
                    pol_thresholds[key] = float(val)
                except ValueError, TypeError:
                    pass
    quality_flags = tuple(
        str(chk.get("name", ""))
        for chk in (checks or [])
        if isinstance(chk, dict) and chk.get("result") == "FAIL"
    )
    return make_failure_context(
        current,
        failure_code,
        observed_metrics={
            k: float(v)
            for k, v in sim_metrics.items()
            if isinstance(v, (int, float)) and v is not None
        },
        active_policy_thresholds=pol_thresholds,
        quality_flags=quality_flags,
    )


def _evaluate_impl(
    state: GraphState,
    evaluation_agent: EvaluationAgent | None = None,
    browser: Any | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)

    if current.simulation_batch:
        cand_map = {c.candidate_id: c for c in current.candidate_batch}
        if current.candidate and current.candidate.candidate_id not in cand_map:
            cand_map[current.candidate.candidate_id] = current.candidate

        hyp_id = (
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis
            else "default-hypothesis"
        )
        matching_exps = [
            e
            for e in current.experiments
            if getattr(e, "hypothesis_id", None) == hyp_id
        ]
        parent_exp_id = (
            current.experiment_plan.parent_experiment_id
            if current.experiment_plan and current.experiment_plan.parent_experiment_id
            else (matching_exps[-1].experiment_id if matching_exps else None)
        )
        exp_type = (
            current.experiment_plan.experiment_type
            if current.experiment_plan
            else ExperimentType.INITIAL_ALPHA
        )

        from brain_research.application.tracing import (
            LangfuseTracer,
            get_active_trace_context,
        )

        eval_trace_ctx = get_active_trace_context() or state.get("trace_context")
        batch_evals: list[
            tuple[
                AlphaCandidate,
                SimulationResult,
                EvaluationDecision,
                CandidateExperiment,
            ]
        ] = []
        for sim_res in current.simulation_batch:
            raw_cand = cand_map.get(sim_res.candidate_id) or current.candidate
            cand_id_str = (
                raw_cand.candidate_id
                if raw_cand
                else (
                    current.candidate.candidate_id
                    if current.candidate
                    else sim_res.candidate_id
                )
            )
            cand_expr_str = (
                raw_cand.expression
                if raw_cand
                else (current.candidate.expression if current.candidate else "")
            )
            cand: AlphaCandidate = (
                raw_cand
                if raw_cand is not None
                else AlphaCandidate(
                    candidate_id=cand_id_str,
                    expression=cand_expr_str or "UNKNOWN",
                    fingerprint=hashlib.sha256(
                        (cand_expr_str or cand_id_str).encode()
                    ).hexdigest()[:16],
                )
            )

            with LangfuseTracer.trace_span(
                name=f"evaluate_alpha:{cand_id_str}",
                input_data={
                    "candidate_id": cand_id_str,
                    "expression": cand_expr_str,
                    "simulation_status": sim_res.status.value
                    if hasattr(sim_res.status, "value")
                    else str(sim_res.status),
                    "sim_metrics": sim_res.metrics,
                },
                metadata={
                    "candidate_id": cand_id_str,
                    "operation_key": sim_res.operation_key,
                },
                trace_context=eval_trace_ctx,
            ) as eval_span_obs:
                if sim_res.status != ExternalOperationStatus.SUCCEEDED:
                    failure_code = (
                        sim_res.error_code or f"SIMULATION_{sim_res.status.value}"
                    )
                    fc = sim_res.failure_context or make_failure_context(
                        current, failure_code
                    )
                    active_policy = current.evaluation_policy
                    expr_str = cand.expression
                    try:
                        diagnostics = build_simulation_diagnostics(
                            sim_res.checks,
                            sim_res.metrics,
                            expr_str,
                            policy=active_policy,
                        )
                    except TypeError:
                        diagnostics = build_simulation_diagnostics(
                            sim_res.checks, sim_res.metrics, expr_str
                        )
                    pol_ver = (
                        current.policy.version
                        if (current.policy and current.policy.version)
                        else "v1"
                    )
                    decision = EvaluationDecision(
                        candidate_id=cand_id_str,
                        policy_version=pol_ver,
                        passed=False,
                        rejection_reasons=[failure_code],
                        failure_context=fc,
                        diagnostic_feedback=diagnostics,
                    )
                    evaluated_candidate = cand.model_copy(
                        update={"status": CandidateStatus.REJECTED_EARLY}
                    )
                    exp = CandidateExperiment(
                        candidate=evaluated_candidate,
                        simulation=sim_res,
                        evaluation=decision,
                        decision=decision,
                        experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                        parent_experiment_id=parent_exp_id,
                        hypothesis_id=hyp_id,
                        experiment_type=exp_type,
                        metrics=dict(sim_res.metrics or {}),
                        rejection_reasons=list(decision.rejection_reasons),
                        lineage=list(evaluated_candidate.lineage),
                    )
                    batch_evals.append((evaluated_candidate, sim_res, decision, exp))
                    if eval_span_obs is not None and hasattr(eval_span_obs, "update"):
                        try:
                            eval_span_obs.update(
                                output={
                                    "passed": False,
                                    "verdict": "REJECTED",
                                    "rejection_reasons": decision.rejection_reasons,
                                }
                            )
                        except Exception:
                            pass

                    obs_id = (
                        getattr(eval_span_obs, "id", None)
                        if eval_span_obs is not None
                        else None
                    )
                    target_trace_id = None
                    if isinstance(eval_trace_ctx, dict):
                        target_trace_id = eval_trace_ctx.get("trace_id")
                    elif eval_trace_ctx is not None:
                        target_trace_id = getattr(eval_trace_ctx, "trace_id", None)
                    if not target_trace_id and eval_span_obs is not None:
                        target_trace_id = getattr(eval_span_obs, "trace_id", None)

                    LangfuseTracer.record_score(
                        name="evaluation_passed",
                        value=False,
                        data_type="BOOLEAN",
                        metadata={"candidate_id": cand_id_str},
                        trace_id=target_trace_id,
                        observation_id=obs_id,
                    )
                    LangfuseTracer.record_score(
                        name="evaluation_verdict",
                        value="REJECTED",
                        data_type="CATEGORICAL",
                        metadata={"candidate_id": cand_id_str},
                        trace_id=target_trace_id,
                        observation_id=obs_id,
                    )
                    continue

                metric_quality_issue = _metric_quality_issue(sim_res)
                decision = (
                    evaluation_agent.evaluate(
                        candidate_id=cand.candidate_id,
                        simulation=sim_res,
                    )
                    if evaluation_agent is not None
                    else evaluate_simulation(
                        candidate_id=cand.candidate_id,
                        metrics=sim_res.metrics,
                        metric_sets=sim_res.metric_sets,
                        policy=current.evaluation_policy,
                        metrics_source=sim_res.metrics_source,
                        quality_grade=sim_res.quality_grade,
                        checks=sim_res.checks,
                        provenance=sim_res.provenance,
                        fitness_mode=sim_res.fitness_mode,
                        train_dataset_id=sim_res.train_dataset_id,
                        test_dataset_id=sim_res.test_dataset_id,
                        holdout_is_derived=sim_res.holdout_is_derived,
                    )
                )
                active_policy = current.evaluation_policy
                try:
                    diagnostics = build_simulation_diagnostics(
                        sim_res.checks,
                        sim_res.metrics,
                        cand.expression,
                        policy=active_policy,
                    )
                except TypeError:
                    diagnostics = build_simulation_diagnostics(
                        sim_res.checks, sim_res.metrics, cand.expression
                    )
                if metric_quality_issue:
                    decision = decision.model_copy(
                        update={
                            "passed": False,
                            "rejection_reasons": [
                                *decision.rejection_reasons,
                                metric_quality_issue,
                            ],
                        }
                    )
                if diagnostics:
                    decision = decision.model_copy(
                        update={"diagnostic_feedback": diagnostics}
                    )
                evaluated_candidate = cand.model_copy(
                    update={"status": CandidateStatus.EVALUATED}
                )
                exp = CandidateExperiment(
                    candidate=evaluated_candidate,
                    simulation=sim_res,
                    evaluation=decision,
                    decision=decision,
                    experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                    parent_experiment_id=parent_exp_id,
                    hypothesis_id=hyp_id,
                    experiment_type=exp_type,
                    metrics=dict(sim_res.metrics),
                    rejection_reasons=list(decision.rejection_reasons),
                    lineage=list(evaluated_candidate.lineage),
                )
                cand_checks_summary = {
                    str(c.get("name", "")): str(c.get("result", ""))
                    for c in (sim_res.checks or [])
                    if isinstance(c, dict) and c.get("name")
                }
                # ADR-199: Gated Self-Correlation Check for IS-Passed Alphas
                cand_self_corr_val: float | None = None
                if (
                    decision.passed
                    and cand_checks_summary.get("SELF_CORRELATION") == "PENDING"
                    and sim_res.alpha_id
                    and browser is not None
                    and hasattr(browser, "fetch_alpha_check")
                ):
                    try:
                        remote_checks = browser.fetch_alpha_check(sim_res.alpha_id)
                        if "SELF_CORRELATION" in remote_checks:
                            sc_chk = remote_checks["SELF_CORRELATION"]
                            cand_checks_summary["SELF_CORRELATION"] = str(
                                sc_chk.get("result", "PENDING")
                            )
                            if sc_chk.get("value") is not None:
                                try:
                                    cand_self_corr_val = float(sc_chk["value"])
                                except ValueError, TypeError:
                                    pass
                            updated_scorecard = dict(decision.scorecard or {})
                            if cand_self_corr_val is not None:
                                updated_scorecard["self_correlation"] = (
                                    cand_self_corr_val
                                )
                            if sc_chk.get("result") == "FAIL":
                                decision = decision.model_copy(
                                    update={
                                        "passed": False,
                                        "scorecard": updated_scorecard,
                                        "rejection_reasons": [
                                            *decision.rejection_reasons,
                                            f"WQ_CHECK_FAILED:SELF_CORRELATION (score={cand_self_corr_val})",
                                        ],
                                    }
                                )
                            elif cand_self_corr_val is not None:
                                decision = decision.model_copy(
                                    update={"scorecard": updated_scorecard}
                                )
                    except Exception as exc:
                        logger.debug(
                            "Failed gated self-correlation check for alpha %s: %s",
                            sim_res.alpha_id,
                            exc,
                        )
                exp = exp.model_copy(
                    update={
                        "evaluation": decision,
                        "decision": decision,
                        "rejection_reasons": list(decision.rejection_reasons),
                    }
                )
                batch_evals.append((evaluated_candidate, sim_res, decision, exp))
                cand_units_msg = next(
                    (
                        c.get("message")
                        for c in (sim_res.checks or [])
                        if isinstance(c, dict)
                        and c.get("name") == "UNITS"
                        and c.get("message")
                    ),
                    None,
                )
                cand_comp_score = round(
                    compute_candidate_composite_score(
                        sim_res.metrics or {}, sim_res.checks, decision.passed
                    ),
                    4,
                )
                if eval_span_obs is not None and hasattr(eval_span_obs, "update"):
                    try:
                        eval_span_obs.update(
                            output={
                                "passed": decision.passed,
                                "verdict": "PASSED" if decision.passed else "REJECTED",
                                "sharpe": (sim_res.metrics or {}).get("sharpe"),
                                "fitness": (sim_res.metrics or {}).get("fitness"),
                                "turnover": (sim_res.metrics or {}).get("turnover"),
                                "returns": (sim_res.metrics or {}).get("returns"),
                                "pnl": (sim_res.metrics or {}).get("pnl"),
                                "composite_score": cand_comp_score,
                                "self_correlation": cand_self_corr_val,
                                "rejection_reasons": decision.rejection_reasons,
                                "checks_summary": cand_checks_summary,
                                "units_warning": cand_units_msg,
                            }
                        )
                    except Exception:
                        pass

                obs_id = (
                    getattr(eval_span_obs, "id", None)
                    if eval_span_obs is not None
                    else None
                )
                target_trace_id = None
                if isinstance(eval_trace_ctx, dict):
                    target_trace_id = eval_trace_ctx.get("trace_id")
                elif eval_trace_ctx is not None:
                    target_trace_id = getattr(eval_trace_ctx, "trace_id", None)
                if not target_trace_id and eval_span_obs is not None:
                    target_trace_id = getattr(eval_span_obs, "trace_id", None)

                sim_m = sim_res.metrics or {}
                sharpe_val = sim_m.get("sharpe")
                fitness_val = sim_m.get("fitness")
                turnover_val = sim_m.get("turnover")
                margin_val = sim_m.get("margin")
                max_dd_val = (
                    sim_m.get("drawdown")
                    if sim_m.get("drawdown") is not None
                    else sim_m.get("draw_down")
                )
                verdict_str = "PASSED" if decision.passed else "REJECTED"

                LangfuseTracer.record_score(
                    name="evaluation_passed",
                    value=bool(decision.passed),
                    data_type="BOOLEAN",
                    metadata={"candidate_id": cand_id_str},
                    trace_id=target_trace_id,
                    observation_id=obs_id,
                )
                LangfuseTracer.record_score(
                    name="evaluation_verdict",
                    value=verdict_str,
                    data_type="CATEGORICAL",
                    metadata={"candidate_id": cand_id_str},
                    trace_id=target_trace_id,
                    observation_id=obs_id,
                )
                if sharpe_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="sharpe_ratio",
                            value=float(sharpe_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass
                if fitness_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="fitness",
                            value=float(fitness_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass
                if turnover_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="turnover",
                            value=float(turnover_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass
                if margin_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="margin",
                            value=float(margin_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass
                if max_dd_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="max_drawdown",
                            value=float(max_dd_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass
                returns_val = sim_m.get("returns")
                if returns_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="returns",
                            value=float(returns_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass

                LangfuseTracer.record_score(
                    name="composite_score",
                    value=cand_comp_score,
                    data_type="NUMERIC",
                    metadata={"candidate_id": cand_id_str},
                    trace_id=target_trace_id,
                    observation_id=obs_id,
                )

                if cand_self_corr_val is not None:
                    try:
                        LangfuseTracer.record_score(
                            name="self_correlation",
                            value=float(cand_self_corr_val),
                            data_type="NUMERIC",
                            metadata={"candidate_id": cand_id_str},
                            trace_id=target_trace_id,
                            observation_id=obs_id,
                        )
                    except ValueError, TypeError:
                        pass

                if not decision.passed and decision.rejection_reasons:
                    primary_fail = str(decision.rejection_reasons[0])
                    LangfuseTracer.record_score(
                        name="primary_failure_reason",
                        value=primary_fail,
                        data_type="CATEGORICAL",
                        metadata={"candidate_id": cand_id_str},
                        trace_id=target_trace_id,
                        observation_id=obs_id,
                    )

        if not batch_evals:
            output = _with_event(
                current,
                "evaluate",
                "EVALUATION_SKIPPED",
                status="NO_SUCCEEDED_SIMULATIONS",
            )
            if not current.candidate_queue and not current.next_candidate_queued:
                output["status"] = RunStatus.BLOCKED.value
            return output

        batch_summary: list[dict[str, Any]] = [
            {
                "candidate_id": item[0].candidate_id,
                "passed": item[2].passed,
                "sharpe": (item[1].metrics or {}).get("sharpe"),
                "fitness": (item[1].metrics or {}).get("fitness"),
                "turnover": (item[1].metrics or {}).get("turnover"),
                "rejection_reasons": item[2].rejection_reasons,
            }
            for item in batch_evals
        ]

        # [POLICY:BATCH_PRIMARY] Passed candidates first, ranked by composite score;
        # failed candidates are ranked by the same composite score (not raw Sharpe).
        def _composite_rank(
            x: tuple[
                AlphaCandidate,
                SimulationResult,
                EvaluationDecision,
                CandidateExperiment,
            ],
        ) -> float:
            return compute_candidate_composite_score(
                x[1].metrics or {}, x[1].checks, bool(x[2].passed)
            )

        passing_evals = [item for item in batch_evals if item[2].passed]
        ranked_pool = passing_evals or batch_evals
        best_item = max(ranked_pool, key=_composite_rank)
        best_cand, best_sim, best_dec, best_exp = best_item
        backlog_passed_ids = {
            item[0].candidate_id for item in passing_evals if item is not best_item
        }

        batch_feedback = (
            build_evaluation_reflection_feedback(
                best_cand.expression,
                best_sim.metrics,
                best_dec.rejection_reasons,
                policy=current.evaluation_policy,
            )
            if not best_dec.passed
            else None
        )
        best_comp_score = round(
            compute_candidate_composite_score(
                best_sim.metrics or {}, best_sim.checks, best_dec.passed
            ),
            4,
        )
        output = _with_event(
            current,
            "evaluate",
            "EVALUATION_COMPLETED",
            passed=best_dec.passed,
            rejection_reasons=best_dec.rejection_reasons,
            batch_evaluated=len(batch_evals),
            passing_count=len(passing_evals),
            reflection_feedback=batch_feedback,
            composite_score=best_comp_score,
        )
        output["candidate"] = best_cand.model_dump(mode="json")
        output["candidate_id"] = best_cand.candidate_id
        output["simulation"] = best_sim.model_dump(mode="json")
        output["evaluation"] = best_dec.model_dump(mode="json")
        output["rejection_reasons"] = list(best_dec.rejection_reasons)
        output["evaluation_status"] = "PASSED" if best_dec.passed else "FAILED"
        output["reflection_feedback"] = batch_feedback
        output["batch_summary"] = batch_summary
        output["batch_overview"] = batch_summary
        output["best_composite_score"] = best_comp_score
        best_sc = getattr(best_dec, "scorecard", {}) or {}
        if best_sc.get("self_correlation") is not None:
            output["self_correlation"] = best_sc.get("self_correlation")
        output["batch_count"] = len(batch_evals)
        output["passing_count"] = len(passing_evals)
        batch_quarantined = list(current.quarantined_fields or [])
        for b_cand, b_sim, b_dec, _ in batch_evals:
            if not b_dec.passed:
                b_checks = (
                    [
                        str(chk.get("name", "")).upper()
                        for chk in (b_sim.checks or [])
                        if chk.get("result") == "FAIL" or chk.get("passed") is False
                    ]
                    if b_sim and b_sim.checks
                    else []
                )
                b_metrics = b_sim.metrics if b_sim else {}
                b_pnl = float(b_metrics.get("pnl", 0.0) or 0.0)
                b_sharpe = float(b_metrics.get("sharpe", 0.0) or 0.0) if b_sim else 0.0
                if (
                    is_quarantine_trigger_failure(
                        b_dec.rejection_reasons,
                        b_checks,
                        pnl=b_pnl,
                        sharpe=b_sharpe,
                    )
                    and b_cand
                ):
                    b_culprits = extract_quarantine_culprits(
                        expression=b_cand.expression,
                        fault_culprit=(
                            getattr(b_dec.diagnostic_feedback, "fault_culprit", None)
                            if b_dec.diagnostic_feedback
                            else None
                        ),
                        reasons=b_dec.rejection_reasons,
                        failed_checks=b_checks,
                        catalog=current.catalog or default_catalog(),
                    )
                    for c in b_culprits:
                        if c not in batch_quarantined:
                            batch_quarantined.append(c)
        output["quarantined_fields"] = batch_quarantined
        if not best_dec.passed:
            best_fc = best_dec.failure_context or _build_evaluation_failure_context(
                current, best_dec.rejection_reasons, best_sim.metrics, best_sim.checks
            )
            output["failure_context"] = best_fc.model_dump(mode="json")
            culprits = list(current.diagnostic_culprits or [])
            for r in best_dec.rejection_reasons:
                if r not in culprits:
                    culprits.append(r)
            if best_dec.diagnostic_feedback and getattr(
                best_dec.diagnostic_feedback, "fault_culprit", None
            ):
                fc_val = getattr(best_dec.diagnostic_feedback, "fault_culprit")
                if fc_val and fc_val not in culprits:
                    culprits.append(fc_val)
            output["diagnostic_culprits"] = culprits
        output["current_experiment"] = best_exp.model_dump(mode="json")
        output["experiments"] = [
            *[e.model_dump(mode="json") for e in current.experiments],
            *[item[3].model_dump(mode="json") for item in batch_evals],
        ]
        # Clean candidate_queue: remove candidates already evaluated in this batch
        batch_evaluated_ids = {item[0].candidate_id for item in batch_evals}
        cleaned_queue: list[dict[str, Any]] = [
            q.model_dump(mode="json")
            for q in current.candidate_queue
            if q.candidate_id not in batch_evaluated_ids
        ]
        # Other passed batch members stay at the queue front (pre-evaluated backlog)
        # so persist_memory can restore them for optimize/robustness/promotion.
        passed_backlog = [
            item[0].model_dump(mode="json")
            for item in passing_evals
            if item[0].candidate_id in backlog_passed_ids
        ]
        cleaned_queue = [*passed_backlog, *cleaned_queue]
        output["candidate_queue"] = cleaned_queue
        # Preserve full candidate_batch and simulation_batch so LLM Strategist can inspect and evaluate all batch candidates
        output["candidate_batch"] = [
            item[0].model_dump(mode="json") for item in batch_evals
        ]
        output["simulation_batch"] = [
            item[1].model_dump(mode="json") for item in batch_evals
        ]
        output["status"] = RunStatus.RUNNING.value
        return output

    if current.simulation is None:
        output = _with_event(
            current, "evaluate", "EVALUATION_BLOCKED", reason="NO_RESULT"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.candidate is None:
        output = _with_event(
            current, "evaluate", "EVALUATION_BLOCKED", reason="MISSING_CANDIDATE"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    active_candidate = current.candidate
    if current.simulation.status != ExternalOperationStatus.SUCCEEDED:
        failure_code = (
            current.simulation.error_code
            or f"SIMULATION_{current.simulation.status.value}"
        )
        fc = current.simulation.failure_context or make_failure_context(
            current, failure_code
        )
        active_policy = current.evaluation_policy
        expr_str = active_candidate.expression
        try:
            single_diagnostics = build_simulation_diagnostics(
                current.simulation.checks,
                current.simulation.metrics,
                expr_str,
                policy=active_policy,
            )
        except TypeError:
            single_diagnostics = build_simulation_diagnostics(
                current.simulation.checks,
                current.simulation.metrics,
                expr_str,
            )
        cand_id = active_candidate.candidate_id
        pol_ver = (
            current.policy.version
            if (current.policy and current.policy.version)
            else "v1"
        )
        decision = EvaluationDecision(
            candidate_id=cand_id,
            policy_version=pol_ver,
            passed=False,
            rejection_reasons=[failure_code],
            failure_context=fc,
            diagnostic_feedback=single_diagnostics,
        )
        single_feedback: str | None = build_evaluation_reflection_feedback(
            active_candidate.expression,
            current.simulation.metrics if current.simulation else {},
            decision.rejection_reasons,
            policy=current.evaluation_policy,
        )
        evaluated_candidate = active_candidate.model_copy(
            update={"status": CandidateStatus.REJECTED_EARLY}
        )
        hyp_id = (
            current.current_hypothesis.hypothesis_id
            if current.current_hypothesis
            else "default-hypothesis"
        )
        matching_exps = [
            e
            for e in current.experiments
            if getattr(e, "hypothesis_id", None) == hyp_id
        ]
        parent_exp_id = (
            current.experiment_plan.parent_experiment_id
            if current.experiment_plan and current.experiment_plan.parent_experiment_id
            else (matching_exps[-1].experiment_id if matching_exps else None)
        )
        exp_type = (
            current.experiment_plan.experiment_type
            if current.experiment_plan
            else ExperimentType.INITIAL_ALPHA
        )
        exp = CandidateExperiment(
            candidate=evaluated_candidate,
            simulation=current.simulation,
            evaluation=decision,
            decision=decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=parent_exp_id,
            hypothesis_id=hyp_id,
            experiment_type=exp_type,
            metrics=dict(current.simulation.metrics or {}),
            rejection_reasons=list(decision.rejection_reasons),
            lineage=list(evaluated_candidate.lineage),
        )
        output = _with_event(
            current,
            "evaluate",
            "EVALUATION_COMPLETED",
            passed=False,
            rejection_reasons=decision.rejection_reasons,
            reflection_feedback=single_feedback,
        )
        output["evaluation"] = decision.model_dump(mode="json")
        output["evaluation_status"] = "FAILED"
        output["reflection_feedback"] = single_feedback
        if decision.failure_context is not None:
            output["failure_context"] = decision.failure_context.model_dump(mode="json")
        output["candidate"] = evaluated_candidate.model_dump(mode="json")
        output["current_experiment"] = exp.model_dump(mode="json")
        output["experiments"] = [
            *[e.model_dump(mode="json") for e in current.experiments],
            exp.model_dump(mode="json"),
        ]
        output["status"] = RunStatus.RUNNING.value
        directives = list(current.reflection_directives)
        if failure_code not in directives:
            directives.append(failure_code)
        output["reflection_directives"] = directives
        return output
    decision = (
        evaluation_agent.evaluate(
            candidate_id=active_candidate.candidate_id,
            simulation=current.simulation,
        )
        if evaluation_agent is not None
        else evaluate_simulation(
            candidate_id=active_candidate.candidate_id,
            metrics=current.simulation.metrics,
            metric_sets=current.simulation.metric_sets,
            policy=current.evaluation_policy,
            metrics_source=current.simulation.metrics_source,
            quality_grade=current.simulation.quality_grade,
            checks=current.simulation.checks,
            provenance=current.simulation.provenance,
            fitness_mode=current.simulation.fitness_mode,
            train_dataset_id=current.simulation.train_dataset_id,
            test_dataset_id=current.simulation.test_dataset_id,
            holdout_is_derived=current.simulation.holdout_is_derived,
        )
    )
    metric_quality_issue = _metric_quality_issue(current.simulation)
    if metric_quality_issue:
        decision = decision.model_copy(
            update={
                "passed": False,
                "rejection_reasons": [
                    *decision.rejection_reasons,
                    metric_quality_issue,
                ],
            }
        )
    # ADR-199: Gated Self-Correlation Check for Single IS-Passed Candidate
    single_self_corr_val: float | None = None
    if (
        decision.passed
        and current.simulation
        and current.simulation.alpha_id
        and browser is not None
        and hasattr(browser, "fetch_alpha_check")
    ):
        try:
            remote_checks = browser.fetch_alpha_check(current.simulation.alpha_id)
            if "SELF_CORRELATION" in remote_checks:
                sc_chk = remote_checks["SELF_CORRELATION"]
                if sc_chk.get("value") is not None:
                    try:
                        single_self_corr_val = float(sc_chk["value"])
                    except ValueError, TypeError:
                        pass
                updated_sc = dict(decision.scorecard or {})
                if single_self_corr_val is not None:
                    updated_sc["self_correlation"] = single_self_corr_val
                if sc_chk.get("result") == "FAIL":
                    decision = decision.model_copy(
                        update={
                            "passed": False,
                            "scorecard": updated_sc,
                            "rejection_reasons": [
                                *decision.rejection_reasons,
                                f"WQ_CHECK_FAILED:SELF_CORRELATION (score={single_self_corr_val})",
                            ],
                        }
                    )
                elif single_self_corr_val is not None:
                    decision = decision.model_copy(update={"scorecard": updated_sc})
        except Exception as exc:
            logger.debug(
                "Failed gated self-correlation check for single alpha %s: %s",
                current.simulation.alpha_id,
                exc,
            )

    single_feedback = (
        build_evaluation_reflection_feedback(
            active_candidate.expression,
            current.simulation.metrics if current.simulation else {},
            decision.rejection_reasons,
            policy=current.evaluation_policy,
        )
        if not decision.passed
        else None
    )
    active_policy = current.evaluation_policy
    try:
        single_diagnostics = build_simulation_diagnostics(
            current.simulation.checks,
            current.simulation.metrics,
            active_candidate.expression,
            policy=active_policy,
        )
    except TypeError:
        single_diagnostics = build_simulation_diagnostics(
            current.simulation.checks,
            current.simulation.metrics,
            active_candidate.expression,
        )
    if single_diagnostics:
        decision = decision.model_copy(
            update={"diagnostic_feedback": single_diagnostics}
        )
    if not decision.passed and decision.failure_context is None:
        fc = _build_evaluation_failure_context(
            current,
            decision.rejection_reasons,
            current.simulation.metrics if current.simulation else {},
            current.simulation.checks if current.simulation else [],
        )
        decision = decision.model_copy(update={"failure_context": fc})
    output = _with_event(
        current,
        "evaluate",
        "EVALUATION_COMPLETED",
        passed=decision.passed,
        rejection_reasons=decision.rejection_reasons,
        reflection_feedback=single_feedback,
    )
    output["evaluation"] = decision.model_dump(mode="json")
    output["evaluation_status"] = "PASSED" if decision.passed else "FAILED"
    output["reflection_feedback"] = single_feedback
    output["quarantined_fields"] = list(current.quarantined_fields or [])
    if single_self_corr_val is not None:
        output["self_correlation"] = single_self_corr_val
    if not decision.passed:
        if decision.failure_context is not None:
            output["failure_context"] = decision.failure_context.model_dump(mode="json")
        culprits = list(current.diagnostic_culprits or [])
        for r in decision.rejection_reasons:
            if r not in culprits:
                culprits.append(r)
        if decision.diagnostic_feedback and getattr(
            decision.diagnostic_feedback, "fault_culprit", None
        ):
            fc_val = getattr(decision.diagnostic_feedback, "fault_culprit")
            if fc_val and fc_val not in culprits:
                culprits.append(fc_val)
        output["diagnostic_culprits"] = culprits

        failed_chks = (
            [
                str(chk.get("name", "")).upper()
                for chk in current.simulation.checks
                if chk.get("result") == "FAIL"
            ]
            if current.simulation and current.simulation.checks
            else []
        )
        sim_metrics = current.simulation.metrics if current.simulation else {}
        cand_pnl = float(sim_metrics.get("pnl", 0.0) or 0.0)
        cand_sharpe = (
            float(sim_metrics.get("sharpe", 0.0) or 0.0) if current.simulation else 0.0
        )
        if is_quarantine_trigger_failure(
            decision.rejection_reasons,
            failed_chks,
            pnl=cand_pnl,
            sharpe=cand_sharpe,
        ):
            q_culprits = extract_quarantine_culprits(
                expression=active_candidate.expression,
                fault_culprit=(
                    getattr(decision.diagnostic_feedback, "fault_culprit", None)
                    if decision.diagnostic_feedback
                    else None
                ),
                reasons=decision.rejection_reasons,
                failed_checks=failed_chks,
                catalog=current.catalog or default_catalog(),
            )
            if q_culprits:
                existing_q = list(current.quarantined_fields or [])
                new_q = [c for c in q_culprits if c not in existing_q]
                if new_q:
                    output["quarantined_fields"] = existing_q + new_q
    evaluated_candidate = active_candidate.model_copy(
        update={"status": CandidateStatus.EVALUATED}
    )
    output["candidate"] = evaluated_candidate.model_dump(mode="json")

    hyp_id = (
        current.current_hypothesis.hypothesis_id
        if current.current_hypothesis
        else "default-hypothesis"
    )
    matching_exps = [
        e for e in current.experiments if getattr(e, "hypothesis_id", None) == hyp_id
    ]
    parent_exp_id = (
        current.experiment_plan.parent_experiment_id
        if current.experiment_plan and current.experiment_plan.parent_experiment_id
        else (matching_exps[-1].experiment_id if matching_exps else None)
    )
    exp_type = (
        current.experiment_plan.experiment_type
        if current.experiment_plan
        else ExperimentType.INITIAL_ALPHA
    )

    new_experiment = CandidateExperiment(
        candidate=evaluated_candidate,
        simulation=current.simulation,
        evaluation=decision,
        decision=decision,
        experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
        parent_experiment_id=parent_exp_id,
        hypothesis_id=hyp_id,
        experiment_type=exp_type,
        metrics=dict(current.simulation.metrics),
        rejection_reasons=list(decision.rejection_reasons),
        lineage=list(evaluated_candidate.lineage),
    )

    output["experiments"] = [
        *[experiment.model_dump(mode="json") for experiment in current.experiments],
        new_experiment.model_dump(mode="json"),
    ]
    output["current_experiment"] = new_experiment.model_dump(mode="json")
    output["candidate_batch"] = []
    output["simulation_batch"] = []
    output["status"] = RunStatus.RUNNING.value
    return output


def _evaluate(
    state: GraphState,
    evaluation_agent: EvaluationAgent | None = None,
    browser: Any | None = None,
) -> GraphState:
    output = _evaluate_impl(state, evaluation_agent=evaluation_agent, browser=browser)
    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    return output


def _analyze(state: GraphState, generator: AlphaGenerator | None = None) -> GraphState:
    current = GraphStateModel.from_state(state)
    if _run_budget_expired(current):
        output = _with_event(
            current,
            "analyze",
            "BUDGET_EXCEEDED",
            budget="duration",
        )
        output["status"] = RunStatus.BLOCKED.value
        output["errors"] = bound_errors(
            [*current.errors, "run duration budget exceeded during analysis"]
        )
        return output
    if not current.experiments:
        return _with_event(
            current, "analyze", "ANALYSIS_SKIPPED", reason="NO_EXPERIMENTS"
        )

    target_exp = None
    if current.current_experiment is not None:
        target_exp = current.current_experiment
    elif current.candidate is not None:
        matching_exps = [
            e
            for e in current.experiments
            if e.candidate
            and e.candidate.candidate_id == current.candidate.candidate_id
        ]
        if matching_exps:
            target_exp = matching_exps[-1]
    if target_exp is None:
        target_exp = current.experiments[-1]

    latest_exp = target_exp
    prior_exps = [
        e for e in current.experiments if e.experiment_id != latest_exp.experiment_id
    ]
    analyzer = ExperimentAnalyzer()
    analysis_res = analyzer.analyze(
        latest_exp,
        prior_experiments=prior_exps,
        hypothesis=current.current_hypothesis,
        policy=current.evaluation_policy,
    )

    findings = list(current.findings)
    synthesizer: FindingSynthesizer | None = None
    new_finding: ResearchFinding | None = None
    if current.current_hypothesis:
        active_policy = getattr(current, "policy", None) or getattr(
            current, "evaluation_policy", None
        )
        synthesizer = FindingSynthesizer(generator=generator, policy=active_policy)
        new_finding = synthesizer.synthesize(
            hypothesis=current.current_hypothesis,
            experiments=current.experiments,
            prior_findings=findings,
            policy=active_policy,
            trace_metadata={
                "run_id": current.run_id,
                "iteration_id": current.iteration_id,
            },
        )
        if new_finding:
            existing_idx = next(
                (
                    i
                    for i, f in enumerate(findings)
                    if f.hypothesis_id == new_finding.hypothesis_id
                ),
                None,
            )
            if existing_idx is not None:
                findings[existing_idx] = new_finding
            else:
                findings.append(new_finding)

    # Extract reflection directives and diagnostic culprits to close the feedback loop
    curr_hyp_id = (
        current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    )
    exp_hyp_id = getattr(latest_exp, "hypothesis_id", None)
    if curr_hyp_id and exp_hyp_id and curr_hyp_id != exp_hyp_id:
        updated_directives = []
        updated_culprits = []
    else:
        updated_directives = list(current.reflection_directives)
        updated_culprits = list(current.diagnostic_culprits)

    extracted_directives: list[str] = []
    if synthesizer is not None and synthesizer.last_reflection is not None:
        extracted_directives = list(synthesizer.last_reflection.next_actions)
        fallback_actions = {
            "Reject scalar max/min clamps on normalized signals and use a catalog-valid temporal operator.",
            "Do not select candidates with incomplete or suspect metrics for further mutation.",
            "Change the signal family and verify cross-sectional dispersion before another simulation.",
            "Use a horizon-aligned persistence mechanism and verify turnover before retaining the family.",
            "Pivot to an orthogonal field family aligned with the hypothesis instead of repeating the failed topology.",
            "Test an orthogonal catalog-supported field family aligned with the economic hypothesis.",
            "Verify metric completeness and cross-sectional dispersion before continuing the loop.",
        }
        is_empty_or_fallback = (not extracted_directives) or set(
            extracted_directives
        ).issubset(fallback_actions)
        if is_empty_or_fallback:
            conclusion_directives: list[str] = []
            for text_source in (
                synthesizer.last_reflection.conclusion,
                synthesizer.last_reflection.evidence_summary,
            ):
                if not text_source:
                    continue
                sentences = re.split(r"(?<=[.!?])\s+|\n+", str(text_source).strip())
                for s in sentences:
                    clean = s.strip("- *•\t\r\n")
                    if len(clean) > 10 and clean not in conclusion_directives:
                        conclusion_directives.append(clean)
            if conclusion_directives:
                extracted_directives = conclusion_directives
            elif (
                not extracted_directives
                and new_finding is not None
                and new_finding.recommended_next_actions
            ):
                extracted_directives = list(new_finding.recommended_next_actions)
    elif new_finding is not None and new_finding.recommended_next_actions:
        extracted_directives = list(new_finding.recommended_next_actions)

    for directive in extracted_directives:
        d_clean = str(directive).strip()
        if d_clean and d_clean not in updated_directives:
            updated_directives.append(d_clean)
    if len(updated_directives) > 4:
        updated_directives = updated_directives[-4:]

    extracted_culprit: str | None = None
    if (
        analysis_res.diagnostic_report is not None
        and analysis_res.diagnostic_report.fault_culprit
    ):
        extracted_culprit = analysis_res.diagnostic_report.fault_culprit
    elif (
        synthesizer is not None
        and synthesizer.last_diagnostic_report is not None
        and synthesizer.last_diagnostic_report.fault_culprit
    ):
        extracted_culprit = synthesizer.last_diagnostic_report.fault_culprit

    if extracted_culprit:
        c_clean = str(extracted_culprit).strip()
        if c_clean and c_clean not in updated_culprits:
            updated_culprits.append(c_clean)

    # Evaluation failure and offending unnormalized fields identification
    eval_passed: bool = True
    if current.evaluation is not None:
        eval_passed = bool(current.evaluation.passed)
    elif latest_exp.passed is not None:
        eval_passed = bool(latest_exp.passed)
    elif analysis_res.passed is not None:
        eval_passed = bool(analysis_res.passed)

    failure_indicators: list[str] = []
    if current.evaluation and current.evaluation.rejection_reasons:
        failure_indicators.extend(current.evaluation.rejection_reasons)
    if latest_exp.rejection_reasons:
        failure_indicators.extend(latest_exp.rejection_reasons)
    if analysis_res.failure_modes:
        failure_indicators.extend(analysis_res.failure_modes)
    if analysis_res.diagnostic_report is not None:
        if analysis_res.diagnostic_report.stability_flag:
            failure_indicators.append(analysis_res.diagnostic_report.stability_flag)
        if analysis_res.diagnostic_report.root_cause_attribution:
            failure_indicators.append(
                analysis_res.diagnostic_report.root_cause_attribution
            )

    has_concentrated_weight = any(
        "CONCENTRATED_WEIGHT" in str(r).upper() for r in failure_indicators
    )

    eval_metrics: dict[str, float] = {}
    if latest_exp.metrics:
        eval_metrics.update(latest_exp.metrics)
    elif analysis_res.metrics:
        eval_metrics.update(analysis_res.metrics)
    if current.simulation and current.simulation.metrics:
        eval_metrics.update(current.simulation.metrics)
    if current.evaluation and getattr(current.evaluation, "scorecard", None):
        eval_metrics.update(current.evaluation.scorecard)

    sharpe_metric = eval_metrics.get(
        "sharpe",
        eval_metrics.get("test_sharpe", eval_metrics.get("train_sharpe")),
    )
    has_severe_negative = False
    if sharpe_metric is not None:
        try:
            has_severe_negative = float(sharpe_metric) <= -0.50
        except TypeError, ValueError:
            pass

    evaluation_failed = (
        (not eval_passed) or has_concentrated_weight or has_severe_negative
    )

    updated_excluded_fields = list(getattr(current, "excluded_field_names", []) or [])
    offending_fields: list[str] = []

    if evaluation_failed:
        active_catalog = current.catalog or default_catalog()
        catalog_field_names_lower = (
            {f.name.lower(): f.name for f in active_catalog.fields}
            if active_catalog
            else {}
        )
        unnormalized_accounting_fields = {
            "ebit",
            "sales",
            "debt",
            "assets",
            "cashflow",
            "cashflow_op",
            "net_income",
            "capex",
            "revenue",
            "operating_income",
            "gross_profit",
            "inventory",
            "liabilities",
            "retained_earnings",
            "total_debt",
            "enterprise_value",
            "market_cap",
            "free_cash_flow",
            "fcf",
            "ebitda",
            "book_value",
            "working_capital",
        }
        all_target_field_names = (
            set(catalog_field_names_lower.keys()) | unnormalized_accounting_fields
        )

        offending_fields = []

        # 1. From synthesizer.last_reflection.tags
        if synthesizer is not None and synthesizer.last_reflection is not None:
            for tag in synthesizer.last_reflection.tags:
                tag_clean = str(tag).strip().lower()
                if tag_clean in all_target_field_names:
                    canonical_name = catalog_field_names_lower.get(tag_clean, tag_clean)
                    if canonical_name not in offending_fields:
                        offending_fields.append(canonical_name)

        # 2. From analysis_res.diagnostic_report.fault_culprit
        fault_culprit = (
            analysis_res.diagnostic_report.fault_culprit
            if analysis_res.diagnostic_report
            else (
                synthesizer.last_diagnostic_report.fault_culprit
                if synthesizer and synthesizer.last_diagnostic_report
                else None
            )
        )
        if fault_culprit:
            culprit_str = str(fault_culprit).strip()
            culprit_lower = culprit_str.lower()
            if culprit_lower in all_target_field_names:
                canonical_name = catalog_field_names_lower.get(
                    culprit_lower, culprit_lower
                )
                if canonical_name not in offending_fields:
                    offending_fields.append(canonical_name)
            else:
                _protected_group_and_market_fields = {
                    "subindustry",
                    "industry",
                    "sector",
                    "market",
                    "exchange",
                    "country",
                    "currency",
                    "close",
                    "open",
                    "high",
                    "low",
                    "volume",
                    "vwap",
                    "returns",
                    "adv20",
                    "cap",
                    "sharesout",
                }
                culprit_tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", culprit_str)
                for tok in culprit_tokens:
                    tok_lower = tok.lower()
                    if (
                        tok_lower in all_target_field_names
                        and tok_lower not in _protected_group_and_market_fields
                    ):
                        canonical_name = catalog_field_names_lower.get(
                            tok_lower, tok_lower
                        )
                        if canonical_name not in offending_fields:
                            offending_fields.append(canonical_name)

        # 3. From current candidate expression tokens if expression contains raw unnormalized fields
        cand_expr = (
            current.candidate.expression
            if current.candidate and current.candidate.expression
            else (latest_exp.candidate.expression if latest_exp.candidate else "")
        )
        if cand_expr and (has_concentrated_weight or has_severe_negative):
            _protected_group_and_market_fields = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "exchange",
                "country",
                "currency",
                "close",
                "open",
                "high",
                "low",
                "volume",
                "vwap",
                "returns",
                "adv20",
                "cap",
                "sharesout",
            }
            is_scale_normalized = has_division_operator(cand_expr)
            tokens = re.findall(r"\b[a-zA-Z_][a-zA-Z0-9_]*\b", cand_expr)
            for tok in tokens:
                tok_lower = tok.lower()
                if (
                    tok_lower in unnormalized_accounting_fields
                    or (not is_scale_normalized and tok_lower in all_target_field_names)
                ) and tok_lower not in _protected_group_and_market_fields:
                    canonical_name = catalog_field_names_lower.get(tok_lower, tok_lower)
                    if canonical_name not in offending_fields:
                        offending_fields.append(canonical_name)

        for f in offending_fields:
            f_clean = str(f).strip()
            _protected_fields_lower = {
                "subindustry",
                "industry",
                "sector",
                "market",
                "exchange",
                "country",
                "currency",
                "close",
                "open",
                "high",
                "low",
                "volume",
                "vwap",
                "returns",
                "adv20",
                "cap",
                "sharesout",
            }
            if f_clean and f_clean.lower() not in _protected_fields_lower:
                if f_clean not in updated_excluded_fields:
                    updated_excluded_fields.append(f_clean)
            if f_clean and f_clean not in updated_culprits:
                updated_culprits.append(f_clean)

    output = _with_event(
        current,
        "analyze",
        "EXPERIMENT_ANALYZED",
        experiment_id=latest_exp.experiment_id,
        analysis=analysis_res.analysis_summary,
        trend=analysis_res.trend_vs_parent,
        fault_culprit=analysis_res.diagnostic_report.fault_culprit
        if analysis_res.diagnostic_report
        else None,
        stability_flag=analysis_res.diagnostic_report.stability_flag
        if analysis_res.diagnostic_report
        else None,
    )
    updated_exp = latest_exp.model_copy(
        update={"analysis": analysis_res.analysis_summary}
    )
    output["experiments"] = [
        (
            updated_exp.model_dump(mode="json")
            if e.experiment_id == latest_exp.experiment_id
            else e.model_dump(mode="json")
        )
        for e in current.experiments
    ]
    output["candidate"] = (
        current.candidate.model_dump(mode="json") if current.candidate else None
    )
    if current.evaluation is not None:
        output["evaluation"] = current.evaluation.model_dump(mode="json")
    output["current_experiment"] = updated_exp.model_dump(mode="json")
    output["findings"] = [f.model_dump(mode="json") for f in findings]
    if analysis_res.diagnostic_report is not None:
        output["diagnostic_report"] = analysis_res.diagnostic_report.model_dump(
            mode="json"
        )
    output["reflection_directives"] = updated_directives
    output["diagnostic_culprits"] = updated_culprits
    output["excluded_field_names"] = updated_excluded_fields

    suspect_quarantine = [
        f
        for f in offending_fields
        if any(
            pat in f.lower()
            for pat in ("_derivative", "_diff", "_change", "revision_rank", "sparse")
        )
    ]
    if suspect_quarantine:
        output["quarantined_fields"] = list(
            dict.fromkeys((current.quarantined_fields or []) + suspect_quarantine)
        )
    else:
        output["quarantined_fields"] = list(current.quarantined_fields or [])

    if (
        current.data_cartography_contract is not None
        and current.current_hypothesis is not None
    ):
        from brain_research.application.cartography_context import (
            cartography_context_identity,
        )
        from brain_research.domain.alpha import resolve_active_catalog

        active_cat = resolve_active_catalog(current.catalog)
        all_restricted = [
            *updated_excluded_fields,
            *output["quarantined_fields"],
        ]
        restricted_lower = {str(f).casefold() for f in all_restricted if f}
        rem_fields = [
            f
            for f in current.data_cartography_contract.final_selected_fields
            if f in active_cat.field_names and f.casefold() not in restricted_lower
        ]
        updated_mappings = [
            m.model_copy(
                update={
                    "selected_fields": [f for f in m.selected_fields if f in rem_fields]
                }
            )
            for m in current.data_cartography_contract.mapped_concepts
        ]
        if rem_fields and all(m.selected_fields for m in updated_mappings):
            updated_contract = current.data_cartography_contract.model_copy(
                update={
                    "final_selected_fields": rem_fields,
                    "mapped_concepts": updated_mappings,
                    "field_specifications": {
                        k: v
                        for k, v in current.data_cartography_contract.field_specifications.items()
                        if k in rem_fields
                    },
                }
            )
            output["data_cartography_contract"] = updated_contract.model_dump(
                mode="json"
            )
            output["selected_prompt_fields"] = list(rem_fields)
            output["cartography_context_hash"] = cartography_context_identity(
                current.current_hypothesis,
                current.hypothesis_card,
                active_cat,
                current.simulation_settings,
                all_restricted,
            )

    if eval_passed and not evaluation_failed:
        output["workflow_mode"] = "exploitation"
        parent_cand = latest_exp.candidate or current.candidate
        if parent_cand:
            output["parent_candidate"] = (
                parent_cand.model_dump(mode="json")
                if hasattr(parent_cand, "model_dump")
                else cast(dict[str, Any], parent_cand)
            )
    return output


def _analyze_node(
    generator: AlphaGenerator | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the analysis node with generator injected for dynamic reflection."""
    return lambda state: _analyze(state, generator=generator)
