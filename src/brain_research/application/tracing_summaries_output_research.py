"""Tracing summaries output research: _output_summary_load_policy, _output_summary_load_catalog, _output_summary_research_agent, _output_summary_data_cartographer_agent and related definitions."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from brain_research.domain.run_state import GraphState
from brain_research.application.tracing_summary_helpers import (
    _enum_value,
    _last_event_payload,
    _safe_dict,
    _safe_get,
)

logger = logging.getLogger(__name__)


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
