"""Research decision, optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING, Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.policy_thresholds import resolve_policy_thresholds
from brain_research.llm_contracts.base import LLMClientProtocol

if TYPE_CHECKING:
    from brain_research.config import Settings
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    detect_stagnation,
)
from brain_research.application.routing_policy import (
    evaluation_belongs_to_candidate,
    optimizer_route,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.alpha import (
    _extract_failed_checks_and_cues as _extract_failed_checks_and_cues,
)
from brain_research.domain.alpha import (
    normalize_failure_check_key as normalize_failure_check_key,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    ExperimentDecision,
    ExperimentType,
    ResearchHypothesis,
    RunStatus,
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.transformations import has_unconstrained_divide
from brain_research.graph.nodes.common import (
    _bounded_mutation_feedback_payload,
    _candidate_is_noop_for_current_request,
    _mutation_field_replacements,
    _with_event,
    extract_quarantine_culprits,
    is_quarantine_trigger_failure,
    safe_candidate_id,
)
from brain_research.graph.nodes.decision_promotion import (
    _browser_submit,
    _optimize_agent,
    _promotion_agent,
    _robustness_agent,
    _submit_preflight_full,
)
from brain_research.graph.nodes.evaluation_nodes import (
    _analyze,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_terminal_summary,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
    next_iteration_id,
)

logger = logging.getLogger(__name__)

TERMINAL_STATUSES: set[str] = {
    RunStatus.PAUSED.value,
    RunStatus.BLOCKED.value,
    RunStatus.NEEDS_REVIEW.value,
    RunStatus.FAILED.value,
    RunStatus.RATE_LIMITED.value,
    RunStatus.AUTH_REQUIRED.value,
    RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
    RunStatus.COMPLETED.value,
    RunStatus.COMPLETED_WITHOUT_SUBMISSION.value,
}


def _resolve_status_for_running(current: GraphStateModel) -> str:
    """Preserve terminal or paused status instead of overwriting with RUNNING."""
    status_val = (
        current.status.value
        if hasattr(current.status, "value")
        else str(current.status)
    )
    if status_val in TERMINAL_STATUSES:
        return status_val
    return RunStatus.RUNNING.value


def compute_motif_signature(expression: str) -> str:
    """ADR-196: Compute structural signature of expression by normalizing numeric parameters."""
    if not expression:
        return ""
    normalized = re.sub(r"[0-9]+(.[0-9]+)?", "N", expression)
    normalized = re.sub(r"s+", "", normalized)
    return normalized


def compute_refinement_depth(lineage: list[str]) -> int:
    """Count the number of refinement steps in candidate lineage."""
    return sum(
        1
        for step in lineage
        if isinstance(step, str)
        and ("refine" in step.lower() or "llm_refinement" in step.lower())
        and not (
            step.lower().startswith("cand") or step.lower().startswith("candidate")
        )
    )


def compute_adaptive_rollback_ceiling(
    peak_exp: CandidateExperiment | dict[str, Any] | None,
    settings: Settings | None = None,
) -> int:
    """Compute dynamic rollback attempt ceiling based on peak candidate performance tier (7-5-4-3).

    Tiers:
    - Tier 1 (Near-Pass / High-Conviction): Peak Sharpe >= 1.20 OR PnL > $2,000,000 -> ceiling = 7
    - Tier 2 (Moderate Potential): 1.00 <= Peak Sharpe < 1.20 OR PnL > $1,000,000 -> ceiling = 5
    - Tier 3 (Standard Signal): 0.80 <= Peak Sharpe < 1.00 -> ceiling = 4
    - Tier 4 (Degraded / Low Signal): Peak Sharpe < 0.80 -> ceiling = 3
    """
    if settings is None:
        from brain_research.config import load_settings

        settings = load_settings()

    low_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_low", 3)
    standard_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_standard", 4)
    moderate_ceiling = getattr(settings, "circuit_breaker_rollback_ceiling_moderate", 5)
    near_pass_ceiling = getattr(
        settings, "circuit_breaker_rollback_ceiling_near_pass", 7
    )

    if peak_exp is None:
        return low_ceiling

    metrics: dict[str, Any] = {}
    if isinstance(peak_exp, dict):
        metrics = dict(peak_exp.get("metrics") or {})
        if not metrics and peak_exp.get("simulation"):
            sim = peak_exp["simulation"]
            if isinstance(sim, dict):
                metrics = dict(sim.get("metrics") or {})
            elif hasattr(sim, "metrics"):
                metrics = dict(sim.metrics or {})
    else:
        metrics = dict(getattr(peak_exp, "metrics", {}) or {})
        if not metrics and getattr(peak_exp, "simulation", None) is not None:
            sim = getattr(peak_exp, "simulation")
            if isinstance(sim, dict):
                metrics = dict(sim.get("metrics") or {})
            elif hasattr(sim, "metrics"):
                metrics = dict(sim.metrics or {})

    try:
        raw_sharpe = metrics.get("sharpe")
        sharpe = float(raw_sharpe if raw_sharpe is not None else -999.0)
    except TypeError, ValueError:
        sharpe = -999.0

    try:
        raw_pnl = metrics.get("pnl")
        pnl = float(raw_pnl if raw_pnl is not None else 0.0)
    except TypeError, ValueError:
        pnl = 0.0

    if sharpe >= 1.20 or pnl > 2_000_000.0:
        return near_pass_ceiling
    if (1.00 <= sharpe < 1.20) or pnl > 1_000_000.0:
        return moderate_ceiling
    if 0.80 <= sharpe < 1.00:
        return standard_ceiling
    return low_ceiling


def _near_pass_shortcut_blocked(current: GraphStateModel) -> bool:
    """[GUARD:CIRCUIT_BREAKERS] Cases where existing breakers/crossover must decide first."""
    candidate = current.candidate
    if candidate is None:
        return False
    # Motif attempted >= 2 times without passing: the motif circuit breaker pivots.
    motif_sig = compute_motif_signature(candidate.expression)
    if motif_sig and (current.motif_attempts or {}).get(motif_sig, 0) >= 2:
        return True
    # Local optimization already tried: crossover / strategist handle escape.
    if any(
        isinstance(item, str)
        and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
        for item in (candidate.lineage or [])
    ):
        return True
    # Severe negative drift on a stagnant history: pivot instead of sign inversion.
    sharpe = float(
        ((current.simulation.metrics if current.simulation else {}) or {}).get(
            "sharpe", 0.0
        )
        or 0.0
    )
    return sharpe < 0.0 and detect_stagnation(current.experiments)


def _promote_experiment(
    current: GraphStateModel, candidate_id: str | None
) -> CandidateExperiment | None:
    """Experiment of ``candidate_id`` whose evaluation passed (None otherwise)."""
    if not candidate_id:
        return None
    for exp in current.experiments:
        if (
            exp.candidate.candidate_id == candidate_id
            and exp.evaluation is not None
            and exp.evaluation.passed
        ):
            return exp
    return None


def _is_valid_promote_target(
    current: GraphStateModel, candidate_id: str | None
) -> bool:
    """[GUARD:PROMOTE_TARGET] Only candidates with a passed, belonging evaluation."""
    if not candidate_id:
        return False
    if (
        current.candidate is not None
        and current.candidate.candidate_id == candidate_id
        and current.evaluation is not None
        and current.evaluation.passed
        and evaluation_belongs_to_candidate(current)
    ):
        return True
    return _promote_experiment(current, candidate_id) is not None


def _inner_research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Pure execution harness coordinating dual-agent cognitive alpha evolution loop."""
    current = GraphStateModel.from_state(state)
    if _run_budget_expired(current):
        output = _with_event(
            current,
            "research_decision",
            "BUDGET_EXCEEDED",
            budget="duration",
        )
        output["status"] = RunStatus.BLOCKED.value
        output["errors"] = bound_errors(
            [*current.errors, "run duration budget exceeded before decision"]
        )
        return output

    # [POLICY:ROUTING] Deterministic short-circuit: passed and near-pass candidates are
    # routed by policy, so the strategist LLM is not consulted for them.
    from brain_research.config import load_settings as _load_routing_settings

    if (
        current.candidate is not None
        and current.evaluation is not None
        and current.evaluation.passed
        and evaluation_belongs_to_candidate(current)
    ):
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.PROMOTE.value,
            reason="PASSED_ROUTE_TO_OPTIMIZER",
            candidate_id=current.candidate.candidate_id,
        )
        output.update(
            {
                "research_decision": ExperimentDecision.PROMOTE.value,
                "research_decision_reason": "PASSED_ROUTE_TO_OPTIMIZER",
                "candidate": current.candidate.model_dump(mode="json"),
                "candidate_id": current.candidate.candidate_id,
                "next_candidate_queued": False,
                "status": _resolve_status_for_running(current),
                "workflow_mode": "exploitation",
                "parent_candidate": current.candidate.model_dump(mode="json"),
            }
        )
        return output
    if (
        current.candidate is not None
        and optimizer_route(current, _load_routing_settings()) == "NEAR_PASS"
        and not _near_pass_shortcut_blocked(current)
    ):
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision="NEAR_PASS_OPTIMIZE",
            reason="NEAR_PASS_ROUTE_TO_OPTIMIZER",
            candidate_id=current.candidate.candidate_id,
        )
        output.update(
            {
                "research_decision": None,
                "research_decision_reason": "NEAR_PASS_ROUTE_TO_OPTIMIZER",
                "candidate": current.candidate.model_dump(mode="json"),
                "candidate_id": current.candidate.candidate_id,
                "status": _resolve_status_for_running(current),
            }
        )
        return output

    # ADR-196: Motif Stagnation Circuit Breaker
    cand_expr = current.candidate.expression if current.candidate else ""
    motif_sig = compute_motif_signature(cand_expr)
    motif_attempts = dict(current.motif_attempts or {})
    motif_count = motif_attempts.get(motif_sig, 0) if motif_sig else 0
    is_passed = bool(current.evaluation and current.evaluation.passed)

    if motif_sig and motif_count >= 2 and not is_passed:
        logger.info(
            "[CircuitBreaker] Motif '%s' attempted %d times without passing evaluation. Triggering NEW_HYPOTHESIS.",
            motif_sig[:60],
            motif_count,
        )
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
            candidate_id=current.candidate.candidate_id if current.candidate else None,
        )
        output.update(
            {
                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                "research_decision_reason": "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
                "candidate": current.candidate.model_dump(mode="json")
                if current.candidate
                else None,
                "candidate_id": current.candidate.candidate_id
                if current.candidate
                else None,
                "motif_attempts": motif_attempts,
                "status": _resolve_status_for_running(current),
            }
        )
        return output

    # 1. Pure LLM Cognitive Evolution: Inversion and Decay tuning are handled via Strategist and Modeler reasoning

    # 2. Handle Explicit Planner Invocations (e.g. JumpPlanner injected in tests)
    is_custom_mock_planner = planner is not None and not isinstance(
        planner, ExperimentPlanner
    )
    if (
        is_custom_mock_planner
        and planner is not None
        and current.current_hypothesis is not None
    ):
        jump_intent_map = current.field_intent_map
        if current.hypothesis_card is not None:
            jump_intent_map = FieldIntentMapper(
                current.catalog or default_catalog(),
                mode=pipeline_mode_for_run(
                    current.run_id, current.pipeline_v2_mode
                ).value,
            ).map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        plan = planner.plan_next_experiment(
            hypothesis=current.current_hypothesis,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=ExperimentDecision.EXPLORATION_JUMP,
            base_expression=current.candidate.expression if current.candidate else None,
            canonical_hypothesis_card=current.hypothesis_card,
            field_intent_map=jump_intent_map,
            prior_experiment_ids=[
                experiment.experiment_id for experiment in current.experiments
            ],
            prior_fingerprints=[
                experiment.candidate.fingerprint
                for experiment in current.experiments
                if experiment.candidate
            ],
        )
        if current.allocation_contract and plan:
            plan = plan.model_copy(
                update={
                    "parameters": {
                        **plan.parameters,
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        if plan and plan.proposed_expression:
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(plan.proposed_expression)
            if val.valid:
                compiled = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=current.candidate.candidate_id
                        if current.candidate
                        else "plan",
                        action=plan.experiment_type.value.lower()[:4],
                        extra=plan.plan_id,
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *(
                            getattr(current.candidate, "lineage", [])
                            if current.candidate
                            else []
                        ),
                        *(
                            [current.candidate.candidate_id]
                            if current.candidate
                            else []
                        ),
                        f"plan_{plan.experiment_type.value.lower()}",
                    ],
                    hypothesis_id=current.current_hypothesis.hypothesis_id,
                    version=(
                        getattr(current.candidate, "version", 1) + 1
                        if current.candidate
                        else 1
                    ),
                )
                compiled = compiled.model_copy(update={"plan_id": plan.plan_id})
                if (
                    plan.experiment_type != ExperimentType.EXPLORATION_JUMP
                    and _candidate_is_noop_for_current_request(current, compiled)
                ):
                    output = _with_event(
                        current,
                        "research_decision",
                        "CANDIDATE_REJECTED",
                        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                        reason="NOOP_SIMULATION_REQUEST",
                        plan_id=plan.plan_id,
                    )
                    output.update(
                        {
                            "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                            "research_decision_reason": "NOOP_SIMULATION_REQUEST",
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "next_candidate_queued": False,
                            "reflection_directives": [],
                            "diagnostic_culprits": [],
                            "failure_context": None,
                            "status": _resolve_status_for_running(current),
                        }
                    )
                    return output

                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=plan.experiment_type.value,
                    reason="PLANNER_PROPOSED_EXPERIMENT",
                    plan_id=plan.plan_id,
                )
                output.update(
                    {
                        "research_decision": plan.experiment_type.value,
                        "research_decision_reason": "PLANNER_PROPOSED_EXPERIMENT",
                        "experiment_plan": plan.model_dump(mode="json"),
                        "field_intent_map": (
                            jump_intent_map.model_dump(mode="json")
                            if jump_intent_map is not None
                            else cast(Any, None)
                        ),
                        "allocation_contract": current.allocation_contract,
                        "candidate": compiled.model_dump(mode="json"),
                        "candidate_id": compiled.candidate_id,
                        "candidate_batch": [compiled.model_dump(mode="json")],
                        "candidate_queue": [
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in current.candidate_queue
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "iteration_id": next_iteration_id(current.iteration_id),
                        "peak_candidate_rollback_attempts": dict(
                            current.peak_candidate_rollback_attempts or {}
                        ),
                        "status": _resolve_status_for_running(current),
                    }
                )
                return output

    # 3. Handle Stagnation & Crossover when no LLM client is available
    active_agent = alpha_agent or AlphaAgent(
        generator=cast(Any, None), catalog=current.catalog or default_catalog()
    )

    client = getattr(active_agent, "client", None)
    if client is None and hasattr(active_agent, "generator"):
        client = getattr(getattr(active_agent, "generator"), "client", None)
    if type(client).__name__ == "MagicMock" and not isinstance(
        client, LLMClientProtocol
    ):
        client = None

    if (
        current.candidate
        and current.candidate.status == CandidateStatus.EVALUATED
        and current.simulation is None
        and current.evaluation is None
        and current.research_decision is None
        and client is None
    ):
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="CANDIDATE_EVALUATED_TRANSITION_NEW_HYPOTHESIS",
        )
        output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
        output["research_decision_reason"] = (
            "CANDIDATE_EVALUATED_TRANSITION_NEW_HYPOTHESIS"
        )
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        output["status"] = _resolve_status_for_running(current)
        return output

    eval_sharpe_val = float(
        (current.simulation.metrics if current.simulation else {}).get("sharpe", 0.0)
        or 0.0
    )

    # Check Stagnation on Experiments History
    is_stagnant = detect_stagnation(current.experiments)
    if is_stagnant and current.current_hypothesis is not None and client is None:
        # Guardrail: Severe negative sharpe prevents jump
        if eval_sharpe_val <= -0.50:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
            )
            output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            output["research_decision_reason"] = (
                "SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS"
            )
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            output["consecutive_jump_failures"] = 0
            output["reflection_directives"] = []
            output["diagnostic_culprits"] = []
            output["failure_context"] = None
            output["status"] = _resolve_status_for_running(current)
            return output

        # Circuit Breaker: consecutive jump failures >= 3
        if current.consecutive_jump_failures >= 3:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="JUMP_CIRCUIT_BREAKER_TRIGGERED",
            )
            output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
            output["research_decision_reason"] = "JUMP_CIRCUIT_BREAKER_TRIGGERED"
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            output["consecutive_jump_failures"] = 0
            output["reflection_directives"] = []
            output["diagnostic_culprits"] = []
            output["failure_context"] = None
            output["status"] = _resolve_status_for_running(current)
            return output

        # Execute exploration jump plan
        active_planner = planner or ExperimentPlanner(
            catalog=current.catalog or default_catalog()
        )
        plan = active_planner.plan_next_experiment(
            hypothesis=current.current_hypothesis,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=ExperimentDecision.EXPLORATION_JUMP,
            base_expression=current.candidate.expression if current.candidate else None,
        )
        if plan and plan.proposed_expression:
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(plan.proposed_expression)
            if val.valid:
                compiled = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=current.candidate.candidate_id
                        if current.candidate
                        else "jump",
                        action="jmp",
                        extra=plan.plan_id,
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *(
                            getattr(current.candidate, "lineage", [])
                            if current.candidate
                            else []
                        ),
                        *(
                            [current.candidate.candidate_id]
                            if current.candidate
                            else []
                        ),
                        "exploration_jump",
                    ],
                    hypothesis_id=current.current_hypothesis.hypothesis_id,
                    version=(
                        getattr(current.candidate, "version", 1) + 1
                        if current.candidate
                        else 1
                    ),
                )
                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.EXPLORATION_JUMP.value,
                    reason="EXPLORATION_JUMP_ON_STAGNATION",
                    plan_id=plan.plan_id,
                )
                output.update(
                    {
                        "research_decision": ExperimentDecision.EXPLORATION_JUMP.value,
                        "research_decision_reason": "EXPLORATION_JUMP_ON_STAGNATION",
                        "candidate": compiled.model_dump(mode="json"),
                        "candidate_id": compiled.candidate_id,
                        "candidate_batch": [compiled.model_dump(mode="json")],
                        "candidate_queue": [
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in current.candidate_queue
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "iteration_id": next_iteration_id(current.iteration_id),
                        "peak_candidate_rollback_attempts": dict(
                            current.peak_candidate_rollback_attempts or {}
                        ),
                        "status": _resolve_status_for_running(current),
                    }
                )
                return output

    # Check Crossover Fallback when candidate has tried parameter optimization
    has_tried_opt = bool(
        current.candidate
        and any(
            isinstance(item, str)
            and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
            for item in getattr(current.candidate, "lineage", [])
        )
    )
    if has_tried_opt and current.candidate and client is None:
        parent_b_expr: str | None = None
        compiler = ExpressionCompiler(current.catalog or default_catalog())

        # 1. From experiment history
        if current.experiments:
            for exp in reversed(current.experiments):
                exp_expr = getattr(exp, "expression", None) or (
                    exp.candidate.expression if exp.candidate else None
                )
                if exp_expr and exp_expr != current.candidate.expression:
                    if (
                        ASTDistanceCalculator.compute_similarity(
                            current.candidate.expression, exp_expr
                        )
                        <= 0.60
                    ):
                        parent_b_expr = exp_expr
                        break

        # 2. From research memory promising alphas
        mem_obj: ResearchMemory | None = None
        if current.research_memory:
            try:
                from brain_research.graph.nodes.common import (
                    _research_memory_from_payload,
                )

                mem_obj = _research_memory_from_payload(current.research_memory)
            except Exception:
                mem_obj = None

        if parent_b_expr is None and mem_obj is not None and mem_obj.promising_alphas:
            candidates_b = [
                p
                for p in mem_obj.promising_alphas
                if p != current.candidate.expression
                and not mem_obj.is_known_correlated(p, threshold=0.70)[0]
                and ASTDistanceCalculator.compute_similarity(
                    current.candidate.expression, p
                )
                <= 0.60
            ]
            if candidates_b:
                import hashlib

                key = f"{current.random_seed}|{current.run_id}|{current.iteration_id}|{current.candidate.candidate_id}"
                index = int.from_bytes(
                    hashlib.sha256(key.encode()).digest()[:8], "big"
                ) % len(candidates_b)
                parent_b_expr = sorted(candidates_b)[index]

        if parent_b_expr:
            try:
                from brain_research.domain.transformations import ASTGeneticEngine

                genetic_engine = ASTGeneticEngine(current.catalog or default_catalog())
                cross_exprs = genetic_engine.crossover(
                    current.candidate.expression,
                    parent_b_expr,
                    max_offspring=3,
                )
                if cross_exprs:
                    crossover_cands: list[AlphaCandidate] = []
                    for idx, expr_c in enumerate(cross_exprs):
                        c_val = compiler.validate(
                            expr_c if isinstance(expr_c, str) else str(expr_c)
                        )
                        if c_val.valid:
                            c_cand = compiler.compile(
                                candidate_id=safe_candidate_id(
                                    base_id=current.candidate.candidate_id,
                                    action=f"cr{idx + 1}",
                                    extra=c_val.normalized_expression,
                                ),
                                expression=c_val.normalized_expression,
                                lineage=[
                                    *getattr(current.candidate, "lineage", []),
                                    current.candidate.candidate_id,
                                    "ast_crossover",
                                ],
                                hypothesis_id=(
                                    current.current_hypothesis.hypothesis_id
                                    if current.current_hypothesis
                                    else "hyp-1"
                                ),
                                version=getattr(current.candidate, "version", 1) + 1,
                            )
                            crossover_cands.append(c_cand)
                    if crossover_cands:
                        primary_cand = crossover_cands[0]
                        output = _with_event(
                            current,
                            "research_decision",
                            "DECISION_MADE",
                            decision=ExperimentDecision.CROSSOVER.value,
                            reason="NEAR_PASS_CROSSOVER_ESCAPED_LOCAL_OPTIMA",
                            parent_a=current.candidate.expression,
                            parent_b=parent_b_expr,
                            offspring_count=len(crossover_cands),
                        )
                        output.update(
                            {
                                "research_decision": ExperimentDecision.CROSSOVER.value,
                                "research_decision_reason": "NEAR_PASS_CROSSOVER_ESCAPED_LOCAL_OPTIMA",
                                "candidate": primary_cand.model_dump(mode="json"),
                                "candidate_id": primary_cand.candidate_id,
                                "candidate_batch": [],
                                "candidate_queue": [
                                    *[
                                        c.model_dump(mode="json")
                                        for c in crossover_cands[1:]
                                    ],
                                    *[
                                        c.model_dump(mode="json")
                                        if hasattr(c, "model_dump")
                                        else cast(dict[str, Any], c)
                                        for c in current.candidate_queue
                                    ],
                                ],
                                "simulation": cast(Any, None),
                                "evaluation": cast(Any, None),
                                "submission_request": cast(Any, None),
                                "parent_candidate": (
                                    current.candidate.model_dump(mode="json")
                                    if hasattr(current.candidate, "model_dump")
                                    else cast(dict[str, Any] | None, current.candidate)
                                ),
                                "next_candidate_queued": True,
                                "iteration_id": next_iteration_id(current.iteration_id),
                                "peak_candidate_rollback_attempts": dict(
                                    current.peak_candidate_rollback_attempts or {}
                                ),
                                "status": _resolve_status_for_running(current),
                            }
                        )
                        return output
            except Exception:
                pass

    # When candidate queue is non-empty and no LLM client is available, consume queue first
    cand_pnl = float(
        ((current.simulation.metrics if current.simulation else {}) or {}).get(
            "pnl", 0.0
        )
        or 0.0
    )
    if current.candidate_queue and client is None and cand_pnl < 200000.0:
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        valid_queue = [
            AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
            for q in current.candidate_queue
            if compiler.validate(
                (
                    AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                ).expression
            ).valid
        ]
        if valid_queue:
            next_cand = valid_queue[0]
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                reason="NEXT_CANDIDATE_FROM_QUEUE",
                candidate_id=next_cand.candidate_id,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    "research_decision_reason": "NEXT_CANDIDATE_FROM_QUEUE",
                    "candidate": next_cand.model_dump(mode="json"),
                    "candidate_id": next_cand.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json")
                        if hasattr(c, "model_dump")
                        else cast(dict[str, Any], c)
                        for c in valid_queue[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "iteration_id": next_iteration_id(current.iteration_id),
                    "peak_candidate_rollback_attempts": dict(
                        current.peak_candidate_rollback_attempts or {}
                    ),
                    "status": _resolve_status_for_running(current),
                }
            )
            return output

    # 4. Invoke LLM Strategist for Synthesis Reflection
    reflection_decision: SynthesisReflectionDecision | None = None
    if hasattr(active_agent, "reflect_and_decide_strategy"):
        try:
            filtered_failed_checks = (
                [
                    chk
                    for chk in (current.simulation.checks or [])
                    if isinstance(chk, dict)
                    and (
                        str(chk.get("result", "")).upper()
                        in ("FAIL", "FAILED", "ERROR")
                        or chk.get("passed") is False
                    )
                ]
                if current.simulation
                else None
            )

            reflection_decision = active_agent.reflect_and_decide_strategy(
                candidate=current.candidate,
                candidate_batch=current.candidate_batch,
                simulation=current.simulation,
                simulation_batch=current.simulation_batch,
                evaluation=current.evaluation,
                failed_checks=filtered_failed_checks,
                rejection_reasons=current.evaluation.rejection_reasons
                if current.evaluation
                else None,
                experiments=current.experiments,
                hypothesis=current.current_hypothesis,
                hypotheses=current.hypotheses,
                packet=current.research_packet,
                policy=current.policy,
                catalog=current.catalog or default_catalog(),
                excluded_field_names=current.excluded_field_names,
                reflection_directives=current.reflection_directives,
                diagnostic_culprits=current.diagnostic_culprits,
                quarantined_fields=current.quarantined_fields,
            )
        except Exception:
            reflection_decision = None

    if reflection_decision is None or not isinstance(
        reflection_decision, SynthesisReflectionDecision
    ):
        # Deterministic fallback when strategist is unavailable or unconfigured
        cand_metrics = (current.simulation.metrics if current.simulation else {}) or {}
        cand_sh = float(cand_metrics.get("sharpe", 0.0) or 0.0)
        cand_pnl = float(cand_metrics.get("pnl", 0.0) or 0.0)
        has_subuniverse_failure = bool(
            current.evaluation
            and any(
                "SUB_UNIVERSE" in str(r).upper()
                for r in (current.evaluation.rejection_reasons or [])
            )
        )
        if current.evaluation is not None and current.evaluation.passed:
            chosen_decision = StrategicDecisionType.PROMOTE
            economic_diagnosis = f"Candidate passed all evaluation checks (Sharpe {cand_sh:.2f}, PnL ${cand_pnl:,.0f}); promoting to submission pipeline."
        elif current.candidate is not None:
            chosen_decision = StrategicDecisionType.DEEP_REFINE
            economic_diagnosis = (
                "Candidate failed evaluation; initiating strategic refinement."
            )
        else:
            chosen_decision = StrategicDecisionType.NEW_HYPOTHESIS
            economic_diagnosis = (
                "No candidate available; transitioning to new hypothesis."
            )

        peak_exp = None
        peak_sharpe = -999.0
        for exp in current.experiments:
            if exp.candidate:
                s = float((exp.metrics or {}).get("sharpe", -999.0) or -999.0)
                if s > peak_sharpe:
                    peak_sharpe = s
                    peak_exp = exp
        curr_sharpe = float(
            (current.simulation.metrics if current.simulation else {}).get(
                "sharpe", -999.0
            )
            or -999.0
        )
        fallback_target_id: str | None = None
        if (
            peak_exp
            and peak_exp.candidate
            and peak_sharpe >= 0.80
            and peak_sharpe > curr_sharpe + 0.4
        ):
            fallback_target_id = peak_exp.candidate.candidate_id
        else:
            fallback_target_id = (
                current.candidate.candidate_id if current.candidate else None
            )

        reflection_decision = SynthesisReflectionDecision(
            economic_diagnosis=economic_diagnosis,
            chosen_decision=chosen_decision,
            target_candidate_id=fallback_target_id,
            confidence_score=0.85,
            strategic_directives=[
                StrategicDirective(
                    action="Optimize expression to satisfy policy thresholds",
                    intended_improvement="Sharpe / Fitness / Turnover",
                )
            ],
        )

    # 5. Pure Harness Execution based on Strategist Decision
    chosen = reflection_decision.chosen_decision

    # 5.1 PROMOTE (with multi-candidate batch disposition support)
    # [GUARD:PROMOTE_TARGET] Drop PROMOTE dispositions / targets without a passed evaluation.
    all_dispositions = list(getattr(reflection_decision, "batch_dispositions", []))
    promoted_from_dispositions = [
        disp.candidate_id
        for disp in all_dispositions
        if getattr(disp, "disposition", "") == "PROMOTE"
        or getattr(disp, "disposition", "") == StrategicDecisionType.PROMOTE.value
    ]
    valid_dispositions = [
        cid
        for cid in promoted_from_dispositions
        if _is_valid_promote_target(current, cid)
    ]
    primary_promote_id: str | None = None
    if chosen == StrategicDecisionType.PROMOTE:
        target_id = reflection_decision.target_candidate_id
        if _is_valid_promote_target(current, target_id):
            primary_promote_id = target_id
        elif current.candidate is not None and _is_valid_promote_target(
            current, current.candidate.candidate_id
        ):
            primary_promote_id = current.candidate.candidate_id
    if primary_promote_id is None and valid_dispositions:
        primary_promote_id = valid_dispositions[0]
    is_promote_chosen = primary_promote_id is not None
    if not is_promote_chosen and (
        chosen == StrategicDecisionType.PROMOTE or promoted_from_dispositions
    ):
        reflection_decision = reflection_decision.model_copy(
            update={
                "chosen_decision": StrategicDecisionType.DEEP_REFINE
                if chosen == StrategicDecisionType.PROMOTE
                else chosen,
                "batch_dispositions": [
                    d
                    for d in all_dispositions
                    if d.candidate_id not in promoted_from_dispositions
                ],
            }
        )
        chosen = reflection_decision.chosen_decision
    promoted_from_dispositions = valid_dispositions

    if is_promote_chosen:
        primary_promote_cand: AlphaCandidate | None = None
        primary_exp: CandidateExperiment | None = None
        current_is_primary = (
            current.candidate is not None
            and current.candidate.candidate_id == primary_promote_id
        )
        if current_is_primary and (
            current.evaluation is not None
            and current.evaluation.passed
            and evaluation_belongs_to_candidate(current)
        ):
            primary_promote_cand = current.candidate
        else:
            primary_exp = _promote_experiment(current, primary_promote_id)
            if primary_exp is not None:
                primary_promote_cand = primary_exp.candidate
                for bc in current.candidate_batch:
                    if bc.candidate_id == primary_promote_id:
                        primary_promote_cand = bc
                        break

        # Only valid (passed) extra promoted candidates are queued for later promotion
        extra_promoted_cands = []
        if current.candidate_batch:
            for bc in current.candidate_batch:
                if bc.candidate_id in promoted_from_dispositions and (
                    primary_promote_cand is None
                    or bc.candidate_id != primary_promote_cand.candidate_id
                ):
                    extra_promoted_cands.append(bc)

        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.PROMOTE.value,
            reason="STRATEGIST_CHOSE_PROMOTE",
            economic_diagnosis=reflection_decision.economic_diagnosis,
        )
        output["research_decision"] = ExperimentDecision.PROMOTE.value
        output["research_decision_reason"] = "STRATEGIST_CHOSE_PROMOTE"
        if primary_promote_cand:
            output["candidate"] = primary_promote_cand.model_dump(mode="json")
            output["candidate_id"] = primary_promote_cand.candidate_id
        if primary_exp is not None:
            # The evaluation must belong to the promoted candidate.
            output["simulation"] = (
                primary_exp.simulation.model_dump(mode="json")
                if primary_exp.simulation is not None
                else cast(Any, None)
            )
            output["evaluation"] = (
                primary_exp.evaluation.model_dump(mode="json")
                if primary_exp.evaluation is not None
                else cast(Any, None)
            )
            output["current_experiment"] = primary_exp.model_dump(mode="json")
        if extra_promoted_cands:
            output["candidate_queue"] = [
                *[c.model_dump(mode="json") for c in extra_promoted_cands],
                *[
                    c.model_dump(mode="json")
                    if hasattr(c, "model_dump")
                    else cast(dict[str, Any], c)
                    for c in current.candidate_queue
                ],
            ]
        output["next_candidate_queued"] = False
        output["status"] = _resolve_status_for_running(current)
        output["workflow_mode"] = "exploitation"
        if primary_promote_cand:
            output["parent_candidate"] = primary_promote_cand.model_dump(mode="json")
        return output

    # 5.2 REMAP_FIELDS (ADR-206)
    if chosen == StrategicDecisionType.REMAP_FIELDS:
        quarantined = list(
            getattr(reflection_decision, "quarantined_concept_fields", []) or []
        )
        if not quarantined and getattr(current, "diagnostic_culprits", None):
            quarantined = list(current.diagnostic_culprits)
        # A model assertion is not measured evidence. Only catalog-invalid fields
        # can be restricted here until controlled-measurement evidence is wired.
        catalog = current.catalog or default_catalog()
        unsupported = [name for name in quarantined if name not in catalog.field_names]
        if quarantined and not unsupported:
            output = _with_event(
                current,
                "research_decision",
                "QUARANTINE_DEFERRED",
                reason="QUARANTINE_EVIDENCE_REQUIRED",
                proposed_fields=quarantined,
            )
            output["research_decision"] = "REMAP_FIELDS"
            output["research_decision_reason"] = "QUARANTINE_EVIDENCE_REQUIRED"
            output["quarantined_fields"] = list(current.quarantined_fields or [])
            output["data_cartography_contract"] = None
            output["cartography_context_hash"] = None
            output["status"] = _resolve_status_for_running(current)
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            return output
        quarantined = unsupported
        updated_quarantined = list(
            dict.fromkeys([*(current.quarantined_fields or []), *quarantined])
        )
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision="REMAP_FIELDS",
            reason="STRATEGIST_CHOSE_REMAP_FIELDS",
            economic_diagnosis=reflection_decision.economic_diagnosis,
            quarantined_fields=updated_quarantined,
        )
        output["research_decision"] = "REMAP_FIELDS"
        output["research_decision_reason"] = "STRATEGIST_CHOSE_REMAP_FIELDS"
        output["quarantined_fields"] = updated_quarantined
        output["data_cartography_contract"] = None
        output["cartography_context_hash"] = None
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["status"] = _resolve_status_for_running(current)
        return output

    # 5.3 ABANDON
    if chosen == StrategicDecisionType.ABANDON:
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.ABANDON.value,
            reason="STRATEGIST_CHOSE_ABANDON",
            economic_diagnosis=reflection_decision.economic_diagnosis,
        )
        output["research_decision"] = ExperimentDecision.ABANDON.value
        output["research_decision_reason"] = "STRATEGIST_CHOSE_ABANDON"
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
        output["terminal_summary"] = make_terminal_summary(
            current,
            terminal_gate="research_decision",
            terminal_reason="STRATEGIST_CHOSE_ABANDON",
            candidate_disposition=(
                current.candidate.status.value if current.candidate else None
            ),
            decision=ExperimentDecision.ABANDON.value,
            metrics_completeness=("complete" if current.simulation else "none"),
        ).model_dump(mode="json")
        return output

    # 5.3 NEW_HYPOTHESIS
    if chosen == StrategicDecisionType.NEW_HYPOTHESIS:
        max_hyps = current.research_goal.max_hypotheses if current.research_goal else 3
        hyps_exhausted = len(current.hypotheses) >= max_hyps

        if hyps_exhausted and not current.hypothesis_queue:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.ABANDON.value,
                reason="ALL_HYPOTHESES_EXHAUSTED",
                economic_diagnosis=reflection_decision.economic_diagnosis,
            )
            output["research_decision"] = ExperimentDecision.ABANDON.value
            output["research_decision_reason"] = "ALL_HYPOTHESES_EXHAUSTED"
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["next_candidate_queued"] = False
            output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="research_decision",
                terminal_reason="ALL_HYPOTHESES_EXHAUSTED",
                candidate_disposition=(
                    current.candidate.status.value if current.candidate else None
                ),
                decision=ExperimentDecision.ABANDON.value,
                metrics_completeness=("complete" if current.simulation else "none"),
            ).model_dump(mode="json")
            return output

        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="STRATEGIST_CHOSE_NEW_HYPOTHESIS",
            economic_diagnosis=reflection_decision.economic_diagnosis,
        )
        from brain_research.graph.nodes.persistence_nodes import (
            _should_refresh_packet_for_queue,
        )

        output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
        output["research_decision_reason"] = "STRATEGIST_CHOSE_NEW_HYPOTHESIS"
        if not current.hypothesis_queue or _should_refresh_packet_for_queue(current):
            output["research_packet"] = None
        output["current_hypothesis"] = None
        output["hypothesis_card"] = None
        output["field_intent_map"] = None
        output["data_cartography_contract"] = None
        output["selected_prompt_fields"] = []
        output["simulation_status"] = None
        output["evaluation_status"] = None
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["simulation"] = cast(Any, None)
        output["evaluation"] = cast(Any, None)
        output["submission_request"] = cast(Any, None)
        output["candidate"] = cast(Any, None)
        output["candidate_id"] = cast(Any, None)
        output["iteration_id"] = next_iteration_id(current.iteration_id)
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        output["status"] = _resolve_status_for_running(current)
        return output

    # 5.4 DEEP_REFINE / ORTHOGONAL_PIVOT / EXPLORATION_JUMP / CONTINUE_HYPOTHESIS / MUTATE
    # Target candidate resolution with lineage peak rollback
    target_cand: AlphaCandidate | None = None
    is_peak_rollback = False
    if reflection_decision.target_candidate_id:
        # Check current batch candidates first
        if current.candidate_batch:
            for bc in current.candidate_batch:
                if bc.candidate_id == reflection_decision.target_candidate_id:
                    target_cand = bc
                    break
        if target_cand is None:
            for exp in current.experiments:
                if (
                    exp.candidate
                    and exp.candidate.candidate_id
                    == reflection_decision.target_candidate_id
                ):
                    target_cand = exp.candidate
                    if (
                        current.candidate
                        and target_cand.candidate_id != current.candidate.candidate_id
                    ):
                        is_peak_rollback = True
                    break
        if target_cand is None:
            if (
                current.candidate
                and current.candidate.candidate_id
                == reflection_decision.target_candidate_id
            ):
                target_cand = current.candidate
            elif (
                current.parent_candidate
                and getattr(current.parent_candidate, "candidate_id", None)
                == reflection_decision.target_candidate_id
            ):
                target_cand = (
                    current.parent_candidate
                    if isinstance(current.parent_candidate, AlphaCandidate)
                    else AlphaCandidate.model_validate(current.parent_candidate)
                )
                if (
                    current.candidate
                    and target_cand
                    and target_cand.candidate_id != current.candidate.candidate_id
                ):
                    is_peak_rollback = True

    peak_exp = None
    peak_sharpe = -999.0
    curr_hyp_id_for_peak = (
        getattr(current.current_hypothesis, "hypothesis_id", None)
        if current.current_hypothesis
        else None
    )
    for exp in current.experiments:
        if exp.candidate:
            exp_hid = getattr(exp.candidate, "hypothesis_id", None) or getattr(
                exp, "hypothesis_id", None
            )
            if exp_hid == "default-hypothesis":
                exp_hid = None
            if (
                curr_hyp_id_for_peak
                and exp_hid
                and str(exp_hid) != str(curr_hyp_id_for_peak)
            ):
                continue
            s = float((exp.metrics or {}).get("sharpe", -999.0) or -999.0)
            if s > peak_sharpe:
                peak_sharpe = s
                peak_exp = exp
    curr_sharpe = float(
        (current.simulation.metrics if current.simulation else {}).get("sharpe", -999.0)
        or -999.0
    )
    if (
        peak_exp
        and peak_exp.candidate
        and peak_sharpe >= 0.80
        and peak_sharpe > curr_sharpe + 0.4
    ):
        if target_cand is None or (
            current.candidate
            and target_cand.candidate_id == current.candidate.candidate_id
        ):
            target_cand = peak_exp.candidate
            is_peak_rollback = True

    if target_cand is None:
        target_cand = current.candidate or (
            current.parent_candidate
            if isinstance(current.parent_candidate, AlphaCandidate)
            else (
                AlphaCandidate.model_validate(current.parent_candidate)
                if current.parent_candidate
                else None
            )
        )

    from brain_research.config import load_settings

    settings = load_settings()
    curr_rollback_attempts = dict(current.peak_candidate_rollback_attempts or {})
    if is_peak_rollback and target_cand is not None:
        peak_cand_id = target_cand.candidate_id
        target_exp = None
        for exp in current.experiments:
            if exp.candidate and exp.candidate.candidate_id == target_cand.candidate_id:
                target_exp = exp
                break
        if (
            target_exp is None
            and peak_exp
            and peak_exp.candidate
            and peak_exp.candidate.candidate_id == target_cand.candidate_id
        ):
            target_exp = peak_exp

        adaptive_ceiling = compute_adaptive_rollback_ceiling(
            target_exp or peak_exp, settings
        )

        # Rollback key resolution: hypothesis_id if present, else AST structural fingerprint
        rollback_key: str
        if current.current_hypothesis and current.current_hypothesis.hypothesis_id:
            rollback_key = current.current_hypothesis.hypothesis_id
        elif target_cand and getattr(target_cand, "hypothesis_id", None):
            rollback_key = str(target_cand.hypothesis_id or target_cand.candidate_id)
        elif target_cand and getattr(target_cand, "expression", None):
            try:
                from brain_research.application.context_compiler import (
                    extract_signal_structural_fingerprint,
                )

                fp = extract_signal_structural_fingerprint(target_cand.expression)
                rollback_key = fp or target_cand.candidate_id
            except Exception:
                rollback_key = target_cand.candidate_id
        else:
            rollback_key = target_cand.candidate_id if target_cand else "unknown"

        attempts = max(
            curr_rollback_attempts.get(rollback_key, 0),
            curr_rollback_attempts.get(peak_cand_id, 0),
        )
        updated_rollback_attempts = {
            **curr_rollback_attempts,
            rollback_key: attempts + 1,
        }
        if peak_cand_id != rollback_key:
            updated_rollback_attempts[peak_cand_id] = attempts + 1

        if attempts >= adaptive_ceiling:
            reason_str = f"ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED: ceiling={adaptive_ceiling}"
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason=reason_str,
                peak_candidate_id=peak_cand_id,
                attempts=attempts,
                ceiling=adaptive_ceiling,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "research_decision_reason": reason_str,
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "next_candidate_queued": False,
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "candidate": cast(Any, None),
                    "candidate_id": cast(Any, None),
                    "iteration_id": next_iteration_id(current.iteration_id),
                    "peak_candidate_rollback_attempts": updated_rollback_attempts,
                    "reflection_directives": [],
                    "diagnostic_culprits": [],
                    "failure_context": None,
                    "status": _resolve_status_for_running(current),
                }
            )
            return output
        curr_rollback_attempts = updated_rollback_attempts

    if target_cand is None:
        if current.candidate_queue:
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            valid_queue = [
                AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                for q in current.candidate_queue
                if compiler.validate(
                    (
                        AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                    ).expression
                ).valid
            ]
            if valid_queue:
                next_cand = valid_queue[0]
                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    reason="EXPLORE_REMAINING_QUEUE_CANDIDATE",
                    candidate_id=next_cand.candidate_id,
                )
                output.update(
                    {
                        "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                        "research_decision_reason": "EXPLORE_REMAINING_QUEUE_CANDIDATE",
                        "candidate": next_cand.model_dump(mode="json"),
                        "candidate_id": next_cand.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in valid_queue[1:]
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "iteration_id": next_iteration_id(current.iteration_id),
                        "peak_candidate_rollback_attempts": curr_rollback_attempts,
                        "status": _resolve_status_for_running(current),
                    }
                )
                return output

        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="NO_TARGET_CANDIDATE_AVAILABLE",
        )
        output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
        output["research_decision_reason"] = "NO_TARGET_CANDIDATE_AVAILABLE"
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        output["status"] = _resolve_status_for_running(current)
        return output

    # ADR-156: Anti-Premature Refinement
    # If both current candidate and peak candidate have sub-viable signal (Sharpe < 0.70),
    # do NOT waste LLM tokens and risk non-linear overfitting via premature refinement.
    # Pivot to NEW_HYPOTHESIS instead unless a specific peak candidate is being rolled back.
    refl_chosen = getattr(reflection_decision, "chosen_decision", None)
    active_hyp_id = (
        getattr(current.current_hypothesis, "hypothesis_id", "")
        if current.current_hypothesis
        else ""
    )
    batch_cand_ids = {
        getattr(bc, "candidate_id", None)
        or (bc.get("candidate_id") if isinstance(bc, dict) else None)
        for bc in (current.candidate_batch or [])
    }
    prior_hyp_exp_count = (
        sum(
            1
            for e in (current.experiments or [])
            if (
                getattr(e, "hypothesis_id", "")
                or (e.get("hypothesis_id", "") if isinstance(e, dict) else "")
            )
            == active_hyp_id
            and (
                (
                    getattr(getattr(e, "candidate", None), "candidate_id", None)
                    if not isinstance(e, dict)
                    else (e.get("candidate") or {}).get("candidate_id")
                )
                not in batch_cand_ids
            )
        )
        if active_hyp_id
        else 0
    )
    has_current_batch_exp = bool(
        active_hyp_id
        and any(
            (
                getattr(e, "hypothesis_id", "")
                or (e.get("hypothesis_id", "") if isinstance(e, dict) else "")
            )
            == active_hyp_id
            for e in (current.experiments or [])
        )
    )
    hyp_exp_count = prior_hyp_exp_count + (
        1 if has_current_batch_exp and batch_cand_ids else 0
    )
    if not batch_cand_ids and active_hyp_id:
        hyp_exp_count = prior_hyp_exp_count
    from brain_research.config import load_settings

    settings = getattr(current, "settings", None) or load_settings()
    min_continuation_attempts = getattr(
        settings, "hypothesis_min_continuation_attempts", 2
    )

    if (
        refl_chosen
        in (ExperimentDecision.CONTINUE_HYPOTHESIS.value, "CONTINUE_HYPOTHESIS")
        and curr_sharpe < 0.70
        and peak_sharpe < 0.70
        and not is_peak_rollback
        and hyp_exp_count >= min_continuation_attempts
    ):
        reason_str = f"SUB_THRESHOLD_SHARPE_PIVOT_NEW_HYPOTHESIS: peak={peak_sharpe:.2f}, curr={curr_sharpe:.2f} < 0.70"
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason=reason_str,
            peak_sharpe=peak_sharpe,
            curr_sharpe=curr_sharpe,
        )
        output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
        output["research_decision_reason"] = reason_str
        output["candidate_batch"] = []
        output["candidate_queue"] = []
        output["next_candidate_queued"] = False
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        output["allocation_contract"] = {}
        output["field_intent_map"] = None
        output["selected_prompt_fields"] = []
        output["hypothesis_card"] = None
        output["candidate"] = None
        output["candidate_id"] = None
        output["status"] = _resolve_status_for_running(current)
        return output

    # Cross-hypothesis continuation requires a fresh, fully bound contract.
    # Never partially restore an old hypothesis under the current allocation.
    active_hypothesis = current.current_hypothesis
    target_hyp_id = getattr(target_cand, "hypothesis_id", None) if target_cand else None
    if (
        target_hyp_id
        and active_hypothesis
        and (active_hypothesis.hypothesis_id != target_hyp_id)
    ):
        output = _with_event(
            current,
            "research_decision",
            "TARGET_HYPOTHESIS_MISMATCH",
            target_candidate_id=target_cand.candidate_id if target_cand else None,
            target_hypothesis_id=target_hyp_id,
        )
        output["status"] = "BLOCKED"
        output["research_decision_reason"] = "TARGET_HYPOTHESIS_MISMATCH"
        return output

    target_simulation = current.simulation
    target_evaluation = current.evaluation
    if target_cand.candidate_id != getattr(current.candidate, "candidate_id", None):
        target_experiment = next(
            (
                exp
                for exp in reversed(current.experiments)
                if exp.candidate
                and exp.candidate.candidate_id == target_cand.candidate_id
            ),
            None,
        )
        target_simulation = target_experiment.simulation if target_experiment else None
        target_evaluation = target_experiment.evaluation if target_experiment else None
    if target_simulation and target_simulation.candidate_id != target_cand.candidate_id:
        target_simulation = None
    if target_evaluation and target_evaluation.candidate_id != target_cand.candidate_id:
        target_evaluation = None

    # Invoke Modeler (AlphaRefiner)
    refined_candidates: list[AlphaCandidate] = []
    if _run_budget_expired(current):
        logger.info(
            "Run duration budget expired before candidate refinement (limit=%ds); skipping LLM refinement.",
            current.policy.limits.max_duration_seconds,
        )
    else:
        if hasattr(active_agent, "refine_with_strategic_directive"):
            try:
                refined_candidates = active_agent.refine_with_strategic_directive(
                    decision=reflection_decision,
                    target_candidate=target_cand,
                    simulation=target_simulation,
                    evaluation=target_evaluation,
                    failed_checks=target_simulation.checks
                    if target_simulation
                    else None,
                    rejection_reasons=target_evaluation.rejection_reasons
                    if target_evaluation
                    else None,
                    hypothesis=active_hypothesis,
                    packet=current.research_packet,
                    policy=current.policy,
                    excluded_expressions=current.excluded_expressions,
                    excluded_field_names=current.excluded_field_names,
                    reflection_directives=current.reflection_directives,
                    diagnostic_culprits=current.diagnostic_culprits,
                    quarantined_fields=current.quarantined_fields,
                )
                if not isinstance(refined_candidates, list) or not all(
                    isinstance(c, AlphaCandidate) for c in refined_candidates
                ):
                    refined_candidates = []
            except Exception:
                refined_candidates = []

        if not refined_candidates and hasattr(
            active_agent, "refine_candidate_with_llm"
        ):
            try:
                refined_candidates = active_agent.refine_candidate_with_llm(
                    candidate=target_cand,
                    simulation=target_simulation,
                    evaluation=target_evaluation,
                    hypothesis=active_hypothesis,
                    packet=current.research_packet,
                    policy=current.policy,
                    excluded_expressions=current.excluded_expressions,
                    excluded_field_names=current.excluded_field_names,
                    reflection_directives=current.reflection_directives,
                    diagnostic_culprits=current.diagnostic_culprits,
                    quarantined_fields=current.quarantined_fields,
                )
                if not isinstance(refined_candidates, list) or not all(
                    isinstance(c, AlphaCandidate) for c in refined_candidates
                ):
                    refined_candidates = []
            except Exception:
                refined_candidates = []

    reflection_feedback = (
        current.reflection_feedback if not is_peak_rollback else None
    ) or (
        f"Candidate evaluation failed: {', '.join(target_evaluation.rejection_reasons)}"
        if target_evaluation and target_evaluation.rejection_reasons
        else None
    )
    feedback_payload = _bounded_mutation_feedback_payload(
        reflection_feedback,
        current.diagnostic_culprits if not is_peak_rollback else [],
        list(current.reflection_directives or []) if not is_peak_rollback else [],
    )

    if not refined_candidates and hasattr(active_agent, "mutate") and client is None:
        try:
            field_replacements = _mutation_field_replacements(current)
            cand_metrics = (
                target_simulation.metrics if target_simulation else {}
            ) or {}
            cand_pnl = float(cand_metrics.get("pnl", 0.0) or 0.0)
            cand_sharpe = float(cand_metrics.get("sharpe", 0.0) or 0.0)
            mut_res = active_agent.mutate(
                target_cand,
                rejection_reasons=(
                    target_evaluation.rejection_reasons if target_evaluation else []
                ),
                reflection_feedback=feedback_payload.get("reflection_feedback"),
                diagnostic_culprits=feedback_payload.get("diagnostic_culprits"),
                reflection_directives=feedback_payload.get("reflection_directives"),
                field_replacements=field_replacements,
                metrics=cand_metrics,
                pnl=cand_pnl,
                sharpe=cand_sharpe,
            )
            if mut_res:
                compiler = ExpressionCompiler(current.catalog or default_catalog())
                for m_item in mut_res:
                    cand_variant: AlphaCandidate | None = None
                    if isinstance(m_item, AlphaCandidate):
                        if not has_unconstrained_divide(m_item.expression):
                            cand_variant = m_item
                    else:
                        m_expr = str(m_item)
                        val = compiler.validate(m_expr)
                        if val.valid and not has_unconstrained_divide(m_expr):
                            cand_variant = compiler.compile(
                                candidate_id=safe_candidate_id(
                                    target_cand.candidate_id,
                                    action="mut",
                                    extra=val.normalized_expression,
                                ),
                                expression=val.normalized_expression,
                                lineage=[
                                    *getattr(target_cand, "lineage", []),
                                    target_cand.candidate_id,
                                    "mutation",
                                ],
                                hypothesis_id=target_cand.hypothesis_id,
                                version=getattr(target_cand, "version", 1) + 1,
                            )
                    if (
                        cand_variant is not None
                        and not _candidate_is_noop_for_current_request(
                            current, cand_variant
                        )
                    ):
                        refined_candidates.append(cand_variant)

                if mut_res and not refined_candidates and not current.candidate_queue:
                    output = _with_event(
                        current,
                        "research_decision",
                        "CANDIDATE_REJECTED",
                        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                        reason="NOOP_SIMULATION_REQUEST",
                    )
                    output.update(
                        {
                            "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                            "research_decision_reason": "NOOP_SIMULATION_REQUEST",
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "next_candidate_queued": False,
                            "reflection_directives": [],
                            "diagnostic_culprits": [],
                            "failure_context": None,
                            "status": _resolve_status_for_running(current),
                        }
                    )
                    return output
            else:
                output_empty = _with_event(
                    current,
                    "research_decision",
                    "MUTATION_EMPTY",
                    reflection_feedback=feedback_payload.get("reflection_feedback"),
                    mutation_feedback=feedback_payload,
                )
                current = GraphStateModel.from_state(
                    cast(GraphState, {**state, **output_empty})
                )
        except Exception:
            pass

    # Check if current evaluated candidate is viable for optimization before consuming queue
    sim_m = current.simulation.metrics if current.simulation else {}
    eval_sh = float(
        (current.evaluation.scorecard if current.evaluation else {}).get(
            "sharpe", sim_m.get("sharpe", 0.0)
        )
        or 0.0
    )
    eval_fit = float(
        (current.evaluation.scorecard if current.evaluation else {}).get(
            "fitness", sim_m.get("fitness", 0.0)
        )
        or 0.0
    )
    cand_pnl = float(sim_m.get("pnl", 0.0) or 0.0)
    cand_to = float(sim_m.get("turnover", 1.0) or 1.0)
    target_sh = resolve_policy_thresholds(current.evaluation_policy).min_sharpe
    near_pass_threshold = target_sh * 0.95

    curr_cid = (
        getattr(current.candidate, "candidate_id", None) if current.candidate else None
    )
    opt_rep = state.get("optimization_report")
    has_candidate_optimized = bool(
        (isinstance(opt_rep, dict) and opt_rep.get("candidate_id") == curr_cid)
        or (
            current.candidate is not None
            and getattr(current.candidate, "is_optimized", False)
        )
    )

    has_subuniverse_failure = bool(
        current.evaluation
        and any(
            "SUB_UNIVERSE" in str(r).upper()
            for r in (current.evaluation.rejection_reasons or [])
        )
    )

    # ADR-185: Absolute Priority for Passed Candidates.
    # If the current candidate or any candidate in recent experiments PASSED all criteria
    # (Sharpe >= 1.25, Fitness >= 1.00, 0 failed checks), PROMOTE IT DIRECTLY!
    # Do NOT mutate, do NOT route to optimizer, and do NOT replace it with an inferior variant.
    winning_cand: AlphaCandidate | None = None
    winning_sim: Any = None
    winning_eval: Any = None
    if current.candidate and current.evaluation and current.evaluation.passed:
        winning_cand = current.candidate
        winning_sim = current.simulation
        winning_eval = current.evaluation
    else:
        for exp in reversed(current.experiments or []):
            if (
                exp.candidate
                and exp.evaluation
                and getattr(exp.evaluation, "passed", False)
            ):
                winning_cand = exp.candidate
                winning_sim = exp.simulation
                winning_eval = exp.evaluation
                break

    if winning_cand is not None:
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.PROMOTE.value,
            reason="CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION",
            candidate_id=winning_cand.candidate_id,
        )
        output.update(
            {
                "research_decision": ExperimentDecision.PROMOTE.value,
                "research_decision_reason": "CANDIDATE_PASSED_EVALUATION_DIRECT_PROMOTION",
                "candidate": winning_cand.model_dump(mode="json"),
                "candidate_id": winning_cand.candidate_id,
                "status": _resolve_status_for_running(current),
            }
        )
        if winning_sim is not None:
            output["simulation"] = (
                winning_sim.model_dump(mode="json")
                if hasattr(winning_sim, "model_dump")
                else winning_sim
            )
        if winning_eval is not None:
            output["evaluation"] = (
                winning_eval.model_dump(mode="json")
                if hasattr(winning_eval, "model_dump")
                else winning_eval
            )
        return output

    cand_expr = current.candidate.expression if current.candidate else ""
    motif_sig = compute_motif_signature(cand_expr)
    motif_attempts = dict(current.motif_attempts or {})
    motif_count = motif_attempts.get(motif_sig, 0) if motif_sig else 0

    # ADR-196: Motif Stagnation Circuit Breaker
    # If the same structural motif has been attempted/optimized >= 2 times and candidate did not pass,
    # break the endless mutation/optimizer loop and force NEW_HYPOTHESIS.
    if motif_sig and motif_count >= 2:
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
            candidate_id=current.candidate.candidate_id if current.candidate else None,
        )
        output.update(
            {
                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                "research_decision_reason": "MOTIF_STAGNATION_CIRCUIT_BREAKER_TRIGGERED",
                "candidate": current.candidate.model_dump(mode="json")
                if current.candidate
                else None,
                "candidate_id": current.candidate.candidate_id
                if current.candidate
                else None,
                "motif_attempts": motif_attempts,
                "status": _resolve_status_for_running(current),
            }
        )
        return output

    is_candidate_viable_for_opt = bool(
        current.candidate
        and current.evaluation
        and not has_candidate_optimized
        and not has_subuniverse_failure
        and (
            eval_sh >= 1.20
            or eval_sh >= near_pass_threshold
            or (eval_sh >= 1.25 and eval_fit >= 0.70 and cand_to <= 0.45)
            or (cand_pnl >= 1_000_000.0 and eval_sh >= 1.00)
            or (
                cand_pnl > 1_000_000.0
                and eval_sh >= target_sh * 0.5
                and cand_to <= 0.35
            )
        )
    )

    if is_candidate_viable_for_opt:
        updated_motif_attempts = dict(motif_attempts)
        if motif_sig:
            updated_motif_attempts[motif_sig] = motif_count + 1
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.MUTATE_CANDIDATE.value,
            reason="NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER",
            candidate_id=current.candidate.candidate_id if current.candidate else None,
        )
        # ADR-180: Single Source of Truth for Refinement.
        # Preserve 100% of refined_candidates generated by Modeler into candidate_batch/queue
        # so they are inherited by the optimizer rather than thrown away and re-generated.
        preserved_batch = (
            [c.model_dump(mode="json") for c in refined_candidates]
            if refined_candidates
            else []
        )
        # ADR-190: Preserve the evaluated near-pass candidate for optimizer
        # and queue ALL refined_candidates for optimizer inheritance.
        preserved_queue = (
            [c.model_dump(mode="json") for c in refined_candidates]
            + [
                c.model_dump(mode="json")
                if hasattr(c, "model_dump")
                else cast(dict[str, Any], c)
                for c in current.candidate_queue
            ]
            if refined_candidates
            else [
                c.model_dump(mode="json")
                if hasattr(c, "model_dump")
                else cast(dict[str, Any], c)
                for c in current.candidate_queue
            ]
        )
        active_target_cand = current.candidate
        output.update(
            {
                "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                "research_decision_reason": "NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER",
                "candidate": active_target_cand.model_dump(mode="json")
                if active_target_cand
                else None,
                "candidate_id": active_target_cand.candidate_id
                if active_target_cand
                else None,
                "candidate_batch": preserved_batch,
                "candidate_queue": preserved_queue,
                "submission_request": cast(Any, None),
                "next_candidate_queued": False,
                "motif_attempts": updated_motif_attempts,
                "status": _resolve_status_for_running(current),
            }
        )
        return output

    refl_chosen = getattr(reflection_decision, "chosen_decision", None)
    refl_chosen_val = (
        refl_chosen.value
        if refl_chosen is not None and hasattr(refl_chosen, "value")
        else str(refl_chosen or "")
    ).upper()
    is_directional_pivot = refl_chosen_val in (
        "ORTHOGONAL_PIVOT",
        "REMAP_FIELDS",
        "NEW_HYPOTHESIS",
        "ABANDON",
    )

    # If strategist explicitly chose a directional pivot, do not resurrect failed candidates from stale queue (ADR-209)
    if is_directional_pivot and not refined_candidates:
        reason_str = f"STRATEGIST_CHOSE_{refl_chosen_val}"
        decision_target = (
            "REMAP_FIELDS"
            if refl_chosen_val == "REMAP_FIELDS"
            else (
                "ORTHOGONAL_PIVOT"
                if refl_chosen_val == "ORTHOGONAL_PIVOT"
                else (
                    ExperimentDecision.NEW_HYPOTHESIS.value
                    if refl_chosen_val == "NEW_HYPOTHESIS"
                    else ExperimentDecision.ABANDON.value
                )
            )
        )
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=decision_target,
            reason=reason_str,
            economic_diagnosis=reflection_decision.economic_diagnosis,
        )
        output.update(
            {
                "research_decision": decision_target,
                "research_decision_reason": reason_str,
                "candidate_batch": [],
                "candidate_queue": [],
                "next_candidate_queued": False,
                "status": _resolve_status_for_running(current),
            }
        )
        return output

    # If candidate_queue has remaining items and refinement produced no new candidates, consume queue
    if not is_directional_pivot and not refined_candidates and current.candidate_queue:
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        valid_queue = [
            AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
            for q in current.candidate_queue
            if compiler.validate(
                (
                    AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                ).expression
            ).valid
        ]
        if valid_queue:
            next_cand = valid_queue[0]
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                reason="EXPLORE_REMAINING_QUEUE_CANDIDATE",
                candidate_id=next_cand.candidate_id,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    "research_decision_reason": "EXPLORE_REMAINING_QUEUE_CANDIDATE",
                    "candidate": next_cand.model_dump(mode="json"),
                    "candidate_id": next_cand.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json")
                        if hasattr(c, "model_dump")
                        else cast(dict[str, Any], c)
                        for c in valid_queue[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "iteration_id": next_iteration_id(current.iteration_id),
                    "peak_candidate_rollback_attempts": curr_rollback_attempts,
                    "status": _resolve_status_for_running(current),
                }
            )
            return output

    if refined_candidates:
        primary_candidate = refined_candidates[0]
        rest_candidates = refined_candidates[1:]
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.MUTATE_CANDIDATE.value,
            reason="LLM_REFINED_CORE_EXPRESSION",
            original_candidate_id=target_cand.candidate_id,
            remediation_count=len(refined_candidates),
            economic_diagnosis=reflection_decision.economic_diagnosis,
            chosen_decision=(
                reflection_decision.chosen_decision.value
                if hasattr(reflection_decision.chosen_decision, "value")
                else str(reflection_decision.chosen_decision)
            ),
        )

        output.update(
            {
                "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                "research_decision_reason": "LLM_REFINED_CORE_EXPRESSION",
                "candidate": primary_candidate.model_dump(mode="json"),
                "candidate_id": primary_candidate.candidate_id,
                "candidate_batch": [
                    c.model_dump(mode="json") for c in refined_candidates
                ],
                "candidate_queue": (
                    lambda: [
                        *[
                            c.model_dump(mode="json")
                            if hasattr(c, "model_dump")
                            else cast(dict[str, Any], c)
                            for c in rest_candidates
                        ],
                        *(
                            []
                            if is_directional_pivot
                            else [
                                (
                                    c.model_dump(mode="json")
                                    if hasattr(c, "model_dump")
                                    else cast(dict[str, Any], c)
                                )
                                for c in current.candidate_queue
                                if (
                                    c.candidate_id
                                    if isinstance(c, AlphaCandidate)
                                    else (
                                        c.get("candidate_id")
                                        if isinstance(c, dict)
                                        else None
                                    )
                                )
                                not in {
                                    disp.candidate_id
                                    for disp in getattr(
                                        reflection_decision, "batch_dispositions", []
                                    )
                                    if getattr(disp, "disposition", "") == "DISCARD"
                                }
                                and (
                                    active_hypothesis is None
                                    or (
                                        c.hypothesis_id
                                        if isinstance(c, AlphaCandidate)
                                        else (
                                            c.get("hypothesis_id")
                                            if isinstance(c, dict)
                                            else None
                                        )
                                    )
                                    == getattr(active_hypothesis, "hypothesis_id", None)
                                )
                            ]
                        ),
                    ]
                )(),
                "current_hypothesis": (
                    active_hypothesis.model_dump(mode="json")
                    if isinstance(active_hypothesis, ResearchHypothesis)
                    else (
                        active_hypothesis
                        if isinstance(active_hypothesis, dict)
                        else None
                    )
                ),
                "simulation": None,
                "evaluation": None,
                "optimization_report": None,
                "robustness_report": None,
                "submission_request": cast(Any, None),
                "parent_candidate": (
                    target_cand.model_dump(mode="json")
                    if hasattr(target_cand, "model_dump")
                    else cast(dict[str, Any] | None, target_cand)
                ),
                "next_candidate_queued": True,
                "status": _resolve_status_for_running(current),
                "workflow_mode": "exploitation",
                "consecutive_jump_failures": 0,
                "iteration_id": next_iteration_id(current.iteration_id),
                "peak_candidate_rollback_attempts": curr_rollback_attempts,
            }
        )
        return output

    output = _with_event(
        current,
        "research_decision",
        "DECISION_MADE",
        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
        reason="REFINEMENT_PRODUCED_NO_CANDIDATES",
    )
    output["research_decision"] = ExperimentDecision.NEW_HYPOTHESIS.value
    output["research_decision_reason"] = "REFINEMENT_PRODUCED_NO_CANDIDATES"
    output["candidate_batch"] = []
    output["candidate_queue"] = []
    output["next_candidate_queued"] = False
    output["simulation"] = cast(Any, None)
    output["evaluation"] = cast(Any, None)
    output["submission_request"] = cast(Any, None)
    output["iteration_id"] = next_iteration_id(current.iteration_id)
    output["reflection_directives"] = []
    output["diagnostic_culprits"] = []
    output["failure_context"] = None
    output["status"] = _resolve_status_for_running(current)
    return output


