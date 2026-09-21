"""Research decision, optimization, robustness, promotion, and submission nodes."""

from __future__ import annotations

import hashlib
import inspect
from typing import Any, cast

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
)
from brain_research.application.planner import (
    ExperimentPlanner,
    detect_stagnation,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    DEFAULT_SIMULATION_SETTINGS,
    AlphaCandidate,
    CandidateStatus,
    ExperimentDecision,
    ExperimentType,
    HypothesisStatus,
    ResearchHypothesis,
    RunStatus,
    SimulationResult,
)
from brain_research.domain.portfolio import ASTDistanceCalculator
from brain_research.domain.transformations import (
    ASTGeneticEngine,
)
from brain_research.graph.nodes.common import (
    _alpha_inversion_is_warranted,
    _bind_candidate_to_current_contract,
    _bounded_mutation_feedback_payload,
    _candidate_is_noop_for_current_request,
    _extract_metric_number,
    _mutation_field_replacements,
    _rank_candidate_variant,
    _rank_stabilization_is_warranted,
    _research_memory_from_payload,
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
    build_evaluation_reflection_feedback,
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
)


def _inner_research_decision_impl(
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
    cand_sharpe_val = float(eval_metrics_map.get("sharpe", 0.0) or 0.0) if current.simulation else 0.0
    eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
    failed_checks_list = [str(chk.get("name", "")).upper() for chk in (current.simulation.checks if current.simulation and current.simulation.checks else []) if chk.get("result") == "FAIL"]
    has_conc = any(
        term in str(r).upper() for r in (eval_reasons + failed_checks_list)
        for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
    )
    is_high_sharpe_or_pnl = (cand_sharpe_val >= 1.25) or (cand_pnl_val >= 1000000.0)
    is_promising_sharpe_pnl = (cand_sharpe_val >= 1.25) or (cand_pnl_val > 200000.0 and (0.30 <= cand_sharpe_val <= 0.80))
    is_high_pnl_or_low_turnover = (
        is_high_sharpe_or_pnl or cand_pnl_val > 200000.0 or (cand_turnover_val < 0.10 and cand_turnover_val > 0.0) or has_conc or is_promising_sharpe_pnl
    )
    if is_high_pnl_or_low_turnover and current.candidate:
        base_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
        new_settings = dict(base_settings)
        new_settings["universe"] = "TOP3000"
        new_settings["decay"] = "4"
        new_settings["neutralization"] = "SUBINDUSTRY"
        new_settings["truncation"] = "0.05"
        new_settings["pasteurization"] = "ON"
        new_settings["nan_handling"] = "OFF"
        new_settings["nanHandling"] = "OFF"
        new_settings["universe"] = "TOP3000"
        new_settings["decay"] = "4"
        new_settings["neutralization"] = "SUBINDUSTRY"
        new_settings["truncation"] = "0.05"
        new_settings["pasteurization"] = "ON"
        parent_cand = current.candidate or current.parent_candidate
        current = current.model_copy(
            update={
                "simulation_settings": new_settings,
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

    # 1.5 Automated Alpha Inversion Gate:
    # If candidate has broad, balanced coverage (longCount >= 300, shortCount >= 300, turnover <= 0.70)
    # and deep negative Sharpe (sharpe <= -0.75), automatically invert the expression.
    target_inversion_cand: AlphaCandidate | None = None
    target_inversion_sim: SimulationResult | None = None

    if _alpha_inversion_is_warranted(current) and current.candidate:
        target_inversion_cand = current.candidate
        target_inversion_sim = current.simulation
    elif current.simulation_batch and current.candidate_batch:
        cand_map = {c.candidate_id: c for c in current.candidate_batch}
        for sim_item in current.simulation_batch:
            matched_c = cand_map.get(sim_item.candidate_id)
            if matched_c:
                temp_model = current.model_copy(update={"candidate": matched_c, "simulation": sim_item})
                if _alpha_inversion_is_warranted(temp_model):
                    target_inversion_cand = matched_c
                    target_inversion_sim = sim_item
                    break

    if target_inversion_cand is not None:
        compiler = ExpressionCompiler(current.catalog or default_catalog())
        inverted_expr = f"multiply(-1.0, {target_inversion_cand.expression})"
        val = compiler.validate(inverted_expr)
        if not val.valid:
            inverted_expr = f"subtract(0, {target_inversion_cand.expression})"
            val = compiler.validate(inverted_expr)

        norm_expr = val.normalized_expression if val.valid else inverted_expr
        fp = compiler.fingerprint(
            expression=norm_expr,
            catalog_version=compiler.catalog.catalog_version,
        )
        inv_cand_id = safe_candidate_id(
            base_id=target_inversion_cand.candidate_id,
            action="invert",
        )
        inverted_cand = AlphaCandidate(
            candidate_id=inv_cand_id,
            expression=inverted_expr,
            fingerprint=fp,
            status=CandidateStatus.STATIC_VALID,
            lineage=[
                *(getattr(target_inversion_cand, "lineage", []) or []),
                target_inversion_cand.candidate_id,
                "automated_inversion",
            ],
            hypothesis_id=(
                target_inversion_cand.hypothesis_id
                or (current.current_hypothesis.hypothesis_id if current.current_hypothesis else "hyp-1")
            ),
            version=getattr(target_inversion_cand, "version", 1) + 1,
        )
        inverted_cand = _bind_candidate_to_current_contract(current, inverted_cand) or inverted_cand

        metrics_map = target_inversion_sim.metrics if target_inversion_sim else (current.simulation.metrics if current.simulation else {})
        orig_sharpe = _extract_metric_number(metrics_map, "sharpe", "test_sharpe", default=cand_sharpe_val)
        orig_turnover = _extract_metric_number(metrics_map, "turnover", default=cand_turnover_val)
        orig_long = _extract_metric_number(metrics_map, "longCount", "long_count")
        orig_short = _extract_metric_number(metrics_map, "shortCount", "short_count")
        orig_pnl = _extract_metric_number(metrics_map, "pnl", default=cand_pnl_val)
        expected_pnl = -orig_pnl if orig_pnl is not None else None

        output = _with_event(
            current,
            "research_decision",
            "ALPHA_INVERSION_TRIGGERED",
            original_candidate_id=target_inversion_cand.candidate_id,
            inverted_candidate_id=inverted_cand.candidate_id,
            original_sharpe=orig_sharpe,
            turnover=orig_turnover,
            long_count=orig_long,
            short_count=orig_short,
            expected_inverted_pnl=expected_pnl,
        )
        output.update({
            "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
            "research_decision_reason": "DEEP_NEGATIVE_SHARPE_INVERSION",
            "candidate": inverted_cand.model_dump(mode="json"),
            "candidate_id": inverted_cand.candidate_id,
            "candidate_batch": [],
            "candidate_queue": [
                inverted_cand.model_dump(mode="json"),
                *[
                    c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                    for c in current.candidate_queue
                ],
            ],
            "simulation": cast(Any, None),
            "evaluation": cast(Any, None),
            "submission_request": cast(Any, None),
            "parent_candidate": (
                target_inversion_cand.model_dump(mode="json")
                if hasattr(target_inversion_cand, "model_dump")
                else target_inversion_cand
            ),
            "next_candidate_queued": True,
            "status": RunStatus.RUNNING.value,
            "consecutive_jump_failures": 0,
            "quarantined_fields": list(current.quarantined_fields or []),
        })
        return output

    # 1.8 Early Research Pruning: If candidate has severe negative Sharpe (Sharpe <= -0.50),
    # immediately abandon current hypothesis and pivot to next hypothesis / NEW_HYPOTHESIS to avoid
    # wasting 2-3 API simulation rounds on ineffective parameter variations.
    eval_sharpe_val = float(current.simulation.metrics.get("sharpe", 0.0) or 0.0) if current.simulation and current.simulation.metrics else 0.0
    if (
        current.evaluation is not None
        and not current.evaluation.passed
        and eval_sharpe_val <= -0.50
        and not is_high_pnl_or_low_turnover
    ):
        abandoned_hyp = (
            current.current_hypothesis.model_copy(update={"status": HypothesisStatus.ABANDONED})
            if current.current_hypothesis
            else None
        )
        updated_hyps = [
            *[h for h in current.hypotheses if abandoned_hyp and h.hypothesis_id != abandoned_hyp.hypothesis_id],
            *([abandoned_hyp] if abandoned_hyp else []),
        ]
        max_hyps = current.research_goal.max_hypotheses if current.research_goal else 3
        if len(current.hypotheses) < max_hyps:
            decision_val = ExperimentDecision.NEW_HYPOTHESIS.value
            status_val = RunStatus.RUNNING.value
            reason_str = "SEVERE_NEGATIVE_SHARPE_EARLY_PRUNING"
        else:
            decision_val = ExperimentDecision.ABANDON.value
            status_val = RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
            reason_str = "SEVERE_NEGATIVE_SHARPE_HYPOTHESES_EXHAUSTED"

        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=decision_val,
            reason=reason_str,
            sharpe=eval_sharpe_val,
        )
        output.update(
            {
                "research_decision": decision_val,
                "excluded_field_names": [],
                "reflection_directives": [],
                "diagnostic_culprits": [],
                "current_hypothesis": abandoned_hyp.model_dump(mode="json") if abandoned_hyp else None,
                "hypotheses": [h.model_dump(mode="json") for h in updated_hyps],
                "hypothesis_card": cast(Any, None),
                "field_intent_map": cast(Any, None),
                "candidate_batch": [],
                "candidate_queue": [],
                "next_candidate_queued": False,
                "simulation": cast(Any, None),
                "evaluation": cast(Any, None),
                "simulation_settings": current.simulation_settings,
                "status": status_val,
                "consecutive_jump_failures": 0,
            }
        )
        if decision_val == ExperimentDecision.ABANDON.value:
            output["terminal_summary"] = make_terminal_summary(
                current,
                terminal_gate="research_decision",
                terminal_reason=reason_str,
                candidate_disposition=(
                    current.candidate.status.value if current.candidate else None
                ),
                decision=ExperimentDecision.ABANDON.value,
                metrics_completeness=("complete" if current.simulation else "none"),
            ).model_dump(mode="json")
        return output

    # Remediation: For high PnL candidates (> $1M USD or > $200k) or candidates failing CONCENTRATED_WEIGHT check,
    # automatically neutralize signal via group_neutralize(group_rank(expression, subindustry), subindustry)
    # and update simulation settings to universe="TOP3000", decay="4", neutralization="SUBINDUSTRY".
    if (
        (cand_pnl_val > 200000.0 or cand_pnl_val > 1000000.0 or has_conc or is_promising_sharpe_pnl)
        and current.candidate
        and (current.evaluation is None or not current.evaluation.passed)
    ):
        has_tried_conc_mut = any(
            isinstance(item, str) and ("smut" in item or "settings_mutation" in item or "conc_neut" in item or "mf_crossover" in item or "LOCAL_OPTIMIZATION" in item or "-opt-" in item or "remediation" in item)
            for item in getattr(current.candidate, "lineage", [])
        )
        if not has_tried_conc_mut:
            base_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
            new_settings = dict(base_settings)
            new_settings["universe"] = "TOP3000"
            new_settings["decay"] = "4"
            new_settings["neutralization"] = "SUBINDUSTRY"
            new_settings["truncation"] = "0.05"
            new_settings["pasteurization"] = "ON"
            new_settings["nan_handling"] = "OFF"
            new_settings["nanHandling"] = "OFF"

            expr = current.candidate.expression
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            from brain_research.application.context_compiler import parse_fast_expr
            from brain_research.domain.transformations import (
                convert_subtractions_to_financial_ratios,
                generate_near_miss_parameter_variants,
                normalize_financial_ratio_expression,
                remove_duplicate_outer_neutralization,
                transform_high_pnl_expression,
                unwrap_outer_groups,
                wrap_high_sharpe_expression,
            )
            try:
                core_expr = unwrap_outer_groups(parse_fast_expr(expr)).to_expr()
            except Exception:
                core_expr = expr

            near_miss_variants = generate_near_miss_parameter_variants(
                expr,
                catalog=current.catalog or default_catalog(),
                decays=(4, 6, 8, 10, 15),
                groups=("subindustry", "industry"),
            )
            ratio_expr = convert_subtractions_to_financial_ratios(core_expr, catalog=current.catalog or default_catalog())
            norm_ratio_expr = normalize_financial_ratio_expression(expr, catalog=current.catalog or default_catalog())

            remediation_candidates: list[str] = [
                *near_miss_variants,
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 4)",
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 8)",
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 10)",
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 15)",
                f"group_neutralize(group_rank({core_expr}, subindustry), subindustry)",
                norm_ratio_expr,
                f"ts_decay_linear(group_neutralize(group_rank({ratio_expr}, subindustry), subindustry), 4)",
                f"group_neutralize(group_rank({ratio_expr}, subindustry), subindustry)",
            ]
            for w in (5, 8, 10, 15, 20):
                for smooth_op in ("ts_decay_linear", "ts_mean"):
                    for use_delta in (False, True):
                        trans = transform_high_pnl_expression(
                            expr,
                            window=w,
                            group="subindustry",
                            catalog=current.catalog or default_catalog(),
                            smooth_op=smooth_op,
                            use_delta=use_delta,
                            delta_window=5,
                        )
                        if trans and trans != current.candidate.expression:
                            remediation_candidates.append(trans)
            remediation_candidates.extend([
                f"group_neutralize(group_rank(ts_decay_linear({core_expr}, 10), subindustry), subindustry)",
                f"group_neutralize(group_rank(ts_decay_linear({core_expr}, 5), subindustry), subindustry)",
                f"group_neutralize(group_rank(ts_mean({core_expr}, 10), subindustry), subindustry)",
                f"group_neutralize(zscore(ts_decay_linear({core_expr}, 20)), subindustry)",
                f"group_neutralize(ts_mean({core_expr}, 5), subindustry)",
            ])

            # Deduplication filter for remediation candidates
            excluded_set: set[str] = set()

            def _add_to_excluded(item: Any) -> None:
                if not item or not isinstance(item, str):
                    return
                excluded_set.add(item)
                try:
                    val_e = compiler.validate(item)
                    if val_e.valid:
                        excluded_set.add(val_e.normalized_expression)
                except Exception:
                    pass

            if current.excluded_expressions:
                for e in current.excluded_expressions:
                    _add_to_excluded(e)

            submitted_recs = (
                state.get("submitted_records")
                if isinstance(state, dict)
                else getattr(current, "submitted_records", None)
            )
            if submitted_recs and isinstance(submitted_recs, list):
                for rec in submitted_recs:
                    sub_expr = getattr(rec, "expression", None) or (
                        rec.get("expression") if isinstance(rec, dict) else None
                    )
                    _add_to_excluded(sub_expr)

            sub_store = (
                state.get("submission_store")
                if isinstance(state, dict)
                else getattr(current, "submission_store", None)
            )
            if sub_store and hasattr(sub_store, "list_submitted"):
                try:
                    for rec in sub_store.list_submitted():
                        sub_expr = getattr(rec, "expression", None) or (
                            rec.get("expression") if isinstance(rec, dict) else None
                        )
                        _add_to_excluded(sub_expr)
                except Exception:
                    pass

            target_cand_val = compiler.validate(current.candidate.expression)
            target_cand_norm = (
                target_cand_val.normalized_expression
                if target_cand_val.valid
                else current.candidate.expression
            )

            valid_remediation_exprs: list[str] = []
            seen_cand_norms: set[str] = set()
            for cand_expr in remediation_candidates:
                cand_clean = remove_duplicate_outer_neutralization(cand_expr, catalog=current.catalog or default_catalog())
                val_cand = compiler.validate(cand_clean)
                if (
                    val_cand.valid
                    and val_cand.normalized_expression != current.candidate.expression
                    and val_cand.normalized_expression != target_cand_norm
                    and cand_clean not in excluded_set
                    and val_cand.normalized_expression not in excluded_set
                    and val_cand.normalized_expression not in seen_cand_norms
                ):
                    seen_cand_norms.add(val_cand.normalized_expression)
                    valid_remediation_exprs.append(val_cand.normalized_expression)
                    if len(valid_remediation_exprs) >= 5:
                        break

            if valid_remediation_exprs:
                remediation_compiled_cands: list[AlphaCandidate] = []
                for idx_c, val_expr in enumerate(valid_remediation_exprs):
                    compiled_cand = compiler.compile(
                        candidate_id=safe_candidate_id(
                            base_id=current.candidate.candidate_id,
                            action="smut",
                            extra=f"opt{idx_c}",
                        ),
                        expression=val_expr,
                        lineage=[
                            *(getattr(current.candidate, "lineage", []) or []),
                            current.candidate.candidate_id,
                            "settings_mutation",
                        ],
                        hypothesis_id=current.candidate.hypothesis_id
                        or (current.current_hypothesis.hypothesis_id if current.current_hypothesis else "hyp-1"),
                        version=getattr(current.candidate, "version", 1) + 1,
                    )
                    smut_intents = list(getattr(current.candidate, "field_intents", []) or [])
                    if current.hypothesis_card and getattr(current.hypothesis_card, "required_intents", None):
                        smut_intents.extend(current.hypothesis_card.required_intents)
                    if current.current_hypothesis and getattr(current.current_hypothesis, "target_intents", None):
                        smut_intents.extend(current.current_hypothesis.target_intents)
                    if smut_intents:
                        compiled_cand = compiled_cand.model_copy(
                            update={"field_intents": list(dict.fromkeys((compiled_cand.field_intents or []) + smut_intents))}
                        )
                    bound_cand = _bind_candidate_to_current_contract(current, compiled_cand) or compiled_cand
                    if bound_cand is not None:
                        remediation_compiled_cands.append(bound_cand)

                if remediation_compiled_cands:
                    primary_remediation = remediation_compiled_cands[0]
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                        reason="CONCENTRATED_WEIGHT_HIGH_PNL_NEUTRALIZATION",
                        original_candidate_id=current.candidate.candidate_id,
                        remediation_count=len(remediation_compiled_cands),
                        universe="TOP3000",
                        decay="4",
                        neutralization="SUBINDUSTRY",
                    )
                    output.update({
                        "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                        "candidate": primary_remediation.model_dump(mode="json"),
                        "candidate_id": primary_remediation.candidate_id,
                        "candidate_batch": [c.model_dump(mode="json") for c in remediation_compiled_cands],
                        "candidate_queue": [
                            *[c.model_dump(mode="json") for c in remediation_compiled_cands[1:]],
                            *[
                                c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                                for c in current.candidate_queue
                            ],
                        ],
                        "simulation": cast(Any, None),
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "simulation_settings": new_settings,
                        "parent_candidate": (
                            current.candidate.model_dump(mode="json")
                            if hasattr(current.candidate, "model_dump")
                            else current.candidate
                        ),
                        "next_candidate_queued": True,
                        "status": RunStatus.RUNNING.value,
                        "consecutive_jump_failures": 0,
                    })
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
                    "candidate_queue": [
                        c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                        for c in current.candidate_queue
                    ],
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
                    "diagnostic_culprits": [],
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
                    "diagnostic_culprits": [],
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
                        "diagnostic_culprits": [],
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
                        "candidate_queue": [
                            c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                            for c in current.candidate_queue
                        ],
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
    is_promising = (
        (0.30 <= sharpe <= 0.80 and cand_pnl_val > 200000.0)
        or (sharpe >= 0.35 and turnover <= 0.70)
        or (sharpe >= 1.00 and fitness >= 0.70)
        or (cand_pnl_val > 200000.0)
        or has_conc
    )
    max_exps = (
        current.research_goal.max_experiments_per_hypothesis
        if current.research_goal
        else 4
    )
    completed_experiments = [
        e for e in current.experiments
        if e.metrics and e.metrics.get("sharpe") is not None
    ]

    if (
        is_promising
        and current.current_hypothesis
        and len(completed_experiments) < max_exps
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

            if parent_b_expr is None and current.candidate and (cand_pnl_val > 200000.0 or (0.30 <= sharpe <= 0.80)):
                compiler = ExpressionCompiler(current.catalog or default_catalog())
                from brain_research.application.context_compiler import parse_fast_expr
                from brain_research.domain.transformations import unwrap_outer_groups
                try:
                    core_expr = unwrap_outer_groups(parse_fast_expr(current.candidate.expression)).to_expr()
                except Exception:
                    core_expr = current.candidate.expression
                mf_expr = f"group_neutralize(group_rank(ts_decay_linear({core_expr}, 10), subindustry), subindustry)"
                val_mf = compiler.validate(mf_expr)
                if val_mf.valid and val_mf.normalized_expression != current.candidate.expression:
                    new_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
                    new_settings["universe"] = "TOP3000"
                    new_settings["decay"] = "4"
                    new_settings["neutralization"] = "SUBINDUSTRY"
                    new_settings["truncation"] = "0.05"
                    new_settings["pasteurization"] = "ON"
                    compiled_mf = compiler.compile(
                        candidate_id=safe_candidate_id(
                            base_id=current.candidate.candidate_id,
                            action="cr_mf",
                            extra="promising_mf_crossover",
                        ),
                        expression=val_mf.normalized_expression,
                        lineage=[
                            *current.candidate.lineage,
                            current.candidate.candidate_id,
                            "promising_mf_crossover",
                        ],
                        hypothesis_id=current.current_hypothesis.hypothesis_id,
                        version=current.candidate.version + 1,
                    )
                    compiled_mf = _bind_candidate_to_current_contract(current, compiled_mf) or compiled_mf
                    if compiled_mf is not None:
                        output = _with_event(
                            current,
                            "research_decision",
                            "DECISION_MADE",
                            decision=ExperimentDecision.CROSSOVER.value,
                            reason="PROMISING_ALPHA_MULTI_FACTOR_CROSSOVER",
                            original_candidate_id=current.candidate.candidate_id,
                            universe="TOP3000",
                            decay="4",
                            neutralization="SUBINDUSTRY",
                        )
                        output.update({
                            "research_decision": ExperimentDecision.CROSSOVER.value,
                            "candidate": compiled_mf.model_dump(mode="json"),
                            "candidate_id": compiled_mf.candidate_id,
                            "candidate_batch": [],
                            "candidate_queue": [
                                c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                                for c in current.candidate_queue
                            ],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "simulation_settings": new_settings,
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                            "consecutive_jump_failures": 0,
                        })
                        return output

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
                            "candidate_queue": [
                                c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                                for c in current.candidate_queue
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

    # 3. Dynamic experiment planning based on failure evidence & findings
    if current.current_hypothesis and len(completed_experiments) < max_exps:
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
                        "candidate_queue": [
                            c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                            for c in current.candidate_queue
                        ],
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
                policy=current.evaluation_policy,
            )
            if current.evaluation is not None and not current.evaluation.passed
            else current.reflection_feedback
        )
        field_replacements = _mutation_field_replacements(current)
        refl_dirs = list(current.reflection_directives or [])
        mutation_feedback_payload = _bounded_mutation_feedback_payload(
            reflection_feedback,
            current.diagnostic_culprits,
            refl_dirs,
            field_replacements,
        )
        forbidden_subtrees: list[str] = []
        if current.candidate and current.candidate.expression:
            forbidden_subtrees.append(current.candidate.expression)
            try:
                from brain_research.application.context_compiler import parse_fast_expr
                from brain_research.domain.transformations import unwrap_outer_groups
                core_expr = unwrap_outer_groups(parse_fast_expr(current.candidate.expression)).to_expr()
                if core_expr and core_expr not in forbidden_subtrees:
                    forbidden_subtrees.append(core_expr)
            except Exception:
                pass
        if current.experiments:
            for exp in current.experiments:
                if exp.expression and exp.metrics:
                    try:
                        sh = float(exp.metrics.get("sharpe", 0.0) or 0.0)
                        if sh <= 0.0 and exp.expression not in forbidden_subtrees:
                            forbidden_subtrees.append(exp.expression)
                    except Exception:
                        pass

        mutation_kwargs = {
            "rejection_reasons": reasons,
            "reflection_feedback": mutation_feedback_payload["reflection_feedback"] or None,
            "diagnostic_culprits": mutation_feedback_payload["diagnostic_culprits"],
            "reflection_directives": mutation_feedback_payload["reflection_directives"],
            "field_replacements": field_replacements,
            "hypothesis_card": current.hypothesis_card,
            "forbidden_unchanged_subtrees": forbidden_subtrees,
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
                policy=current.evaluation_policy,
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
            candidate_id=current.candidate.candidate_id if current.candidate else None,
            reflection_feedback=reflection_feedback,
            mutation_feedback=mutation_feedback_payload,
            generated_mutation_count=generated_mutation_count,
            rejected_mutation_count=len(rejected_mutations),
        )
        current = GraphStateModel.from_state(cast(GraphState, {**state, **output_empty}))

        # Escalation: Settings Mutation Fallback for near-pass / high PnL candidates when MUTATION_EMPTY occurs
        target_cand = current.candidate or current.parent_candidate
        eval_metrics_map = current.simulation.metrics if current.simulation else {}
        cand_pnl_val = float(eval_metrics_map.get("pnl", 0.0) or 0.0)
        eval_reasons = current.evaluation.rejection_reasons if current.evaluation else []
        failed_checks_list = [
            str(chk.get("name", "")).upper()
            for chk in (current.simulation.checks if current.simulation and current.simulation.checks else [])
            if chk.get("result") == "FAIL"
        ]
        has_conc_empty = any(
            term in str(r).upper()
            for r in (eval_reasons + failed_checks_list)
            for term in ("CONCENTRATED_WEIGHT", "WEIGHT_CONCENTRATION", "SUB_UNIVERSE")
        )
        cand_sharpe_val = float(eval_metrics_map.get("sharpe", 0.0) or 0.0)
        is_promising_sharpe_pnl = (cand_sharpe_val >= 1.25) or (cand_pnl_val > 200000.0 and (0.30 <= cand_sharpe_val <= 0.80))
        is_high_pnl_empty = (cand_sharpe_val >= 1.25) or cand_pnl_val > 200000.0 or has_conc_empty or is_promising_sharpe_pnl

        smut_count = sum(
            1
            for item in getattr(target_cand, "lineage", [])
            if isinstance(item, str) and ("settings_mutation" in item or "smut" in item)
        )
        can_try_settings_mut = smut_count < 1

        if target_cand is not None and is_high_pnl_empty and can_try_settings_mut:
            base_settings = dict(current.simulation_settings or DEFAULT_SIMULATION_SETTINGS)
            new_settings = dict(base_settings)
            new_settings["universe"] = "TOP3000"
            new_settings["decay"] = "4"
            new_settings["neutralization"] = "SUBINDUSTRY"
            new_settings["truncation"] = "0.05"
            new_settings["pasteurization"] = "ON"
            new_settings["nan_handling"] = "OFF"
            new_settings["nanHandling"] = "OFF"

            expr = target_cand.expression
            compiler = ExpressionCompiler(current.catalog or default_catalog())
            from brain_research.application.context_compiler import parse_fast_expr
            from brain_research.domain.transformations import (
                convert_subtractions_to_financial_ratios,
                normalize_financial_ratio_expression,
                remove_duplicate_outer_neutralization,
                transform_high_pnl_expression,
                unwrap_outer_groups,
                wrap_high_sharpe_expression,
            )
            try:
                core_expr = unwrap_outer_groups(parse_fast_expr(expr)).to_expr()
            except Exception:
                core_expr = expr

            ratio_expr = convert_subtractions_to_financial_ratios(core_expr, catalog=current.catalog or default_catalog())
            norm_ratio_expr = normalize_financial_ratio_expression(expr, catalog=current.catalog or default_catalog())

            settings_mut_candidates: list[str] = [
                norm_ratio_expr,
                f"ts_decay_linear(group_neutralize(group_rank({ratio_expr}, subindustry), subindustry), 4)",
                f"group_neutralize(group_rank({ratio_expr}, subindustry), subindustry)",
                wrap_high_sharpe_expression(expr, decay=4, group="subindustry", catalog=current.catalog or default_catalog()),
                wrap_high_sharpe_expression(expr, decay=8, group="subindustry", catalog=current.catalog or default_catalog()),
                wrap_high_sharpe_expression(expr, decay=10, group="subindustry", catalog=current.catalog or default_catalog()),
                wrap_high_sharpe_expression(expr, decay=15, group="subindustry", catalog=current.catalog or default_catalog()),
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 8)",
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 10)",
                f"ts_decay_linear(group_neutralize(group_rank({core_expr}, subindustry), subindustry), 15)",
            ]
            for w in (5, 8, 10, 15, 20):
                for smooth_op in ("ts_decay_linear", "ts_mean"):
                    for use_delta in (False, True):
                        trans = transform_high_pnl_expression(
                            expr,
                            window=w,
                            group="subindustry",
                            catalog=current.catalog or default_catalog(),
                            smooth_op=smooth_op,
                            use_delta=use_delta,
                            delta_window=5,
                        )
                        if trans and trans != target_cand.expression:
                            settings_mut_candidates.append(trans)
            settings_mut_candidates.extend([
                f"group_neutralize(group_rank(ts_decay_linear({core_expr}, 5), subindustry), subindustry)",
                f"group_neutralize(group_rank(ts_mean({core_expr}, 10), subindustry), subindustry)",
                f"group_neutralize(zscore(ts_decay_linear({core_expr}, 20)), subindustry)",
                f"group_neutralize(group_rank(ts_decay_linear({core_expr}, 10), subindustry), subindustry)",
                f"group_neutralize(ts_mean({core_expr}, 5), subindustry)",
            ])

            # Deduplication filter: exclude previously failed/submitted expressions or excluded motifs
            fallback_excluded_set: set[str] = set()

            def _add_to_fallback_excluded(item: Any) -> None:
                if not item or not isinstance(item, str):
                    return
                fallback_excluded_set.add(item)
                try:
                    val_e = compiler.validate(item)
                    if val_e.valid:
                        fallback_excluded_set.add(val_e.normalized_expression)
                except Exception:
                    pass

            if current.excluded_expressions:
                for e in current.excluded_expressions:
                    _add_to_fallback_excluded(e)

            submitted_recs = (
                state.get("submitted_records")
                if isinstance(state, dict)
                else getattr(current, "submitted_records", None)
            )
            if submitted_recs and isinstance(submitted_recs, list):
                for rec in submitted_recs:
                    sub_expr = getattr(rec, "expression", None) or (
                        rec.get("expression") if isinstance(rec, dict) else None
                    )
                    _add_to_fallback_excluded(sub_expr)

            sub_store = (
                state.get("submission_store")
                if isinstance(state, dict)
                else getattr(current, "submission_store", None)
            )
            if sub_store and hasattr(sub_store, "list_submitted"):
                try:
                    for rec in sub_store.list_submitted():
                        sub_expr = getattr(rec, "expression", None) or (
                            rec.get("expression") if isinstance(rec, dict) else None
                        )
                        _add_to_fallback_excluded(sub_expr)
                except Exception:
                    pass

            target_cand_val = compiler.validate(target_cand.expression)
            target_cand_norm = (
                target_cand_val.normalized_expression
                if target_cand_val.valid
                else target_cand.expression
            )

            for cand_expr in settings_mut_candidates:
                cand_clean = remove_duplicate_outer_neutralization(cand_expr, catalog=current.catalog or default_catalog())
                val_cand = compiler.validate(cand_clean)
                if (
                    val_cand.valid
                    and val_cand.normalized_expression != target_cand.expression
                    and val_cand.normalized_expression != target_cand_norm
                    and cand_clean not in fallback_excluded_set
                    and val_cand.normalized_expression not in fallback_excluded_set
                ):
                    expr = val_cand.normalized_expression
                    break

            val = compiler.validate(expr)
            if val.valid:
                compiled_smut = compiler.compile(
                    candidate_id=safe_candidate_id(
                        base_id=target_cand.candidate_id,
                        action="smut",
                        extra="settings_mutation",
                    ),
                    expression=val.normalized_expression,
                    lineage=[
                        *(getattr(target_cand, "lineage", []) or []),
                        target_cand.candidate_id,
                        "settings_mutation",
                    ],
                    hypothesis_id=target_cand.hypothesis_id
                    or (current.current_hypothesis.hypothesis_id if current.current_hypothesis else "hyp-1"),
                    version=getattr(target_cand, "version", 1) + 1,
                )
                smut_intents = list(getattr(target_cand, "field_intents", []) or [])
                if current.hypothesis_card and getattr(current.hypothesis_card, "required_intents", None):
                    smut_intents.extend(current.hypothesis_card.required_intents)
                if current.current_hypothesis and getattr(current.current_hypothesis, "target_intents", None):
                    smut_intents.extend(current.current_hypothesis.target_intents)
                if smut_intents:
                    compiled_smut = compiled_smut.model_copy(
                        update={"field_intents": list(dict.fromkeys((compiled_smut.field_intents or []) + smut_intents))}
                    )
                compiled_smut = _bind_candidate_to_current_contract(current, compiled_smut) or compiled_smut
                if compiled_smut is not None:
                    output = _with_event(
                        current,
                        "research_decision",
                        "DECISION_MADE",
                        decision=ExperimentDecision.MUTATE_CANDIDATE.value,
                        reason="SETTINGS_MUTATION_HIGH_PNL_FALLBACK",
                        original_candidate_id=target_cand.candidate_id,
                        universe="TOP3000",
                        decay=new_settings["decay"],
                        neutralization="SUBINDUSTRY",
                    )
                    output.update(
                        {
                            "research_decision": ExperimentDecision.MUTATE_CANDIDATE.value,
                            "candidate": compiled_smut.model_dump(mode="json"),
                            "candidate_id": compiled_smut.candidate_id,
                            "candidate_batch": [],
                            "candidate_queue": [
                                c.model_dump(mode="json") if hasattr(c, "model_dump") else cast(dict[str, Any], c)
                                for c in current.candidate_queue
                            ],
                            "simulation": cast(Any, None),
                            "evaluation": cast(Any, None),
                            "submission_request": cast(Any, None),
                            "simulation_settings": new_settings,
                            "next_candidate_queued": True,
                            "status": RunStatus.RUNNING.value,
                            "consecutive_jump_failures": 0,
                        }
                    )
                    return output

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
                "diagnostic_culprits": [],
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

    # 5.5 Fresh Research Fallback: if budget remains, trigger fresh research loop instead of premature exit
    consumed_exps = (
        current.research_budget.experiments_consumed
        if current.research_budget
        else len(current.experiments)
    )
    max_exps = (
        current.research_budget.max_total_experiments
        if current.research_budget
        else (current.policy.limits.max_iterations * 4 or 20)
    )
    iter_raw = str(current.iteration_id or "1").replace("iter-", "")
    iter_num = int(iter_raw) if iter_raw.isdigit() else 1
    max_iters = current.policy.limits.max_iterations or 10

    if consumed_exps < max_exps and iter_num <= max_iters:
        output = _with_event(
            current,
            "research_decision",
            "DECISION_MADE",
            decision=ExperimentDecision.NEW_HYPOTHESIS.value,
            reason="FRESH_RESEARCH_LOOP_FALLBACK",
            evidence_ids=[current.current_hypothesis.hypothesis_id if current.current_hypothesis else "hyp-fresh-fallback"],
        )
        output.update(
            {
                "research_decision": ExperimentDecision.NEW_HYPOTHESIS.value,
                "current_hypothesis": cast(Any, None),
                "hypothesis_card": cast(Any, None),
                "field_intent_map": cast(Any, None),
                "candidate": None,
                "candidate_id": None,
                "candidate_batch": [],
                "candidate_queue": [],
                "next_candidate_queued": False,
                "simulation": cast(Any, None),
                "evaluation": cast(Any, None),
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
        evidence_ids=[current.current_hypothesis.hypothesis_id if current.current_hypothesis else "hyp-abandon-fallback"],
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
    new_quarantined_fields: list[str] = []
    if is_quarantine_trigger_failure(eval_reasons, failed_checks_list) and current.candidate:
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
    if "quarantined_fields" in output and isinstance(output["quarantined_fields"], list):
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



research_decision_node = _research_decision

__all__ = [
    "_browser_submit",
    "_improve_or_queue",
    "_optimize_agent",
    "_promotion_agent",
    "_research_decision",
    "_research_decision_impl",
    "_robustness_agent",
    "_submit_preflight_full",
    "research_decision_node",
]
