"""Research and catalog ingestion nodes for autonomous research graph."""

from __future__ import annotations

from collections.abc import Callable

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.manager import ResearchManager
from brain_research.domain.alpha import BrainCatalog
from brain_research.domain.manager import ResearchAction, ResearchBudget
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    ExperimentDecision,
    ResearchGoal,
    ResearchPacket,
    RunStatus,
    SubmissionStatus,
)
from brain_research.graph.nodes.common import (
    ResearchProvider,
    _inject_memory_lessons_into_packet,
    _research_memory_from_payload,
    _with_event,
)
from brain_research.graph.nodes.hypothesis_nodes import _materialize_allocation_contract
from brain_research.graph.state import GraphState, GraphStateModel
from brain_research.graph.workflow import _load_policy

__all__ = ["_load_catalog", "_load_policy", "_research_agent", "_research_manager"]


def _load_catalog(
    catalog: BrainCatalog,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        import brain_research.graph.autonomous as auto

        mem_dict = auto._ensure_research_memory_loaded(current)
        output = _with_event(
            current,
            "load_catalog",
            "CATALOG_LOADED",
            catalog_version=catalog.catalog_version,
            field_count=len(catalog.fields),
            operator_count=len(catalog.operators),
        )
        output["catalog"] = catalog.model_dump(mode="json")
        if mem_dict:
            output["research_memory"] = mem_dict
        return output

    return node


def _research_agent(
    provider: ResearchProvider | None,
    seed_packet: ResearchPacket | None,
    research_agent: ResearchAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        import brain_research.graph.autonomous as auto

        mem_dict = auto._ensure_research_memory_loaded(current)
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
        goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=(
                f"Autonomous quantitative research for '{current.research_topic}'"
                if current.research_topic
                else "Autonomous data-driven quantitative alpha research"
            ),
            target_universe=target_univ,
            target_region=target_reg,
        )

        if research_agent is not None:
            eval_reasons = (
                current.evaluation.rejection_reasons if current.evaluation else None
            )
            packet = research_agent.resolve_packet(
                existing=current.research_packet,
                seed=seed_packet,
                topic=current.research_topic,
                provider=provider,
                rejection_reasons=eval_reasons or current.errors,
                memory=mem_dict or current.research_memory,
                goal=goal,
                catalog=current.catalog,
            )
        else:
            packet = seed_packet or current.research_packet
            if packet is None and provider is not None:
                packet = provider(current.research_topic)
        if packet is None:
            output = _with_event(
                current, "research_agent", "RESEARCH_BLOCKED", reason="NO_PACKET"
            )
            output["status"] = RunStatus.BLOCKED.value
            if mem_dict:
                output["research_memory"] = mem_dict
            return output

        if mem_dict and packet is not None:
            packet = _inject_memory_lessons_into_packet(packet, mem_dict)

        output = _with_event(
            current,
            "research_agent",
            "RESEARCH_PACKET_ACCEPTED",
            packet_id=packet.packet_id,
            source_count=len(packet.source_manifest),
            target_categories=list(packet.target_categories),
            target_field_keywords=list(packet.target_field_keywords),
            claim_previews=[claim.text[:300] for claim in packet.claims],
        )
        output.update(
            {
                "research_packet": packet.model_dump(mode="json"),
                "source_manifest": packet.source_manifest,
                "research_goal": goal.model_dump(mode="json"),
            }
        )
        if current.current_hypothesis and packet:
            curr_hyp = current.current_hypothesis
            is_fresh_packet = bool(
                (curr_hyp.packet_id and curr_hyp.packet_id != packet.packet_id)
                or (
                    current.research_packet is not None
                    and current.research_packet.packet_id != packet.packet_id
                )
            )
            if is_fresh_packet:
                output.update(
                    {
                        "current_hypothesis": None,
                        "hypothesis_card": None,
                        "field_intent_map": None,
                        "data_cartography_contract": None,
                        "cartography_context_hash": None,
                        "selected_prompt_fields": [],
                        "excluded_field_names": [],
                        "quarantined_fields": [],
                        "research_decision": None,
                    }
                )
            else:
                packet_claim_ids = (
                    [c.claim_id for c in packet.claims]
                    if packet.claims
                    else list(packet.supporting_claim_ids)
                )
                valid_claim_ids = set(packet_claim_ids)
                if packet_claim_ids and (
                    not curr_hyp.supporting_claim_ids
                    or not any(
                        cid in valid_claim_ids for cid in curr_hyp.supporting_claim_ids
                    )
                ):
                    updated_hyp = curr_hyp.model_copy(
                        update={
                            "supporting_claim_ids": packet_claim_ids[:8],
                            "target_categories": list(packet.target_categories[:16])
                            if packet.target_categories
                            else curr_hyp.target_categories,
                            "target_field_keywords": list(
                                packet.target_field_keywords[:32]
                            )
                            if packet.target_field_keywords
                            else curr_hyp.target_field_keywords,
                        }
                    )
                    output["current_hypothesis"] = updated_hyp.model_dump(mode="json")
        if mem_dict:
            output["research_memory"] = mem_dict
        return output

    return node


def _research_manager(
    manager: ResearchManager | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        goal = current.research_goal or ResearchGoal(
            goal_id=f"goal-{current.run_id}",
            description=(
                f"Autonomous quantitative research for '{current.research_topic}'"
                if current.research_topic
                else "Autonomous data-driven quantitative alpha research"
            ),
        )
        prior_consumed = (
            current.research_budget.experiments_consumed
            if current.research_budget
            else 0
        )
        if isinstance(current.research_memory, ResearchMemory):
            raw_memory = current.research_memory.model_dump(mode="json")
        elif isinstance(current.research_memory, dict):
            raw_memory = dict(current.research_memory)
        else:
            raw_memory = {}
        memory_counts = {
            key: len(value) if isinstance(value, list) else 0
            for key, value in raw_memory.items()
            if key in {"findings", "hypotheses", "experiments", "known_correlations"}
        }
        memory_exps_count = 0
        if raw_memory:
            raw_exps = raw_memory.get("experiments", [])
            if isinstance(raw_exps, list):
                current_run_matches = [
                    e
                    for e in raw_exps
                    if (isinstance(e, dict) and e.get("run_id") == current.run_id)
                    or (hasattr(e, "run_id") and getattr(e, "run_id") == current.run_id)
                ]
                other_run_matches = [
                    e
                    for e in raw_exps
                    if (
                        isinstance(e, dict)
                        and e.get("run_id")
                        and e.get("run_id") != current.run_id
                    )
                    or (
                        hasattr(e, "run_id")
                        and getattr(e, "run_id")
                        and getattr(e, "run_id") != current.run_id
                    )
                ]
                if current_run_matches:
                    memory_exps_count = len(current_run_matches)
                elif other_run_matches:
                    memory_exps_count = 0
                else:
                    memory_exps_count = len(raw_exps)

        consumed_exps = max(
            len(current.experiments),
            memory_exps_count,
            prior_consumed,
        )
        budget = current.research_budget or ResearchBudget(
            max_total_experiments=max(current.policy.limits.max_iterations * 5, 500),
            experiments_consumed=consumed_exps,
            max_hypotheses=goal.max_hypotheses,
            per_hypothesis_budget=goal.max_experiments_per_hypothesis,
        )
        object.__setattr__(budget, "experiments_consumed", consumed_exps)

        active_manager = manager or ResearchManager(
            memory=_research_memory_from_payload(current.research_memory)
            if current.research_memory
            else None,
            budget=budget,
        )
        alloc = active_manager.allocate(
            goal=goal,
            hypotheses=current.hypotheses,
            experiments=current.experiments,
            findings=current.findings,
            latest_robustness=current.robustness_report,
            latest_portfolio=current.portfolio_assessment,
            topic=current.research_topic,
            packet=current.research_packet,
            catalog=current.catalog,
            research_decision=current.research_decision,
        )
        # If allocating a fresh hypothesis exploration or transitioning to a new packet,
        # re-materialize allocation_contract to prevent stale candidate fields from leaking.
        is_fresh_allocation = (
            alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
            or current.research_decision
            in {"NEW_HYPOTHESIS", ExperimentDecision.NEW_HYPOTHESIS}
            or not current.allocation_contract
        )
        allocation_contract = (
            _materialize_allocation_contract(alloc, current.catalog)
            if is_fresh_allocation
            else (
                current.allocation_contract
                or _materialize_allocation_contract(alloc, current.catalog)
            )
        )
        output = _with_event(
            current,
            "research_manager",
            "RESEARCH_ALLOCATED",
            action=alloc.action.value,
            priority=alloc.priority,
            objective=alloc.objective,
            hypothesis_id=alloc.selected_hypothesis_id,
            branch_id=alloc.selected_branch_id,
            allocation_contract=allocation_contract,
            memory_counts=memory_counts,
        )
        manager_memory = active_manager.memory.model_dump(mode="json")
        preserved_memory = dict(raw_memory)
        for key, value in manager_memory.items():
            if key not in preserved_memory or value:
                preserved_memory[key] = value
        output.update(
            {
                "research_allocation": alloc.model_dump(mode="json"),
                "allocation_contract": allocation_contract,
                "research_budget": budget.model_dump(mode="json"),
                "research_goal": goal.model_dump(mode="json"),
                "research_memory": preserved_memory,
            }
        )
        if current.candidate:
            processed_statuses = {
                "EVALUATED",
                "SIMULATED",
                "DUPLICATE",
                "BLOCKED",
                "REJECTED_EARLY",
                "CONTRACT_GATE_BLOCKED",
            }
            cand_status = current.candidate.status
            cand_status_str = (
                cand_status.value if hasattr(cand_status, "value") else str(cand_status)
            )
            is_processed = (
                cand_status_str in processed_statuses
                or any(
                    getattr(e.candidate, "candidate_id", None)
                    == current.candidate.candidate_id
                    for e in current.experiments
                    if getattr(e, "candidate", None)
                )
                or (
                    getattr(current.evaluation, "candidate_id", None)
                    == current.candidate.candidate_id
                    if current.evaluation
                    else False
                )
            )
            if is_processed:
                output["candidate"] = None
                output["candidate_id"] = None
        if alloc.action == ResearchAction.TERMINATE:
            output["status"] = (
                RunStatus.COMPLETED.value
                if current.submission
                and current.submission.status == SubmissionStatus.SUCCEEDED
                else RunStatus.BLOCKED.value
            )
        return output

    return node
