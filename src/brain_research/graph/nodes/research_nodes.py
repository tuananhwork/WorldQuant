"""Research and catalog ingestion nodes for autonomous research graph."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, cast

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.manager import ResearchManager
from brain_research.domain.alpha_default_catalog import BrainCatalog
from brain_research.domain.manager import ResearchAction, ResearchBudget
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import ExperimentDecision
from brain_research.domain.models_core import RunStatus, SubmissionStatus
from brain_research.domain.models_research import (
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
)
from brain_research.graph.nodes.common import (
    ResearchProvider,
    _inject_memory_lessons_into_packet,
    _is_processed_candidate,
    _research_memory_from_payload,
    _target_scope,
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


def _research_goal(
    current: GraphStateModel, target_univ: str, target_reg: str
) -> ResearchGoal:
    """The active research goal, or an autonomous default scoped to the target."""
    return current.research_goal or ResearchGoal(
        goal_id=f"goal-{current.run_id}",
        description=(
            f"Autonomous quantitative research for '{current.research_topic}'"
            if current.research_topic
            else "Autonomous data-driven quantitative alpha research"
        ),
        target_universe=target_univ,
        target_region=target_reg,
    )


def _fresh_packet_reset() -> dict[str, Any]:
    """State fields cleared when a new research packet supersedes the hypothesis."""
    return {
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


def _rebind_hypothesis_claims(
    curr_hyp: ResearchHypothesis, packet: ResearchPacket
) -> ResearchHypothesis | None:
    """Re-point the hypothesis at the packet's claims when none of its own resolve."""
    packet_claim_ids = (
        [c.claim_id for c in packet.claims]
        if packet.claims
        else list(packet.supporting_claim_ids)
    )
    valid_claim_ids = set(packet_claim_ids)
    if packet_claim_ids and (
        not curr_hyp.supporting_claim_ids
        or not any(cid in valid_claim_ids for cid in curr_hyp.supporting_claim_ids)
    ):
        return curr_hyp.model_copy(
            update={
                "supporting_claim_ids": packet_claim_ids[:8],
                "target_categories": list(packet.target_categories[:16])
                if packet.target_categories
                else curr_hyp.target_categories,
                "target_field_keywords": list(packet.target_field_keywords[:32])
                if packet.target_field_keywords
                else curr_hyp.target_field_keywords,
            }
        )
    return None


def _resolve_research_packet(
    current: GraphStateModel,
    goal: ResearchGoal,
    mem_dict: Any,
    provider: ResearchProvider | None,
    seed_packet: ResearchPacket | None,
    research_agent: ResearchAgent | None,
) -> ResearchPacket | None:
    """Resolve the research packet via the research agent or the seed/provider."""
    if research_agent is not None:
        eval_reasons = (
            current.evaluation.rejection_reasons if current.evaluation else None
        )
        return research_agent.resolve_packet(
            existing=current.research_packet,
            seed=seed_packet,
            topic=current.research_topic,
            provider=provider,
            rejection_reasons=eval_reasons or current.errors,
            memory=mem_dict or current.research_memory,
            goal=goal,
            catalog=current.catalog,
        )
    packet = seed_packet or current.research_packet
    if packet is None and provider is not None:
        packet = provider(current.research_topic)
    return packet


def _reconcile_current_hypothesis(
    current: GraphStateModel, packet: ResearchPacket, output: GraphState
) -> None:
    """Reset or re-bind the active hypothesis against the accepted packet."""
    curr_hyp = current.current_hypothesis
    if curr_hyp is None:
        return
    is_fresh_packet = bool(
        (curr_hyp.packet_id and curr_hyp.packet_id != packet.packet_id)
        or (
            current.research_packet is not None
            and current.research_packet.packet_id != packet.packet_id
        )
    )
    if is_fresh_packet:
        output.update(cast(Any, _fresh_packet_reset()))
        return
    updated_hyp = _rebind_hypothesis_claims(curr_hyp, packet)
    if updated_hyp is not None:
        output["current_hypothesis"] = updated_hyp.model_dump(mode="json")


def _research_agent(
    provider: ResearchProvider | None,
    seed_packet: ResearchPacket | None,
    research_agent: ResearchAgent | None = None,
) -> Callable[[GraphState], GraphState]:
    def node(state: GraphState) -> GraphState:
        current = GraphStateModel.from_state(state)
        import brain_research.graph.autonomous as auto

        mem_dict = auto._ensure_research_memory_loaded(current)
        target_univ, target_reg = _target_scope(current)
        goal = _research_goal(current, target_univ, target_reg)
        packet = _resolve_research_packet(
            current, goal, mem_dict, provider, seed_packet, research_agent
        )
        if packet is None:
            output = _with_event(
                current, "research_agent", "RESEARCH_BLOCKED", reason="NO_PACKET"
            )
            output["status"] = RunStatus.BLOCKED.value
            if mem_dict:
                output["research_memory"] = mem_dict
            return output

        if mem_dict:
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
        _reconcile_current_hypothesis(current, packet, output)
        if mem_dict:
            output["research_memory"] = mem_dict
        return output

    return node


def _raw_memory_dict(current: GraphStateModel) -> dict[str, Any]:
    """Research memory as a plain dict, whatever its stored representation."""
    if isinstance(current.research_memory, ResearchMemory):
        return current.research_memory.model_dump(mode="json")
    if isinstance(current.research_memory, dict):
        return dict(current.research_memory)
    return {}


def _memory_experiment_count(raw_memory: dict[str, Any], run_id: str) -> int:
    """Experiments recorded for this run, ignoring other runs' memory."""
    raw_exps = raw_memory.get("experiments", []) if raw_memory else []
    if not isinstance(raw_exps, list):
        return 0

    def run_of(entry: Any) -> Any:
        return (
            entry.get("run_id")
            if isinstance(entry, dict)
            else getattr(entry, "run_id", None)
        )

    current_run = [e for e in raw_exps if run_of(e) == run_id]
    if current_run:
        return len(current_run)
    other_runs = [e for e in raw_exps if run_of(e) and run_of(e) != run_id]
    return 0 if other_runs else len(raw_exps)


def _manager_budget(
    current: GraphStateModel, goal: ResearchGoal, raw_memory: dict[str, Any]
) -> ResearchBudget:
    """The research budget with consumed experiments reconciled against state and memory."""
    prior_consumed = (
        current.research_budget.experiments_consumed if current.research_budget else 0
    )
    consumed_exps = max(
        len(current.experiments),
        _memory_experiment_count(raw_memory, current.run_id),
        prior_consumed,
    )
    budget = current.research_budget or ResearchBudget(
        max_total_experiments=max(current.policy.limits.max_iterations * 5, 500),
        experiments_consumed=consumed_exps,
        max_hypotheses=goal.max_hypotheses,
        per_hypothesis_budget=goal.max_experiments_per_hypothesis,
    )
    object.__setattr__(budget, "experiments_consumed", consumed_exps)
    return budget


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
        raw_memory = _raw_memory_dict(current)
        memory_counts = {
            key: len(value) if isinstance(value, list) else 0
            for key, value in raw_memory.items()
            if key in {"findings", "hypotheses", "experiments", "known_correlations"}
        }
        budget = _manager_budget(current, goal, raw_memory)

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
        if current.candidate and _is_processed_candidate(current):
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
