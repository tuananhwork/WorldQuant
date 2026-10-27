"""Telemetry summaries of node inputs/outputs for Langfuse traces.

Each node has a small summarizer registered in ``_INPUT_SUMMARIZERS`` /
``_OUTPUT_SUMMARIZERS``; the public ``_extract_node_*`` functions dispatch by node name
and never raise (a broken summary must not break the graph).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Callable

if TYPE_CHECKING:
    from brain_research.domain.run_state import GraphState
from brain_research.application.tracing_summaries_output_research import (
    _output_summary_data_cartographer_agent,
    _output_summary_dedupe,
    _output_summary_expression_agent,
    _output_summary_hypothesis_agent,
    _output_summary_load_catalog,
    _output_summary_load_policy,
    _output_summary_planner_agent,
    _output_summary_research_agent,
    _output_summary_research_manager,
    _output_summary_static_validate,
)
from brain_research.application.tracing_summaries_output_simulation import (
    _output_summary_browser_simulate,
    _output_summary_evaluate,
    _output_summary_screening_evaluate,
    _output_summary_screening_simulate,
)
from brain_research.application.tracing_summary_helpers import (
    _diagnostic_summary,
    _enum_value,
    _last_event_payload,
    _safe_dict,
    _safe_get,
)

logger = logging.getLogger(__name__)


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
