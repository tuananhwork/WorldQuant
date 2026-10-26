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
from brain_research.domain.policy_thresholds import resolve_policy_thresholds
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


class _EvaluateStage:
    """Phase state for one _evaluate_impl pass (method-object form of the former function)."""

    def __init__(self, evaluation_agent: Any = None, browser: Any = None) -> None:
        self.evaluation_agent = evaluation_agent
        self.browser = browser

    def run(self, state: GraphState) -> GraphState:
        self.state = state
        self.current = GraphStateModel.from_state(self.state)

        if self.current.simulation_batch:
            self.cand_map = {c.candidate_id: c for c in self.current.candidate_batch}
            if (
                self.current.candidate
                and self.current.candidate.candidate_id not in self.cand_map
            ):
                self.cand_map[self.current.candidate.candidate_id] = (
                    self.current.candidate
                )

            self.hyp_id = (
                self.current.current_hypothesis.hypothesis_id
                if self.current.current_hypothesis
                else "default-hypothesis"
            )
            self.matching_exps = [
                e
                for e in self.current.experiments
                if getattr(e, "hypothesis_id", None) == self.hyp_id
            ]
            self.parent_exp_id = (
                self.current.experiment_plan.parent_experiment_id
                if self.current.experiment_plan
                and self.current.experiment_plan.parent_experiment_id
                else (
                    self.matching_exps[-1].experiment_id if self.matching_exps else None
                )
            )
            self.exp_type = (
                self.current.experiment_plan.experiment_type
                if self.current.experiment_plan
                else ExperimentType.INITIAL_ALPHA
            )

            from brain_research.application.tracing import (
                LangfuseTracer,
                get_active_trace_context,
            )

            self.eval_trace_ctx = get_active_trace_context() or self.state.get(
                "trace_context"
            )
            self.batch_evals: list[
                tuple[
                    AlphaCandidate,
                    SimulationResult,
                    EvaluationDecision,
                    CandidateExperiment,
                ]
            ] = []
            for self.sim_res in self.current.simulation_batch:
                self.raw_cand = (
                    self.cand_map.get(self.sim_res.candidate_id)
                    or self.current.candidate
                )
                self.cand_id_str = (
                    self.raw_cand.candidate_id
                    if self.raw_cand
                    else (
                        self.current.candidate.candidate_id
                        if self.current.candidate
                        else self.sim_res.candidate_id
                    )
                )
                self.cand_expr_str = (
                    self.raw_cand.expression
                    if self.raw_cand
                    else (
                        self.current.candidate.expression
                        if self.current.candidate
                        else ""
                    )
                )
                self.cand: AlphaCandidate = (
                    self.raw_cand
                    if self.raw_cand is not None
                    else AlphaCandidate(
                        candidate_id=self.cand_id_str,
                        expression=self.cand_expr_str or "UNKNOWN",
                        fingerprint=hashlib.sha256(
                            (self.cand_expr_str or self.cand_id_str).encode()
                        ).hexdigest()[:16],
                    )
                )

                with LangfuseTracer.trace_span(
                    name=f"evaluate_alpha:{self.cand_id_str}",
                    input_data={
                        "candidate_id": self.cand_id_str,
                        "expression": self.cand_expr_str,
                        "simulation_status": self.sim_res.status.value
                        if hasattr(self.sim_res.status, "value")
                        else str(self.sim_res.status),
                        "sim_metrics": self.sim_res.metrics,
                    },
                    metadata={
                        "candidate_id": self.cand_id_str,
                        "operation_key": self.sim_res.operation_key,
                    },
                    trace_context=self.eval_trace_ctx,
                ) as self.eval_span_obs:
                    if self.sim_res.status != ExternalOperationStatus.SUCCEEDED:
                        self.failure_code = (
                            self.sim_res.error_code
                            or f"SIMULATION_{self.sim_res.status.value}"
                        )
                        self.fc = self.sim_res.failure_context or make_failure_context(
                            self.current, self.failure_code
                        )
                        self.active_policy = self.current.evaluation_policy
                        self.expr_str = self.cand.expression
                        self.diagnostics = build_simulation_diagnostics(
                            self.sim_res.checks,
                            self.sim_res.metrics,
                            self.expr_str,
                            policy=self.active_policy,
                        )
                        self.pol_ver = (
                            self.current.policy.version
                            if (self.current.policy and self.current.policy.version)
                            else "v1"
                        )
                        self.decision = EvaluationDecision(
                            candidate_id=self.cand_id_str,
                            policy_version=self.pol_ver,
                            passed=False,
                            rejection_reasons=[self.failure_code],
                            failure_context=self.fc,
                            diagnostic_feedback=self.diagnostics,
                        )
                        self.evaluated_candidate = self.cand.model_copy(
                            update={"status": CandidateStatus.REJECTED_EARLY}
                        )
                        self.exp = CandidateExperiment(
                            candidate=self.evaluated_candidate,
                            simulation=self.sim_res,
                            evaluation=self.decision,
                            decision=self.decision,
                            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                            parent_experiment_id=self.parent_exp_id,
                            hypothesis_id=self.hyp_id,
                            experiment_type=self.exp_type,
                            metrics=dict(self.sim_res.metrics or {}),
                            rejection_reasons=list(self.decision.rejection_reasons),
                            lineage=list(self.evaluated_candidate.lineage),
                        )
                        self.batch_evals.append(
                            (
                                self.evaluated_candidate,
                                self.sim_res,
                                self.decision,
                                self.exp,
                            )
                        )
                        if self.eval_span_obs is not None and hasattr(
                            self.eval_span_obs, "update"
                        ):
                            try:
                                self.eval_span_obs.update(
                                    output={
                                        "passed": False,
                                        "verdict": "REJECTED",
                                        "rejection_reasons": self.decision.rejection_reasons,
                                    }
                                )
                            except Exception:
                                logger.debug(
                                    "Suppressed exception in _evaluate_impl()",
                                    exc_info=True,
                                )
                                pass

                        self.obs_id = (
                            getattr(self.eval_span_obs, "id", None)
                            if self.eval_span_obs is not None
                            else None
                        )
                        self.target_trace_id = None
                        if isinstance(self.eval_trace_ctx, dict):
                            self.target_trace_id = self.eval_trace_ctx.get("trace_id")
                        elif self.eval_trace_ctx is not None:
                            self.target_trace_id = getattr(
                                self.eval_trace_ctx, "trace_id", None
                            )
                        if not self.target_trace_id and self.eval_span_obs is not None:
                            self.target_trace_id = getattr(
                                self.eval_span_obs, "trace_id", None
                            )

                        LangfuseTracer.record_score(
                            name="evaluation_passed",
                            value=False,
                            data_type="BOOLEAN",
                            metadata={"candidate_id": self.cand_id_str},
                            trace_id=self.target_trace_id,
                            observation_id=self.obs_id,
                        )
                        LangfuseTracer.record_score(
                            name="evaluation_verdict",
                            value="REJECTED",
                            data_type="CATEGORICAL",
                            metadata={"candidate_id": self.cand_id_str},
                            trace_id=self.target_trace_id,
                            observation_id=self.obs_id,
                        )
                        continue

                    self.metric_quality_issue = _metric_quality_issue(self.sim_res)
                    self.decision = (
                        self.evaluation_agent.evaluate(
                            candidate_id=self.cand.candidate_id,
                            simulation=self.sim_res,
                        )
                        if self.evaluation_agent is not None
                        else evaluate_simulation(
                            candidate_id=self.cand.candidate_id,
                            metrics=self.sim_res.metrics,
                            metric_sets=self.sim_res.metric_sets,
                            policy=self.current.evaluation_policy,
                            metrics_source=self.sim_res.metrics_source,
                            quality_grade=self.sim_res.quality_grade,
                            checks=self.sim_res.checks,
                            provenance=self.sim_res.provenance,
                            fitness_mode=self.sim_res.fitness_mode,
                            train_dataset_id=self.sim_res.train_dataset_id,
                            test_dataset_id=self.sim_res.test_dataset_id,
                            holdout_is_derived=self.sim_res.holdout_is_derived,
                        )
                    )
                    self.active_policy = self.current.evaluation_policy
                    self.diagnostics = build_simulation_diagnostics(
                        self.sim_res.checks,
                        self.sim_res.metrics,
                        self.cand.expression,
                        policy=self.active_policy,
                    )
                    if self.metric_quality_issue:
                        self.decision = self.decision.model_copy(
                            update={
                                "passed": False,
                                "rejection_reasons": [
                                    *self.decision.rejection_reasons,
                                    self.metric_quality_issue,
                                ],
                            }
                        )
                    if self.diagnostics:
                        self.decision = self.decision.model_copy(
                            update={"diagnostic_feedback": self.diagnostics}
                        )
                    self.evaluated_candidate = self.cand.model_copy(
                        update={"status": CandidateStatus.EVALUATED}
                    )
                    self.exp = CandidateExperiment(
                        candidate=self.evaluated_candidate,
                        simulation=self.sim_res,
                        evaluation=self.decision,
                        decision=self.decision,
                        experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                        parent_experiment_id=self.parent_exp_id,
                        hypothesis_id=self.hyp_id,
                        experiment_type=self.exp_type,
                        metrics=dict(self.sim_res.metrics),
                        rejection_reasons=list(self.decision.rejection_reasons),
                        lineage=list(self.evaluated_candidate.lineage),
                    )
                    self.cand_checks_summary = {
                        str(c.get("name", "")): str(c.get("result", ""))
                        for c in (self.sim_res.checks or [])
                        if isinstance(c, dict) and c.get("name")
                    }
                    # ADR-199: Gated Self-Correlation Check for IS-Passed Alphas
                    self.cand_self_corr_val: float | None = None
                    if (
                        self.decision.passed
                        and self.cand_checks_summary.get("SELF_CORRELATION")
                        == "PENDING"
                        and self.sim_res.alpha_id
                        and self.browser is not None
                        and hasattr(self.browser, "fetch_alpha_check")
                    ):
                        try:
                            self.remote_checks = self.browser.fetch_alpha_check(
                                self.sim_res.alpha_id
                            )
                            if "SELF_CORRELATION" in self.remote_checks:
                                self.sc_chk = self.remote_checks["SELF_CORRELATION"]
                                self.cand_checks_summary["SELF_CORRELATION"] = str(
                                    self.sc_chk.get("result", "PENDING")
                                )
                                if self.sc_chk.get("value") is not None:
                                    try:
                                        self.cand_self_corr_val = float(
                                            self.sc_chk["value"]
                                        )
                                    except ValueError, TypeError:
                                        pass
                                self.updated_scorecard = dict(
                                    self.decision.scorecard or {}
                                )
                                if self.cand_self_corr_val is not None:
                                    self.updated_scorecard["self_correlation"] = (
                                        self.cand_self_corr_val
                                    )
                                if self.sc_chk.get("result") == "FAIL":
                                    self.decision = self.decision.model_copy(
                                        update={
                                            "passed": False,
                                            "scorecard": self.updated_scorecard,
                                            "rejection_reasons": [
                                                *self.decision.rejection_reasons,
                                                f"WQ_CHECK_FAILED:SELF_CORRELATION (score={self.cand_self_corr_val})",
                                            ],
                                        }
                                    )
                                elif self.cand_self_corr_val is not None:
                                    self.decision = self.decision.model_copy(
                                        update={"scorecard": self.updated_scorecard}
                                    )
                        except Exception as exc:
                            logger.debug(
                                "Failed gated self-correlation check for alpha %s: %s",
                                self.sim_res.alpha_id,
                                exc,
                            )
                    self.exp = self.exp.model_copy(
                        update={
                            "evaluation": self.decision,
                            "decision": self.decision,
                            "rejection_reasons": list(self.decision.rejection_reasons),
                        }
                    )
                    self.batch_evals.append(
                        (
                            self.evaluated_candidate,
                            self.sim_res,
                            self.decision,
                            self.exp,
                        )
                    )
                    self.cand_units_msg = next(
                        (
                            c.get("message")
                            for c in (self.sim_res.checks or [])
                            if isinstance(c, dict)
                            and c.get("name") == "UNITS"
                            and c.get("message")
                        ),
                        None,
                    )
                    self.cand_comp_score = round(
                        compute_candidate_composite_score(
                            self.sim_res.metrics or {},
                            self.sim_res.checks,
                            self.decision.passed,
                        ),
                        4,
                    )
                    if self.eval_span_obs is not None and hasattr(
                        self.eval_span_obs, "update"
                    ):
                        try:
                            self.eval_span_obs.update(
                                output={
                                    "passed": self.decision.passed,
                                    "verdict": "PASSED"
                                    if self.decision.passed
                                    else "REJECTED",
                                    "sharpe": (self.sim_res.metrics or {}).get(
                                        "sharpe"
                                    ),
                                    "fitness": (self.sim_res.metrics or {}).get(
                                        "fitness"
                                    ),
                                    "turnover": (self.sim_res.metrics or {}).get(
                                        "turnover"
                                    ),
                                    "returns": (self.sim_res.metrics or {}).get(
                                        "returns"
                                    ),
                                    "pnl": (self.sim_res.metrics or {}).get("pnl"),
                                    "composite_score": self.cand_comp_score,
                                    "self_correlation": self.cand_self_corr_val,
                                    "rejection_reasons": self.decision.rejection_reasons,
                                    "checks_summary": self.cand_checks_summary,
                                    "units_warning": self.cand_units_msg,
                                }
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in _evaluate_impl()",
                                exc_info=True,
                            )
                            pass

                    self.obs_id = (
                        getattr(self.eval_span_obs, "id", None)
                        if self.eval_span_obs is not None
                        else None
                    )
                    self.target_trace_id = None
                    if isinstance(self.eval_trace_ctx, dict):
                        self.target_trace_id = self.eval_trace_ctx.get("trace_id")
                    elif self.eval_trace_ctx is not None:
                        self.target_trace_id = getattr(
                            self.eval_trace_ctx, "trace_id", None
                        )
                    if not self.target_trace_id and self.eval_span_obs is not None:
                        self.target_trace_id = getattr(
                            self.eval_span_obs, "trace_id", None
                        )

                    self.sim_m = self.sim_res.metrics or {}
                    self.sharpe_val = self.sim_m.get("sharpe")
                    self.fitness_val = self.sim_m.get("fitness")
                    self.turnover_val = self.sim_m.get("turnover")
                    self.margin_val = self.sim_m.get("margin")
                    self.max_dd_val = (
                        self.sim_m.get("drawdown")
                        if self.sim_m.get("drawdown") is not None
                        else self.sim_m.get("draw_down")
                    )
                    self.verdict_str = "PASSED" if self.decision.passed else "REJECTED"

                    LangfuseTracer.record_score(
                        name="evaluation_passed",
                        value=bool(self.decision.passed),
                        data_type="BOOLEAN",
                        metadata={"candidate_id": self.cand_id_str},
                        trace_id=self.target_trace_id,
                        observation_id=self.obs_id,
                    )
                    LangfuseTracer.record_score(
                        name="evaluation_verdict",
                        value=self.verdict_str,
                        data_type="CATEGORICAL",
                        metadata={"candidate_id": self.cand_id_str},
                        trace_id=self.target_trace_id,
                        observation_id=self.obs_id,
                    )
                    if self.sharpe_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="sharpe_ratio",
                                value=float(self.sharpe_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass
                    if self.fitness_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="fitness",
                                value=float(self.fitness_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass
                    if self.turnover_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="turnover",
                                value=float(self.turnover_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass
                    if self.margin_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="margin",
                                value=float(self.margin_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass
                    if self.max_dd_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="max_drawdown",
                                value=float(self.max_dd_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass
                    self.returns_val = self.sim_m.get("returns")
                    if self.returns_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="returns",
                                value=float(self.returns_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass

                    LangfuseTracer.record_score(
                        name="composite_score",
                        value=self.cand_comp_score,
                        data_type="NUMERIC",
                        metadata={"candidate_id": self.cand_id_str},
                        trace_id=self.target_trace_id,
                        observation_id=self.obs_id,
                    )

                    if self.cand_self_corr_val is not None:
                        try:
                            LangfuseTracer.record_score(
                                name="self_correlation",
                                value=float(self.cand_self_corr_val),
                                data_type="NUMERIC",
                                metadata={"candidate_id": self.cand_id_str},
                                trace_id=self.target_trace_id,
                                observation_id=self.obs_id,
                            )
                        except ValueError, TypeError:
                            pass

                    if not self.decision.passed and self.decision.rejection_reasons:
                        self.primary_fail = str(self.decision.rejection_reasons[0])
                        LangfuseTracer.record_score(
                            name="primary_failure_reason",
                            value=self.primary_fail,
                            data_type="CATEGORICAL",
                            metadata={"candidate_id": self.cand_id_str},
                            trace_id=self.target_trace_id,
                            observation_id=self.obs_id,
                        )

            if not self.batch_evals:
                self.output = _with_event(
                    self.current,
                    "evaluate",
                    "EVALUATION_SKIPPED",
                    status="NO_SUCCEEDED_SIMULATIONS",
                )
                if (
                    not self.current.candidate_queue
                    and not self.current.next_candidate_queued
                ):
                    self.output["status"] = RunStatus.BLOCKED.value
                return self.output

            self.batch_summary: list[dict[str, Any]] = [
                {
                    "candidate_id": item[0].candidate_id,
                    "passed": item[2].passed,
                    "sharpe": (item[1].metrics or {}).get("sharpe"),
                    "fitness": (item[1].metrics or {}).get("fitness"),
                    "turnover": (item[1].metrics or {}).get("turnover"),
                    "rejection_reasons": item[2].rejection_reasons,
                }
                for item in self.batch_evals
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

            self.passing_evals = [item for item in self.batch_evals if item[2].passed]
            self.ranked_pool = self.passing_evals or self.batch_evals
            self.best_item = max(self.ranked_pool, key=_composite_rank)
            self.best_cand, self.best_sim, self.best_dec, self.best_exp = self.best_item
            self.backlog_passed_ids = {
                item[0].candidate_id
                for item in self.passing_evals
                if item is not self.best_item
            }

            self.batch_feedback = (
                build_evaluation_reflection_feedback(
                    self.best_cand.expression,
                    self.best_sim.metrics,
                    self.best_dec.rejection_reasons,
                    policy=self.current.evaluation_policy,
                )
                if not self.best_dec.passed
                else None
            )
            self.best_comp_score = round(
                compute_candidate_composite_score(
                    self.best_sim.metrics or {},
                    self.best_sim.checks,
                    self.best_dec.passed,
                ),
                4,
            )
            self.output = _with_event(
                self.current,
                "evaluate",
                "EVALUATION_COMPLETED",
                passed=self.best_dec.passed,
                rejection_reasons=self.best_dec.rejection_reasons,
                batch_evaluated=len(self.batch_evals),
                passing_count=len(self.passing_evals),
                reflection_feedback=self.batch_feedback,
                composite_score=self.best_comp_score,
            )
            self.output["candidate"] = self.best_cand.model_dump(mode="json")
            self.output["candidate_id"] = self.best_cand.candidate_id
            self.output["simulation"] = self.best_sim.model_dump(mode="json")
            self.output["evaluation"] = self.best_dec.model_dump(mode="json")
            self.output["rejection_reasons"] = list(self.best_dec.rejection_reasons)
            self.output["evaluation_status"] = (
                "PASSED" if self.best_dec.passed else "FAILED"
            )
            self.output["reflection_feedback"] = self.batch_feedback
            self.output["batch_summary"] = self.batch_summary
            self.output["batch_overview"] = self.batch_summary
            self.output["best_composite_score"] = self.best_comp_score
            self.best_sc = getattr(self.best_dec, "scorecard", {}) or {}
            if self.best_sc.get("self_correlation") is not None:
                self.output["self_correlation"] = self.best_sc.get("self_correlation")
            self.output["batch_count"] = len(self.batch_evals)
            self.output["passing_count"] = len(self.passing_evals)
            self.batch_quarantined = list(self.current.quarantined_fields or [])
            for self.b_cand, self.b_sim, self.b_dec, self._ in self.batch_evals:
                if not self.b_dec.passed:
                    self.b_checks = (
                        [
                            str(chk.get("name", "")).upper()
                            for chk in (self.b_sim.checks or [])
                            if chk.get("result") == "FAIL" or chk.get("passed") is False
                        ]
                        if self.b_sim and self.b_sim.checks
                        else []
                    )
                    self.b_metrics = self.b_sim.metrics if self.b_sim else {}
                    self.b_pnl = float(self.b_metrics.get("pnl", 0.0) or 0.0)
                    self.b_sharpe = (
                        float(self.b_metrics.get("sharpe", 0.0) or 0.0)
                        if self.b_sim
                        else 0.0
                    )
                    if (
                        is_quarantine_trigger_failure(
                            self.b_dec.rejection_reasons,
                            self.b_checks,
                            pnl=self.b_pnl,
                            sharpe=self.b_sharpe,
                        )
                        and self.b_cand
                    ):
                        self.b_culprits = extract_quarantine_culprits(
                            expression=self.b_cand.expression,
                            fault_culprit=(
                                getattr(
                                    self.b_dec.diagnostic_feedback,
                                    "fault_culprit",
                                    None,
                                )
                                if self.b_dec.diagnostic_feedback
                                else None
                            ),
                            reasons=self.b_dec.rejection_reasons,
                            failed_checks=self.b_checks,
                            catalog=self.current.catalog or default_catalog(),
                        )
                        for c in self.b_culprits:
                            if c not in self.batch_quarantined:
                                self.batch_quarantined.append(c)
            self.output["quarantined_fields"] = self.batch_quarantined
            if not self.best_dec.passed:
                self.best_fc = (
                    self.best_dec.failure_context
                    or _build_evaluation_failure_context(
                        self.current,
                        self.best_dec.rejection_reasons,
                        self.best_sim.metrics,
                        self.best_sim.checks,
                    )
                )
                self.output["failure_context"] = self.best_fc.model_dump(mode="json")
                self.culprits = list(self.current.diagnostic_culprits or [])
                for self.r in self.best_dec.rejection_reasons:
                    if self.r not in self.culprits:
                        self.culprits.append(self.r)
                if self.best_dec.diagnostic_feedback and getattr(
                    self.best_dec.diagnostic_feedback, "fault_culprit", None
                ):
                    self.fc_val = getattr(
                        self.best_dec.diagnostic_feedback, "fault_culprit"
                    )
                    if self.fc_val and self.fc_val not in self.culprits:
                        self.culprits.append(self.fc_val)
                self.output["diagnostic_culprits"] = self.culprits
            self.output["current_experiment"] = self.best_exp.model_dump(mode="json")
            self.output["experiments"] = [
                *[e.model_dump(mode="json") for e in self.current.experiments],
                *[item[3].model_dump(mode="json") for item in self.batch_evals],
            ]
            # Clean candidate_queue: remove candidates already evaluated in this batch
            self.batch_evaluated_ids = {
                item[0].candidate_id for item in self.batch_evals
            }
            self.cleaned_queue: list[dict[str, Any]] = [
                q.model_dump(mode="json")
                for q in self.current.candidate_queue
                if q.candidate_id not in self.batch_evaluated_ids
            ]
            # Other passed batch members stay at the queue front (pre-evaluated backlog)
            # so persist_memory can restore them for optimize/robustness/promotion.
            self.passed_backlog = [
                item[0].model_dump(mode="json")
                for item in self.passing_evals
                if item[0].candidate_id in self.backlog_passed_ids
            ]
            self.cleaned_queue = [*self.passed_backlog, *self.cleaned_queue]
            self.output["candidate_queue"] = self.cleaned_queue
            # Preserve full candidate_batch and simulation_batch so LLM Strategist can inspect and evaluate all batch candidates
            self.output["candidate_batch"] = [
                item[0].model_dump(mode="json") for item in self.batch_evals
            ]
            self.output["simulation_batch"] = [
                item[1].model_dump(mode="json") for item in self.batch_evals
            ]
            self.output["status"] = RunStatus.RUNNING.value
            return self.output

        if self.current.simulation is None:
            self.output = _with_event(
                self.current, "evaluate", "EVALUATION_BLOCKED", reason="NO_RESULT"
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        if self.current.candidate is None:
            self.output = _with_event(
                self.current,
                "evaluate",
                "EVALUATION_BLOCKED",
                reason="MISSING_CANDIDATE",
            )
            self.output["status"] = RunStatus.BLOCKED.value
            return self.output
        self.active_candidate = self.current.candidate
        if self.current.simulation.status != ExternalOperationStatus.SUCCEEDED:
            self.failure_code = (
                self.current.simulation.error_code
                or f"SIMULATION_{self.current.simulation.status.value}"
            )
            self.fc = self.current.simulation.failure_context or make_failure_context(
                self.current, self.failure_code
            )
            self.active_policy = self.current.evaluation_policy
            self.expr_str = self.active_candidate.expression
            self.single_diagnostics = build_simulation_diagnostics(
                self.current.simulation.checks,
                self.current.simulation.metrics,
                self.expr_str,
                policy=self.active_policy,
            )
            self.cand_id = self.active_candidate.candidate_id
            self.pol_ver = (
                self.current.policy.version
                if (self.current.policy and self.current.policy.version)
                else "v1"
            )
            self.decision = EvaluationDecision(
                candidate_id=self.cand_id,
                policy_version=self.pol_ver,
                passed=False,
                rejection_reasons=[self.failure_code],
                failure_context=self.fc,
                diagnostic_feedback=self.single_diagnostics,
            )
            self.single_feedback: str | None = build_evaluation_reflection_feedback(
                self.active_candidate.expression,
                self.current.simulation.metrics if self.current.simulation else {},
                self.decision.rejection_reasons,
                policy=self.current.evaluation_policy,
            )
            self.evaluated_candidate = self.active_candidate.model_copy(
                update={"status": CandidateStatus.REJECTED_EARLY}
            )
            self.hyp_id = (
                self.current.current_hypothesis.hypothesis_id
                if self.current.current_hypothesis
                else "default-hypothesis"
            )
            self.matching_exps = [
                e
                for e in self.current.experiments
                if getattr(e, "hypothesis_id", None) == self.hyp_id
            ]
            self.parent_exp_id = (
                self.current.experiment_plan.parent_experiment_id
                if self.current.experiment_plan
                and self.current.experiment_plan.parent_experiment_id
                else (
                    self.matching_exps[-1].experiment_id if self.matching_exps else None
                )
            )
            self.exp_type = (
                self.current.experiment_plan.experiment_type
                if self.current.experiment_plan
                else ExperimentType.INITIAL_ALPHA
            )
            self.exp = CandidateExperiment(
                candidate=self.evaluated_candidate,
                simulation=self.current.simulation,
                evaluation=self.decision,
                decision=self.decision,
                experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
                parent_experiment_id=self.parent_exp_id,
                hypothesis_id=self.hyp_id,
                experiment_type=self.exp_type,
                metrics=dict(self.current.simulation.metrics or {}),
                rejection_reasons=list(self.decision.rejection_reasons),
                lineage=list(self.evaluated_candidate.lineage),
            )
            self.output = _with_event(
                self.current,
                "evaluate",
                "EVALUATION_COMPLETED",
                passed=False,
                rejection_reasons=self.decision.rejection_reasons,
                reflection_feedback=self.single_feedback,
            )
            self.output["evaluation"] = self.decision.model_dump(mode="json")
            self.output["evaluation_status"] = "FAILED"
            self.output["reflection_feedback"] = self.single_feedback
            if self.decision.failure_context is not None:
                self.output["failure_context"] = (
                    self.decision.failure_context.model_dump(mode="json")
                )
            self.output["candidate"] = self.evaluated_candidate.model_dump(mode="json")
            self.output["current_experiment"] = self.exp.model_dump(mode="json")
            self.output["experiments"] = [
                *[e.model_dump(mode="json") for e in self.current.experiments],
                self.exp.model_dump(mode="json"),
            ]
            self.output["status"] = RunStatus.RUNNING.value
            self.directives = list(self.current.reflection_directives)
            if self.failure_code not in self.directives:
                self.directives.append(self.failure_code)
            self.output["reflection_directives"] = self.directives
            return self.output
        self.decision = (
            self.evaluation_agent.evaluate(
                candidate_id=self.active_candidate.candidate_id,
                simulation=self.current.simulation,
            )
            if self.evaluation_agent is not None
            else evaluate_simulation(
                candidate_id=self.active_candidate.candidate_id,
                metrics=self.current.simulation.metrics,
                metric_sets=self.current.simulation.metric_sets,
                policy=self.current.evaluation_policy,
                metrics_source=self.current.simulation.metrics_source,
                quality_grade=self.current.simulation.quality_grade,
                checks=self.current.simulation.checks,
                provenance=self.current.simulation.provenance,
                fitness_mode=self.current.simulation.fitness_mode,
                train_dataset_id=self.current.simulation.train_dataset_id,
                test_dataset_id=self.current.simulation.test_dataset_id,
                holdout_is_derived=self.current.simulation.holdout_is_derived,
            )
        )
        self.metric_quality_issue = _metric_quality_issue(self.current.simulation)
        if self.metric_quality_issue:
            self.decision = self.decision.model_copy(
                update={
                    "passed": False,
                    "rejection_reasons": [
                        *self.decision.rejection_reasons,
                        self.metric_quality_issue,
                    ],
                }
            )
        # ADR-199: Gated Self-Correlation Check for Single IS-Passed Candidate
        self.single_self_corr_val: float | None = None
        if (
            self.decision.passed
            and self.current.simulation
            and self.current.simulation.alpha_id
            and self.browser is not None
            and hasattr(self.browser, "fetch_alpha_check")
        ):
            try:
                self.remote_checks = self.browser.fetch_alpha_check(
                    self.current.simulation.alpha_id
                )
                if "SELF_CORRELATION" in self.remote_checks:
                    self.sc_chk = self.remote_checks["SELF_CORRELATION"]
                    if self.sc_chk.get("value") is not None:
                        try:
                            self.single_self_corr_val = float(self.sc_chk["value"])
                        except ValueError, TypeError:
                            pass
                    self.updated_sc = dict(self.decision.scorecard or {})
                    if self.single_self_corr_val is not None:
                        self.updated_sc["self_correlation"] = self.single_self_corr_val
                    if self.sc_chk.get("result") == "FAIL":
                        self.decision = self.decision.model_copy(
                            update={
                                "passed": False,
                                "scorecard": self.updated_sc,
                                "rejection_reasons": [
                                    *self.decision.rejection_reasons,
                                    f"WQ_CHECK_FAILED:SELF_CORRELATION (score={self.single_self_corr_val})",
                                ],
                            }
                        )
                    elif self.single_self_corr_val is not None:
                        self.decision = self.decision.model_copy(
                            update={"scorecard": self.updated_sc}
                        )
            except Exception as exc:
                logger.debug(
                    "Failed gated self-correlation check for single alpha %s: %s",
                    self.current.simulation.alpha_id,
                    exc,
                )

        self.single_feedback = (
            build_evaluation_reflection_feedback(
                self.active_candidate.expression,
                self.current.simulation.metrics if self.current.simulation else {},
                self.decision.rejection_reasons,
                policy=self.current.evaluation_policy,
            )
            if not self.decision.passed
            else None
        )
        self.active_policy = self.current.evaluation_policy
        self.single_diagnostics = build_simulation_diagnostics(
            self.current.simulation.checks,
            self.current.simulation.metrics,
            self.active_candidate.expression,
            policy=self.active_policy,
        )
        if self.single_diagnostics:
            self.decision = self.decision.model_copy(
                update={"diagnostic_feedback": self.single_diagnostics}
            )
        if not self.decision.passed and self.decision.failure_context is None:
            self.fc = _build_evaluation_failure_context(
                self.current,
                self.decision.rejection_reasons,
                self.current.simulation.metrics if self.current.simulation else {},
                self.current.simulation.checks if self.current.simulation else [],
            )
            self.decision = self.decision.model_copy(
                update={"failure_context": self.fc}
            )
        self.output = _with_event(
            self.current,
            "evaluate",
            "EVALUATION_COMPLETED",
            passed=self.decision.passed,
            rejection_reasons=self.decision.rejection_reasons,
            reflection_feedback=self.single_feedback,
        )
        self.output["evaluation"] = self.decision.model_dump(mode="json")
        self.output["evaluation_status"] = (
            "PASSED" if self.decision.passed else "FAILED"
        )
        self.output["reflection_feedback"] = self.single_feedback
        self.output["quarantined_fields"] = list(self.current.quarantined_fields or [])
        if self.single_self_corr_val is not None:
            self.output["self_correlation"] = self.single_self_corr_val
        if not self.decision.passed:
            if self.decision.failure_context is not None:
                self.output["failure_context"] = (
                    self.decision.failure_context.model_dump(mode="json")
                )
            self.culprits = list(self.current.diagnostic_culprits or [])
            for self.r in self.decision.rejection_reasons:
                if self.r not in self.culprits:
                    self.culprits.append(self.r)
            if self.decision.diagnostic_feedback and getattr(
                self.decision.diagnostic_feedback, "fault_culprit", None
            ):
                self.fc_val = getattr(
                    self.decision.diagnostic_feedback, "fault_culprit"
                )
                if self.fc_val and self.fc_val not in self.culprits:
                    self.culprits.append(self.fc_val)
            self.output["diagnostic_culprits"] = self.culprits

            self.failed_chks = (
                [
                    str(chk.get("name", "")).upper()
                    for chk in self.current.simulation.checks
                    if chk.get("result") == "FAIL"
                ]
                if self.current.simulation and self.current.simulation.checks
                else []
            )
            self.sim_metrics = (
                self.current.simulation.metrics if self.current.simulation else {}
            )
            self.cand_pnl = float(self.sim_metrics.get("pnl", 0.0) or 0.0)
            self.cand_sharpe = (
                float(self.sim_metrics.get("sharpe", 0.0) or 0.0)
                if self.current.simulation
                else 0.0
            )
            if is_quarantine_trigger_failure(
                self.decision.rejection_reasons,
                self.failed_chks,
                pnl=self.cand_pnl,
                sharpe=self.cand_sharpe,
            ):
                self.q_culprits = extract_quarantine_culprits(
                    expression=self.active_candidate.expression,
                    fault_culprit=(
                        getattr(
                            self.decision.diagnostic_feedback, "fault_culprit", None
                        )
                        if self.decision.diagnostic_feedback
                        else None
                    ),
                    reasons=self.decision.rejection_reasons,
                    failed_checks=self.failed_chks,
                    catalog=self.current.catalog or default_catalog(),
                )
                if self.q_culprits:
                    self.existing_q = list(self.current.quarantined_fields or [])
                    self.new_q = [
                        c for c in self.q_culprits if c not in self.existing_q
                    ]
                    if self.new_q:
                        self.output["quarantined_fields"] = self.existing_q + self.new_q
        self.evaluated_candidate = self.active_candidate.model_copy(
            update={"status": CandidateStatus.EVALUATED}
        )
        self.output["candidate"] = self.evaluated_candidate.model_dump(mode="json")

        self.hyp_id = (
            self.current.current_hypothesis.hypothesis_id
            if self.current.current_hypothesis
            else "default-hypothesis"
        )
        self.matching_exps = [
            e
            for e in self.current.experiments
            if getattr(e, "hypothesis_id", None) == self.hyp_id
        ]
        self.parent_exp_id = (
            self.current.experiment_plan.parent_experiment_id
            if self.current.experiment_plan
            and self.current.experiment_plan.parent_experiment_id
            else (self.matching_exps[-1].experiment_id if self.matching_exps else None)
        )
        self.exp_type = (
            self.current.experiment_plan.experiment_type
            if self.current.experiment_plan
            else ExperimentType.INITIAL_ALPHA
        )

        self.new_experiment = CandidateExperiment(
            candidate=self.evaluated_candidate,
            simulation=self.current.simulation,
            evaluation=self.decision,
            decision=self.decision,
            experiment_id=f"exp-{uuid.uuid4().hex[:12]}",
            parent_experiment_id=self.parent_exp_id,
            hypothesis_id=self.hyp_id,
            experiment_type=self.exp_type,
            metrics=dict(self.current.simulation.metrics),
            rejection_reasons=list(self.decision.rejection_reasons),
            lineage=list(self.evaluated_candidate.lineage),
        )

        self.output["experiments"] = [
            *[
                experiment.model_dump(mode="json")
                for experiment in self.current.experiments
            ],
            self.new_experiment.model_dump(mode="json"),
        ]
        self.output["current_experiment"] = self.new_experiment.model_dump(mode="json")
        self.output["candidate_batch"] = []
        self.output["simulation_batch"] = []
        self.output["status"] = RunStatus.RUNNING.value
        return self.output


def _evaluate_impl(
    state: GraphState,
    evaluation_agent: EvaluationAgent | None = None,
    browser: Any | None = None,
) -> GraphState:
    return _EvaluateStage(evaluation_agent, browser).run(state)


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

        self.extracted_directives: list[str] = []
        if (
            self.synthesizer is not None
            and self.synthesizer.last_reflection is not None
        ):
            self.extracted_directives = list(
                self.synthesizer.last_reflection.next_actions
            )
            self.fallback_actions = {
                "Reject scalar max/min clamps on normalized signals and use a catalog-valid temporal operator.",
                "Do not select candidates with incomplete or suspect metrics for further mutation.",
                "Change the signal family and verify cross-sectional dispersion before another simulation.",
                "Use a horizon-aligned persistence mechanism and verify turnover before retaining the family.",
                "Pivot to an orthogonal field family aligned with the hypothesis instead of repeating the failed topology.",
                "Test an orthogonal catalog-supported field family aligned with the economic hypothesis.",
                "Verify metric completeness and cross-sectional dispersion before continuing the loop.",
            }
            self.is_empty_or_fallback = (not self.extracted_directives) or set(
                self.extracted_directives
            ).issubset(self.fallback_actions)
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

        # Evaluation failure and offending unnormalized fields identification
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

        if self.evaluation_failed:
            self.active_catalog = self.current.catalog or default_catalog()
            self.catalog_field_names_lower = (
                {f.name.lower(): f.name for f in self.active_catalog.fields}
                if self.active_catalog
                else {}
            )
            self.unnormalized_accounting_fields = {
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
                    self._protected_group_and_market_fields = {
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

            # 3. From current candidate expression tokens if expression contains raw unnormalized fields
            self.cand_expr = (
                self.current.candidate.expression
                if self.current.candidate and self.current.candidate.expression
                else (
                    self.latest_exp.candidate.expression
                    if self.latest_exp.candidate
                    else ""
                )
            )
            if self.cand_expr and (
                self.has_concentrated_weight or self.has_severe_negative
            ):
                self._protected_group_and_market_fields = {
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

            for f in self.offending_fields:
                self.f_clean = str(f).strip()
                self._protected_fields_lower = {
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
                if (
                    self.f_clean
                    and self.f_clean.lower() not in self._protected_fields_lower
                ):
                    if self.f_clean not in self.updated_excluded_fields:
                        self.updated_excluded_fields.append(self.f_clean)
                if self.f_clean and self.f_clean not in self.updated_culprits:
                    self.updated_culprits.append(self.f_clean)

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


def _analyze(state: GraphState, generator: AlphaGenerator | None = None) -> GraphState:
    return _AnalyzeStage(generator).run(state)


def _analyze_node(
    generator: AlphaGenerator | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the analysis node with generator injected for dynamic reflection."""
    return lambda state: _analyze(state, generator=generator)
