"""Tracing summaries output simulation: _output_summary_screening_simulate, _output_summary_screening_evaluate, _output_summary_simulation_polling, _output_summary_browser_simulate and related definitions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from brain_research.domain.run_state import GraphState
from brain_research.application.tracing_summary_helpers import (
    _enum_value,
    _last_event_payload,
    _metric_set_summary,
    _safe_dict,
    _safe_get,
)

logger = logging.getLogger(__name__)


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
