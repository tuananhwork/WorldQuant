"""Telemetry summaries of node inputs/outputs for Langfuse traces.

Each node has a small summarizer registered in ``_INPUT_SUMMARIZERS`` /
``_OUTPUT_SUMMARIZERS``; the public ``_extract_node_*`` functions dispatch by node name
and never raise (a broken summary must not break the graph).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from brain_research.graph.state import GraphState

logger = logging.getLogger(__name__)


def _safe_get(data: Any, key: str, default: Any = None) -> Any:
    if data is None:
        return default
    if isinstance(data, dict):
        val = data.get(key, default)
    elif hasattr(data, key):
        val = getattr(data, key, default)
    elif hasattr(data, "get"):
        val = data.get(key, default)
    else:
        return default
    return default if val is None else val


def _safe_dict(data: Any, key: str | None = None) -> dict[str, Any]:
    target = _safe_get(data, key) if key is not None else data
    if target is None:
        return {}
    if isinstance(target, dict):
        return target
    if hasattr(target, "model_dump"):
        try:
            dumped = target.model_dump(mode="json")
            if isinstance(dumped, dict):
                return dumped
        except Exception:
            logger.debug("Suppressed exception in _safe_dict()", exc_info=True)
            pass
    if hasattr(target, "__dict__"):
        return {k: v for k, v in target.__dict__.items() if not k.startswith("_")}
    return {}


def _enum_value(value: Any) -> Any:
    """Return a stable primitive for enum-like values in trace payloads."""
    return getattr(value, "value", value)


def _last_event_payload(state: GraphState) -> dict[str, Any]:
    """Read the latest bounded audit payload without assuming model types."""
    events = _safe_get(state, "audit_events", []) or []
    if not isinstance(events, list) or not events:
        return {}
    event = events[-1]
    payload = _safe_get(event, "payload", {})
    return payload if isinstance(payload, dict) else {}


def _metric_set_summary(simulation: dict[str, Any]) -> dict[str, Any]:
    """Summarize metric partitions while preserving their provenance semantics."""
    metric_sets = simulation.get("metric_sets") or {}
    if not isinstance(metric_sets, dict):
        metric_sets = {}
    return {
        "names": sorted(str(name) for name in metric_sets),
        "has_train": bool(metric_sets.get("train") or metric_sets.get("is")),
        "has_test": bool(metric_sets.get("test") or metric_sets.get("os")),
        "holdout_is_derived": bool(simulation.get("holdout_is_derived", False)),
    }


def _diagnostic_summary(report: dict[str, Any]) -> dict[str, Any] | None:
    """Keep diagnostic lineage useful without emitting the full report text."""
    if not report:
        return None
    subperiod = _safe_dict(report, "subperiod_performance")
    return {
        "candidate_id": report.get("candidate_id"),
        "fault_culprit": report.get("fault_culprit"),
        "fault_reason": report.get("fault_reason"),
        "root_cause_attribution": report.get("root_cause_attribution"),
        "stability_flag": report.get("stability_flag"),
        "actionable_prescription": report.get("actionable_prescription"),
        "sub_component_count": len(report.get("sub_components") or []),
        "component_attribution_count": len(report.get("component_attributions") or []),
        "subperiod": {
            "stability_flag": subperiod.get("stability_flag"),
            "decay_rate": subperiod.get("decay_rate"),
            "positive_years_ratio": subperiod.get("positive_years_ratio"),
        }
        if subperiod
        else None,
    }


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


def _output_summary_load_policy(result: GraphState, output: dict[str, Any]) -> None:
    output["policy_version"] = result.get("policy_version")


def _output_summary_load_catalog(result: GraphState, output: dict[str, Any]) -> None:
    catalog = _safe_dict(result, "catalog")
    fields = catalog.get("fields") or []
    operators = catalog.get("operators") or []
    output["catalog_version"] = catalog.get("catalog_version")
    output["field_count"] = len(fields) if isinstance(fields, list) else 0
    output["operator_count"] = len(operators) if isinstance(operators, list) else 0


def _output_summary_research_agent(result: GraphState, output: dict[str, Any]) -> None:
    rp_raw = _safe_get(result, "research_packet")
    packet = _safe_dict(result, "research_packet")
    sources = (
        packet.get("source_manifest") or _safe_get(rp_raw, "source_manifest") or []
    )
    source_urls = packet.get("source_urls") or _safe_get(rp_raw, "source_urls") or {}
    if isinstance(source_urls, dict) and source_urls:
        source_uris = list(source_urls.values())
    else:
        source_uris = sources if isinstance(sources, list) else []
    output["packet_id"] = packet.get("packet_id") or _safe_get(rp_raw, "packet_id")
    topic = (
        packet.get("topic")
        or _safe_get(rp_raw, "topic")
        or (
            result.get("research_topic")
            if isinstance(result, dict)
            else _safe_get(result, "research_topic")
        )
    )
    if topic is not None:
        output["topic"] = topic
    successful_sources = packet.get("successful_sources_count")
    if successful_sources is None:
        successful_sources = _safe_get(rp_raw, "successful_sources_count")
    output["source_count"] = (
        int(successful_sources)
        if isinstance(successful_sources, int)
        else len(source_uris)
    )
    requested_sources = packet.get("requested_sources_count")
    if requested_sources is None:
        requested_sources = _safe_get(rp_raw, "requested_sources_count")
    output["requested_source_count"] = requested_sources
    has_contract = packet.get("has_falsifiable_contract")
    if has_contract is None:
        has_contract = _safe_get(rp_raw, "has_falsifiable_contract")
    if has_contract is not None:
        output["has_falsifiable_contract"] = bool(has_contract)
    eq = packet.get("evidence_quality")
    if eq is None:
        eq = _safe_get(rp_raw, "evidence_quality")
    output["evidence_quality"] = (
        getattr(eq, "value", str(eq)) if eq is not None else None
    )
    output["fallback_reason"] = (
        packet.get("fallback_reason")
        if "fallback_reason" in packet
        else _safe_get(rp_raw, "fallback_reason")
    )
    output["source_uris"] = source_uris[:5]
    categories = (
        packet.get("target_categories")
        if "target_categories" in packet
        else _safe_get(rp_raw, "target_categories")
    )
    output["target_categories"] = categories[:5] if isinstance(categories, list) else []
    keywords = (
        packet.get("target_field_keywords")
        if "target_field_keywords" in packet
        else _safe_get(rp_raw, "target_field_keywords")
    )
    output["target_field_keywords"] = keywords[:8] if isinstance(keywords, list) else []
    descs = (
        packet.get("target_data_descriptions")
        if "target_data_descriptions" in packet
        else _safe_get(rp_raw, "target_data_descriptions")
    )
    output["target_data_descriptions"] = descs[:8] if isinstance(descs, list) else []
    claims = packet.get("claims") if "claims" in packet else _safe_get(rp_raw, "claims")
    output["claims_count"] = len(claims) if isinstance(claims, list) else 0
    output["sufficient_for_promotion"] = bool(
        packet.get("sufficient_for_promotion")
        if "sufficient_for_promotion" in packet
        else _safe_get(rp_raw, "sufficient_for_promotion", False)
    )


def _output_summary_data_cartographer_agent(
    result: GraphState, output: dict[str, Any]
) -> None:
    contract = _safe_dict(result, "allocation_contract")
    fields = (
        result.get("selected_prompt_fields") if isinstance(result, dict) else None
    ) or []
    cat_val = contract.get("category")
    output.update(
        {
            "category": cat_val,
            "opportunity_id": contract.get("opportunity_id"),
            "target_categories": contract.get("target_categories") or [],
            "selected_prompt_fields": fields if isinstance(fields, list) else [],
            "prompt_fields_count": len(fields) if isinstance(fields, list) else 0,
        }
    )


def _output_summary_research_manager(
    result: GraphState, output: dict[str, Any]
) -> None:
    alloc = _safe_dict(result, "research_allocation")
    budget = _safe_dict(result, "research_budget")
    cat_val = alloc.get("category")
    output.update(
        {
            "allocation_id": alloc.get("allocation_id"),
            "allocation_action": _enum_value(alloc.get("action")),
            "selected_hypothesis_id": alloc.get("selected_hypothesis_id"),
            "selected_branch_id": alloc.get("selected_branch_id"),
            "selected_opportunity_id": alloc.get("selected_opportunity_id"),
            "category": cat_val,
            "objective": alloc.get("objective"),
            "expected_information_gain": alloc.get("expected_information_gain"),
            "estimated_cost": alloc.get("estimated_cost"),
            "experiments_consumed": budget.get("experiments_consumed"),
            "remaining_experiments": max(
                0,
                int(budget.get("max_total_experiments", 0) or 0)
                - int(budget.get("experiments_consumed", 0) or 0),
            )
            if budget
            else None,
        }
    )


def _output_summary_hypothesis_agent(
    result: GraphState, output: dict[str, Any]
) -> None:
    hyp = _safe_dict(result, "current_hypothesis") or _safe_dict(result, "hypothesis")
    output["hypothesis_id"] = hyp.get("hypothesis_id")
    output["statement"] = hyp.get("statement")
    if hyp.get("status") is not None:
        output["hypothesis_status"] = hyp.get("status")
    if hyp.get("has_falsifiable_contract") is not None:
        output["contract_complete"] = hyp.get("has_falsifiable_contract")
    output["goal_id"] = hyp.get("goal_id")
    output["lineage_id"] = hyp.get("lineage_id")
    output["card_hash"] = _safe_get(
        _safe_get(result, "hypothesis_card"), "card_hash"
    ) or hyp.get("card_hash")
    output["transferability_status"] = _safe_get(
        _safe_get(result, "hypothesis_card"), "transferability_status"
    )
    output["target_categories"] = (hyp.get("target_categories") or [])[:16]
    output["target_field_keywords"] = (hyp.get("target_field_keywords") or [])[:32]
    output["target_data_descriptions"] = (hyp.get("target_data_descriptions") or [])[
        :16
    ]


def _output_summary_planner_agent(result: GraphState, output: dict[str, Any]) -> None:
    plan = _safe_dict(result, "experiment_plan") or _safe_dict(result, "plan")
    plan_raw = _safe_get(result, "experiment_plan") or _safe_get(result, "plan")
    sim_settings = _safe_dict(result, "simulation_settings") or _safe_dict(
        plan, "simulation_settings"
    )
    if not sim_settings:
        sim_settings = {
            "universe": plan.get("target_universe")
            or _safe_get(plan_raw, "target_universe")
            or result.get("target_universe"),
            "delay": plan.get("delay")
            or _safe_get(plan_raw, "delay")
            or result.get("delay"),
            "neutralization": plan.get("neutralization")
            or _safe_get(plan_raw, "neutralization")
            or result.get("neutralization"),
            "decay": plan.get("decay")
            or _safe_get(plan_raw, "decay")
            or result.get("decay"),
            "truncation": plan.get("truncation")
            or _safe_get(plan_raw, "truncation")
            or result.get("truncation"),
        }
    else:
        sim_settings = {
            "universe": sim_settings.get("universe"),
            "delay": sim_settings.get("delay"),
            "neutralization": sim_settings.get("neutralization"),
            "decay": sim_settings.get("decay"),
            "truncation": sim_settings.get("truncation"),
        }
    output["plan_id"] = plan.get("plan_id") or _safe_get(plan_raw, "plan_id")
    output["experiment_type"] = plan.get("experiment_type") or _safe_get(
        plan_raw, "experiment_type"
    )
    output["objective"] = plan.get("objective") or _safe_get(plan_raw, "objective")
    output["simulation_settings"] = sim_settings
    output["target_universe"] = (
        plan.get("target_universe")
        or sim_settings.get("universe")
        or result.get("target_universe")
        or _safe_get(plan_raw, "target_universe")
    )
    output["target_region"] = (
        plan.get("target_region")
        or sim_settings.get("region")
        or result.get("target_region")
        or _safe_get(plan_raw, "target_region")
    )
    output["hypothesis_id"] = plan.get("hypothesis_id") or _safe_get(
        plan_raw, "hypothesis_id"
    )
    output["parent_experiment_id"] = plan.get("parent_experiment_id") or _safe_get(
        plan_raw, "parent_experiment_id"
    )
    output["expected_information_gain"] = plan.get("expected_information_gain")
    output["expected_cost"] = plan.get("expected_cost")
    output["priority"] = plan.get("priority")
    output["required_intents"] = (plan.get("required_intents") or [])[:32]


def _output_summary_expression_tail(
    result: GraphState,
    output: dict[str, Any],
    cand: Any,
    cand_raw: Any,
    event_payload: Any,
    prompt_fields: Any,
) -> None:
    output["error_type"] = event_payload.get("error_type")
    output["error_message"] = event_payload.get("error_message")
    output["generated_candidate_count"] = event_payload.get("candidate_count")
    output["rejected_count"] = event_payload.get("rejected_count")
    output["prompt_model_version"] = result.get(
        "prompt_model_version"
    ) or event_payload.get("prompt_model_version")
    output["prompt_hash"] = result.get("prompt_hash") or event_payload.get(
        "prompt_hash"
    )
    output["selected_prompt_fields"] = (
        prompt_fields[:20] if isinstance(prompt_fields, list) else []
    )
    output["prompt_fields_count"] = (
        len(prompt_fields) if isinstance(prompt_fields, list) else 0
    )
    status_val = (
        cand.get("status") or _safe_get(cand_raw, "status") or output.get("status")
    )
    output["status"] = str(status_val) if status_val is not None else "COMPLETED"
    output["card_hash"] = cand.get("card_hash") or _safe_get(cand_raw, "card_hash")
    output["hypothesis_id"] = cand.get("hypothesis_id") or _safe_get(
        cand_raw, "hypothesis_id"
    )
    output["plan_id"] = cand.get("plan_id") or _safe_get(cand_raw, "plan_id")
    output["budget_usage"] = result.get("budget_usage") or {}
    output["field_gate_status"] = _safe_get(
        _safe_get(result, "field_intent_map"), "status"
    )
    output["expression_coverage"] = _safe_get(result, "expression_coverage")


def _output_summary_expression_agent(
    result: GraphState, output: dict[str, Any]
) -> None:
    cand = _safe_dict(result, "candidate")
    cand_raw = _safe_get(result, "candidate")
    batch = (
        result.get("candidate_batch")
        if isinstance(result, dict)
        else _safe_get(result, "candidate_batch") or []
    )
    prompt_fields = (
        (result.get("selected_prompt_fields") if isinstance(result, dict) else None)
        or cand.get("selected_prompt_fields")
        or _safe_get(cand_raw, "selected_prompt_fields")
        or []
    )
    event_payload = _last_event_payload(result)
    output["candidate_id"] = cand.get("candidate_id") or _safe_get(
        cand_raw, "candidate_id"
    )
    output["expression"] = cand.get("expression") or _safe_get(cand_raw, "expression")
    output["fingerprint"] = cand.get("fingerprint") or _safe_get(
        cand_raw, "fingerprint"
    )
    payload_cand_cnt = event_payload.get("candidate_count")
    output["batch_count"] = (
        len(batch)
        if isinstance(batch, list) and batch
        else (
            int(payload_cand_cnt)
            if isinstance(payload_cand_cnt, int)
            else (
                1 + len(result.get("candidate_queue", []))
                if cand.get("candidate_id")
                else 0
            )
        )
    )
    cand_ids = (
        [
            getattr(c, "candidate_id", None)
            or (c.get("candidate_id") if isinstance(c, dict) else None)
            for c in batch
            if getattr(c, "candidate_id", None)
            or (isinstance(c, dict) and c.get("candidate_id"))
        ]
        if isinstance(batch, list) and batch
        else (
            event_payload.get("candidate_ids")
            or ([cand.get("candidate_id")] if cand.get("candidate_id") else [])
        )
    )
    cand_exprs = (
        [
            getattr(c, "expression", None)
            or (c.get("expression") if isinstance(c, dict) else None)
            for c in batch
            if getattr(c, "expression", None)
            or (isinstance(c, dict) and c.get("expression"))
        ]
        if isinstance(batch, list) and batch
        else (
            event_payload.get("candidate_expressions")
            or ([cand.get("expression")] if cand.get("expression") else [])
        )
    )
    if cand_ids:
        output["candidate_ids"] = cand_ids
    if cand_exprs:
        output["candidate_expressions"] = cand_exprs
    # ADR-198: Omit duplicated 1.5 KB candidate_batch since candidate_ids and candidate_expressions already record batch items
    output["block_reason"] = event_payload.get("reason")
    output["error_code"] = event_payload.get("error_code")
    _output_summary_expression_tail(
        result, output, cand, cand_raw, event_payload, prompt_fields
    )


def _output_summary_static_validate(result: GraphState, output: dict[str, Any]) -> None:
    batch = result.get("candidate_batch") or []
    errors = result.get("errors") or []
    output["is_valid"] = not result.get("static_validation_failed")
    candidate = _safe_dict(result, "candidate")
    output["valid_count"] = (
        len(batch)
        if isinstance(batch, list) and batch
        else int(bool(candidate.get("expression") and output["is_valid"]))
    )
    output["errors"] = errors[:5] if isinstance(errors, list) else []
    candidate = _safe_dict(result, "candidate")
    output["candidate_id"] = candidate.get("candidate_id")
    output["normalized_expression"] = candidate.get("expression")
    output["validation_event"] = _last_event_payload(result).get("reason")


def _output_summary_dedupe(result: GraphState, output: dict[str, Any]) -> None:
    cand = _safe_dict(result, "candidate")
    status = cand.get("status")
    output["is_duplicate"] = status == "DUPLICATE"
    output["fingerprint"] = cand.get("fingerprint")
    output["candidate_status"] = status
    output["consecutive_duplicates"] = result.get("consecutive_duplicates")
    output["dedup_consecutive_failures"] = result.get("dedup_consecutive_failures")
    output["candidate_queue_length"] = len(result.get("candidate_queue") or [])


def _output_summary_screening_simulate(
    result: GraphState, output: dict[str, Any]
) -> None:
    screening_sim = _safe_dict(result, "screening_simulation")
    output["screening_status"] = screening_sim.get("status")
    output["screening_external_id"] = screening_sim.get("external_id")
    output["screening_metrics"] = screening_sim.get("metrics") or {}
    output["screening_error_code"] = screening_sim.get("error_code")


def _output_summary_screening_evaluate(
    result: GraphState, output: dict[str, Any]
) -> None:
    screening_eval = _safe_dict(result, "screening_evaluation")
    output["screening_passed"] = screening_eval.get("passed")
    output["screening_rejection_reasons"] = (
        screening_eval.get("rejection_reasons") or []
    )
    output["screening_scorecard"] = screening_eval.get("scorecard") or {}


def _output_summary_simulation_polling(
    result: GraphState,
    output: dict[str, Any],
    metrics_extraction_suspect: Any,
    metrics_summary: Any,
    sim: Any,
    sim_metrics: Any,
) -> None:
    poll_count = (
        sim.get("poll_count")
        or sim.get("polling_count")
        or _safe_get(result, "poll_count")
    )
    if poll_count is not None:
        output["poll_count"] = poll_count
    poll_duration = (
        sim.get("poll_duration_seconds")
        or sim.get("polling_duration_seconds")
        or sim.get("duration_seconds")
        or _safe_get(result, "poll_duration_seconds")
    )
    if poll_duration is not None:
        output["poll_duration_seconds"] = poll_duration
    http_status = (
        sim.get("http_status")
        or sim.get("response_code")
        or sim.get("status_code")
        or _safe_get(result, "http_status")
    )
    if http_status is not None:
        output["http_status"] = http_status
    if "execution_mode" in sim:
        output["execution_mode"] = sim.get("execution_mode")
    if "error_code" in sim:
        output["error_code"] = sim.get("error_code")
    if "activity_reason" in sim or "error_reason" in sim:
        output["error_reason"] = sim.get("activity_reason") or sim.get("error_reason")
    output["external_id"] = sim.get("external_id")
    output["alpha_id"] = sim.get("alpha_id")
    output["operation_key"] = sim.get("operation_key")
    output["metrics_source"] = _enum_value(sim.get("metrics_source"))
    output["provenance"] = _enum_value(sim.get("provenance"))
    output["fitness_mode"] = _enum_value(sim.get("fitness_mode"))
    output["metric_sets"] = _metric_set_summary(sim)
    output["train_dataset_id"] = sim.get("train_dataset_id")
    output["test_dataset_id"] = sim.get("test_dataset_id")
    output["activity_status"] = sim.get("activity_status")
    output["activity_reason"] = sim.get("activity_reason")
    output["quality_grade"] = sim.get("quality_grade")
    output["checks_count"] = len(sim.get("checks") or [])
    output["error_code"] = sim.get("error_code")
    # Keep the complete numeric payload available to consumers. The
    # compact summary remains for dashboards, while callers reading
    # ``output.metrics`` must not lose successful simulation data.
    output["metrics"] = dict(sim_metrics)
    output["metrics_summary"] = metrics_summary
    sim_batch = result.get("simulation_batch") or []
    if sim_batch:
        output["batch_count"] = len(sim_batch)
        output["batch_summary"] = [
            {
                "candidate_id": getattr(r, "candidate_id", None)
                or (r.get("candidate_id") if isinstance(r, dict) else None),
                "status": getattr(r, "status", None)
                or (r.get("status") if isinstance(r, dict) else None),
                "alpha_id": getattr(r, "alpha_id", None)
                or (r.get("alpha_id") if isinstance(r, dict) else None),
                "sharpe": (
                    getattr(r, "metrics", {})
                    or (r.get("metrics", {}) if isinstance(r, dict) else {})
                ).get("sharpe"),
                "fitness": (
                    getattr(r, "metrics", {})
                    or (r.get("metrics", {}) if isinstance(r, dict) else {})
                ).get("fitness"),
            }
            for r in sim_batch
        ]
    if "graph_status" in result:
        output["graph_status"] = result.get("graph_status")
    if metrics_extraction_suspect:
        output["metrics_extraction_suspect"] = metrics_extraction_suspect
        output["extraction_status"] = "SUSPECT"


def _output_summary_browser_simulate(
    result: GraphState, output: dict[str, Any]
) -> None:
    sim = _safe_dict(result, "simulation")
    sim_metrics = _safe_dict(sim, "metrics")
    drawdown_val = (
        sim_metrics.get("draw_down")
        if sim_metrics.get("draw_down") is not None
        else (
            sim_metrics.get("drawdown")
            if sim_metrics.get("drawdown") is not None
            else sim_metrics.get("drawDown")
        )
    )
    metrics_summary: dict[str, Any] = {
        "sharpe": sim_metrics.get("sharpe"),
        "fitness": sim_metrics.get("fitness"),
        "turnover": sim_metrics.get("turnover"),
        "returns": sim_metrics.get("returns"),
        "margin": sim_metrics.get("margin"),
        "draw_down": drawdown_val,
    }
    if sim_metrics.get("drawdown") is not None:
        metrics_summary["drawdown"] = drawdown_val
    numeric_metrics = [
        value for value in metrics_summary.values() if isinstance(value, (int, float))
    ]
    metrics_extraction_suspect = bool(
        sim.get("status") == "SUCCEEDED"
        and metrics_summary.get("fitness") is None
        and numeric_metrics
        and all(value == 0 for value in numeric_metrics)
    )
    output["status"] = result.get("status")
    output["simulation_status"] = sim.get("status")
    output["extraction_status"] = result.get("extraction_status") or (
        "COMPLETED" if sim.get("metrics") or sim.get("metric_sets") else "FAILED"
    )
    _output_summary_simulation_polling(
        result, output, metrics_extraction_suspect, metrics_summary, sim, sim_metrics
    )


def _output_summary_evaluation_batch(
    result: GraphState, output: dict[str, Any]
) -> None:
    batch_payload = _last_event_payload(result)
    batch_eval_count = batch_payload.get("batch_evaluated")
    passing_count = batch_payload.get("passing_count")
    if batch_eval_count is not None:
        output["batch_count"] = batch_eval_count
        output["passing_count"] = passing_count
    sim_batch = result.get("simulation_batch") or []
    if sim_batch and "batch_count" not in output:
        output["batch_count"] = len(sim_batch)
    if "batch_summary" in result and result.get("batch_summary"):
        output["batch_summary"] = result.get("batch_summary")
        output["batch_overview"] = result.get("batch_summary")
    elif "batch_overview" in result and result.get("batch_overview"):
        output["batch_overview"] = result.get("batch_overview")
        output["batch_summary"] = result.get("batch_overview")
    exps = result.get("experiments") or []
    if isinstance(exps, list) and exps and batch_eval_count and batch_eval_count > 1:
        batch_slice = exps[-batch_eval_count:]
        batch_list: list[dict[str, Any]] = []
        for e in batch_slice:
            cand_obj = (
                _safe_dict(e, "candidate")
                if isinstance(e, dict)
                else getattr(e, "candidate", None)
            )
            eval_obj = (
                _safe_dict(e, "evaluation")
                if isinstance(e, dict)
                else getattr(e, "evaluation", None)
            )
            met_obj = (
                _safe_dict(e, "metrics")
                if isinstance(e, dict)
                else getattr(e, "metrics", {}) or {}
            )
            rej_obj = _safe_get(e, "rejection_reasons") or []
            batch_list.append(
                {
                    "candidate_id": _safe_get(cand_obj, "candidate_id")
                    or _safe_get(e, "candidate_id"),
                    "passed": _safe_get(eval_obj, "passed"),
                    "sharpe": met_obj.get("sharpe")
                    if isinstance(met_obj, dict)
                    else None,
                    "fitness": met_obj.get("fitness")
                    if isinstance(met_obj, dict)
                    else None,
                    "turnover": met_obj.get("turnover")
                    if isinstance(met_obj, dict)
                    else None,
                    "rejection_reasons": rej_obj if isinstance(rej_obj, list) else [],
                }
            )
        output["batch_summary"] = batch_list


def _output_summary_evaluation_risk(
    result: GraphState,
    output: dict[str, Any],
    eval_raw: Any,
    eval_res: Any,
    risk_summary: Any,
    scorecard: Any,
    sim: Any,
) -> None:
    output["portfolio_correlation"] = (
        scorecard.get("portfolio_correlation")
        if scorecard.get("portfolio_correlation") is not None
        else scorecard.get("max_absolute_correlation")
    )
    output["self_correlation"] = (
        scorecard.get("self_correlation")
        if scorecard.get("self_correlation") is not None
        else eval_res.get("self_correlation")
    )
    output["risk_summary"] = risk_summary
    output["metrics_source"] = _enum_value(eval_res.get("metrics_source"))
    output["provenance"] = _enum_value(eval_res.get("provenance"))
    output["fitness_mode"] = _enum_value(eval_res.get("fitness_mode"))
    output["metric_sets"] = _metric_set_summary(sim)
    output["train_dataset_id"] = eval_res.get("train_dataset_id")
    output["test_dataset_id"] = eval_res.get("test_dataset_id")
    output["evaluation_status"] = _enum_value(eval_res.get("status"))
    output["risk_has_risk"] = risk_summary.get("has_risk")
    output["sub_universe_sharpe"] = risk_summary.get("sub_universe_sharpe")
    output["weight_concentration"] = risk_summary.get("weight_concentration")
    output["checks"] = sim.get("checks") or result.get("checks") or []
    output["rejection_reasons"] = (
        eval_res.get("rejection_reasons")
        if "rejection_reasons" in eval_res
        else _safe_get(eval_raw, "rejection_reasons")
    )
    _output_summary_evaluation_batch(result, output)


def _output_summary_evaluate(result: GraphState, output: dict[str, Any]) -> None:
    eval_res = _safe_dict(result, "evaluation")
    eval_raw = _safe_get(result, "evaluation")
    scorecard = _safe_dict(eval_res, "scorecard") or _safe_dict(result, "scorecard")
    sim = _safe_dict(result, "simulation")
    sim_raw = _safe_get(result, "simulation")
    sim_metrics = _safe_dict(sim, "metrics") or _safe_dict(sim_raw, "metrics")

    passed = (
        eval_res.get("passed")
        if "passed" in eval_res
        else _safe_get(eval_raw, "passed")
    )
    verdict = "PASSED" if passed is True else ("REJECTED" if passed is False else None)
    output["passed"] = passed
    output["verdict"] = verdict
    output["sharpe"] = (
        scorecard.get("sharpe") if "sharpe" in scorecard else sim_metrics.get("sharpe")
    )
    output["fitness"] = (
        scorecard.get("fitness")
        if "fitness" in scorecard
        else sim_metrics.get("fitness")
    )
    output["turnover"] = (
        scorecard.get("turnover")
        if "turnover" in scorecard
        else sim_metrics.get("turnover")
    )
    output["returns"] = (
        scorecard.get("returns")
        if scorecard.get("returns") is not None
        else sim_metrics.get("returns")
    )
    output["pnl"] = (
        scorecard.get("pnl")
        if scorecard.get("pnl") is not None
        else sim_metrics.get("pnl")
    )
    output["composite_score"] = result.get("best_composite_score") or result.get(
        "composite_score"
    )
    output["candidate_id"] = (
        result.get("candidate_id")
        or eval_res.get("candidate_id")
        or _safe_dict(result, "candidate").get("candidate_id")
    )

    max_dd = (
        scorecard.get("max_drawdown")
        if scorecard.get("max_drawdown") is not None
        else (
            scorecard.get("draw_down")
            if scorecard.get("draw_down") is not None
            else (
                scorecard.get("drawdown")
                if scorecard.get("drawdown") is not None
                else (
                    sim_metrics.get("max_drawdown")
                    if sim_metrics.get("max_drawdown") is not None
                    else (
                        sim_metrics.get("draw_down")
                        if sim_metrics.get("draw_down") is not None
                        else sim_metrics.get("drawdown")
                    )
                )
            )
        )
    )
    margin = (
        scorecard.get("margin")
        if scorecard.get("margin") is not None
        else sim_metrics.get("margin")
    )
    output["max_drawdown"] = max_dd
    output["margin"] = margin
    risk_summary = _safe_dict(eval_res, "risk_summary")
    _output_summary_evaluation_risk(
        result, output, eval_raw, eval_res, risk_summary, scorecard, sim
    )


def _output_summary_analysis_diagnostics(
    result: GraphState,
    output: dict[str, Any],
    diagnostic_report: Any,
    eval_raw: Any,
    eval_res: Any,
    findings: Any,
) -> None:
    output["diagnostic_summary"] = _diagnostic_summary(diagnostic_report)

    fail_cat = (
        eval_res.get("failure_category")
        or _safe_get(eval_raw, "failure_category")
        or (
            result.get("failure_category")
            if isinstance(result, dict)
            else _safe_get(result, "failure_category")
        )
    )
    rejs = (
        eval_res.get("rejection_reasons")
        or (result.get("rejection_reasons") if isinstance(result, dict) else None)
        or []
    )
    if fail_cat and "(" not in str(fail_cat):
        output["failure_category"] = str(fail_cat)
    elif rejs:
        output["failure_category"] = str(rejs[0])
    elif diagnostic_report and diagnostic_report.get("root_cause_attribution"):
        output["failure_category"] = str(diagnostic_report["root_cause_attribution"])
    else:
        output["failure_category"] = "UNSPECIFIED_FAILURE"

    diag_sev = (
        eval_res.get("diagnostic_severity")
        or _safe_get(eval_raw, "diagnostic_severity")
        or (
            result.get("diagnostic_severity")
            if isinstance(result, dict)
            else _safe_get(result, "diagnostic_severity")
        )
    )
    if diag_sev is not None:
        output["diagnostic_severity"] = diag_sev
    elif diagnostic_report.get("stability_flag") is not None:
        output["diagnostic_severity"] = diagnostic_report.get("stability_flag")

    output["remediation_variants"] = eval_res.get("remediation_variants", [])
    output["findings_count"] = len(findings) if isinstance(findings, list) else 0
    output["failure_context"] = _safe_dict(result, "failure_context") or None
    output["reflection_directives_count"] = len(
        result.get("reflection_directives") or []
    )
    output["diagnostic_culprits"] = (result.get("diagnostic_culprits") or [])[:16]


def _output_summary_analyze(result: GraphState, output: dict[str, Any]) -> None:
    cand = _safe_dict(result, "candidate")
    cand_raw = _safe_get(result, "candidate")
    eval_res = _safe_dict(result, "evaluation")
    eval_raw = _safe_get(result, "evaluation")
    scorecard = _safe_dict(eval_res, "scorecard") or _safe_dict(result, "scorecard")
    diagnostic_report = _safe_dict(result, "diagnostic_report")
    findings = (
        result.get("findings")
        if isinstance(result, dict)
        else _safe_get(result, "findings") or []
    )
    cur_exp = _safe_dict(result, "current_experiment")
    target_exp_id = (
        diagnostic_report.get("experiment_id")
        or _last_event_payload(result).get("experiment_id")
        or cur_exp.get("experiment_id")
    )
    target_cand_id = (
        diagnostic_report.get("candidate_id")
        or cand.get("candidate_id")
        or _safe_get(cand_raw, "candidate_id")
        or cur_exp.get("candidate_id")
        or (_safe_dict(cur_exp, "candidate").get("candidate_id"))
        or eval_res.get("candidate_id")
        or _safe_get(eval_raw, "candidate_id")
    )

    output["candidate_id"] = target_cand_id
    if target_exp_id:
        output["experiment_id"] = target_exp_id
    output["passed"] = (
        eval_res.get("passed")
        if "passed" in eval_res
        else (
            _safe_get(eval_raw, "passed")
            if _safe_get(eval_raw, "passed") is not None
            else (
                result.get("passed")
                if isinstance(result, dict)
                else _safe_get(result, "passed")
            )
        )
    )
    output["rejection_reasons"] = (
        eval_res.get("rejection_reasons")
        if "rejection_reasons" in eval_res
        else (
            _safe_get(eval_raw, "rejection_reasons")
            if _safe_get(eval_raw, "rejection_reasons") is not None
            else (
                result.get("rejection_reasons")
                if isinstance(result, dict)
                else _safe_get(result, "rejection_reasons")
            )
        )
    )
    output["scorecard"] = scorecard if scorecard else None
    # ADR-198: Prune oversized diagnostic_report in trace output to lean summary
    if diagnostic_report:
        output["diagnostic_report"] = {
            "stability_flag": diagnostic_report.get("stability_flag"),
            "root_cause_attribution": diagnostic_report.get("root_cause_attribution"),
            "fault_culprit": str(diagnostic_report.get("fault_culprit") or "")[:80],
        }
    _output_summary_analysis_diagnostics(
        result, output, diagnostic_report, eval_raw, eval_res, findings
    )


def _output_summary_research_decision(
    result: GraphState, output: dict[str, Any]
) -> None:
    decision = (
        (result.get("research_decision") if isinstance(result, dict) else None)
        or _safe_get(result, "research_decision")
        or (result.get("decision") if isinstance(result, dict) else None)
        or _safe_get(result, "decision")
    )
    reason = (
        (result.get("research_decision_reason") if isinstance(result, dict) else None)
        or _safe_get(result, "research_decision_reason")
        or (result.get("reason") if isinstance(result, dict) else None)
        or _safe_get(result, "reason")
    )
    plan = _safe_dict(result, "experiment_plan") or _safe_dict(result, "plan")
    plan_raw = _safe_get(result, "experiment_plan") or _safe_get(result, "plan")
    plan_id = (
        (result.get("plan_id") if isinstance(result, dict) else None)
        or _safe_get(result, "plan_id")
        or plan.get("plan_id")
        or _safe_get(plan_raw, "plan_id")
    )
    queue = (
        result.get("candidate_queue")
        if isinstance(result, dict)
        else _safe_get(result, "candidate_queue")
    )
    queue_len = (
        result.get("candidate_queue_length")
        if isinstance(result, dict)
        else _safe_get(result, "candidate_queue_length")
    )
    if queue_len is None and isinstance(queue, list):
        queue_len = len(queue)
    cand = _safe_dict(result, "candidate")
    q_fields = (
        result.get("quarantined_fields")
        if isinstance(result, dict)
        else _safe_get(result, "quarantined_fields")
    )

    output["research_decision"] = decision
    output["decision"] = decision
    output["reason"] = reason
    output["plan_id"] = plan_id
    if cand.get("candidate_id"):
        output["candidate_id"] = cand.get("candidate_id")
    if cand.get("expression"):
        output["expression"] = cand.get("expression")
    if result.get("next_candidate_queued") is not None:
        output["next_candidate_queued"] = result.get("next_candidate_queued")
    output["candidate_queue_length"] = queue_len
    output["consecutive_jump_failures"] = result.get("consecutive_jump_failures")
    output["allocation_action"] = _safe_get(
        _safe_get(result, "research_allocation"), "action"
    )
    output["experiment_type"] = _safe_get(
        _safe_get(result, "experiment_plan"), "experiment_type"
    )
    if q_fields:
        output["quarantined_fields"] = q_fields[:16]
    output["terminal_summary"] = result.get("terminal_summary")


def _output_summary_submit_preflight(
    result: GraphState, output: dict[str, Any]
) -> None:
    sub_req = _safe_dict(result, "submission_request")
    output["preflight_passed"] = sub_req.get("passed")
    output["operation_key"] = sub_req.get("operation_key")
    output["alpha_id"] = sub_req.get("alpha_id")
    output["evidence_ref_count"] = len(sub_req.get("evidence_refs") or [])
    output["block_reason"] = _last_event_payload(result).get("reason")


def _output_summary_browser_submit(result: GraphState, output: dict[str, Any]) -> None:
    sub = _safe_dict(result, "submission")
    checks = sub.get("checks") or []
    failed_checks = [
        check.get("name", "UNKNOWN")
        for check in checks
        if isinstance(check, dict)
        and str(check.get("result", check.get("status", ""))).upper()
        in {"FAIL", "FAILED"}
    ]
    pending_checks = [
        check.get("name", "UNKNOWN")
        for check in checks
        if isinstance(check, dict)
        and str(check.get("result", check.get("status", ""))).upper() == "PENDING"
    ]
    output["submission_status"] = sub.get("status")
    output["alpha_id"] = sub.get("alpha_id")
    output["operation_key"] = sub.get("operation_key")
    output["external_id"] = sub.get("external_id")
    output["stage"] = sub.get("stage")
    output["date_submitted"] = sub.get("date_submitted")
    output["checks_count"] = len(checks)
    output["failed_checks"] = failed_checks[:16]
    output["pending_checks"] = pending_checks[:16]
    output["self_correlation"] = sub.get("self_correlation")
    output["sharpe"] = sub.get("sharpe")
    output["fitness"] = sub.get("fitness")
    output["turnover"] = sub.get("turnover")
    output["returns"] = sub.get("returns")
    output["evidence_ref_count"] = len(sub.get("evidence_refs") or [])
    output["error_code"] = _safe_get(
        _safe_get(result, "last_external_operation"), "status"
    )


def _output_summary_persist_memory(result: GraphState, output: dict[str, Any]) -> None:
    output["persisted"] = True
    if result.get("status") is not None:
        output["status"] = str(result.get("status"))
    output["persisted_experiment_count"] = len(result.get("experiments") or [])
    output["persisted_finding_count"] = len(result.get("findings") or [])
    if result.get("next_candidate_queued") is not None:
        output["next_candidate_queued"] = result.get("next_candidate_queued")


def _output_summary_optimize_agent(result: GraphState, output: dict[str, Any]) -> None:
    report = _safe_dict(result, "optimization_report")
    output.update(
        {
            "improved": report.get("improved"),
            "iterations_run": report.get("iterations_run"),
            "initial_score": report.get("initial_score"),
            "best_score": report.get("best_score"),
            "initial_metrics": report.get("initial_metrics") or {},
            "best_metrics": report.get("best_metrics") or {},
            "history_count": len(report.get("history") or []),
            "candidate_id": _safe_get(_safe_get(result, "candidate"), "candidate_id"),
        }
    )


def _output_summary_robustness_agent(
    result: GraphState, output: dict[str, Any]
) -> None:
    report = _safe_dict(result, "robustness_report")
    output.update(
        {
            "candidate_id": report.get("candidate_id"),
            "status": _enum_value(report.get("status")) or output.get("status"),
            "test_type": _enum_value(report.get("test_type")),
            "passed": report.get("passed"),
            "configurations_tested": report.get("configurations_tested"),
            "passed_count": report.get("passed_count"),
            "failed_count": report.get("failed_count"),
            "pass_rate": report.get("pass_rate"),
            "deflated_sharpe_ratio": report.get("deflated_sharpe_ratio"),
            "parameter_cliff_detected": report.get("parameter_cliff_detected"),
            "confidence": report.get("confidence"),
            "failure_patterns": (report.get("failure_patterns") or [])[:16],
            "early_stopped": bool(
                _safe_dict(report, "details").get("early_stopped", False)
            ),
        }
    )


def _output_summary_promotion_agent(result: GraphState, output: dict[str, Any]) -> None:
    promotion = _safe_dict(result, "promotion_decision")
    portfolio = _safe_dict(result, "portfolio_assessment")
    readiness = _safe_dict(result, "candidate_readiness")
    output.update(
        {
            "stage": _enum_value(promotion.get("stage")),
            "promoted": promotion.get("promoted"),
            "passed_gates": (promotion.get("passed_gates") or [])[:16],
            "rejection_reasons": (promotion.get("rejection_reasons") or [])[:16],
            "promotion_confidence": promotion.get("confidence"),
            "portfolio_ready": portfolio.get("is_portfolio_ready"),
            "max_absolute_correlation": portfolio.get("max_absolute_correlation"),
            "marginal_sharpe_gain": portfolio.get("marginal_sharpe_gain"),
            "readiness": _enum_value(readiness.get("readiness")),
            "eligible_for_submit": readiness.get("eligible_for_submit"),
            "readiness_reasons": (readiness.get("reasons") or [])[:16],
        }
    )


def _output_summary_reconcile(result: GraphState, output: dict[str, Any]) -> None:
    sim = _safe_dict(result, "simulation")
    sub = _safe_dict(result, "submission")
    output.update(
        {
            "simulation_status": _enum_value(sim.get("status")),
            "simulation_external_id": sim.get("external_id"),
            "submission_status": _enum_value(sub.get("status")),
            "submission_external_id": sub.get("external_id"),
            "last_external_operation": _safe_dict(result, "last_external_operation")
            or None,
        }
    )


_OUTPUT_SUMMARIZERS: dict[str, Callable[[GraphState, dict[str, Any]], None]] = {
    "load_policy": _output_summary_load_policy,
    "load_catalog": _output_summary_load_catalog,
    "research_agent": _output_summary_research_agent,
    "data_cartographer_agent": _output_summary_data_cartographer_agent,
    "research_manager": _output_summary_research_manager,
    "hypothesis_agent": _output_summary_hypothesis_agent,
    "planner_agent": _output_summary_planner_agent,
    "expression_agent": _output_summary_expression_agent,
    "static_validate": _output_summary_static_validate,
    "dedupe": _output_summary_dedupe,
    "screening_simulate": _output_summary_screening_simulate,
    "screening_evaluate": _output_summary_screening_evaluate,
    "browser_simulate": _output_summary_browser_simulate,
    "platform_simulate": _output_summary_browser_simulate,
    "simulation_node": _output_summary_browser_simulate,
    "evaluate": _output_summary_evaluate,
    "analyze": _output_summary_analyze,
    "research_decision": _output_summary_research_decision,
    "submit_preflight": _output_summary_submit_preflight,
    "browser_submit": _output_summary_browser_submit,
    "persist_memory": _output_summary_persist_memory,
    "optimize_agent": _output_summary_optimize_agent,
    "robustness_agent": _output_summary_robustness_agent,
    "promotion_agent": _output_summary_promotion_agent,
    "reconcile": _output_summary_reconcile,
}


def _extract_node_output_summary(name: str, result: GraphState) -> dict[str, Any]:
    """Safely extract node-specific output summary according to the telemetry matrix."""
    try:
        if not isinstance(result, dict):
            status = _safe_get(result, "status")
            return {"status": str(status) if status is not None else "COMPLETED"}

        output: dict[str, Any] = {}
        if not result:
            output["status"] = None
        elif result.get("status") is not None:
            output["status"] = str(result.get("status"))
        else:
            output["status"] = "COMPLETED"

        summarizer = _OUTPUT_SUMMARIZERS.get(name)
        if summarizer is not None:
            summarizer(result, output)

        return output
    except Exception:
        fallback_status = _safe_get(result, "status")
        return {
            "status": str(fallback_status)
            if fallback_status is not None
            else "COMPLETED"
        }


def _extract_node_trace_metadata(name: str, state: GraphState) -> dict[str, Any]:
    """Attach stable run/iteration lineage without duplicating full state payloads."""
    if not isinstance(state, dict):
        return {"node": name}
    metadata: dict[str, Any] = {"node": name}
    for key in ("run_id", "iteration_id"):
        if state.get(key) is not None:
            metadata[key] = state[key]
    context = state.get("trace_context")
    if isinstance(context, dict):
        if context.get("hypothesis_id") is not None:
            metadata["hypothesis_id"] = context["hypothesis_id"]
        if context.get("card_hash") is not None:
            metadata["card_hash"] = context["card_hash"]
    hypothesis = _safe_dict(state, "current_hypothesis") or _safe_dict(
        state, "hypothesis"
    )
    card = _safe_dict(state, "hypothesis_card")
    if hypothesis.get("hypothesis_id") is not None:
        metadata.setdefault("hypothesis_id", hypothesis["hypothesis_id"])
    card_hash = card.get("card_hash") or hypothesis.get("card_hash")
    if card_hash is not None:
        metadata.setdefault("card_hash", card_hash)
    cand = _safe_dict(state, "candidate")
    cid = state.get("candidate_id") or cand.get("candidate_id")
    if cid is not None:
        metadata["candidate_id"] = cid
    plan = _safe_dict(state, "experiment_plan") or _safe_dict(state, "plan")
    if plan.get("plan_id"):
        metadata["plan_id"] = plan.get("plan_id")
    topic = state.get("research_topic")
    if topic:
        metadata["topic"] = topic
    # ADR-204: Tag inner graph cycle lineage so long iterative runs are distinguishable
    exp_count = len(state.get("experiments") or [])
    metadata["experiment_cycle"] = exp_count
    metadata["cycle_id"] = f"{state.get('iteration_id', 'iter')}:cycle-{exp_count}"
    return metadata