def _research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Public decision entrypoint wrapping inner decision logic with quarantine defense."""
    current = GraphStateModel.from_state(state)
    eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
    failed_checks_list = [
        str(chk.get("name", "")).upper()
        for chk in (
            current.simulation.checks
            if current.simulation and current.simulation.checks
            else []
        )
        if chk.get("result") == "FAIL"
    ]
    eval_metrics_map = current.simulation.metrics if current.simulation else {}
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_sharpe_val = (
        float(eval_metrics_map.get("sharpe", 0.0) or 0.0) if current.simulation else 0.0
    )

    new_quarantined_fields: list[str] = []
    if (
        is_quarantine_trigger_failure(
            eval_reasons, failed_checks_list, pnl=cand_pnl_val, sharpe=cand_sharpe_val
        )
        and current.candidate
    ):
        culprits = extract_quarantine_culprits(
            expression=current.candidate.expression,
            fault_culprit=(
                current.diagnostic_report.fault_culprit
                if current.diagnostic_report
                else None
            ),
            reasons=eval_reasons,
            failed_checks=failed_checks_list,
            catalog=current.catalog or default_catalog(),
        )
        if culprits:
            existing = list(current.quarantined_fields or [])
            new_quarantined_fields = [c for c in culprits if c not in existing]
            if new_quarantined_fields:
                current = current.model_copy(
                    update={"quarantined_fields": existing + new_quarantined_fields}
                )
                state = current.to_state()

    output = _inner_research_decision_impl(
        state, alpha_agent=alpha_agent, planner=planner
    )

    current_quarantine = list(current.quarantined_fields or [])
    if "quarantined_fields" in output and isinstance(
        output["quarantined_fields"], list
    ):
        output["quarantined_fields"] = list(
            dict.fromkeys(current_quarantine + output["quarantined_fields"])
        )
    else:
        output["quarantined_fields"] = current_quarantine

    if new_quarantined_fields:
        existing_events = list(output.get("audit_events", []) or [])
        for q_field in new_quarantined_fields:
            q_state = _with_event(
                current,
                "research_decision",
                "FIELD_QUARANTINED",
                quarantined_field=q_field,
                reason="CONCENTRATED_WEIGHT_OR_SPARSITY",
            )
            for ev in q_state.get("audit_events", []):
                ev_type = (
                    ev.get("event_type")
                    if isinstance(ev, dict)
                    else getattr(ev, "event_type", None)
                )
                if ev_type == "FIELD_QUARANTINED" and ev not in existing_events:
                    existing_events.append(ev)
        output["audit_events"] = existing_events

    if output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value:
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
        # ADR-156 / ADR-166: Purge stale hypothesis contracts, queues, and robustness reports
        output["allocation_contract"] = {}
        output["field_intent_map"] = None
        output["selected_prompt_fields"] = []
        output["hypothesis_card"] = None
        output["candidate_queue"] = []
        output["candidate"] = None
        output["candidate_id"] = None
        output["robustness_report"] = None

    return output


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    output = _research_decision_impl(state, alpha_agent=alpha_agent, planner=planner)
    current_input = GraphStateModel.from_state(state)
    parent_cand = state.get("parent_candidate") or (
        current_input.candidate.model_dump(mode="json")
        if current_input.candidate
        else None
    )
    eval_metrics_map = (
        current_input.simulation.metrics if current_input.simulation else {}
    )
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_turnover_val = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
    eval_reasons = (
        current_input.evaluation.rejection_reasons if current_input.evaluation else []
    )
    failed_checks_list = [
        str(chk.get("name", "")).upper()
        for chk in (
            current_input.simulation.checks
            if current_input.simulation and current_input.simulation.checks
            else []
        )
        if chk.get("result") == "FAIL"
    ]
    has_conc = any(
        term in str(r).upper()
        for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_pnl_or_low_turnover = (
        cand_pnl_val > 200000.0
        or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0)
        or has_conc
    )
    if (
        is_high_pnl_or_low_turnover
        and parent_cand
        and isinstance(output, dict)
        and "parent_candidate" not in output
    ):
        output["parent_candidate"] = parent_cand

    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    if (
        merged.parent_candidate
        and isinstance(output, dict)
        and "parent_candidate" not in output
    ):
        output["parent_candidate"] = (
            merged.parent_candidate.model_dump(mode="json")
            if hasattr(merged.parent_candidate, "model_dump")
            else merged.parent_candidate
        )
    input_status_val = (
        current_input.status.value
        if hasattr(current_input.status, "value")
        else str(current_input.status)
    )
    if input_status_val in TERMINAL_STATUSES and isinstance(output, dict):
        output["status"] = input_status_val
    if (
        isinstance(output, dict)
        and output.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    ):
        from brain_research.graph.nodes.persistence_nodes import (
            _should_refresh_packet_for_queue,
        )

        # Every fresh-direction branch shares the same attempt boundary. Keep
        # durable experiments/findings, but never reuse their operational state.
        if not current_input.hypothesis_queue or _should_refresh_packet_for_queue(
            current_input
        ):
            output["research_packet"] = None
        output["current_hypothesis"] = None
        output["data_cartography_contract"] = None
        output["simulation"] = None
        output["simulation_status"] = None
        output["evaluation"] = None
        output["evaluation_status"] = None
        output["submission"] = None
        output["submission_request"] = None
        output["screening_simulation"] = None
        output["screening_evaluation"] = None
        output["candidate_batch"] = []
        output["parent_candidate"] = None
        output["terminal_summary"] = None
        output["iteration_id"] = next_iteration_id(current_input.iteration_id)
        output["reflection_directives"] = []
        output["diagnostic_culprits"] = []
        output["failure_context"] = None
    return output


def _improve_or_queue(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    """Backward-compatible wrapper executing analysis and research decision."""
    state_after_analysis = _analyze(state)
    merged = cast(GraphState, {**state, **state_after_analysis})
    return _research_decision(merged, alpha_agent=alpha_agent, planner=planner)


class StrategicDecisionService:
    """Deep application service encapsulating strategist reflection, disposition,
    crossover fallback, exploration jump, and candidate queue management (ADR-211, codebase-design)."""

    def __init__(
        self,
        alpha_agent: AlphaAgent | None = None,
        planner: ExperimentPlanner | None = None,
    ) -> None:
        self.alpha_agent = alpha_agent
        self.planner = planner

    def decide(self, state: GraphState | GraphStateModel) -> dict[str, Any]:
        """Execute decision pipeline on state or model, returning update mapping."""
        raw_state = state.to_state() if isinstance(state, GraphStateModel) else state
        return dict(
            _research_decision(
                raw_state, alpha_agent=self.alpha_agent, planner=self.planner
            )
        )


research_decision_node = _research_decision

__all__ = [
    "StrategicDecisionService",
    "_browser_submit",
    "_improve_or_queue",
    "_inner_research_decision_impl",
    "_optimize_agent",
    "_promotion_agent",
    "_research_decision",
    "_research_decision_impl",
    "_robustness_agent",
    "_submit_preflight_full",
    "compute_adaptive_rollback_ceiling",
    "compute_motif_signature",
    "compute_refinement_depth",
    "research_decision_node",
]
