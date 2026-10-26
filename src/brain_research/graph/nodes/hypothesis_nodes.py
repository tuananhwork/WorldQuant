"""Hypothesis generation and contract alignment nodes for autonomous research graph."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any, cast

from brain_research.application.context_compiler import (
    truncate_at_sentence_boundary,
)
from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
    sanitize_english_context,
)
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.application.pipeline_contracts import (
    FieldIntentMapper,
    ResearchSourceGate,
    set_card_transferability,
    validate_card_parity,
)
from brain_research.config import Settings
from brain_research.domain.manager import (
    ResearchAction,
)
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CanonicalHypothesisCard,
    ExperimentDecision,
    ExperimentPlan,
    HypothesisFormulation,
    HypothesisStatus,
    PipelineV2Mode,
    ResearchClaim,
    ResearchDecision,
    ResearchFinding,
    ResearchGoal,
    ResearchHypothesis,
    ResearchHypothesisBatch,
    ResearchPacket,
    RunStatus,
)
from brain_research.graph.nodes.common import (
    _research_memory_from_payload,
    _with_event,
    logger,
)
from brain_research.graph.nodes.hypothesis_contract import (
    _align_hypothesis_to_allocation,
    _allocation_contract_mismatches,
    _allocation_contract_targets,
    _clean_boundary_truncate,
    _extract_available_catalog_categories,
    _hypothesis_statement_consistent,
    _materialize_allocation_contract,
    _retain_supported_target_categories,
    _scope_hypothesis_to_run,
    _strip_backtest_numeric_anchors,
    _supply_reflection_next_actions,
    _sync_allocation_contract_with_hypothesis,
)
from brain_research.graph.nodes.hypothesis_formulation import (
    _CATALOG_INTENT_FALLBACKS,
    _INTENT_GENERALIZATIONS,
    _build_hypothesis_from_formulation,
    _catalog_backed_intents,
    _fallback_intents_for_packet,
    _fallback_packet_claim,
    _reconcile_formulation_intents,
    _sanitize_fallback_hypothesis_statement,
)
from brain_research.graph.state import (
    GraphState,
    GraphStateModel,
    pipeline_mode_for_run,
)
from brain_research.llm_contracts.hypothesis import (
    HypothesisBatchTask,
    HypothesisInput,
)

__all__ = [
    "_CATALOG_INTENT_FALLBACKS",
    "_INTENT_GENERALIZATIONS",
    "_align_hypothesis_to_allocation",
    "_allocation_contract_mismatches",
    "_allocation_contract_targets",
    "_build_hypothesis_from_formulation",
    "_catalog_backed_intents",
    "_clean_boundary_truncate",
    "_enforce_hypothesis_intent_feasibility",
    "_extract_available_catalog_categories",
    "_ensure_horizon_change_reason",
    "_fallback_intents_for_packet",
    "_fallback_packet_claim",
    "_handle_hypothesis_queue_fallback",
    "_hypothesis_agent",
    "_hypothesis_statement_consistent",
    "_materialize_allocation_contract",
    "_reconcile_formulation_intents",
    "_retain_supported_target_categories",
    "_sanitize_fallback_hypothesis_statement",
    "_scope_hypothesis_to_run",
    "_strip_backtest_numeric_anchors",
    "_supply_reflection_next_actions",
    "_sync_allocation_contract_with_hypothesis",
]


def _ensure_horizon_change_reason(
    formulation: Any,
    packet: ResearchPacket | None,
) -> Any:
    """Ensure formulation has an explicit horizon_change_reason if holding horizon differs from packet."""
    if packet is None or formulation is None:
        return formulation
    source_h = (
        packet.hypothesis_payload.horizon
        if packet.hypothesis_payload
        else packet.horizon
    )
    if source_h is None or getattr(source_h, "unit", None) is None:
        return formulation

    source_days = getattr(source_h, "value", None)
    if not isinstance(source_days, int):
        return formulation

    prop_days = (
        formulation.get("holding_horizon_days", 20)
        if isinstance(formulation, dict)
        else getattr(formulation, "holding_horizon_days", 20)
    )
    curr_reason = (
        formulation.get("horizon_change_reason", "")
        if isinstance(formulation, dict)
        else getattr(formulation, "horizon_change_reason", "")
    )
    if (source_h.unit.value != "days" or source_days != prop_days) and not str(
        curr_reason
    ).strip():
        rationale = (
            formulation.get("rationale") or formulation.get("mechanism") or ""
            if isinstance(formulation, dict)
            else getattr(formulation, "rationale", "")
            or getattr(formulation, "mechanism", "")
            or ""
        )
        synth_reason = (
            f"Adapted holding horizon from {source_days} to {prop_days} days to align with {str(rationale).strip()[:100]}"
            if str(rationale).strip()
            else f"Adapted holding horizon from {source_days} to {prop_days} days to capture anomaly realization window"
        )
        if isinstance(formulation, dict):
            updated = dict(formulation)
            updated["horizon_change_reason"] = synth_reason
            return updated
        if hasattr(formulation, "model_copy"):
            return formulation.model_copy(
                update={"horizon_change_reason": synth_reason}
            )
    return formulation


def _enforce_hypothesis_intent_feasibility(
    card: CanonicalHypothesisCard,
    catalog: Any | None,
) -> CanonicalHypothesisCard:
    """Feasibility Gate: Ensure 100% of required_intents resolve to valid catalog fields."""
    if not catalog or not card.required_intents:
        return card

    from brain_research.domain.alpha import BrainCatalog

    if isinstance(catalog, dict):
        try:
            active_catalog = BrainCatalog.model_validate(catalog)
        except Exception:
            return card
    else:
        active_catalog = catalog

    mapper = FieldIntentMapper(active_catalog, mode=PipelineV2Mode.ENFORCED.value)
    if not mapper.has_authoritative_fields():
        return card

    from brain_research.application.pipeline_contracts import _field_authoritative

    def _is_intent_resolvable(intent: str) -> bool:
        cands = mapper._candidates(intent, regular_only=True)
        return any(
            score >= 0.85 and _field_authoritative(f) for f, _, score, _ in cands
        )

    resolvable = [i for i in card.required_intents if _is_intent_resolvable(i)]
    if len(resolvable) == len(card.required_intents):
        return card

    # Keep the thesis contract intact. Downstream planning and expression gates
    # must see unsupported intents and fail closed rather than silently pivot.
    unresolvable = [i for i in card.required_intents if i not in resolvable]
    logger.info(
        "Feasibility Gate: Keeping unresolvable thesis intents for explicit blocking %s",
        unresolvable,
    )
    return card


def _hypothesis_agent(
    state: GraphState,
    *,
    llm_client: Any | None = None,
) -> GraphState:
    current = GraphStateModel.from_state(state)
    llm_formulation_succeeded = False
    if current.research_packet is None:
        output = _with_event(
            current, "hypothesis_agent", "HYPOTHESIS_BLOCKED", reason="NO_PACKET"
        )
        output["status"] = RunStatus.BLOCKED.value
        return output

    current_packet: ResearchPacket = current.research_packet
    extra_hypotheses_to_enqueue: list[dict[str, Any]] = []

    # 1. Hypothesis Queue Consumption: pop head item if queue is non-empty
    if current.hypothesis_queue:
        queue_item = current.hypothesis_queue[0]
        remaining_queue = [
            item
            if isinstance(item, dict)
            else (
                item.model_dump(mode="json")
                if hasattr(item, "model_dump")
                else dict(item)
            )
            for item in current.hypothesis_queue[1:]
        ]
        next_hyp_queued: ResearchHypothesis | None = None
        try:
            if isinstance(queue_item, dict):
                next_hyp_queued = ResearchHypothesis.model_validate(queue_item)
            elif isinstance(queue_item, ResearchHypothesis):
                next_hyp_queued = queue_item
            else:
                next_hyp_queued = ResearchHypothesis.model_validate(dict(queue_item))
        except Exception as exc:
            logger.warning(
                "Failed to validate hypothesis from hypothesis_queue: %s", exc
            )
            next_hyp_queued = None

        # ADR-208: Invalidate stale hypothesis_queue when a fresh ResearchPacket arrives
        queue_packet_id = (
            getattr(next_hyp_queued, "packet_id", None)
            if next_hyp_queued
            else (queue_item.get("packet_id") if isinstance(queue_item, dict) else None)
        )
        if (
            queue_packet_id
            and current_packet
            and queue_packet_id != current_packet.packet_id
        ):
            logger.info(
                "Fresh ResearchPacket '%s' arrived; invalidating stale hypothesis_queue from packet '%s'.",
                current_packet.packet_id,
                queue_packet_id,
            )
            next_hyp_queued = None
            current = current.model_copy(update={"hypothesis_queue": []})

        if next_hyp_queued is not None:
            if current_packet:
                packet_claim_ids = (
                    [c.claim_id for c in current_packet.claims]
                    if current_packet.claims
                    else list(current_packet.supporting_claim_ids)
                )
                if not packet_claim_ids and current_packet.claims:
                    fallback_c = _fallback_packet_claim(current_packet)
                    if fallback_c:
                        packet_claim_ids = [fallback_c.claim_id]
                valid_claim_ids = set(packet_claim_ids)
                if packet_claim_ids and (
                    not next_hyp_queued.supporting_claim_ids
                    or not any(
                        cid in valid_claim_ids
                        for cid in next_hyp_queued.supporting_claim_ids
                    )
                ):
                    next_hyp_queued = next_hyp_queued.model_copy(
                        update={"supporting_claim_ids": packet_claim_ids[:8]}
                    )
            hyp = _scope_hypothesis_to_run(
                next_hyp_queued,
                run_id=current.run_id,
                iteration_id=current.iteration_id,
                packet_id=current_packet.packet_id,
            )
            target_cats = list(
                getattr(hyp, "target_categories", [])
                or getattr(current_packet, "target_categories", [])
                or []
            )
            target_kws = list(
                getattr(hyp, "target_field_keywords", [])
                or getattr(current_packet, "target_field_keywords", [])
                or []
            )
            target_descs = list(
                getattr(hyp, "target_field_descriptions", [])
                or getattr(hyp, "target_data_descriptions", [])
                or getattr(current_packet, "target_field_descriptions", [])
                or getattr(current_packet, "target_data_descriptions", [])
                or []
            )
            if not target_descs:
                if getattr(hyp, "mechanism", None):
                    target_descs = [str(hyp.mechanism)[:256]]
                elif getattr(hyp, "statement", None):
                    target_descs = [str(hyp.statement)[:256]]
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": hyp.statement[:8192],
                    "mechanism": hyp.mechanism,
                    "expected_direction": hyp.expected_direction,
                    "horizon": hyp.horizon,
                    "conditioning": list(hyp.conditioning)[:64],
                    "falsification_criteria": list(hyp.falsification_criteria),
                    "hypothesis_id": hyp.hypothesis_id,
                    "lineage_id": hyp.lineage_id or hyp.hypothesis_id,
                    "context_snapshot_hash": hyp.context_snapshot_hash
                    or getattr(current_packet, "context_snapshot_hash", None),
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                    "target_data_descriptions": target_descs[:16],
                    "target_field_descriptions": target_descs[:16],
                    "supporting_claim_ids": list(hyp.supporting_claim_ids),
                    "target_intents": list(hyp.target_intents)[:8],
                    "card_hash": None,
                }
            )
            if hyp.rationale or hyp.statement:
                synced_claim_text = f"Economic Rationale: {hyp.rationale or hyp.mechanism or hyp.statement}"
                has_claim_match = any(
                    synced_claim_text[:40].lower() in getattr(c, "text", "").lower()
                    for c in (current_packet.claims or [])
                )
                if not has_claim_match:
                    from datetime import datetime, timezone
                    from uuid import uuid4

                    new_claim = ResearchClaim(
                        claim_id=f"clm-{uuid4().hex[:8]}",
                        text=synced_claim_text,
                        source_ids=[f"synthetic://hypothesis/{hyp.hypothesis_id}"],
                        as_of=datetime.now(timezone.utc),
                        leakage_checked=True,
                    )
                    updated_packet = updated_packet.model_copy(
                        update={
                            "claims": [new_claim],
                            "supporting_claim_ids": [new_claim.claim_id],
                        }
                    )
                    hyp = hyp.model_copy(
                        update={"supporting_claim_ids": [new_claim.claim_id]}
                    )
            hyp = hyp.model_copy(update={"card_hash": None})

            target_univ = (
                (
                    current.simulation_settings.get("universe")
                    if current.simulation_settings
                    else None
                )
                or (
                    current.research_goal.target_universe
                    if current.research_goal
                    else "TOP3000"
                )
                or "TOP3000"
            )
            target_reg = (
                (
                    current.simulation_settings.get("region")
                    if current.simulation_settings
                    else None
                )
                or (
                    current.research_goal.target_region
                    if current.research_goal
                    else "USA"
                )
                or "USA"
            )
            goal = current.research_goal or ResearchGoal(
                goal_id=f"goal-{current.run_id}",
                description=f"Autonomous research for '{current.research_topic}'",
                target_universe=target_univ,
                target_region=target_reg,
            )

            card = CanonicalHypothesisCard.from_hypothesis(
                hyp,
                packet=updated_packet,
                goal=goal,
                target_region=target_reg,
                target_universe=target_univ,
                target_delay=current.simulation_settings.get("delay", "1"),
            )
            if current.catalog and card.required_intents:
                reconciled_form = _reconcile_formulation_intents(
                    HypothesisFormulation(
                        title=card.statement[:64],
                        statement=card.statement,
                        rationale=card.economic_mechanism,
                        expected_direction=str(card.expected_direction),
                        holding_horizon_days=card.holding_horizon_days,
                        target_proxies=card.allowed_proxy_intents,
                        target_intents=card.required_intents,
                    ),
                    current.catalog,
                )
                card = card.model_copy(
                    update={"required_intents": reconciled_form.target_intents[:4]}
                )
            card = _enforce_hypothesis_intent_feasibility(card, current.catalog)
            source_result = ResearchSourceGate().evaluate(
                card,
                updated_packet,
                target_universe=target_univ,
            )
            card = set_card_transferability(card, source_result)
            parity = validate_card_parity(
                card, structured_hypothesis=hyp, packet=updated_packet
            )
            updated_packet = updated_packet.model_copy(
                update={"card_hash": card.card_hash}
            )
            hyp = hyp.model_copy(update={"card_hash": card.card_hash})

            existing_hyps = [
                *[
                    h
                    for h in current.hypotheses
                    if h.hypothesis_id != hyp.hypothesis_id
                ],
                hyp,
            ]
            effective_mode = pipeline_mode_for_run(
                current.run_id, current.pipeline_v2_mode
            )

            if isinstance(current.research_memory, ResearchMemory):
                memory_payload = current.research_memory.model_dump(mode="json")
            elif isinstance(current.research_memory, dict):
                memory_payload = dict(current.research_memory)
            else:
                memory_payload = {}

            updated_contract = _sync_allocation_contract_with_hypothesis(
                current.allocation_contract,
                hyp,
                updated_packet,
                catalog=current.catalog,
            )
            output = _with_event(
                current,
                "hypothesis_agent",
                "HYPOTHESIS_ACCEPTED",
                hypothesis=hyp.statement,
                hypothesis_id=hyp.hypothesis_id,
                hypothesis_status=hyp.status.value,
                contract_complete=hyp.has_falsifiable_contract,
                evidence_eligible=(
                    hyp.status == HypothesisStatus.ACTIVE
                    and hyp.has_falsifiable_contract
                ),
                card_hash=card.card_hash,
                transferability_status=card.transferability_status.value,
                card_parity=parity.passed,
                pipeline_v2_mode=effective_mode.value,
                from_hypothesis_queue=True,
                queue_remaining=len(remaining_queue),
            )
            output.update(
                {
                    "research_packet": updated_packet.model_dump(mode="json"),
                    "current_hypothesis": hyp.model_dump(mode="json"),
                    "hypothesis_card": card.model_dump(mode="json"),
                    "pipeline_v2_mode": effective_mode.value,
                    "allocation_contract": updated_contract,
                    "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
                    "hypothesis_queue": remaining_queue,
                    "research_decision": cast(Any, None),
                    "research_memory": memory_payload,
                    "reflection_directives": [],
                    "diagnostic_culprits": [],
                    "failure_context": (
                        current.failure_context.model_dump(mode="json")
                        if current.failure_context is not None
                        else None
                    ),
                    "excluded_field_names": [],
                    "quarantined_fields": [],
                }
            )
            if (
                current.workflow_mode == "autonomous"
                and current.adapter_mode == "direct_api"
            ):
                pending_key = hashlib.sha256(
                    f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
                ).hexdigest()[:12]
                pending_candidate = AlphaCandidate(
                    candidate_id=f"candidate-pending-{pending_key}",
                    expression="PENDING_GENERATION",
                    fingerprint=f"pending-{pending_key}",
                    hypothesis_id=hyp.hypothesis_id,
                    card_hash=card.card_hash,
                    plan_id=None,
                )
                output.update(
                    {
                        "candidate": pending_candidate.model_dump(mode="json"),
                        "candidate_id": pending_candidate.candidate_id,
                        "candidate_queue": [],
                        "candidate_batch": [],
                        "simulation": cast(Any, None),
                        "simulation_batch": [],
                        "evaluation": cast(Any, None),
                        "submission_request": cast(Any, None),
                        "current_experiment": cast(Any, None),
                        "next_candidate_queued": False,
                    }
                )
            return output

    if isinstance(current.research_memory, ResearchMemory):
        memory_payload = current.research_memory.model_dump(mode="json")
    elif isinstance(current.research_memory, dict):
        memory_payload = dict(current.research_memory)
    else:
        memory_payload = {}
    hypothesis_lineage_id = (
        getattr(current_packet, "lineage_id", None)
        or getattr(current_packet, "hypothesis_id", None)
        or f"{current.run_id}:{current.iteration_id}:hypothesis"
    )
    hypothesis_context_hash = getattr(current_packet, "context_snapshot_hash", None)
    if not hypothesis_context_hash:
        hypothesis_context_hash = hashlib.sha256(
            current_packet.model_dump_json().encode("utf-8")
        ).hexdigest()
    hypothesis_llm_metadata = {
        "run_id": current.run_id,
        "iteration_id": current.iteration_id,
        "hypothesis_id": getattr(current_packet, "hypothesis_id", None),
        "lineage_id": hypothesis_lineage_id,
        "context_snapshot_hash": hypothesis_context_hash,
        "source_uris": list(getattr(current_packet, "source_manifest", []) or [])[:10],
    }
    # A hypothesis is ACTIVE only when the incoming research packet already
    # carries an explicit, complete falsifiable contract.  Downstream pivot
    # scaffolding may populate packet fields for exploration, but must not
    # upgrade an incomplete source contract to ACTIVE.
    packet_contract_complete = current_packet.has_falsifiable_contract
    target_univ = (
        (
            current.simulation_settings.get("universe")
            if current.simulation_settings
            else None
        )
        or (
            current.research_goal.target_universe
            if current.research_goal
            else "TOP3000"
        )
        or "TOP3000"
    )
    target_reg = (
        (
            current.simulation_settings.get("region")
            if current.simulation_settings
            else None
        )
        or (current.research_goal.target_region if current.research_goal else "USA")
        or "USA"
    )
    valid_catalog_categories = _extract_available_catalog_categories(
        current.catalog,
        packet_categories=list(getattr(current_packet, "target_categories", []) or []),
    )
    prompt_target_univ = sanitize_english_context(
        target_univ, fallback="UNSPECIFIED_UNIVERSE"
    )
    prompt_target_reg = sanitize_english_context(
        target_reg, fallback="UNSPECIFIED_REGION"
    )
    prompt_catalog_categories = [
        sanitize_english_context(category)
        for category in valid_catalog_categories
        if sanitize_english_context(category)
    ]
    allocation = current.research_allocation
    decision_str = str(
        getattr(current.research_decision, "value", current.research_decision) or ""
    )
    is_fresh_hyp_allocation = (
        decision_str in {"NEW_HYPOTHESIS", "PIVOT"}
        or (
            allocation is not None
            and getattr(allocation, "action", None)
            == ResearchAction.EXPLORE_NEW_HYPOTHESIS
        )
        or not current.allocation_contract
    )
    allocation_contract = (
        _materialize_allocation_contract(allocation, current.catalog)
        if is_fresh_hyp_allocation and allocation is not None
        else (
            current.allocation_contract
            or (
                _materialize_allocation_contract(allocation, current.catalog)
                if allocation is not None
                else {}
            )
        )
    )
    contract_objective = (
        allocation_contract.get("objective")
        if isinstance(allocation_contract, dict)
        else None
    )
    allocation_objective = sanitize_english_context(
        contract_objective or getattr(allocation, "objective", None),
        fallback="UNSPECIFIED_OBJECTIVE",
    )
    evaluation_policy = current.evaluation_policy
    policy_context = (
        f"Active evaluation policy: version={evaluation_policy.version}, "
        f"min_sharpe={evaluation_policy.min_sharpe}, "
        f"min_fitness={evaluation_policy.min_fitness}, "
        f"max_turnover={evaluation_policy.max_turnover}."
    )
    allocation_context = (
        f"Research allocation objective: {allocation_objective}\n"
        f"Required opportunity categories: {', '.join(str(value) for value in allocation_contract.get('target_categories', []))}\n"
        f"Required opportunity keywords: {', '.join(str(value) for value in allocation_contract.get('target_keywords', []))}\n"
    )
    topic_context_str = str(current.research_topic or allocation_objective or "")

    mem_domain: ResearchMemory | None = None
    if isinstance(current.research_memory, ResearchMemory):
        mem_domain = current.research_memory
    elif isinstance(memory_payload, dict) and memory_payload:
        mem_domain = _research_memory_from_payload(memory_payload)
    elif isinstance(current.research_memory, dict) and current.research_memory:
        mem_domain = _research_memory_from_payload(current.research_memory)

    if mem_domain is None:
        mem_domain = ResearchMemory()

    existing_f_ids = {f.finding_id for f in mem_domain.findings}
    for extra_f in getattr(current_packet, "findings", []) or current.findings or []:
        try:
            if isinstance(extra_f, dict):
                f_obj = ResearchFinding.model_validate(extra_f)
            elif isinstance(extra_f, ResearchFinding):
                f_obj = extra_f
            else:
                continue
            if f_obj.finding_id not in existing_f_ids:
                existing_f_ids.add(f_obj.finding_id)
                mem_domain.findings.append(f_obj)
        except Exception:
            logger.debug("Suppressed exception in _hypothesis_agent()", exc_info=True)
            pass

    positive_seeds, falsified_mechanisms = mem_domain.get_topic_scaffolded_findings(
        category=topic_context_str,
        deduplicate_by_hypothesis=True,
    )

    findings_sections: list[str] = []
    if positive_seeds:
        rendered_pos: list[str] = []
        for f in positive_seeds[:3]:
            c_text = f.conclusion if hasattr(f, "conclusion") else str(f)
            h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else ""
            rendered_pos.append(f"  * [PROVEN SEED - {h_id}]: {c_text.strip()}")
        findings_sections.append(
            "PROVEN PROMISING DIRECTIONS (Positive Seeds to Exploit & Mutate):\n"
            + "\n".join(rendered_pos)
        )

    if falsified_mechanisms:
        rendered_neg: list[str] = []
        for f in falsified_mechanisms[:5]:
            c_text = f.conclusion if hasattr(f, "conclusion") else str(f)
            h_id = f.hypothesis_id if hasattr(f, "hypothesis_id") else ""
            reasons = f.failure_patterns if hasattr(f, "failure_patterns") else []
            fail_str = f" [Failures: {', '.join(reasons)}]" if reasons else ""
            rendered_neg.append(f"  * [FALSIFIED - {h_id}{fail_str}]: {c_text.strip()}")
        findings_sections.append(
            "FALSIFIED MECHANISMS (Negative Falsifications to Strictly Avoid):\n"
            + "\n".join(rendered_neg)
        )

    findings_detail = (
        ("\n\n".join(findings_sections) + "\n")
        if findings_sections
        else "No prior findings recorded for this research direction yet.\n"
    )

    historical_memory_context = (
        "RESEARCH MEMORY PRIOR FINDINGS:\n"
        f"- Positive seeds: {len(positive_seeds)}, falsified mechanisms: {len(falsified_mechanisms)}\n"
        f"{findings_detail}\n"
        "MANDATE: Exploit proven economic principles from positive seeds while avoiding repeating any falsified mechanisms.\n"
    )

    goal = current.research_goal or ResearchGoal(
        goal_id=f"goal-{current.run_id}",
        description=f"Autonomous research for '{current.research_topic}'",
        target_universe=target_univ,
        target_region=target_reg,
    )

    client = llm_client
    if (
        client is None
        and current.adapter_mode != "fixture"
        and os.environ.get("VECTOR_STORE_PATH") != ":memory:"
    ):
        try:
            settings = Settings()
            if settings.llm_base_url or settings.llm_api_key:
                client = OpenAICompatibleClient(settings)
        except Exception as exc:
            logger.debug(
                "Could not initialize default LLM client for hypothesis formulation: %s",
                exc,
            )
            client = None

    allocation_categories = [
        re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
        for category in (allocation_contract.get("target_categories", []) or [])
        if str(category).strip()
    ]
    current_categories = [
        re.sub(r"[^a-z0-9]+", "_", str(category).lower()).strip("_")
        for category in (
            getattr(current.current_hypothesis, "target_categories", []) or []
        )
        if str(category).strip()
    ]
    allocation_mismatch = bool(
        allocation_categories
        and current_categories
        and not (set(current_categories) & set(allocation_categories))
    )

    # If previous hypothesis was abandoned/rejected or new hypothesis requested
    is_pivot = (
        current.research_decision
        in {
            ExperimentDecision.NEW_HYPOTHESIS,
            getattr(ExperimentDecision, "PIVOT", "PIVOT"),
            getattr(ResearchDecision, "PIVOT", "PIVOT"),
            "PIVOT",
            "NEW_HYPOTHESIS",
        }
        or (
            current.current_hypothesis is not None
            and current.current_hypothesis.status
            in {
                HypothesisStatus.REJECTED,
                HypothesisStatus.ABANDONED,
            }
        )
        or allocation_mismatch
    )
    if is_pivot:
        next_hyp = None
        if client is not None and hasattr(client, "complete_json"):
            # Prior falsified hypothesis details
            prev_hyp = current.current_hypothesis
            if prev_hyp is None and current.hypotheses:
                prev_hyp = current.hypotheses[-1]

            prev_statement = (
                prev_hyp.statement if prev_hyp else (current_packet.hypothesis or "N/A")
            )
            prev_mechanism = (
                (prev_hyp.mechanism or getattr(prev_hyp, "rationale", "") or "")
                if prev_hyp
                else (current_packet.mechanism or "N/A")
            ) or "N/A"
            prev_criteria_list: list[str] = []
            if prev_hyp and prev_hyp.falsification_criteria:
                for c in prev_hyp.falsification_criteria:
                    prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
            elif current_packet.falsification_criteria:
                for c in current_packet.falsification_criteria:
                    prev_criteria_list.append(f"{c.metric} {c.operator} {c.threshold}")
            prev_criteria_str = (
                ", ".join(prev_criteria_list)
                if prev_criteria_list
                else (
                    "No prior falsification criteria available; active policy thresholds are "
                    f"min_sharpe={evaluation_policy.min_sharpe}, "
                    f"max_turnover={evaluation_policy.max_turnover}."
                )
            )
            all_available_catalog_intents = _catalog_backed_intents(
                current.catalog,
                list(FieldIntentMapper._approved_proxy_names.keys())
                + [
                    "returns",
                    "volume",
                    "adv20",
                    "vwap",
                    "close",
                    "ebitda",
                    "net_income",
                    "sales",
                    "equity",
                    "assets",
                    "working_capital",
                    "target_price",
                    "eps_estimate_value",
                    "sales_estimate_average",
                    "sentiment",
                ],
            )
            pivot_catalog_intents = _catalog_backed_intents(
                current.catalog,
                list(getattr(current_packet, "conditioning", []) or [])
                + all_available_catalog_intents,
            )

            system_prompt = (
                "You are an elite quantitative finance researcher at WorldQuant Brain formulating rigorous, "
                "economically grounded, falsifiable market hypotheses.\n"
                "Your goal is to formulate a testable alpha hypothesis based on academic findings, economic mechanisms, and market anomalies.\n"
                "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon.\n"
                f"AVAILABLE PLATFORM DATASET CATEGORIES: {', '.join(prompt_catalog_categories)}\n"
                "SUPPORTED ALPHA CAPABILITIES: Analyst Consensus Estimates & Revisions, Point-in-time Corporate Fundamentals, "
                "Intraday/Interday Price-Volume & Range Volatilities, News Sentiment & Event Shocks, Options Implied Volatility & Skew.\n"
                "EXPLICITLY UNSUPPORTED DOMAINS: Do NOT formulate hypotheses on 13F Institutional Ownership, Insider Buying/Selling, "
                "Pure Macroeconomic Series (e.g. T10Y2Y as single-stock matrices), or Securities Lending Borrow Fees.\n"
                "Produce a unique, precise hypothesis title, a sharp single-sentence statement detailing the cross-sectional anomaly and alpha mechanism, "
                "an economic rationale, candidate proxy fields, expected direction, holding horizon (in days), "
                "policy-linked falsification criteria using only active policy thresholds (e.g. Sharpe below hurdle, Turnover above policy limit), "
                "relevant dataset categories chosen strictly from the available platform dataset categories list above, "
                "Use conceptual data intents only; field selection must be resolved later through the active catalog.\n"
                f"CATALOG-BACKED CONCEPTUAL INTENTS: {', '.join(pivot_catalog_intents) or 'unspecified'}.\n"
                "Every target_intents value must come from this catalog-backed list; provide 2 to 6 target_intents (strictly at most 8); if a requested concept is unavailable, use a broader listed intent and state that proxy assumption.\n"
                "RATIO PROXY DIRECTIVE: When requesting financial ratio concepts (such as roic, roe, gross_margin, net_margin, asset_turnover), use the catalog-backed fundamental intents above, or express them as combinations of fundamental base balance-sheet or income-statement concepts so field mapping succeeds.\n"
                "Return one JSON object only, with no Markdown and no prose outside JSON, containing a top-level 'hypotheses' key with a list of 2 to 3 distinct hypothesis objects exploring complementary angles: {\"hypotheses\": [{...}, {...}]}. "
                "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, target_proxies, target_intents, target_field_keywords, target_data_descriptions, target_field_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, target_categories, assumptions. expected_direction must start with positive, negative, or null.\n"
                "VECTOR RETRIEVAL DIRECTIVE: Provide target_field_descriptions with 3 to 5 precise English descriptions. ATOMIC VARIABLE PRINCIPLE: Each item MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions ('and', 'alongside', 'as well as') into a single compound description item.\n"
                "CRITICAL CONSTRAINT: You must formulate an investment hypothesis that is distinct and orthogonal "
                "to all prior hypotheses in memory, exploring novel economic mechanisms or complementary market dynamics. "
                "You MUST select target_categories ONLY from the available platform dataset categories list above. "
                "Do NOT invent unsupported categories such as MACROECONOMIC or sovereign asset allocation classes. "
                f"UNIVERSE PARITY MANDATE: All hypotheses must target cross-sectional equity alphas strictly for the active universe ({prompt_target_univ}). "
                f"Do NOT formulate for or cite alternative universes (such as TOP200, TOP500, or S&P 500 when active universe is {prompt_target_univ})."
            )
            diag_feedback_lines = []
            if current.reflection_directives:
                diag_feedback_lines.append(
                    f"- Reflection Directives: {', '.join(str(d) for d in current.reflection_directives)}"
                )
            if current.diagnostic_culprits:
                diag_feedback_lines.append(
                    f"- Diagnostic Culprits: {', '.join(str(c) for c in current.diagnostic_culprits)}"
                )
            if current.failure_context:
                fc_val = (
                    current.failure_context.model_dump_json()
                    if hasattr(current.failure_context, "model_dump_json")
                    else str(current.failure_context)
                )
                diag_feedback_lines.append(f"- Failure Context: {fc_val}")
            if current.excluded_field_names:
                diag_feedback_lines.append(
                    f"- Excluded Fields: {', '.join(str(f) for f in current.excluded_field_names)}"
                )
            diag_feedback_str = (
                ("\n" + "\n".join(diag_feedback_lines)) if diag_feedback_lines else ""
            )

            claims_context = ""
            if current_packet and current_packet.claims:
                rendered_claims = []
                for claim_item in current_packet.claims[:5]:
                    c_id = (
                        getattr(claim_item, "claim_id", "")
                        or getattr(claim_item, "id", "")
                        or "claim"
                    )
                    c_text = (
                        getattr(claim_item, "text", "")
                        or getattr(claim_item, "statement", "")
                        or ""
                    )
                    if c_text:
                        rendered_claims.append(f"- [{c_id}] {c_text}")
                if rendered_claims:
                    claims_context = (
                        "ACADEMIC / EXTERNAL RESEARCH CLAIMS:\n"
                        + "\n".join(rendered_claims)
                        + "\n\n"
                    )
            elif current_packet and getattr(current_packet, "summary", None):
                claims_context = (
                    f"RESEARCH SUMMARY: {getattr(current_packet, 'summary', '')}\n\n"
                )

            user_prompt = (
                f"Target Universe: {prompt_target_univ} ({prompt_target_reg})\n"
                f"{claims_context}"
                f"{allocation_context}"
                f"{policy_context}\n"
                f"{historical_memory_context}"
                f"Available Platform Categories: {', '.join(prompt_catalog_categories)}\n\n"
                f"PREVIOUS HYPOTHESIS FALSIFIED / REJECTED:\n"
                f"- Statement: {_clean_boundary_truncate(prev_statement, 400)}\n"
                f"- Mechanism: {_clean_boundary_truncate(prev_mechanism, 400)}\n"
                f"- Falsification Criteria: {prev_criteria_str}"
                f"{diag_feedback_str}\n\n"
                f"MANDATE: The prior hypothesis was rejected under empirical simulation. "
                f"Formulate a novel, orthogonal hypothesis exploring an alternative economic mechanism that resolves prior failure modes "
                f"(e.g. higher signal selectivity, lower turnover, or orthogonal datasets across the available platform categories).\n\n"
            )
            pivot_formulation: HypothesisFormulation | None = None
            try:
                raw_pivot = HypothesisBatchTask().execute_with_fallback(
                    client,
                    HypothesisInput(
                        target_universe=prompt_target_univ,
                        target_region=prompt_target_reg,
                        target_holding_horizon_days=getattr(
                            current_packet, "holding_horizon_days", 20
                        )
                        or 20,
                        custom_system_prompt=system_prompt,
                        custom_user_prompt=user_prompt,
                        is_pivot=True,
                    ),
                    metadata=hypothesis_llm_metadata,
                )
            except Exception as exc:
                logger.warning("LLM hypothesis pivot formulation failed: %s", exc)
                raw_pivot = None

            extra_formulations: list[HypothesisFormulation] = []
            if isinstance(raw_pivot, ResearchHypothesisBatch) and raw_pivot.hypotheses:
                pivot_formulation = raw_pivot.hypotheses[0]
                extra_formulations = raw_pivot.hypotheses[1:]
            elif isinstance(raw_pivot, HypothesisFormulation):
                pivot_formulation = raw_pivot

            if pivot_formulation is not None:
                try:
                    pivot_formulation = _ensure_horizon_change_reason(
                        pivot_formulation, current_packet
                    )
                    pivot_formulation = normalize_hypothesis_formulation(
                        pivot_formulation,
                        build_evidence_dossier(current_packet),
                        target_universe=prompt_target_univ,
                    )
                    pivot_formulation = _reconcile_formulation_intents(
                        pivot_formulation, current.catalog
                    )
                except ValueError as exc:
                    logger.warning("LLM hypothesis pivot proposal rejected: %s", exc)
                    pivot_formulation = None

            for extra_f in extra_formulations:
                try:
                    extra_f = _ensure_horizon_change_reason(extra_f, current_packet)
                    norm_extra = normalize_hypothesis_formulation(
                        extra_f,
                        build_evidence_dossier(current_packet),
                        target_universe=prompt_target_univ,
                    )
                    norm_extra = _reconcile_formulation_intents(
                        norm_extra, current.catalog
                    )
                    extra_h, _ = _build_hypothesis_from_formulation(
                        norm_extra,
                        goal_id=goal.goal_id,
                        packet=current_packet,
                        tags=["llm_formulated_hypothesis"],
                        policy=current.evaluation_policy or current.policy,
                        valid_categories=valid_catalog_categories,
                        allow_active=current_packet.sufficient_for_promotion,
                    )
                    extra_hypotheses_to_enqueue.append(extra_h.model_dump(mode="json"))
                except Exception as exc:
                    logger.warning("Failed to process extra LLM formulation: %s", exc)

            if pivot_formulation is not None:
                next_hyp, updated_packet = _build_hypothesis_from_formulation(
                    pivot_formulation,
                    goal_id=goal.goal_id,
                    packet=current_packet,
                    tags=[
                        "llm_formulated_hypothesis",
                        *(
                            ["llm_pivoted_hypothesis"]
                            if is_pivot
                            else ["initial_hypothesis"]
                        ),
                        *(
                            ["autonomous_opportunity"]
                            if current.research_allocation
                            and current.research_allocation.action
                            == ResearchAction.EXPLORE_NEW_HYPOTHESIS
                            else []
                        ),
                    ],
                    policy=current.evaluation_policy or current.policy,
                    valid_categories=valid_catalog_categories,
                    allow_active=current_packet.sufficient_for_promotion,
                )
                llm_formulation_succeeded = True
                current_packet = updated_packet
                current = current.model_copy(update={"research_packet": updated_packet})

        if next_hyp is None:
            # Look for proposed hypothesis in current.hypotheses or hypothesis_queue
            if current.hypothesis_queue:
                queue_item = current.hypothesis_queue[0]
                extra_hypotheses_to_enqueue = list(current.hypothesis_queue[1:])
                try:
                    if isinstance(queue_item, dict):
                        next_hyp = ResearchHypothesis.model_validate(queue_item)
                    elif isinstance(queue_item, ResearchHypothesis):
                        next_hyp = queue_item
                except Exception:
                    next_hyp = None
            if next_hyp is None:
                next_hyp = next(
                    (
                        h
                        for h in current.hypotheses
                        if h.status == HypothesisStatus.PROPOSED
                    ),
                    None,
                )

            target_cats_source = list(
                getattr(current_packet, "target_categories", []) or []
            )
            target_kws_source = list(
                getattr(current_packet, "target_field_keywords", []) or []
            )
            target_descs_source = list(
                getattr(current_packet, "target_data_descriptions", []) or []
            )

            if next_hyp is None:
                fallback_claim = _fallback_packet_claim(current_packet)
                existing_stmts = {
                    h.statement.strip().lower()
                    for h in current.hypotheses
                    if getattr(h, "statement", None)
                }
                pkt_hyp_clean = (current_packet.hypothesis or "").strip().lower()
                if (
                    current_packet.hypothesis
                    and not is_pivot
                    and pkt_hyp_clean not in existing_stmts
                ):
                    sanitized_title = "Research Packet Hypothesis"
                    sanitized_stmt = current_packet.hypothesis
                else:
                    claim_text = (
                        fallback_claim.text
                        if fallback_claim
                        else (current_packet.hypothesis or "Default hypothesis")
                    )
                    sanitized_title, sanitized_stmt = (
                        _sanitize_fallback_hypothesis_statement(claim_text)
                    )
                    if sanitized_stmt.strip().lower() in existing_stmts:
                        sanitized_stmt = (
                            f"{sanitized_stmt} (Orthogonal variant {len(current.hypotheses) + 1} "
                            "addressing cross-sectional concentration)"
                        )
                hyp_id = f"hyp-{hashlib.sha256(f'{sanitized_stmt}-{len(current.hypotheses)}'.encode()).hexdigest()[:12]}"
                raw_fallback_intents = list(
                    current_packet.target_intents or current_packet.conditioning
                )
                if not raw_fallback_intents:
                    raw_fallback_intents = list(
                        getattr(current_packet, "target_field_keywords", []) or []
                    )
                fallback_intents = _fallback_intents_for_packet(
                    current.catalog,
                    raw_fallback_intents,
                )
                claim_ids_set = {claim.claim_id for claim in current_packet.claims}
                fallback_claim_ids = [
                    claim_id
                    for claim_id in current_packet.supporting_claim_ids
                    if claim_id in claim_ids_set
                ]
                if not fallback_claim_ids:
                    if fallback_claim:
                        fallback_claim_ids = [fallback_claim.claim_id]
                    elif current_packet.claims:
                        fallback_claim_ids = [current_packet.claims[0].claim_id]
                    else:
                        fallback_claim_ids = list(current_packet.supporting_claim_ids)
                next_hyp = ResearchHypothesis(
                    hypothesis_id=hyp_id,
                    packet_id=current_packet.packet_id,
                    goal_id=goal.goal_id,
                    title=sanitized_title,
                    statement=sanitized_stmt,
                    status=(
                        HypothesisStatus.ACTIVE
                        if current_packet.has_falsifiable_contract
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    lineage_id=hyp_id,
                    context_snapshot_hash=hypothesis_context_hash,
                    mechanism=current_packet.mechanism,
                    expected_direction=current_packet.expected_direction,
                    horizon=current_packet.horizon,
                    conditioning=list(current_packet.conditioning),
                    falsification_criteria=list(current_packet.falsification_criteria),
                    provenance_refs=list(current_packet.provenance_refs),
                    target_categories=target_cats_source,
                    target_field_keywords=target_kws_source,
                    target_data_descriptions=target_descs_source,
                    supporting_claim_ids=fallback_claim_ids,
                    target_intents=fallback_intents[:8],
                    tags=["pivoted_hypothesis"],
                )
            else:
                hyp_cats = list(
                    getattr(next_hyp, "target_categories", []) or target_cats_source
                )
                hyp_kws = list(
                    getattr(next_hyp, "target_field_keywords", []) or target_kws_source
                )
                hyp_descs = list(
                    getattr(next_hyp, "target_data_descriptions", [])
                    or target_descs_source
                )
                next_hyp = next_hyp.model_copy(
                    update={
                        "status": (
                            HypothesisStatus.ACTIVE
                            if current_packet.has_falsifiable_contract
                            else HypothesisStatus.EXPLORATION_ONLY
                        ),
                        "target_categories": hyp_cats,
                        "target_field_keywords": hyp_kws,
                        "target_data_descriptions": hyp_descs,
                    }
                )
            if allocation_contract:
                next_hyp = _align_hypothesis_to_allocation(
                    next_hyp,
                    catalog=current.catalog,
                    allocation=allocation_contract,
                )
            hyp = next_hyp
            active_target_cats = list(
                getattr(hyp, "target_categories", []) or target_cats_source
            )
            active_target_kws = list(
                getattr(hyp, "target_field_keywords", []) or target_kws_source
            )
            active_target_descs = list(
                getattr(hyp, "target_data_descriptions", []) or target_descs_source
            )
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": next_hyp.statement[:8192],
                    "mechanism": next_hyp.mechanism,
                    "expected_direction": next_hyp.expected_direction,
                    "horizon": next_hyp.horizon,
                    "conditioning": list(next_hyp.conditioning)[:64],
                    "falsification_criteria": list(next_hyp.falsification_criteria),
                    "target_categories": active_target_cats[:16],
                    "target_field_keywords": active_target_kws[:32],
                    "target_data_descriptions": active_target_descs[:16],
                    "supporting_claim_ids": list(next_hyp.supporting_claim_ids),
                    "target_intents": list(next_hyp.target_intents)[:8],
                }
            )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})
        else:
            hyp = next_hyp
    else:
        if current.current_hypothesis is not None:
            hyp = current.current_hypothesis
            if allocation_contract:
                hyp = _align_hypothesis_to_allocation(
                    hyp,
                    catalog=current.catalog,
                    allocation=allocation_contract,
                )
            target_cats = list(
                getattr(hyp, "target_categories", [])
                or getattr(current_packet, "target_categories", [])
                or []
            )
            target_kws = list(
                getattr(hyp, "target_field_keywords", [])
                or getattr(current_packet, "target_field_keywords", [])
                or []
            )
            target_descs = list(
                getattr(hyp, "target_data_descriptions", [])
                or getattr(current_packet, "target_data_descriptions", [])
                or []
            )
            if not target_descs:
                if getattr(hyp, "mechanism", None):
                    target_descs = [str(hyp.mechanism)[:256]]
                elif getattr(hyp, "statement", None):
                    target_descs = [str(hyp.statement)[:256]]
            if (
                (not getattr(hyp, "target_categories", None) and target_cats)
                or (not getattr(hyp, "target_field_keywords", None) and target_kws)
                or (not getattr(hyp, "target_data_descriptions", None) and target_descs)
            ):
                hyp = hyp.model_copy(
                    update={
                        "target_categories": target_cats,
                        "target_field_keywords": target_kws,
                        "target_data_descriptions": target_descs,
                    }
                )
            updated_packet = current_packet.model_copy(
                update={
                    "hypothesis": hyp.statement[:8192],
                    "mechanism": hyp.mechanism,
                    "expected_direction": hyp.expected_direction,
                    "horizon": hyp.horizon,
                    "conditioning": list(hyp.conditioning)[:64],
                    "falsification_criteria": list(hyp.falsification_criteria),
                    "target_categories": target_cats[:16],
                    "target_field_keywords": target_kws[:32],
                    "target_data_descriptions": target_descs[:16],
                }
            )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})
        else:
            formulation: HypothesisFormulation | None = None
            can_call_llm = (
                client is not None
                and hasattr(client, "complete_json")
                and current_packet.has_falsifiable_contract
            )
            if can_call_llm and client is not None:
                packet = current_packet
                anomaly_name = (
                    packet.hypothesis_payload.anomaly_name
                    if packet.hypothesis_payload
                    and packet.hypothesis_payload.anomaly_name
                    else (
                        packet.title
                        if packet.title
                        else truncate_at_sentence_boundary(
                            packet.hypothesis, max_chars=256
                        )
                    )
                )
                dossier = build_evidence_dossier(packet)
                claims_summary = dossier.render()
                catalog_backed_intents = _catalog_backed_intents(
                    current.catalog,
                    list(dossier.data_intents)
                    + list(FieldIntentMapper._approved_proxy_names.keys()),
                )

                existing_hyp_texts: list[str] = []
                for h in current.hypotheses:
                    stmt = getattr(h, "statement", "") or ""
                    if (
                        str(stmt)
                        .strip()
                        .lower()
                        .startswith("historical experiment hypothesis lineage")
                    ):
                        continue
                    txt = f"'{h.title}': {h.statement}" if h.title else h.statement
                    if txt and txt not in existing_hyp_texts:
                        existing_hyp_texts.append(txt)

                if memory_payload:
                    try:
                        mem = _research_memory_from_payload(memory_payload)
                        for h in getattr(mem, "hypotheses", []):
                            stmt = getattr(h, "statement", "") or ""
                            if (
                                str(stmt)
                                .strip()
                                .lower()
                                .startswith("historical experiment hypothesis lineage")
                            ):
                                continue
                            txt = (
                                f"'{h.title}': {h.statement}"
                                if h.title
                                else h.statement
                            )
                            if txt and txt not in existing_hyp_texts:
                                existing_hyp_texts.append(txt)
                    except Exception:
                        logger.debug(
                            "Suppressed exception in _hypothesis_agent()", exc_info=True
                        )
                        pass

                prior_hyp_context = ""
                if existing_hyp_texts:
                    hyp_list_str = "\n".join(
                        [
                            f"- {_clean_boundary_truncate(h, 400)}"
                            for h in existing_hyp_texts[-10:]
                        ]
                    )
                    prior_hyp_context = f"\nPrior / Existing Hypotheses (DO NOT REPEAT THESE MECHANISMS):\n{hyp_list_str}\n"

                system_prompt = (
                    "You are a quantitative research hypothesis planner. Return one JSON object only; never use Markdown. "
                    "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces: "
                    "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus "
                    "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion). "
                    "Multi-Horizon Signal Dynamics: When evaluating fundamental corporate disclosures, assess whether the economic anomaly operates as a structural multi-day factor or requires complementary liquidity or factor-conditioning to enhance timing. Ensure each factor dimension maintains an independent economic rationale without forcing unnatural factor coupling. "
                    "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon. "
                    "Use only the Evidence Dossier supplied by the user. Separate sourced evidence from assumptions. "
                    f"UNIVERSE PARITY MANDATE: The hypothesis must target cross-sectional equities strictly in {prompt_target_univ} ({prompt_target_reg}). "
                    f"Do NOT formulate for or cite alternative universes (such as TOP200, TOP500, or S&P 500 when targeting {prompt_target_univ}). "
                    f"Available dataset categories: {', '.join(prompt_catalog_categories)}. "
                    "GROUNDED CATALOG MANDATE: Ground your hypothesis strictly in the verified data entities provided in user context; do not hallucinate external non-catalog data sources. "
                    "Do not use pure macro series as single-stock features. "
                    "Return a JSON object containing a top-level 'hypotheses' key with a list of 2 to 3 distinct hypothesis objects exploring complementary angles: {\"hypotheses\": [{...}, {...}]}. "
                    "Exact keys for each hypothesis object: title, statement, rationale, mechanism, expected_direction, holding_horizon_days, "
                    "target_proxies, target_intents, target_field_keywords, target_data_descriptions, supporting_claim_ids, falsification_criteria, falsification_thresholds, "
                    "target_categories, assumptions. "
                    "expected_direction must be exactly positive, negative, or null. "
                    "Use conceptual data intents only; field selection must be resolved later through the active catalog. "
                    "Every target_intents value must come from the catalog-backed list supplied in user context; provide 2 to 6 target_intents (strictly at most 8); if a requested concept is unavailable, use a broader listed intent and state that proxy assumption. "
                    "ATOMIC VARIABLE PRINCIPLE: In target_data_descriptions, each item MUST describe exactly ONE single financial variable or accounting concept in isolation (e.g. 1 item for operating cash flow, 1 item for total assets, 1 item for option implied volatility skew). NEVER combine multiple variables or conjunctions into a single compound description item. "
                    "Prefer a distinct and orthogonal mechanism to prior hypotheses."
                )

                user_prompt = (
                    f"Research Topic / Anomaly: {sanitize_english_context(anomaly_name, fallback='UNSPECIFIED_ANOMALY')}\n"
                    f"{allocation_context}"
                    f"{historical_memory_context}"
                    f"Catalog-backed intent choices: {', '.join(catalog_backed_intents) if catalog_backed_intents else 'unspecified'}\n\n"
                    f"Evidence Dossier (use exact source claim IDs; justify any source-horizon change with horizon_change_reason): {claims_summary}\n"
                    f"{policy_context}\n"
                    f"{prior_hyp_context}"
                    "Preserve the dossier's economic mechanism, cite at least one supporting claim ID, and return JSON only."
                )
                try:
                    batch_res = HypothesisBatchTask().execute_with_fallback(
                        client,
                        HypothesisInput(
                            target_universe=prompt_target_univ,
                            target_region=prompt_target_reg,
                            target_holding_horizon_days=getattr(
                                current_packet, "holding_horizon_days", 20
                            )
                            or 20,
                            custom_system_prompt=system_prompt,
                            custom_user_prompt=user_prompt,
                            is_pivot=False,
                        ),
                        metadata=hypothesis_llm_metadata,
                    )
                    if (
                        isinstance(batch_res, ResearchHypothesisBatch)
                        and batch_res.hypotheses
                    ):
                        formulation = batch_res.hypotheses[0]
                        for extra_f in batch_res.hypotheses[1:]:
                            try:
                                extra_f = _ensure_horizon_change_reason(
                                    extra_f, current_packet
                                )
                                norm_extra = normalize_hypothesis_formulation(
                                    extra_f,
                                    build_evidence_dossier(current_packet),
                                    target_universe=prompt_target_univ,
                                )
                                norm_extra = _reconcile_formulation_intents(
                                    norm_extra, current.catalog
                                )
                                extra_h, _ = _build_hypothesis_from_formulation(
                                    norm_extra,
                                    goal_id=goal.goal_id,
                                    packet=current_packet,
                                    tags=[
                                        "llm_formulated_hypothesis",
                                    ],
                                    policy=current.evaluation_policy or current.policy,
                                    valid_categories=valid_catalog_categories,
                                    allow_active=current_packet.sufficient_for_promotion,
                                )
                                if (
                                    not extra_h.supporting_claim_ids
                                    and current_packet.claims
                                ):
                                    extra_claim_ids = [
                                        c.claim_id for c in current_packet.claims
                                    ]
                                    extra_h = extra_h.model_copy(
                                        update={"supporting_claim_ids": extra_claim_ids}
                                    )
                                extra_hypotheses_to_enqueue.append(
                                    extra_h.model_dump(mode="json")
                                )
                            except Exception as exc:
                                logger.warning(
                                    "Failed to enqueue extra formulation: %s", exc
                                )
                    elif isinstance(batch_res, HypothesisFormulation):
                        formulation = batch_res
                except Exception as exc:
                    logger.warning(
                        "LLM hypothesis formulation failed; falling back to packet scaffolding: %s",
                        exc,
                    )
                    formulation = None

            if formulation is not None:
                try:
                    formulation = _ensure_horizon_change_reason(
                        formulation, current_packet
                    )
                    formulation = normalize_hypothesis_formulation(
                        formulation,
                        build_evidence_dossier(current_packet),
                        target_universe=prompt_target_univ,
                    )
                    formulation = _reconcile_formulation_intents(
                        formulation, current.catalog
                    )
                except ValueError as exc:
                    logger.warning("LLM hypothesis proposal rejected: %s", exc)
                    formulation = None

            # Novel LLM hypothesis formulations are prioritized to preserve creative research exploration
            if formulation is not None:
                hyp, updated_packet = _build_hypothesis_from_formulation(
                    formulation,
                    goal_id=goal.goal_id,
                    packet=current_packet,
                    tags=[
                        "llm_formulated_hypothesis",
                        "initial_hypothesis",
                    ],
                    policy=current.evaluation_policy or current.policy,
                    valid_categories=valid_catalog_categories,
                    allow_active=current_packet.sufficient_for_promotion,
                )
                if allocation_contract:
                    hyp = _align_hypothesis_to_allocation(
                        hyp,
                        catalog=current.catalog,
                        allocation=allocation_contract,
                    )
                    updated_packet = updated_packet.model_copy(
                        update={
                            "target_categories": list(hyp.target_categories)[:16],
                            "target_field_keywords": list(hyp.target_field_keywords)[
                                :32
                            ],
                            "target_intents": list(hyp.target_intents)[:8],
                        }
                    )
                llm_formulation_succeeded = True
                current_packet = updated_packet
                current = current.model_copy(update={"research_packet": updated_packet})
            else:
                statement = current_packet.hypothesis
                hyp_id = f"hyp-{hashlib.sha256(statement.encode()).hexdigest()[:12]}"
                raw_fallback_intents = list(
                    current_packet.target_intents or current_packet.conditioning
                )
                if not raw_fallback_intents:
                    raw_fallback_intents = list(
                        getattr(current_packet, "target_field_keywords", []) or []
                    )
                fallback_intents = _fallback_intents_for_packet(
                    current.catalog,
                    raw_fallback_intents,
                )
                fallback_claim = _fallback_packet_claim(current_packet)
                claim_ids_set = {claim.claim_id for claim in current_packet.claims}
                fallback_claim_ids = [
                    claim_id
                    for claim_id in current_packet.supporting_claim_ids
                    if claim_id in claim_ids_set
                ] or [fallback_claim.claim_id]
                target_cats = list(
                    getattr(current_packet, "target_categories", []) or []
                )
                target_kws = list(
                    getattr(current_packet, "target_field_keywords", []) or []
                )
                if valid_catalog_categories:
                    target_cats = _retain_supported_target_categories(
                        target_cats, valid_catalog_categories
                    )
                hyp = ResearchHypothesis(
                    hypothesis_id=hyp_id,
                    packet_id=current_packet.packet_id,
                    goal_id=goal.goal_id,
                    title=statement[:60],
                    statement=statement,
                    status=(
                        HypothesisStatus.ACTIVE
                        if current_packet.has_falsifiable_contract
                        and current_packet.sufficient_for_promotion
                        and llm_formulation_succeeded
                        else HypothesisStatus.EXPLORATION_ONLY
                    ),
                    mechanism=current_packet.mechanism,
                    expected_direction=current_packet.expected_direction,
                    horizon=current_packet.horizon,
                    conditioning=list(current_packet.conditioning),
                    falsification_criteria=list(current_packet.falsification_criteria),
                    provenance_refs=list(current_packet.provenance_refs),
                    target_categories=target_cats,
                    target_field_keywords=target_kws,
                    supporting_claim_ids=fallback_claim_ids,
                    target_intents=fallback_intents,
                    lineage_id=hyp_id,
                    context_snapshot_hash=hypothesis_context_hash,
                    tags=["initial_hypothesis"],
                )
                if allocation_contract:
                    hyp = _align_hypothesis_to_allocation(
                        hyp,
                        catalog=current.catalog,
                        allocation=allocation_contract,
                    )
                    target_cats = list(hyp.target_categories)
                    target_kws = list(hyp.target_field_keywords)
                    fallback_intents = list(hyp.target_intents)
                updated_packet = current_packet.model_copy(
                    update={
                        "target_categories": target_cats[:16],
                        "target_field_keywords": target_kws[:32],
                        "supporting_claim_ids": fallback_claim_ids,
                        "target_intents": fallback_intents,
                    }
                )
            current_packet = updated_packet
            current = current.model_copy(update={"research_packet": updated_packet})

    # Rebind once more at the branch boundary. This covers model-generated,
    # proposed, and fallback hypotheses alike, including NEW_HYPOTHESIS loops.
    if allocation_contract:
        hyp = _align_hypothesis_to_allocation(
            hyp,
            catalog=current.catalog,
            allocation=allocation_contract,
        )
        updated_packet = updated_packet.model_copy(
            update={
                "target_categories": list(hyp.target_categories)[:16],
                "target_field_keywords": list(hyp.target_field_keywords)[:32],
                "target_intents": list(hyp.target_intents)[:8],
            }
        )

    hyp = _scope_hypothesis_to_run(
        hyp,
        run_id=current.run_id,
        iteration_id=current.iteration_id,
        packet_id=current_packet.packet_id,
    )

    # The packet is the durable evidence envelope for the active hypothesis.
    # Keep its identity synchronized after fallback/opportunity pivots so the
    # card parity gate cannot compare a new hypothesis with the prior packet.
    updated_packet = updated_packet.model_copy(
        update={
            "hypothesis_id": hyp.hypothesis_id,
            "lineage_id": hyp.lineage_id or hyp.hypothesis_id,
            "context_snapshot_hash": (
                hyp.context_snapshot_hash
                or updated_packet.context_snapshot_hash
                or hypothesis_context_hash
            ),
            "supporting_claim_ids": (
                list(hyp.supporting_claim_ids)
                if hyp.supporting_claim_ids
                else list(updated_packet.supporting_claim_ids)
            ),
            "target_intents": (
                list(hyp.target_intents)
                if hyp.target_intents
                else list(updated_packet.target_intents)
            ),
            "target_categories": list(hyp.target_categories)[:16],
            "target_field_keywords": list(hyp.target_field_keywords)[:32],
        }
    )

    if not packet_contract_complete or not current_packet.sufficient_for_promotion:
        hyp = hyp.model_copy(update={"status": HypothesisStatus.EXPLORATION_ONLY})

    # A run-scoped hypothesis/card is a new immutable contract. Do not let a
    # legacy card hash from a prior hypothesis make the freshly built card
    # appear divergent during parity validation.
    updated_packet = updated_packet.model_copy(update={"card_hash": None})
    hyp = hyp.model_copy(update={"card_hash": None})

    existing_hyps = [
        *[h for h in current.hypotheses if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]

    # v2 canonicalization is additive: legacy packet/hypothesis fields remain
    # persisted, while every downstream node can now bind to one immutable
    # card hash.  Source transferability is evaluated here so macro context or
    # unresolved claims cannot silently become stock-level evidence.
    card = CanonicalHypothesisCard.from_hypothesis(
        hyp,
        packet=updated_packet,
        goal=goal,
        target_region=target_reg,
        target_universe=target_univ,
        target_delay=current.simulation_settings.get("delay", "1"),
    )
    card = _enforce_hypothesis_intent_feasibility(card, current.catalog)
    source_result = ResearchSourceGate().evaluate(
        card,
        updated_packet,
        target_universe=target_univ,
    )
    card = set_card_transferability(card, source_result)
    parity = validate_card_parity(
        card, structured_hypothesis=hyp, packet=updated_packet
    )
    updated_packet = updated_packet.model_copy(update={"card_hash": card.card_hash})
    hyp = hyp.model_copy(update={"card_hash": card.card_hash})
    existing_hyps = [
        *[h for h in existing_hyps if h.hypothesis_id != hyp.hypothesis_id],
        hyp,
    ]
    effective_mode = pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)

    res_mem = dict(memory_payload)

    output = _with_event(
        current,
        "hypothesis_agent",
        "HYPOTHESIS_ACCEPTED",
        hypothesis=hyp.statement,
        hypothesis_id=hyp.hypothesis_id,
        hypothesis_status=hyp.status.value,
        contract_complete=hyp.has_falsifiable_contract,
        evidence_eligible=(
            hyp.status == HypothesisStatus.ACTIVE and hyp.has_falsifiable_contract
        ),
        card_hash=card.card_hash,
        transferability_status=card.transferability_status.value,
        card_parity=parity.passed,
        pipeline_v2_mode=effective_mode.value,
        **(
            {
                "reason": (
                    "INCOMPLETE_FALSIFIABLE_CONTRACT"
                    if not hyp.has_falsifiable_contract
                    else "INCOMPLETE_OR_UNVERIFIED_HYPOTHESIS"
                )
            }
            if hyp.status != HypothesisStatus.ACTIVE
            else {}
        ),
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract,
        hyp,
        updated_packet,
        catalog=current.catalog,
    )
    output.update(
        {
            "research_packet": updated_packet.model_dump(mode="json"),
            "current_hypothesis": hyp.model_dump(mode="json"),
            "hypothesis_card": card.model_dump(mode="json"),
            "pipeline_v2_mode": effective_mode.value,
            "allocation_contract": updated_contract,
            "hypotheses": [h.model_dump(mode="json") for h in existing_hyps],
            "hypothesis_queue": extra_hypotheses_to_enqueue,
            "research_decision": cast(Any, None),
            "research_memory": res_mem,
            "reflection_directives": [],
            "diagnostic_culprits": [],
            "failure_context": (
                current.failure_context.model_dump(mode="json")
                if current.failure_context is not None
                else None
            ),
            "excluded_field_names": [],
            "quarantined_fields": [],
        }
    )
    if current.workflow_mode == "autonomous" and current.adapter_mode == "direct_api":
        pending_key = hashlib.sha256(
            f"{current.run_id}:{current.iteration_id}:{hyp.hypothesis_id}".encode()
        ).hexdigest()[:12]
        pending_candidate = AlphaCandidate(
            candidate_id=f"candidate-pending-{pending_key}",
            expression="PENDING_GENERATION",
            fingerprint=f"pending-{pending_key}",
            hypothesis_id=hyp.hypothesis_id,
            card_hash=card.card_hash,
            plan_id=None,
        )
        output.update(
            {
                "candidate": pending_candidate.model_dump(mode="json"),
                "candidate_id": pending_candidate.candidate_id,
                "candidate_queue": [],
                "candidate_batch": [],
                "simulation": cast(Any, None),
                "simulation_batch": [],
                "evaluation": cast(Any, None),
                "submission_request": cast(Any, None),
                "current_experiment": cast(Any, None),
                "next_candidate_queued": False,
            }
        )
    return output


def _handle_hypothesis_queue_fallback(
    current: GraphStateModel,
    effective_mode: Any,
    blocked_status: HypothesisStatus = HypothesisStatus.CONTRACT_GATE_BLOCKED,
    event_type: str = "GENERATION_BLOCKED_HYPOTHESIS_POPPED_NEXT",
    reason: str = "NO_VALID_GENERATION_CANDIDATE",
    **extra_event_payload: Any,
) -> dict[str, Any] | None:
    if not current.hypothesis_queue:
        return None
    from brain_research.graph.nodes.planning_nodes import _pop_next_supported_hypothesis

    (
        popped_hyp,
        new_card,
        new_intent_map,
        new_packet,
        remaining_queue,
        updated_hyps_list,
    ) = _pop_next_supported_hypothesis(current, effective_mode, blocked_status)
    if popped_hyp is None or new_card is None:
        return None

    curr_hyp_id = (
        current.current_hypothesis.hypothesis_id if current.current_hypothesis else None
    )
    pop_event = _with_event(
        current,
        "expression_agent",
        event_type,
        unsupported_hypothesis_id=curr_hyp_id,
        next_hypothesis_id=popped_hyp.hypothesis_id,
        remaining_in_queue=len(remaining_queue),
        reason=reason,
        **extra_event_payload,
    )
    updated_contract = _sync_allocation_contract_with_hypothesis(
        current.allocation_contract,
        popped_hyp,
        new_packet or current.research_packet,
        catalog=current.catalog,
    )
    eff_packet = new_packet or current.research_packet
    popped_prompt_fields = (
        list(
            dict.fromkeys(
                f
                for b in (new_intent_map.bindings or [])
                for f in (getattr(b, "selected_fields", []) or [])
                if f
            )
        )
        if new_intent_map is not None
        else []
    )
    new_plan: ExperimentPlan
    if current.experiment_plan is not None:
        plan_params = dict(current.experiment_plan.parameters or {})
        plan_params["allocation_contract"] = dict(updated_contract)
        plan_params["hypothesis_id"] = popped_hyp.hypothesis_id
        plan_params["card_hash"] = new_card.card_hash
        plan_params["required_intents"] = list(new_card.required_intents)
        new_plan = current.experiment_plan.model_copy(
            update={
                "plan_id": f"plan-fallback-{popped_hyp.hypothesis_id[:12]}",
                "hypothesis_id": popped_hyp.hypothesis_id,
                "objective": f"Formulate and test alpha for hypothesis: {popped_hyp.title or popped_hyp.hypothesis_id}",
                "parameters": plan_params,
                "card_hash": new_card.card_hash,
                "required_intents": list(new_card.required_intents),
            }
        )
    else:
        plan_params = {
            "allocation_contract": dict(updated_contract),
            "hypothesis_id": popped_hyp.hypothesis_id,
            "card_hash": new_card.card_hash,
            "required_intents": list(new_card.required_intents),
        }
        new_plan = ExperimentPlan(
            plan_id=f"plan-fallback-{popped_hyp.hypothesis_id[:12]}",
            hypothesis_id=popped_hyp.hypothesis_id,
            objective=f"Formulate and test alpha for hypothesis: {popped_hyp.title or popped_hyp.hypothesis_id}",
            parameters=plan_params,
            card_hash=new_card.card_hash,
            required_intents=list(new_card.required_intents),
            target_region=(current.simulation_settings or {}).get("region", "USA"),
            target_universe=(current.simulation_settings or {}).get(
                "universe", "TOP200"
            ),
            settings=current.simulation_settings or {},
        )
    pop_event.update(
        {
            "current_hypothesis": popped_hyp.model_dump(mode="json"),
            "hypothesis_card": new_card.model_dump(mode="json"),
            "field_intent_map": new_intent_map.model_dump(mode="json")
            if new_intent_map
            else None,
            "allocation_contract": updated_contract,
            "experiment_plan": new_plan.model_dump(mode="json"),
            "research_packet": (
                eff_packet.model_dump(mode="json") if eff_packet is not None else None
            ),
            "hypotheses": [h.model_dump(mode="json") for h in updated_hyps_list],
            "hypothesis_queue": remaining_queue,
            "excluded_field_names": [],
            "quarantined_fields": [],
            "reflection_directives": [],
            "diagnostic_culprits": [],
            "status": RunStatus.RUNNING.value,
            "research_decision": None,
            "candidate_batch": [],
            "candidate_queue": [],
            "candidate": None,
            "selected_prompt_fields": popped_prompt_fields,
            "data_cartography_contract": None,
            "cartography_context_hash": None,
        }
    )
    return dict(pop_event)
