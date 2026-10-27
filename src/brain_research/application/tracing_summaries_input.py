"""Tracing summaries input: _input_summary_load_policy, _input_summary_load_catalog, _input_summary_research_agent, _input_summary_research_manager and related definitions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from brain_research.domain.run_state import GraphState
from brain_research.application.tracing_summary_helpers import (
    _metric_set_summary,
    _safe_dict,
    _safe_get,
)

logger = logging.getLogger(__name__)


def _input_summary_load_policy(state: GraphState) -> dict[str, Any]:
    return {
        "status": state.get("status"),
        "iteration_id": state.get("iteration_id"),
    }


def _input_summary_load_catalog(state: GraphState) -> dict[str, Any]:
    sim_settings = _safe_dict(state, "simulation_settings")
    return {
        "status": state.get("status"),
        "universe": sim_settings.get("universe"),
    }


def _input_summary_research_agent(state: GraphState) -> dict[str, Any]:
    res = {
        "topic": state.get("research_topic")
        if isinstance(state, dict)
        else _safe_get(state, "research_topic"),
        "iteration_id": state.get("iteration_id")
        if isinstance(state, dict)
        else _safe_get(state, "iteration_id"),
    }
    run_id = (
        state.get("run_id") if isinstance(state, dict) else _safe_get(state, "run_id")
    )
    if run_id is not None:
        res["run_id"] = run_id
    return res


def _input_summary_research_manager(state: GraphState) -> dict[str, Any]:
    packet = _safe_dict(state, "research_packet")
    budget = _safe_dict(state, "research_budget")
    result = {
        "topic": state.get("research_topic"),
        "packet_id": packet.get("packet_id"),
        "findings_count": len(state.get("findings") or []),
        "hypotheses_count": len(state.get("hypotheses") or []),
        "experiments_count": len(state.get("experiments") or []),
        "experiments_consumed": budget.get("experiments_consumed"),
        "remaining_experiments": max(
            0,
            int(budget.get("max_total_experiments", 0) or 0)
            - int(budget.get("experiments_consumed", 0) or 0),
        )
        if budget
        else None,
    }
    return result


def _input_summary_hypothesis_agent(state: GraphState) -> dict[str, Any]:
    packet = _safe_dict(state, "research_packet")
    return {
        "packet_id": packet.get("packet_id"),
        "packet_hypothesis": packet.get("hypothesis"),
        "research_topic": state.get("research_topic"),
        "prior_hypotheses_count": len(state.get("hypotheses") or []),
        "card_hash": _safe_get(_safe_get(state, "hypothesis_card"), "card_hash"),
    }


def _input_summary_planner_agent(state: GraphState) -> dict[str, Any]:
    hyp = _safe_dict(state, "current_hypothesis") or _safe_dict(state, "hypothesis")
    hyp_raw = _safe_get(state, "current_hypothesis") or _safe_get(state, "hypothesis")
    experiments = (
        state.get("experiments")
        if isinstance(state, dict)
        else _safe_get(state, "experiments") or []
    )
    sim_settings = _safe_dict(state, "simulation_settings")
    plan = _safe_dict(state, "experiment_plan") or _safe_dict(state, "plan")
    planner_input: dict[str, Any] = {
        "hypothesis_id": hyp.get("hypothesis_id")
        or _safe_get(hyp_raw, "hypothesis_id"),
        "hypothesis_statement": hyp.get("statement") or _safe_get(hyp_raw, "statement"),
        "prior_experiments_count": len(experiments)
        if isinstance(experiments, list)
        else 0,
        "research_decision": state.get("research_decision")
        if isinstance(state, dict)
        else _safe_get(state, "research_decision"),
        "target_universe": state.get("target_universe")
        or sim_settings.get("universe")
        or plan.get("target_universe")
        or _safe_get(state, "target_universe"),
        "target_region": state.get("target_region")
        or sim_settings.get("region")
        or plan.get("target_region")
        or _safe_get(state, "target_region"),
    }
    return planner_input


def _input_summary_expression_agent(state: GraphState) -> dict[str, Any]:
    plan = _safe_dict(state, "experiment_plan") or _safe_dict(state, "plan")
    plan_raw = _safe_get(state, "experiment_plan") or _safe_get(state, "plan")
    hyp = _safe_dict(state, "current_hypothesis") or _safe_dict(state, "hypothesis")
    hyp_raw = _safe_get(state, "current_hypothesis") or _safe_get(state, "hypothesis")
    return {
        "plan_id": plan.get("plan_id") or _safe_get(plan_raw, "plan_id"),
        "experiment_type": plan.get("experiment_type")
        or _safe_get(plan_raw, "experiment_type"),
        "hypothesis_id": hyp.get("hypothesis_id")
        or _safe_get(hyp_raw, "hypothesis_id"),
    }


def _input_summary_static_validate(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    cand_batch = (
        state.get("candidate_batch")
        if isinstance(state, dict)
        else _safe_get(state, "candidate_batch") or []
    )
    res_sv: dict[str, Any] = {
        "candidate_id": cand.get("candidate_id"),
        "expression": cand.get("expression"),
        "batch_count": len(cand_batch)
        if isinstance(cand_batch, list) and cand_batch
        else (1 if cand.get("candidate_id") else 0),
    }
    if isinstance(cand_batch, list) and cand_batch:
        cand_ids = [
            getattr(c, "candidate_id", None)
            or (c.get("candidate_id") if isinstance(c, dict) else None)
            for c in cand_batch
            if getattr(c, "candidate_id", None)
            or (isinstance(c, dict) and c.get("candidate_id"))
        ]
        if cand_ids:
            res_sv["candidate_ids"] = cand_ids
    return res_sv


def _input_summary_dedupe(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    cand_batch = (
        state.get("candidate_batch")
        if isinstance(state, dict)
        else _safe_get(state, "candidate_batch") or []
    )
    res_dd: dict[str, Any] = {
        "candidate_id": cand.get("candidate_id"),
        "expression": cand.get("expression"),
        "fingerprint": cand.get("fingerprint"),
    }
    if isinstance(cand_batch, list) and cand_batch:
        res_dd["batch_count"] = len(cand_batch)
        cand_ids = [
            getattr(c, "candidate_id", None)
            or (c.get("candidate_id") if isinstance(c, dict) else None)
            for c in cand_batch
            if getattr(c, "candidate_id", None)
            or (isinstance(c, dict) and c.get("candidate_id"))
        ]
        if cand_ids:
            res_dd["candidate_ids"] = cand_ids
    return res_dd


def _input_summary_screening_simulate(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    return {
        "candidate_id": cand.get("candidate_id"),
        "expression": cand.get("expression"),
    }


def _input_summary_screening_evaluate(state: GraphState) -> dict[str, Any]:
    screening_sim = _safe_dict(state, "screening_simulation")
    return {
        "screening_status": screening_sim.get("status"),
        "candidate_id": _safe_get(_safe_get(state, "candidate"), "candidate_id"),
        "screening_metrics": screening_sim.get("metrics") or {},
    }


def _input_summary_browser_simulate(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    cand_batch_val = (
        state.get("candidate_batch")
        if isinstance(state, dict)
        else _safe_get(state, "candidate_batch") or []
    )
    res_sim: dict[str, Any] = {
        "candidate_id": cand.get("candidate_id"),
        "expression": cand.get("expression"),
        "simulation_settings": state.get("simulation_settings")
        if isinstance(state, dict)
        else _safe_get(state, "simulation_settings"),
    }
    if isinstance(cand_batch_val, list) and cand_batch_val:
        res_sim["batch_count"] = len(cand_batch_val)
        res_sim["candidate_ids"] = [
            getattr(c, "candidate_id", None)
            or (c.get("candidate_id") if isinstance(c, dict) else None)
            for c in cand_batch_val
        ]
    return res_sim


def _input_summary_evaluate(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    sim = _safe_dict(state, "simulation")
    sim_batch_val = (
        state.get("simulation_batch")
        if isinstance(state, dict)
        else _safe_get(state, "simulation_batch") or []
    )
    res_eval: dict[str, Any] = {
        "candidate_id": cand.get("candidate_id"),
        "expression": cand.get("expression"),
        "simulation_status": sim.get("status"),
        "sim_metrics": sim.get("metrics"),
        "simulation_metric_sets": _metric_set_summary(sim),
    }
    if isinstance(sim_batch_val, list) and sim_batch_val:
        res_eval["batch_count"] = len(sim_batch_val)
        res_eval["candidate_ids"] = [
            getattr(s, "candidate_id", None)
            or (s.get("candidate_id") if isinstance(s, dict) else None)
            for s in sim_batch_val
        ]
    return res_eval


def _input_summary_analyze(state: GraphState) -> dict[str, Any]:
    cur_exp = _safe_dict(state, "current_experiment")
    cand = _safe_dict(state, "candidate")
    cand_id = (
        cur_exp.get("candidate_id")
        or (_safe_dict(cur_exp, "candidate").get("candidate_id"))
        or cand.get("candidate_id")
    )
    eval_res = _safe_dict(cur_exp, "evaluation") or _safe_dict(state, "evaluation")
    scorecard = _safe_dict(eval_res, "scorecard")
    res_an: dict[str, Any] = {
        "candidate_id": cand_id,
        "passed": eval_res.get("passed"),
        "rejection_reasons": eval_res.get("rejection_reasons"),
        "scorecard": scorecard,
    }
    if cur_exp.get("experiment_id"):
        res_an["experiment_id"] = cur_exp.get("experiment_id")
    return res_an


def _input_summary_research_decision(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    eval_res = _safe_dict(state, "evaluation")
    sim = _safe_dict(state, "simulation")
    sim_metrics = _safe_dict(sim, "metrics") or _safe_dict(eval_res, "scorecard")
    findings = (
        state.get("findings")
        if isinstance(state, dict)
        else _safe_get(state, "findings") or []
    )
    experiments = (
        state.get("experiments")
        if isinstance(state, dict)
        else _safe_get(state, "experiments") or []
    )
    quarantined = (
        state.get("quarantined_fields")
        if isinstance(state, dict)
        else _safe_get(state, "quarantined_fields") or []
    )
    inp: dict[str, Any] = {
        "findings_count": len(findings) if isinstance(findings, list) else 0,
        "experiments_count": len(experiments) if isinstance(experiments, list) else 0,
    }
    if cand.get("candidate_id"):
        inp["candidate_id"] = cand.get("candidate_id")
    if cand.get("expression"):
        inp["expression"] = cand.get("expression")
    if eval_res.get("passed") is not None:
        inp["evaluation_passed"] = eval_res.get("passed")
    if sim_metrics:
        for k in ("sharpe", "fitness", "turnover", "pnl"):
            if sim_metrics.get(k) is not None:
                inp[k] = sim_metrics.get(k)
    if eval_res.get("rejection_reasons"):
        inp["rejection_reasons"] = eval_res.get("rejection_reasons")
    if quarantined:
        inp["quarantined_fields_count"] = len(quarantined)

    queue = (
        state.get("candidate_queue")
        if isinstance(state, dict)
        else _safe_get(state, "candidate_queue")
    )
    queue_len = (
        state.get("candidate_queue_length")
        if isinstance(state, dict)
        else _safe_get(state, "candidate_queue_length")
    )
    if queue_len is not None:
        inp["candidate_queue_length"] = queue_len
    elif isinstance(queue, list):
        inp["candidate_queue_length"] = len(queue)

    c_jump_fail = (
        state.get("consecutive_jump_failures")
        if isinstance(state, dict)
        else _safe_get(state, "consecutive_jump_failures")
    )
    if c_jump_fail is not None:
        inp["consecutive_jump_failures"] = c_jump_fail
    return inp


def _input_summary_submit_preflight(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    eval_res = _safe_dict(state, "evaluation")
    readiness = _safe_dict(state, "candidate_readiness")
    return {
        "candidate_id": cand.get("candidate_id"),
        "evaluation_passed": eval_res.get("passed"),
        "promotion_stage": _safe_get(_safe_get(state, "promotion_decision"), "stage"),
        "readiness": readiness.get("readiness"),
        "autonomous_submit_enabled": _safe_get(
            _safe_get(state, "policy"), "autonomous_submit_enabled"
        ),
    }


def _input_summary_browser_submit(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    return {
        "candidate_id": cand.get("candidate_id"),
        "submission_request": state.get("submission_request"),
        "alpha_id": _safe_get(_safe_get(state, "submission_request"), "alpha_id"),
    }


def _input_summary_persist_memory(state: GraphState) -> dict[str, Any]:
    cand = _safe_dict(state, "candidate")
    res_pm: dict[str, Any] = {
        "run_id": state.get("run_id"),
        "iteration_id": state.get("iteration_id"),
        "experiments_count": len(state.get("experiments") or []),
        "findings_count": len(state.get("findings") or []),
    }
    if state.get("status") is not None:
        res_pm["status"] = state.get("status")
    if state.get("research_decision") is not None:
        res_pm["decision"] = state.get("research_decision")
    if cand.get("candidate_id"):
        res_pm["candidate_id"] = cand.get("candidate_id")
    return res_pm


def _input_summary_improve_or_queue(state: GraphState) -> dict[str, Any]:
    candidate = _safe_dict(state, "candidate")
    return {
        "candidate_id": candidate.get("candidate_id"),
        "expression": candidate.get("expression"),
        "hypothesis_id": _safe_get(
            _safe_get(state, "current_hypothesis"), "hypothesis_id"
        ),
        "plan_id": _safe_get(_safe_get(state, "experiment_plan"), "plan_id"),
        "simulation_count": state.get("simulation_count", 0),
        "experiments_count": len(state.get("experiments") or []),
    }


_INPUT_SUMMARIZERS: dict[str, Callable[[GraphState], dict[str, Any]]] = {
    "load_policy": _input_summary_load_policy,
    "load_catalog": _input_summary_load_catalog,
    "research_agent": _input_summary_research_agent,
    "research_manager": _input_summary_research_manager,
    "hypothesis_agent": _input_summary_hypothesis_agent,
    "planner_agent": _input_summary_planner_agent,
    "expression_agent": _input_summary_expression_agent,
    "static_validate": _input_summary_static_validate,
    "dedupe": _input_summary_dedupe,
    "screening_simulate": _input_summary_screening_simulate,
    "screening_evaluate": _input_summary_screening_evaluate,
    "browser_simulate": _input_summary_browser_simulate,
    "platform_simulate": _input_summary_browser_simulate,
    "simulation_node": _input_summary_browser_simulate,
    "evaluate": _input_summary_evaluate,
    "analyze": _input_summary_analyze,
    "research_decision": _input_summary_research_decision,
    "submit_preflight": _input_summary_submit_preflight,
    "browser_submit": _input_summary_browser_submit,
    "persist_memory": _input_summary_persist_memory,
    "improve_or_queue": _input_summary_improve_or_queue,
    "optimize_agent": _input_summary_improve_or_queue,
    "promotion_agent": _input_summary_improve_or_queue,
    "reconcile": _input_summary_improve_or_queue,
    "robustness_agent": _input_summary_improve_or_queue,
}


def _extract_node_input_summary(name: str, state: GraphState) -> dict[str, Any]:
    """Safely extract node-specific input summary according to the telemetry matrix."""
    try:
        if not isinstance(state, dict):
            return {
                "status": _safe_get(state, "status"),
                "iteration_id": _safe_get(state, "iteration_id"),
            }

        summarizer = _INPUT_SUMMARIZERS.get(name)
        if summarizer is not None:
            return summarizer(state)
        return {
            "status": state.get("status"),
            "iteration_id": state.get("iteration_id"),
        }
    except Exception:
        return {
            "status": _safe_get(state, "status"),
            "iteration_id": _safe_get(state, "iteration_id"),
        }
