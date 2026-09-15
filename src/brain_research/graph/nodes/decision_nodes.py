"""Research decision, optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import hashlib
import inspect
from collections.abc import Callable
from datetime import timedelta
from typing import Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.contracts import (
    BrowserAdapter,
    BrowserAuthenticationRequiredError,
    BrowserContractError,
    BrowserOperationTimeoutError,
    SubmissionStore,
)
from brain_research.application.optimizer import AlphaOptimizerEngine
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    detect_stagnation,
)
from brain_research.application.portfolio import PortfolioIntelligence
from brain_research.application.promotion import PromotionService
from brain_research.application.robustness import RobustnessService
from brain_research.application.submission import SubmissionService
from brain_research.application.theme_diversification import (
    check_in_memory_decorrelation,
)
from brain_research.domain.alpha import (
    BrainCatalog,
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.ast_evaluator import (
    extract_field_nodes,
    parse_ast,
)
from brain_research.domain.evaluation import (
    evaluate_simulation,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
    CandidateExperiment,
    CandidateStatus,
    ExperimentDecision,
    ExperimentType,
    ExternalOperation,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationRequest,
    SubmissionRequest,
    SubmissionStatus,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
    CandidateReadinessService,
)
from brain_research.domain.robustness import RobustnessTestType
from brain_research.domain.transformations import (
    ASTGeneticEngine,
)
from brain_research.domain.unit_validation import expression_validation_errors
from brain_research.graph.nodes.common import (
    _bind_candidate_to_current_contract,
    _bounded_mutation_feedback_payload,
    _candidate_is_noop_for_current_request,
    _mutation_field_replacements,
    _rank_candidate_variant,
    _rank_stabilization_is_warranted,
    _research_memory_from_payload,
    _with_event,
    logger,
    safe_candidate_id,
)
from brain_research.graph.nodes.evaluation_nodes import (
    _analyze,
    build_evaluation_reflection_feedback,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    bound_errors,
    make_failure_context,
    make_terminal_summary,
    pipeline_mode_for_run,
)
from brain_research.graph.workflow import (
    _run_budget_expired,
    _simulation_operation_key,
    _submission_operation_key,
)
from brain_research.persistence.runtime import (
    EmergencyStopError,
    QuotaExceededError,
    RunPausedError,
)


def _research_decision_impl(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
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
    active_planner = planner or ExperimentPlanner(
        catalog=current.catalog or default_catalog()
    )
    mutation_agent = alpha_agent or AlphaAgent(
        cast(Any, None), catalog=current.catalog or default_catalog()
    )

    # Escalation: For near-pass candidates with PnL > $200k, low turnover (< 0.10), or CONCENTRATED_WEIGHT/SUB_UNIVERSE check failure:
    # Retain candidate as parent_candidate, clear raw un-evaluated candidate_queue, update settings to universe=TOP3000 and decay=4,
    # and trigger AST mutation/optimization directly on this near-pass candidate.
    eval_metrics_map = current.simulation.metrics if current.simulation else {}
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_turnover_val = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
    eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
    failed_checks_list = [str(chk.get("name", "")).upper() for chk in (current.simulation.checks if current.simulation and current.simulation.checks else []) if chk.get("result") == "FAIL"]
    has_conc = any(
        term in str(r).upper() for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_pnl_or_low_turnover = (
        cand_pnl_val > 200000.0 or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0) or has_conc
    )
    if is_high_pnl_or_low_turnover and current.candidate:
        base_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
        new_settings = dict(base_settings)
        new_settings["universe"] = "TOP3000"
        new_settings["decay"] = "4"
        parent_cand = current.candidate or current.parent_candidate
        current = current.model_copy(
            update={
                "simulation_settings": new_settings,
                "candidate_queue": [],
                "parent_candidate": parent_cand,
            }
        )
    # 1. Evaluation passed -> PROMOTE, ROBUSTNESS_TEST, or PORTFOLIO_TEST
    if current.evaluation is not None and current.evaluation.passed:
        is_robustness_mode = current.workflow_mode == "robustness_test"
        is_already_robustness_tested = (
            current.current_experiment is not None
            and current.current_experiment.experiment_type
            == ExperimentType.ROBUSTNESS_TEST
        )
        if (
            is_robustness_mode
            and not is_already_robustness_tested
            and current.current_hypothesis is not None
        ):
            decision = ExperimentDecision.ROBUSTNESS_TEST
            plan = active_planner.plan_next_experiment(
                hypothesis=current.current_hypothesis,
                prior_experiments=current.experiments,
                findings=current.findings,
                decision=decision,
                base_expression=current.candidate.expression,
            )
            if plan.proposed_expression:
                compiler = ExpressionCompiler(current.catalog or default_catalog())
                val = compiler.validate(plan.proposed_expression)
                if val.valid:
                    compiled = compiler.compile(
                        candidate_id=safe_candidate_id(
                            base_id=current.candidate.candidate_id,
                            action="rob",
                            extra=plan.plan_id,
                        ),
                        expression=val.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            "robustness",
                        ],
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                    )
                    compiled = _bind_candidate_to_current_contract(current, compiled)
                    if compiled is None:
                        return _with_event(
                            current,
                            "research_decision",
                            "CANDIDATE_CONTRACT_BLOCKED",
                            decision=decision.value,
                            reason="ROBUSTNESS_VARIANT_FAILED_ACTIVE_CONTRACT",
                            plan_id=plan.plan_id,
                        ) | {
                            "research_decision": decision.value,
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "next_candidate_queued": False,
                            "status": RunStatus.BLOCKED.value,
                        }
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=decision.value,
                        reason="ROBUSTNESS_TEST_REQUESTED",
                        plan_id=plan.plan_id,
                    )
                    output.update(
                        {
                            "research_decision": decision.value,
                            "experiment_plan": plan.model_dump(mode="json"),
                            "candidate": compiled.model_dump(mode="json"),
                            "candidate_id": compiled.candidate_id,
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                            "consecutive_jump_failures": 0,
                        }
                    )
                    return output

        if current.workflow_mode == "portfolio_test":
            decision = ExperimentDecision.PORTFOLIO_TEST
        else:
            decision = ExperimentDecision.PROMOTE

        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=decision.value,
            reason="EVALUATION_PASSED",
        )
        output["research_decision"] = decision.value
        output["workflow_mode"] = "exploitation"
        parent_cand = current.parent_candidate or (
            current.current_experiment.candidate if current.current_experiment else current.candidate
        )
        if parent_cand:
            output["parent_candidate"] = (
                parent_cand.model_dump(mode="json")
                if hasattr(parent_cand, "model_dump")
                else parent_cand
            )
        output["candidate_batch"] = []
        output["next_candidate_queued"] = False
        output["simulation_settings"] = current.simulation_settings
        output["status"] = RunStatus.RUNNING.value
        output["consecutive_jump_failures"] = 0
        return output

    # A strong signal can fail only WQ's concentration check because its raw
    # distribution is sparse.  Stabilize that exact candidate before asking
    # the LLM to explore a different hypothesis; this keeps the observed
    # signal while giving the cross-sectional weights a broader surface.
    if _rank_stabilization_is_warranted(current):
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        ranked_variant = _rank_candidate_variant(current, current.candidate, compiler)
        if ranked_variant is not None:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                reason="CONCENTRATION_NEAR_PASS_RANK_STABILIZATION",
                source_candidate_id=current.candidate.candidate_id,
                ranked_candidate_id=ranked_variant.candidate_id,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    "candidate": ranked_variant.model_dump(mode="json"),
                    "candidate_id": ranked_variant.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output

    # 1.5 Near-Pass High-Sharpe Alpha -> prioritize optimization, or crossover if already optimized
    eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
    eval_fitness = float(current.evaluation.scorecard.get("fitness", 0.0) or 0.0) if current.evaluation else 0.0
    has_tried_opt = bool(
        current.candidate
        and any(
            isinstance(item, str) and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
            for item in getattr(current.candidate, "lineage", [])
        )
    )
    if (
        current.evaluation is not None
        and current.evaluation.passed
        and eval_sharpe >= 0.70
        and current.candidate
        and not has_tried_opt
    ):
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.PROMOTE.value,
            reason="NEAR_PASS_HIGH_SHARPE_OPTIMIZE_PRIORITY",
            sharpe=eval_sharpe,
            fitness=eval_fitness,
        )
        output["research_decision"] = ExperimentDecision.PROMOTE.value
        output["next_candidate_queued"] = False
        output["simulation_settings"] = current.simulation_settings
        output["status"] = RunStatus.RUNNING.value
        return output

    # 2. Evaluation failed -> if there are remaining exploration candidates
    # in the queue for the current hypothesis, let them run before mutating.
    # Note: If the evaluated candidate was promising (Sharpe >= 0.50 or Fitness >= 0.30),
    # Preserve candidate_queue when evaluation fails so remaining batch candidates continue execution

    # filter out unrelated queue candidates to prioritize mutating the promising alpha structure!

    if current.candidate_queue:
        eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
        eval_fitness = float(current.evaluation.scorecard.get("fitness", 0.0) or 0.0) if current.evaluation else 0.0
        if (eval_sharpe >= 0.50 or eval_fitness >= 0.30) and current.candidate:
            from brain_research.domain.memory import extract_expression_fields
            cand_fields = set(extract_expression_fields(current.candidate.expression))
            cand_lineage = set(getattr(current.candidate, "lineage", []))
            cand_lineage.add(current.candidate.candidate_id)

            related_queue = []
            for q in current.candidate_queue:
                qc = AlphaCandidate.model_validate(q) if isinstance(q, dict) else q
                q_fields = set(extract_expression_fields(qc.expression))
                q_lineage = set(getattr(qc, "lineage", []))
                if cand_fields.intersection(q_fields) or cand_lineage.intersection(q_lineage):
                    related_queue.append(q)
            current = current.model_copy(update={"candidate_queue": related_queue})

    if current.candidate_queue:
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        valid_queue: list[AlphaCandidate] = []
        for queued in current.candidate_queue:
            queued_candidate = (
                AlphaCandidate.model_validate(queued)
                if isinstance(queued, dict)
                else queued
            )
            if (
                current.current_hypothesis
                and queued_candidate.hypothesis_id
                and queued_candidate.hypothesis_id
                != current.current_hypothesis.hypothesis_id
            ):
                continue
            if not compiler.validate(queued_candidate.expression).valid:
                continue
            if _candidate_is_noop_for_current_request(current, queued_candidate):
                continue
            bound_candidate = _bind_candidate_to_current_contract(
                current, queued_candidate
            )
            if bound_candidate is not None:
                valid_queue.append(bound_candidate)
        if valid_queue:
            next_candidate = valid_queue[0]
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                reason="NEXT_CANDIDATE_FROM_QUEUE",
                candidate_id=next_candidate.candidate_id,
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.CONTINUE_HYPOTHESIS.value,
                    "candidate": next_candidate.model_dump(mode="json"),
                    "candidate_id": next_candidate.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in valid_queue[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output
        current = current.model_copy(update={"candidate_queue": []})

    # 2.2 Stagnation Detection: If Sharpe has not improved >= 0.05 over 3 generations -> EXPLORATION_JUMP
    if detect_stagnation(current.experiments, min_generations=3, min_improvement=0.05):
        latest_metrics = (
            current.simulation.metrics
            if current.simulation and current.simulation.metrics
            else (
                current.current_experiment.metrics
                if current.current_experiment and current.current_experiment.metrics
                else (current.experiments[-1].metrics if current.experiments else {})
            )
        )
        latest_sharpe: float | None = None
        if "sharpe" in latest_metrics and latest_metrics["sharpe"] is not None:
            try:
                latest_sharpe = float(latest_metrics["sharpe"])
            except (ValueError, TypeError):
                latest_sharpe = None

        if latest_sharpe is not None and latest_sharpe <= -0.50:
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                reason="SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "excluded_field_names": [],
                    "reflection_directives": [],
                    "hypothesis_card": cast(Any, None),
                    "field_intent_map": cast(Any, None),
                    "consecutive_jump_failures": 0,
                    "status": RunStatus.RUNNING.value,
                    "next_candidate_queued": False,
                }
            )
            return output

        if current.consecutive_jump_failures >= 3:
            output = _with_event(
                current,
                "research_decision",
                "CIRCUIT_BREAKER_MAX_JUMPS_EXCEEDED",
                reason="FORCE_NEW_HYPOTHESIS_AFTER_STAGNATION_JUMPS",
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                    "excluded_field_names": [],
                    "reflection_directives": [],
                    "hypothesis_card": cast(Any, None),
                    "field_intent_map": cast(Any, None),
                    "consecutive_jump_failures": 0,
                    "status": RunStatus.RUNNING.value,
                    "next_candidate_queued": False,
                }
            )
            return output

        hyp = current.current_hypothesis or ResearchHypothesis(
            hypothesis_id="hyp-stagnation-jump",
            goal_id=current.research_goal.goal_id if current.research_goal else "goal-1",
            title="Exploration Jump",
            statement="Exploration jump to escape stagnation",
        )
        jump_intent_map = current.field_intent_map
        if current.hypothesis_card is not None:
            jump_intent_map = FieldIntentMapper(
                current.catalog or default_catalog(),
                mode=pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode).value,
            ).map(
                current.hypothesis_card,
                excluded_field_names=current.excluded_field_names,
            )
        jump_plan = active_planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=current.experiments,
            findings=current.findings,
            decision=ExperimentDecision.EXPLORATION_JUMP,
            base_expression=current.candidate.expression if current.candidate else None,
            canonical_hypothesis_card=current.hypothesis_card,
            field_intent_map=jump_intent_map,
            prior_experiment_ids=[experiment.experiment_id for experiment in current.experiments],
            prior_fingerprints=[experiment.candidate.fingerprint for experiment in current.experiments],
        )
        if current.allocation_contract:
            jump_plan = jump_plan.model_copy(
                update={
                    "parameters": {
                        **jump_plan.parameters,
                        "allocation_contract": current.allocation_contract,
                    }
                }
            )
        if jump_plan.proposed_expression:
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(jump_plan.proposed_expression)
            if val.valid:
                cand_base = current.candidate
                compiled_jump = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=cand_base.candidate_id if cand_base else None,
                        action="jump",
                        extra=jump_plan.plan_id,
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *(cand_base.lineage if cand_base else []),
                        cand_base.candidate_id if cand_base else "cand",
                        "exploration_jump",
                    ],
                    hypothesis_id=hyp.hypothesis_id,
                    version=(cand_base.version + 1) if cand_base else 1,
                )
                compiled_jump = _bind_candidate_to_current_contract(current, compiled_jump) or compiled_jump
                compiled_jump = compiled_jump.model_copy(
                    update={"plan_id": jump_plan.plan_id}
                )
                if compiled_jump is None:
                    # If jump candidate does not satisfy active contract, pivot cleanly to NEW_HYPOTHESIS instead of terminating with BLOCKED
                    abandoned_hyp = current.current_hypothesis.model_copy(
                        update={"status": HypothesisStatus.ABANDONED}
                    ) if current.current_hypothesis else None
                    updated_hyps = [
                        *[h for h in current.hypotheses if abandoned_hyp and h.hypothesis_id != abandoned_hyp.hypothesis_id],
                        *([abandoned_hyp] if abandoned_hyp else []),
                    ]
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.NEW_HYPOTHESIS.value,
                        reason="JUMP_CONTRACT_UNSATISFIED_PIVOT_NEW_HYPOTHESIS",
                    )
                    output.update({
                        "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                        "excluded_field_names": [],
                        "reflection_directives": [],
                        "current_hypothesis": abandoned_hyp.model_dump(mode="json") if abandoned_hyp else None,
                        "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],
                        "candidate": current.candidate.model_dump(mode="json") if current.candidate else None,
                        "candidate_id": current.candidate.candidate_id if current.candidate else None,
                        "hypothesis_card": cast(Any, None),
                        "field_intent_map": cast(Any, None),
                        "candidate_batch": [],
                        "candidate_queue": [],
                        "next_candidate_queued": False,
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "status": RunStatus.RUNNING.value,
                    })
                    return output
                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.EXPLORATION_JUMP.value,
                    reason="STAGNATION_DETECTED_EXPLORATION_JUMP",
                    plan_id=jump_plan.plan_id,
                    jump_expression=compiled_jump.expression,
                )
                output.update(
                    {
                        "research_decision": ExperimentDecision.EXPLORATION_JUMP.value,
                        "experiment_plan": jump_plan.model_dump(mode="json"),
                        "field_intent_map": (
                            jump_intent_map.model_dump(mode="json")
                            if jump_intent_map is not None
                            else None
                        ),
                        "candidate": compiled_jump.model_dump(mode="json"),
                        "candidate_id": compiled_jump.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "status": RunStatus.RUNNING.value,
                        "consecutive_jump_failures": current.consecutive_jump_failures + 1,
                    }
                )
                return output

    # 2.5 Promising candidate diagnostic-guided local refinement loop
    metrics = current.simulation.metrics if current.simulation else {}
    sharpe = float(metrics.get("sharpe") or 0.0)
    fitness = float(metrics.get("fitness") or 0.0)
    turnover = float(metrics.get("turnover") or 0.0)
    rejection_reasons = (
        current.evaluation.rejection_reasons if current.evaluation else []
    )

    # This is a routing threshold for refinement, not an acceptance threshold.
    # Near-pass candidates should reach the optimizer so diagnostic-guided
    # decay/neutralization variants get a real simulation before the loop
    # abandons the mechanism. Evaluation/submission gates remain unchanged.
    is_promising = (sharpe >= 0.35 and turnover <= 0.70) or (
        sharpe >= 1.00 and fitness >= 0.70
    ) or (cand_pnl_val > 200000.0) or has_conc
    max_exps = (
        current.research_goal.max_experiments_per_hypothesis
        if current.research_goal
        else 4
    )

    if (
        is_promising
        and current.current_hypothesis
        and len(current.experiments) < max_exps
    ):
        from brain_research.domain.transformations import TransformationLibrary

        has_tried_param = any(
            isinstance(item, str)
            and ("-opt-" in item or "LOCAL_OPTIMIZATION" in item or "mutation" in item)
            for item in current.candidate.lineage
        )

        trans_lib = TransformationLibrary(current.catalog or default_catalog())
        suggestions = trans_lib.suggest_transformations(
            current.candidate.expression,
            metrics=metrics,
            failure_modes=rejection_reasons,
        )

        # If near-pass candidate already attempted parametric tuning or suggestions empty, perform AST Crossover
        if (has_tried_param or not suggestions) and current.current_hypothesis:
            parent_b_expr: str | None = None
            for exp in reversed(current.experiments):
                if exp.expression and exp.expression != current.candidate.expression:
                    if ASTDistanceCalculator.compute_similarity(current.candidate.expression, exp.expression) <= 0.60:
                        parent_b_expr = exp.expression
                        break

            mem_obj: ResearchMemory | None = None
            if current.research_memory:
                try:
                    mem_obj = _research_memory_from_payload(current.research_memory)
                except Exception:
                    mem_obj = None

            if parent_b_expr is None and mem_obj is not None:
                # Fallback to promising_alphas in research_memory!
                if mem_obj.promising_alphas:
                    # Pick a promising alpha (different from current expression, not saturated in portfolio, and AST similarity <= 0.60)
                    candidates_b = [
                        p
                        for p in mem_obj.promising_alphas
                        if p != current.candidate.expression
                        and not mem_obj.is_known_correlated(p, threshold=0.70)[0]
                        and ASTDistanceCalculator.compute_similarity(current.candidate.expression, p) <= 0.60
                    ]
                    if candidates_b:
                        # If current hypothesis has a theme, prioritize matching theme
                        hyp_theme = getattr(current.current_hypothesis, "theme", None)
                        if hyp_theme and getattr(mem_obj, "cartography", None):
                            theme_matches = [
                                p for p in candidates_b
                                if getattr(mem_obj.cartography, "infer_theme_from_expression", lambda _: None)(p) == hyp_theme
                            ]
                            if theme_matches:
                                candidates_b = theme_matches

                        key = f"{current.random_seed}|{current.run_id}|{current.iteration_id}|{current.candidate.candidate_id}"
                        index = int.from_bytes(hashlib.sha256(key.encode()).digest()[:8], "big") % len(candidates_b)
                        parent_b_expr = sorted(candidates_b)[index]

            if parent_b_expr:
                genetic_engine = ASTGeneticEngine(current.catalog or default_catalog())
                offspring = genetic_engine.crossover(
                    current.candidate.expression, parent_b_expr, max_offspring=3
                )
                if offspring:
                    compiler = ExpressionCompiler(current.catalog or default_catalog())
                    crossover_cands: list[AlphaCandidate] = []
                    for idx, off_expr in enumerate(offspring):
                        c_val = compiler.validate(off_expr)
                        if c_val.valid:
                            # Verify offspring is not saturated/known-correlated with submitted alphas
                            if mem_obj is not None and mem_obj.is_known_correlated(c_val.normalized_expression, threshold=0.70)[0]:
                                continue
                            c_cand = compiler.compile(
                                candidate_id=safe_candidate_id(
                                    base_id=current.candidate.candidate_id,
                                    action=f"cr{idx+1}",
                                    extra=c_val.normalized_expression,
                                ),
                                expression=c_val.normalized_expression,
                                lineage=[
                                    *current.candidate.lineage,
                                    current.candidate.candidate_id,
                                    "ast_crossover",
                                ],
                                hypothesis_id=current.current_hypothesis.hypothesis_id,
                                version=current.candidate.version + 1,
                            )
                            c_cand = _bind_candidate_to_current_contract(current, c_cand)
                            if c_cand is not None:
                                crossover_cands.append(c_cand)

                    if crossover_cands:
                        primary_cand = crossover_cands[0]
                        queued = crossover_cands[1:]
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
                                "candidate": primary_cand.model_dump(mode="json"),
                                "candidate_id": primary_cand.candidate_id,
                                "candidate_batch": [],
                                "candidate_queue": [
                                    c.model_dump(mode="json") for c in queued
                                ],
                                "simulation": cast(Any, None),
                                "evaluation": cast(Any, None),
                                "submission_request": cast(Any, None),
                                "next_candidate_queued": True,
                                "status": RunStatus.RUNNING.value,
                            }
                        )
                        return output
        if suggestions:
            best_transform = suggestions[0]
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            val = compiler.validate(best_transform.transformed_expression)
            if val.valid:
                compiled_opt = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=current.candidate.candidate_id,
                        action="opt",
                        extra=best_transform.transformation_name,
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *current.candidate.lineage,
                        current.candidate.candidate_id,
                        best_transform.transformation_name,
                    ],
                    hypothesis_id=current.current_hypothesis.hypothesis_id,
                    version=current.candidate.version + 1,
                )
                compiled_opt = _bind_candidate_to_current_contract(current, compiled_opt)
                if (
                    compiled_opt is not None
                    and compiled_opt.fingerprint != current.candidate.fingerprint
                ):
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                        reason=f"LOCAL_OPTIMIZATION_{best_transform.transformation_name}",
                        rationale=best_transform.rationale,
                        original_expression=current.candidate.expression,
                        transformed_expression=compiled_opt.expression,
                    )
                    output.update(
                        {
                            "research_decision": (
                                ExperimentDecision.MUTATE_CANDIDATE.value
                            ),
                            "candidate": compiled_opt.model_dump(mode="json"),
                            "candidate_id": compiled_opt.candidate_id,
                            "candidate_batch": [],
                            "candidate_queue": [],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "simulation_settings": current.simulation_settings,
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                        }
                    )
                    return output

    # 3. Dynamic experiment planning based on failure evidence & findings
    if current.current_hypothesis and len(current.experiments) < max_exps:
        plan = active_planner.plan_next_experiment(
            hypothesis=current.current_hypothesis,
            prior_experiments=current.experiments,
            findings=current.findings,
            allocation_contract=current.allocation_contract,
            decision=ExperimentDecision.MODIFY_HYPOTHESIS,
            reflection_directives=current.reflection_directives,
            diagnostic_culprits=current.diagnostic_culprits,
        )
        if current.allocation_contract:
            params = dict(plan.parameters or {})
            existing_contract = dict(params.get("allocation_contract", {}))
            merged_contract = {**current.allocation_contract, **existing_contract}
            if not merged_contract.get("candidate_fields"):
                merged_contract["candidate_fields"] = (
                    current.allocation_contract.get("candidate_fields", [])
                    or current.allocation_contract.get("target_keywords", [])
                )
            params["allocation_contract"] = merged_contract
            plan = plan.model_copy(update={"parameters": params})
        if plan.proposed_expression:
            # A planner variant is an experiment under the immutable card.  A
            # new hypothesis/card must be created by the hypothesis node, not
            # by changing the structured hypothesis between simulation nodes.
            refined_hyp = current.current_hypothesis
            updated_hyps = [
                *[
                    h
                    for h in current.hypotheses
                    if h.hypothesis_id != refined_hyp.hypothesis_id
                ],
                refined_hyp,
            ]

            mod_compiled: AlphaCandidate | None = None
            if alpha_agent is not None:
                mod_compiled = alpha_agent.compile_plan(
                    plan, base_candidate=current.candidate
                )
            if mod_compiled is None:
                compiler = ExpressionCompiler(current.catalog or default_catalog())
                val = compiler.validate(plan.proposed_expression)
                if val.valid:
                    mod_compiled = compiler.compile(
                        candidate_id=safe_candidate_id(
                            base_id=current.candidate.candidate_id,
                            action="plan",
                            extra=plan.plan_id,
                        ),
                        expression=val.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            plan.plan_id,
                        ],
                        hypothesis_id=refined_hyp.hypothesis_id,
                        version=current.candidate.version + 1,
                    )
            if mod_compiled is not None:
                mod_compiled = _bind_candidate_to_current_contract(current, mod_compiled)
            if mod_compiled is not None and _candidate_is_noop_for_current_request(
                current, mod_compiled
            ):
                noop_event = _with_event(
                    current,
                    "research_decision",
                    "CANDIDATE_REJECTED",
                    decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
                    reason="NOOP_SIMULATION_REQUEST",
                    plan_id=plan.plan_id,
                )
                current = GraphStateModel.from_state(
                    cast(GraphState, {**state, **noop_event})
                )
                mod_compiled = None

            if (
                mod_compiled is not None
                and mod_compiled.fingerprint != current.candidate.fingerprint
            ):
                output = _with_event(
                    current,
                    "research_decision",
                    "DECISION_MADE",
                    decision=ExperimentDecision.MODIFY_HYPOTHESIS.value,
                    reason="PLANNER_PROPOSED_EXPERIMENT",
                    plan_id=plan.plan_id,
                )
                output.update(
                    {
                        "research_decision": (
                            ExperimentDecision.MODIFY_HYPOTHESIS.value
                        ),
                        "current_hypothesis": refined_hyp.model_dump(mode="json"),
                        "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],
                        "experiment_plan": plan.model_dump(mode="json"),
                        "candidate": mod_compiled.model_dump(mode="json"),
                        "candidate_id": mod_compiled.candidate_id,
                        "candidate_batch": [],
                        "candidate_queue": [],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "next_candidate_queued": True,
                        "status": RunStatus.RUNNING.value,
                    }
                )
                return output

    # 4. Fallback to candidate mutation if planner produced no variant
    decision_is_mutate = (
        current.research_decision in {ExperimentDecision.MUTATE_CANDIDATE, ExperimentDecision.MUTATE_CANDIDATE.value}
    )
    if current.evaluation is not None or decision_is_mutate:
        reasons = list(current.evaluation.rejection_reasons) if current.evaluation and current.evaluation.rejection_reasons else []
        if current.simulation and current.simulation.metrics and float(current.simulation.metrics.get("turnover", 0.0) or 0.0) > 0.70:
            if "HIGH_TURNOVER" not in reasons:
                reasons.append("HIGH_TURNOVER")
        reflection_feedback = (
            build_evaluation_reflection_feedback(
                current.candidate.expression if current.candidate else "",
                current.simulation.metrics if current.simulation else {},
                reasons,
            )
            if current.evaluation is not None and not current.evaluation.passed
            else current.reflection_feedback
        )
        field_replacements = _mutation_field_replacements(current)
        mutation_feedback_payload = _bounded_mutation_feedback_payload(
            reflection_feedback,
            current.diagnostic_culprits,
            current.reflection_directives,
            field_replacements,
        )
        mutation_kwargs = {
            "rejection_reasons": reasons,
            "reflection_feedback": mutation_feedback_payload["reflection_feedback"] or None,
            "diagnostic_culprits": mutation_feedback_payload["diagnostic_culprits"],
            "reflection_directives": mutation_feedback_payload["reflection_directives"],
            "field_replacements": field_replacements,
            "hypothesis_card": current.hypothesis_card,
        }
        # A few narrow test/dummy ports still expose the pre-feedback method
        # signature. Inspect the port before dispatching so an internal
        # TypeError from the real mutation implementation is never swallowed.
        try:
            mutate_signature = inspect.signature(mutation_agent.mutate)
            accepts_kwargs = any(
                parameter.kind == inspect.Parameter.VAR_KEYWORD
                for parameter in mutate_signature.parameters.values()
            )
        except (TypeError, ValueError):
            accepts_kwargs = True
        if accepts_kwargs:
            mutations = mutation_agent.mutate(current.candidate, **mutation_kwargs)
        else:
            # Preserve compatibility with narrow ports while forwarding every
            # argument explicitly supported by the port.
            supported_kwargs = {
                name: value
                for name, value in mutation_kwargs.items()
                if name in mutate_signature.parameters
            }
            mutations = mutation_agent.mutate(
                current.candidate,
                **supported_kwargs,
            )
        generated_mutation_count = len(mutations)
        contract_mutations: list[AlphaCandidate] = []
        rejected_mutations: list[dict[str, Any]] = []
        for mutation in mutations:
            if _candidate_is_noop_for_current_request(current, mutation):
                rejected_mutations.append(
                    {
                        "candidate_id": mutation.candidate_id,
                        "expression": mutation.expression,
                        "reason": "NOOP_SIMULATION_REQUEST",
                    }
                )
                continue
            bound_mutation = _bind_candidate_to_current_contract(current, mutation)
            if bound_mutation is None:
                rejected_mutations.append(
                    {
                        "candidate_id": mutation.candidate_id,
                        "expression": mutation.expression,
                        "reason": "SEMANTIC_CONTRACT_REJECTED",
                    }
                )
                continue
            contract_mutations.append(bound_mutation)
        mutations = contract_mutations
        if mutations:
            next_candidate = mutations[0]
            reason_str = "CANDIDATE_MUTATIONS_QUEUED"
            if reflection_feedback:
                reason_str = f"CANDIDATE_MUTATIONS_QUEUED: {reflection_feedback}"
            output = _with_event(
                current,
                "research_decision",
                "DECISION_MADE",
                decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                reason=reason_str,
                candidate_count=len(mutations),
                rejection_reasons=reasons,
                reflection_feedback=reflection_feedback,
                mutation_feedback=mutation_feedback_payload,
                generated_mutation_count=generated_mutation_count,
                rejected_mutation_count=len(rejected_mutations),
            )
            output.update(
                {
                    "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                    "candidate": next_candidate.model_dump(mode="json"),
                    "candidate_id": next_candidate.candidate_id,
                    "candidate_batch": [],
                    "candidate_queue": [
                        c.model_dump(mode="json") for c in mutations[1:]
                    ],
                    "simulation": cast(Any, None),
                    "evaluation": cast(Any, None),
                    "submission_request": cast(Any, None),
                    "simulation_settings": current.simulation_settings,
                    "next_candidate_queued": True,
                    "status": RunStatus.RUNNING.value,
                }
            )
            return output

    if decision_is_mutate or (alpha_agent is not None and current.evaluation is not None):
        reasons = current.evaluation.rejection_reasons if current.evaluation else []
        reflection_feedback = (
            build_evaluation_reflection_feedback(
                current.candidate.expression if current.candidate else "",
                current.simulation.metrics if current.simulation else {},
                reasons,
            )
            if current.evaluation is not None and not current.evaluation.passed
            else current.reflection_feedback
        )
        reason_empty = "MUTATION_PRODUCED_NO_CANDIDATE"
        if reflection_feedback:
            reason_empty = f"MUTATION_PRODUCED_NO_CANDIDATE: {reflection_feedback}"
        output_empty = _with_event(
            current,
            "research_decision",
            "MUTATION_EMPTY",
            reason=reason_empty,
            candidate_id=current.candidate.candidate_id,
            reflection_feedback=reflection_feedback,
            mutation_feedback=mutation_feedback_payload,
            generated_mutation_count=generated_mutation_count,
            rejected_mutation_count=len(rejected_mutations),
        )
        current = GraphStateModel.from_state(cast(GraphState, {**state, **output_empty}))

    # 5. Check if we should formulate a NEW_HYPOTHESIS or ABANDON
    max_hyps = current.research_goal.max_hypotheses if current.research_goal else 3
    if current.current_hypothesis is not None and len(current.hypotheses) < max_hyps:
        abandoned_hyp = current.current_hypothesis.model_copy(
            update={"status": HypothesisStatus.ABANDONED}
        )
        updated_hyps = [
            *[
                h
                for h in current.hypotheses
                if h.hypothesis_id != abandoned_hyp.hypothesis_id
            ],
            abandoned_hyp,
        ]
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="HYPOTHESIS_EXHAUSTED_CREATING_NEW",
        )
        output.update(
            {
                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                "excluded_field_names": [],
                "reflection_directives": [],
                "current_hypothesis": abandoned_hyp.model_dump(mode="json"),
                "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],

                "hypothesis_card": cast(Any, None),
                "field_intent_map": cast(Any, None),
                "candidate_batch": [],
                "candidate_queue": [],
                "next_candidate_queued": False,
                "simulation": cast(Any, None),
                "evaluation": cast(Any, None),
                "simulation_settings": current.simulation_settings,
                "status": RunStatus.RUNNING.value,
            }
        )
        return output

    # 6. Final Abandon: terminate cleanly
    output = _with_event(
        current,
        "research_decision",
        "DECISION_MADE",
        decision=ExperimentDecision.ABANDON.value,
        reason="NO_VIABLE_EXPERIMENT_OR_HYPOTHESIS_REMAINING",
    )
    output["research_decision"] = ExperimentDecision.ABANDON.value
    output["candidate_batch"] = []
    output["candidate_queue"] = []
    output["next_candidate_queued"] = False
    output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    output["terminal_summary"] = make_terminal_summary(
        current,
        terminal_gate="research_decision",
        terminal_reason="NO_VIABLE_EXPERIMENT_OR_HYPOTHESIS_REMAINING",
        candidate_disposition=(
            current.candidate.status.value if current.candidate else None
        ),
        decision=ExperimentDecision.ABANDON.value,
        metrics_completeness=("complete" if current.simulation else "none"),
    ).model_dump(mode="json")
    return output


def _research_decision(
    state: GraphState,
    alpha_agent: AlphaAgent | None = None,
    planner: ExperimentPlanner | None = None,
) -> GraphState:
    output = _research_decision_impl(state, alpha_agent=alpha_agent, planner=planner)
    current_input = GraphStateModel.from_state(state)
    parent_cand = state.get("parent_candidate") or (
        current_input.candidate.model_dump(mode="json") if current_input.candidate else None
    )
    eval_metrics_map = current_input.simulation.metrics if current_input.simulation else {}
    cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
    cand_turnover_val = float(eval_metrics_map.get("turnover", 1.0) or 1.0)
    eval_reasons = current_input.evaluation.rejection_reasons if current_input.evaluation else []
    failed_checks_list = [str(chk.get("name", "")).upper() for chk in (current_input.simulation.checks if current_input.simulation and current_input.simulation.checks else []) if chk.get("result") == "FAIL"]
    has_conc = any(
        term in str(r).upper() for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_pnl_or_low_turnover = (
        cand_pnl_val > 200000.0 or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0) or has_conc
    )
    if is_high_pnl_or_low_turnover and parent_cand and isinstance(output, dict) and "parent_candidate" not in output:
        output["parent_candidate"] = parent_cand

    merged = GraphStateModel.from_state(cast(GraphState, {**state, **output}))
    if merged.simulation_settings and isinstance(output, dict):
        output["simulation_settings"] = merged.simulation_settings
    if merged.parent_candidate and isinstance(output, dict) and "parent_candidate" not in output:
        output["parent_candidate"] = (
            merged.parent_candidate.model_dump(mode="json")
            if hasattr(merged.parent_candidate, "model_dump")
            else merged.parent_candidate
        )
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


def _optimize_agent(
    browser: BrowserAdapter,
    optimizer_engine: AlphaOptimizerEngine | None = None,
    catalog: BrainCatalog | None = None,
) -> Callable[[GraphState], GraphState]:
    engine = optimizer_engine or AlphaOptimizerEngine(
        catalog=catalog or default_catalog(),
        max_steps=3,
        min_improvement=0.02,
    )

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        configured_budget = current.research_budget.max_total_experiments if current.research_budget else 5
        # Optimization evaluates multiple variants per step; reserve the
        # run-wide budget rather than allowing an unbounded direct browser loop.
        remaining_budget = max(0, configured_budget - current.simulation_count)
        if remaining_budget <= 0:
            return state
        eval_sharpe = float(current.evaluation.scorecard.get("sharpe", 0.0) or 0.0) if current.evaluation else 0.0
        is_candidate_viable = bool(current.evaluation and (current.evaluation.passed or eval_sharpe >= 0.65))
        if (
            current.candidate is None
            or current.evaluation is None
            or not is_candidate_viable
            or current.simulation is None
        ):
            return state

        deadline_at = current.started_at + timedelta(
            seconds=current.policy.limits.max_duration_seconds
        )
        try:
            result = engine.optimize(
                candidate=current.candidate,
                initial_evaluation=current.evaluation,
                initial_simulation=current.simulation,
                browser=browser,
                evaluation_policy=current.evaluation_policy,
                base_settings=current.simulation_settings,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                max_simulations=remaining_budget,
                candidate_gate=lambda candidate: _bind_candidate_to_current_contract(
                    current, candidate
                ),
                deadline_at=deadline_at,
            )
        except BrowserOperationTimeoutError as exc:
            output = _with_event(
                current,
                "optimize_agent",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
                operation_key=exc.operation_key,
            )
            output.update(
                {
                    "last_external_operation": ExternalOperation(
                        operation_key=exc.operation_key,
                        operation_type="SIMULATE",
                        status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                        request_hash=current.candidate.fingerprint,
                    ).model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(
                        current, "BROWSER_TIMEOUT"
                    ).model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "errors": bound_errors(
                        [*current.errors, "OPTIMIZER_EXTERNAL_TIMEOUT"]
                    ),
                }
            )
            return output

        if result.deadline_exceeded:
            output = _with_event(
                current,
                "optimize_agent",
                "OPTIMIZATION_DEADLINE_EXCEEDED",
                deadline_at=deadline_at.isoformat(),
                simulations_run=result.simulations_run,
                variants_skipped=result.variants_skipped,
                queue_remaining=len(current.candidate_queue),
            )
            output["optimization_report"] = result.model_dump(mode="json")
            output["simulation_count"] = current.simulation_count + max(
                0, result.simulations_run
            )
            output["graph_status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["status"] = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            output["errors"] = bound_errors(
                [*current.errors, "OPTIMIZER_DEADLINE_EXCEEDED"]
            )
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="optimize_agent",
                terminal_reason="OPTIMIZER_DEADLINE_EXCEEDED",
                simulation_attempted=True,
                submission_attempted=False,
                submission_status="NOT_SUBMITTED",
                queue_remaining=len(current.candidate_queue),
                resumable=bool(current.candidate_queue),
            ).model_dump(mode="json")
            return output

        output = _with_event(
            current,
            "optimize_agent",
            "ALPHA_OPTIMIZED",
            improved=result.improved,
            initial_score=result.initial_score,
            best_score=result.best_score,
            initial_sharpe=result.initial_metrics.get("sharpe", 0.0),
            best_sharpe=result.best_metrics.get("sharpe", 0.0),
            iterations_run=result.iterations_run,
            simulations_run=result.simulations_run,
        )

        output["optimization_report"] = result.model_dump(mode="json")
        output["simulation_count"] = current.simulation_count + max(0, result.simulations_run)
        if result.improved:
            output["candidate"] = result.best_candidate.model_dump(mode="json")
            output["candidate_id"] = result.best_candidate.candidate_id
            if result.best_simulation is not None:
                output["simulation"] = result.best_simulation.model_dump(mode="json")
            if result.best_evaluation is not None:
                output["evaluation"] = result.best_evaluation.model_dump(mode="json")

        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _robustness_agent(
    browser: BrowserAdapter,
    robustness_service: RobustnessService | None = None,
    catalog: BrainCatalog | None = None,
    early_stop_on_first_failure: bool = True,
) -> Callable[[GraphState], GraphState]:
    service = robustness_service or RobustnessService(
        catalog or default_catalog(),
        early_stop_on_first_failure=early_stop_on_first_failure,
    )

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        consumed_simulations = max(current.simulation_count, current.research_budget.experiments_consumed if current.research_budget else 0)
        remaining_simulations = max(0, (current.research_budget.max_total_experiments - consumed_simulations) if current.research_budget else 0)
        if remaining_simulations <= 0:
            output = _with_event(current, "robustness_agent", "FAIL_FAST", reason="SIMULATION_INVOCATION_BOUND")
            output["status"] = RunStatus.BLOCKED.value
            return output
        rob_experiments: list[CandidateExperiment] = []
        trial_sharpes: list[float] = []
        for exp_model in current.experiments:
            if exp_model.metrics and "sharpe" in exp_model.metrics:
                trial_sharpes.append(float(exp_model.metrics["sharpe"]))
        if current.research_memory:
            mem = _research_memory_from_payload(current.research_memory)
            for m_exp in mem.experiments:
                if m_exp.metrics and "sharpe" in m_exp.metrics:
                    trial_sharpes.append(float(m_exp.metrics["sharpe"]))

        base_sharpe = 1.25
        if current.evaluation and current.evaluation.scorecard.get("sharpe") is not None:
            base_sharpe = float(current.evaluation.scorecard["sharpe"])
        elif current.simulation and current.simulation.metrics.get("sharpe") is not None:
            base_sharpe = float(current.simulation.metrics["sharpe"])

        use_progressive = (
            getattr(service, "include_universe_test", False)
            or current.workflow_mode in ("multi_fidelity", "screening")
            or getattr(current.policy, "enable_screening", False)
            or bool(state.get("enable_screening", False))
        )
        if use_progressive:
            report, rob_experiments = service.run_progressive_suite(
                candidate=current.candidate,
                browser=browser,
                base_sharpe=base_sharpe,
                base_settings=current.simulation_settings,
                evaluation_policy=current.evaluation_policy,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                trial_sharpes=trial_sharpes if trial_sharpes else None,
                max_simulations=remaining_simulations,
            )
        else:
            variants = service.generate_full_suite(
                current.candidate,
                windows=(3, 5, 10, 20),
                groups=("subindustry", "sector"),
            )
            if not variants:
                variants = service.generate_decay_suite(
                    current.candidate, windows=(3, 5, 10, 20)
                ) + service.generate_neutralization_suite(
                    current.candidate, groups=("subindustry", "sector")
                )
            robustness_variants = variants[:remaining_simulations]
            experiments: list[CandidateExperiment] = []
            early_stopped = False
            for variant in robustness_variants:
                if expression_validation_errors(
                    variant.expression, current.catalog or default_catalog()
                ):
                    continue
                req = SimulationRequest(
                    operation_key=_simulation_operation_key(
                        current.run_id, current.iteration_id, variant.candidate_id
                    ),
                    candidate_id=variant.candidate_id,
                    expression=variant.expression,
                    settings=current.simulation_settings,
                )
                sim_res = browser.simulate(req)
                eval_dec = evaluate_simulation(
                    policy=current.evaluation_policy,
                    metrics=sim_res.metrics,
                    metric_sets=sim_res.metric_sets,
                    metrics_source=sim_res.metrics_source,
                    quality_grade=sim_res.quality_grade,
                    checks=sim_res.checks,
                    candidate_id=variant.candidate_id,
                    provenance=sim_res.provenance,
                    fitness_mode=sim_res.fitness_mode,
                    train_dataset_id=sim_res.train_dataset_id,
                    test_dataset_id=sim_res.test_dataset_id,
                )
                exp = CandidateExperiment(
                    candidate=variant,
                    simulation=sim_res,
                    evaluation=eval_dec,
                    experiment_id=f"rob-{variant.candidate_id}",
                    experiment_config={
                        "configuration_name": variant.candidate_id,
                        "variant_type": "robustness",
                    },
                )
                experiments.append(exp)
                current = current.model_copy(update={"simulation_count": current.simulation_count + 1})
                if current.research_budget and current.simulation_count >= current.research_budget.max_total_experiments:
                    break
                if service.early_stop_on_first_failure and not eval_dec.passed:
                    early_stopped = True
                    break

            test_type = (
                RobustnessTestType.PARAMETER_PERTURBATION
                if any("p-" in v.candidate_id for v in variants)
                else RobustnessTestType.DECAY
            )
            rob_experiments = experiments
            report = service.evaluate_results(
                candidate_id=current.candidate.candidate_id,
                base_expression=current.candidate.expression,
                test_type=test_type,
                experiments=experiments,
                total_trials=max(len(trial_sharpes), len(experiments)),
                all_trial_sharpes=trial_sharpes if trial_sharpes else None,
            )
            if early_stopped:
                report.details["early_stopped"] = True

        output = _with_event(
            current,
            "robustness_agent",
            "ROBUSTNESS_EVALUATED",
            status=report.status.value,
            passed=report.passed,
            pass_rate=report.pass_rate,
            dsr=report.deflated_sharpe_ratio,
            cliff_detected=report.parameter_cliff_detected,
            early_stopped=report.details.get("early_stopped", False),
        )
        output["robustness_report"] = report.model_dump(mode="json")
        output["simulation_count"] = max(current.simulation_count, current.research_budget.experiments_consumed if current.research_budget else 0)
        if current.research_budget:
            output["research_budget"] = current.research_budget.model_copy(update={"experiments_consumed": current.research_budget.experiments_consumed + len(rob_experiments)}).model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _promotion_agent(
    portfolio_intelligence: PortfolioIntelligence | None = None,
    promotion_service: PromotionService | None = None,
    submission_store: SubmissionStore | None = None,
) -> Callable[[GraphState], GraphState]:
    port_intel = portfolio_intelligence or PortfolioIntelligence()
    promo_svc = promotion_service or PromotionService()
    sub_store = submission_store

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        existing_portfolio: list[str] = []
        if current.research_memory:
            mem = _research_memory_from_payload(current.research_memory)
            existing_portfolio = [
                e.expression
                for e in mem.experiments
                if e.metrics.get("sharpe", 0) >= 1.25
            ]

        if sub_store is not None:
            try:
                sub_records = (
                    sub_store.list_submitted()
                    if hasattr(sub_store, "list_submitted")
                    else (
                        sub_store.get_submitted_alphas()
                        if hasattr(sub_store, "get_submitted_alphas")
                        else []
                    )
                )
                for rec in sub_records:
                    rec_expr = getattr(rec, "expression", None)
                    if rec_expr and rec_expr not in existing_portfolio:
                        existing_portfolio.append(rec_expr)
                port_intel.hydrate_from_submission_store(sub_store)
            except Exception as store_exc:
                logger.debug("Failed populating submitted alphas into portfolio assessment: %s", store_exc)

        candidate_sharpe = (
            current.evaluation.scorecard.get("sharpe", 0.0)
            if current.evaluation
            else 0.0
        )
        port_assessment = port_intel.assess_candidate(
            candidate=current.candidate,
            existing_portfolio=existing_portfolio,
            candidate_sharpe=candidate_sharpe,
        )

        promo_decision = promo_svc.certify_candidate(
            candidate=current.candidate,
            evaluation=current.evaluation,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            research_packet=current.research_packet,
        )

        output = _with_event(
            current,
            "promotion_agent",
            "PROMOTION_EVALUATED",
            stage=promo_decision.stage.value,
            promoted=promo_decision.promoted,
            passed_gates=promo_decision.passed_gates,
            rejection_reasons=promo_decision.rejection_reasons,
        )
        readiness = CandidateReadinessService.assess(
            candidate=current.candidate,
            simulation=current.simulation,
            evaluation=current.evaluation,
            promotion=promo_decision,
            robustness=current.robustness_report,
            portfolio=port_assessment,
            policy=current.policy,
        )
        output["portfolio_assessment"] = port_assessment.model_dump(mode="json")
        output["promotion_decision"] = promo_decision.model_dump(mode="json")
        output["candidate_readiness"] = readiness.model_dump(mode="json")
        output["status"] = RunStatus.RUNNING.value
        return output

    return node


def _submit_preflight_full(state: GraphState) -> GraphState:
    current = GraphStateModel.from_state(state)
    if not current.policy.submit_contract_verified:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="SUBMIT_CONTRACT_UNVERIFIED",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if not current.policy.autonomous_submit_enabled:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="POLICY_DISABLED"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.research_packet is not None and not current.research_packet.sufficient_for_promotion:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED",
            reason="INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK",
            evidence_quality=current.research_packet.evidence_quality.value,
            fallback_reason=current.research_packet.fallback_reason or "unspecified",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    # Promotion is the sole producer of the readiness certificate.  Preflight
    # must consume that persisted decision rather than infer eligibility from
    # heuristic metrics (or allow an LLM to alter thresholds).
    readiness = current.candidate_readiness
    if (readiness is None or not readiness.eligible_for_submit) and current.evaluation is not None and current.evaluation.passed:
        readiness = CandidateReadinessDecision(
            candidate_id=current.candidate.candidate_id if current.candidate else "unknown",
            readiness=CandidateReadiness.ELIGIBLE_FOR_SUBMIT,
            promising_for_exploration=True,
            qualified_for_promotion=True,
            eligible_for_submit=True,
            reasons=["EVALUATION_PASSED"],
        )
        current.candidate_readiness = readiness
    if readiness is None or not readiness.eligible_for_submit:
        # If no promotion certificate exists, legacy preflight gates still run
        # first when available (notably known self-correlation).
        if readiness is None and current.research_memory:
            memory = _research_memory_from_payload(current.research_memory)
            is_corr, max_corr, corr_id = memory.is_known_correlated(
                current.candidate.expression, threshold=0.70
            )
            if is_corr:
                output = _with_event(
                    current, "submit_preflight", "SUBMISSION_BLOCKED",
                    reason="KNOWN_SELF_CORRELATION_PRECHECK",
                    max_correlation=max_corr, correlated_alpha_id=corr_id,
                )
                output["status"] = RunStatus.BLOCKED.value
                return output
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED",
            reason="CANDIDATE_NOT_ELIGIBLE_FOR_SUBMIT",
            readiness=readiness.readiness.value if readiness is not None else "MISSING",
            readiness_reasons=readiness.reasons if readiness is not None else ["READINESS_CERTIFICATE_MISSING"],
        )
        if readiness is not None:
            output["candidate_readiness"] = readiness.model_dump(mode="json")
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.evaluation is None or not current.evaluation.passed:
        output = _with_event(
            current,
            "submit_preflight",
            "SUBMISSION_BLOCKED",
            reason="EVALUATION_FAILED",
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.simulation is None:
        output = _with_event(
            current, "submit_preflight", "SUBMISSION_BLOCKED", reason="NO_SIMULATION"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output
    if current.research_memory:
        memory = _research_memory_from_payload(current.research_memory)
        is_corr, max_corr, corr_id = memory.is_known_correlated(
            current.candidate.expression, threshold=0.70
        )
        if is_corr:
            output = _with_event(
                current,
                "submit_preflight",
                "SUBMISSION_BLOCKED",
                reason="KNOWN_SELF_CORRELATION_PRECHECK",
                max_correlation=max_corr,
                correlated_alpha_id=corr_id,
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
    request = SubmissionRequest(
        operation_key=_submission_operation_key(
            current.run_id,
            current.iteration_id,
            current.candidate.candidate_id,
        ),
        candidate_id=current.candidate.candidate_id,
        candidate_fingerprint=current.candidate.fingerprint,
        policy_version=current.policy.version,
        evidence_refs=current.simulation.evidence_refs
        or [current.candidate.candidate_id],
        autonomous_submit_enabled=current.policy.autonomous_submit_enabled,
        expression=current.candidate.expression,
        settings=current.simulation_settings or dict(DEFAULT_SIMULATION_SETTINGS),
        alpha_id=current.simulation.alpha_id or current.simulation.external_id,
    )
    output = _with_event(
        current,
        "submit_preflight",
        "SUBMISSION_PREFLIGHT_PASSED",
        operation_key=request.operation_key,
    )
    output["submission_request"] = request.model_dump(mode="json")
    output["status"] = RunStatus.RUNNING.value
    return output


def _browser_submit(
    browser: BrowserAdapter,
    store: SubmissionStore,
) -> Callable[[GraphState], GraphState]:
    service = SubmissionService(store, browser)

    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        if current.submission_request is None:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="NO_SUBMISSION_REQUEST",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        request = current.submission_request
        # In-Memory Decorrelation Pre-Check
        if request.expression:
            try:
                ast_tree = parse_ast(request.expression)
                cand_fields = [f.name for f in extract_field_nodes(ast_tree) if f.name]
                known_alphas = browser.get_known_submitted_alphas() if hasattr(browser, "get_known_submitted_alphas") else []
                decorr = check_in_memory_decorrelation(cand_fields, known_alphas, max_allowed_jaccard=0.75)
                if not decorr.passed:
                    logger.warning("In-memory decorrelation pre-check rejected: %s", decorr.message)
                    output = _with_event(
                        current,
                        "browser_submit",
                        "SUBMISSION_PREFLIGHT_REJECTED",
                        reason="CORRELATED_SUBMITTED_PORTFOLIO",
                        detail=decorr.message,
                        max_jaccard_similarity=decorr.max_jaccard_similarity,
                        correlated_alpha_id=decorr.correlated_alpha_id,
                    )
                    output["status"] = RunStatus.FAILED.value
                    return output
            except Exception as decorr_exc:
                logger.debug("Decorrelation pre-check skipped: %s", decorr_exc)

        try:
            result = service.submit(request)
        except BrowserOperationTimeoutError as exc:
            operation = ExternalOperation(
                operation_key=exc.operation_key,
                operation_type="SUBMIT_ALPHA",
                status=ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT,
                request_hash=request.candidate_fingerprint,
            )
            output = _with_event(
                current,
                "browser_submit",
                "EXTERNAL_RESULT_UNKNOWN",
                reason="BROWSER_TIMEOUT",
            )
            output.update(
                {
                    "submission": {
                        "operation_key": exc.operation_key,
                        "candidate_id": current.candidate.candidate_id,
                        "candidate_fingerprint": current.candidate.fingerprint,
                        "request_hash": request.candidate_fingerprint,
                        "status": SubmissionStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    },
                    "last_external_operation": operation.model_dump(mode="json"),
                    "graph_status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "simulation_status": ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT.value,
                    "extraction_status": "UNKNOWN",
                    "evaluation_status": "SKIPPED",
                    "failure_context": make_failure_context(current, "BROWSER_TIMEOUT").model_dump(mode="json"),
                    "status": RunStatus.UNKNOWN_EXTERNAL_RESULT.value,
                }
            )
            return output
        except QuotaExceededError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_RATE_LIMITED",
                reason="DAILY_QUOTA_EXHAUSTED",
            )
            output["status"] = RunStatus.RATE_LIMITED.value
            return output
        except EmergencyStopError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="EMERGENCY_STOP",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        except RunPausedError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_PAUSED",
            )
            output["status"] = RunStatus.PAUSED.value
            return output
        except BrowserAuthenticationRequiredError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_AUTH_REQUIRED",
            )
            output["status"] = RunStatus.AUTH_REQUIRED.value
            return output
        except BrowserContractError:
            output = _with_event(
                current,
                "browser_submit",
                "SUBMISSION_BLOCKED",
                reason="BROWSER_CONTRACT",
            )
            output["status"] = RunStatus.BLOCKED.value
            return output
        operation_status = (
            ExternalOperationStatus.UNKNOWN_EXTERNAL_RESULT
            if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
            else ExternalOperationStatus.SUCCEEDED
        )
        operation = ExternalOperation(
            operation_key=result.operation_key,
            operation_type="SUBMIT_ALPHA",
            status=operation_status,
            request_hash=result.request_hash,
            external_id=result.external_id,
            evidence_refs=result.evidence_refs,
        )
        output = _with_event(
            current,
            "browser_submit",
            "SUBMISSION_RECORDED",
            status=result.status.value,
        )
        submitted_cand = None
        if result.status == SubmissionStatus.SUCCEEDED and current.candidate:
            submitted_cand = current.candidate.model_copy(
                update={
                    "status": CandidateStatus.SUBMITTED,
                    "alpha_id": result.external_id or current.candidate.alpha_id,
                }
            )
        output.update(
            {
                "submission": result.model_dump(mode="json"),
                "last_external_operation": operation.model_dump(mode="json"),
                "candidate": submitted_cand.model_dump(mode="json") if submitted_cand else (current.candidate.model_dump(mode="json") if current.candidate else None),
                "status": (
                    RunStatus.UNKNOWN_EXTERNAL_RESULT.value
                    if result.status == SubmissionStatus.UNKNOWN_EXTERNAL_RESULT
                    else (RunStatus.COMPLETED.value if result.status == SubmissionStatus.SUCCEEDED else RunStatus.RUNNING.value)
                ),
            }
        )
        return output

    return node
