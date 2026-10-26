"""Data Cartography Node Flow Map:
  [Current Hypothesis & Concept Descriptions]
                      │
                      ▼
            [Hypothesis Present?] ───NO───► [CARTOGRAPHY_SKIPPED]
                      │
                     YES
                      ▼
     DataCartographerAgent.explore_and_map()
                      │
     ┌────────────────┴────────────────┐
     ▼                                 ▼
[Autonomous Tools: FTS5/Vector]   [Fallback Deterministic Tools]
     │                                 │
     └────────────────┬────────────────┘
                      ▼
     [Authoritative DataCartographyContract]
                      │
                      ▼
             (planner / expression)
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from brain_research.agents.data_cartographer.agent import (
    CartographyMappingError,
    DataCartographerAgent,
)
from brain_research.application.cartography_context import (
    cartography_context_identity,
    cartography_intent_map,
    restrict_cartography_contract,
)
from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.models import (
    DataCartographyContract,
    RunStatus,
)
from brain_research.graph.nodes.common import _with_event, typed_node
from brain_research.graph.state import GraphState, GraphStateModel, bound_errors
from brain_research.graph.workflow import _run_budget_expired

logger = logging.getLogger(__name__)


def _data_cartographer_agent(
    agent: DataCartographerAgent | None = None,
    llm_client: Any | None = None,
) -> Callable[[GraphState], GraphState]:
    """Factory creating the data_cartographer_agent node function (ADR-181).

    [ROLE]: Điều phối Agent tự hành khám phá trường dữ liệu khớp với ý niệm giả thuyết.
    [INPUTS]:
      - current.current_hypothesis: ResearchHypothesis (Ý niệm, mô tả biến, conditioning)
      - current.allocation_contract: dict[str, Any] (Hạn ngạch và mục tiêu dataset)
      - current.simulation_settings: dict[str, Any] (Universe, Delay)
    [DEEP DELEGATE]:
      - brain_research.agents.data_cartographer.agent.DataCartographerAgent
    [INVARIANTS]:
      - [GUARD:NO_HALLUCINATION] Trường dữ liệu được chọn bắt buộc tồn tại trong catalog thật.
      - [GUARD:MIN_COVERAGE] Tỷ lệ bao phủ khái niệm đạt chuẩn >= 0.65.
    [EVENTS]:
      - CARTOGRAPHY_SKIPPED, CARTOGRAPHY_EXPLORATION_COMPLETED
    """

    @typed_node
    def node(current: GraphStateModel) -> dict[str, Any]:
        if _run_budget_expired(current):
            output = _with_event(
                current,
                "data_cartographer_agent",
                "BUDGET_EXCEEDED",
                budget="duration",
            )
            output["status"] = RunStatus.BLOCKED.value
            output["errors"] = bound_errors(
                [*current.errors, "run duration budget exceeded before cartography"]
            )
            return dict(output)
        if current.status == RunStatus.BLOCKED:
            # [GUARD:UPSTREAM_BLOCKED] Hypothesis stage already blocked: no LLM call.
            blocked_output = _with_event(
                current,
                "data_cartographer_agent",
                "CARTOGRAPHY_SKIPPED",
                reason="UPSTREAM_BLOCKED",
            )
            blocked_output["status"] = RunStatus.BLOCKED.value
            return dict(blocked_output)
        if current.current_hypothesis is None:
            return dict(
                _with_event(
                    current,
                    "data_cartographer_agent",
                    "CARTOGRAPHY_SKIPPED",
                    reason="NO_CURRENT_HYPOTHESIS",
                )
            )

        active_catalog = resolve_active_catalog(current.catalog)

        # Build agent instance if not provided
        active_agent = agent
        if active_agent is None and llm_client is not None:
            active_agent = DataCartographerAgent(
                llm_client=llm_client,
                catalog=active_catalog,
                max_turns=6,
            )

        # Prepare input payload for exploration
        hyp_dict = current.current_hypothesis.model_dump(mode="json")
        alloc_dict = current.allocation_contract or {}
        runtime_env = {
            "target_region": current.simulation_settings.get("region", "USA"),
            "target_universe": current.simulation_settings.get("universe", "TOP3000")
            if current.simulation_settings
            else "TOP3000",
            "market_delay": current.simulation_settings.get("delay", 1)
            if current.simulation_settings
            else 1,
            "min_required_coverage": 0.65,
        }
        if current.hypothesis_card is not None and not hyp_dict.get(
            "target_atomic_concepts"
        ):
            hyp_dict["target_atomic_concepts"] = list(
                current.hypothesis_card.required_intents
            )

        # [GUARD:CARTOGRAPHY_DIVERSITY_INJECTION] Build dynamic saturation feedback from submitted OS alphas
        saturation_feedback: str | None = None
        mem = current.research_memory
        os_field_set: set[str] = set()
        submitted_pool: list[Any] = []
        if hasattr(mem, "submitted_alphas") and mem.submitted_alphas:
            submitted_pool = list(mem.submitted_alphas)
        elif isinstance(mem, dict) and mem.get("submitted_alphas"):
            submitted_pool = list(mem["submitted_alphas"])

        for sa in submitted_pool:
            if isinstance(sa, dict):
                for f in sa.get("fields", []):
                    if isinstance(f, str) and f.strip():
                        os_field_set.add(f.strip().lower())
            elif hasattr(sa, "fields"):
                for f in getattr(sa, "fields", []):
                    if isinstance(f, str) and f.strip():
                        os_field_set.add(f.strip().lower())

        if os_field_set:
            top_sat = sorted(list(os_field_set))[:15]
            saturation_feedback = (
                f"Saturated / Highly Utilized Fields across submitted alphas: {', '.join(top_sat)}. "
                "Where the economic hypothesis permits, prioritize orthogonal catalog fields with adequate cross-sectional coverage to avoid self-correlation."
            )

        restricted = sorted(
            {*current.excluded_field_names, *current.quarantined_fields}
        )
        if restricted:
            saturation_feedback = (
                f"{saturation_feedback or ''} Forbidden fields (excluded or "
                f"quarantined; the mapping is rejected if it uses any): "
                f"{', '.join(restricted)}."
            ).strip()

        # Execute autonomous exploration
        contract: DataCartographyContract | None = None
        failure_details: dict[str, Any] = {}
        if active_agent is not None:
            try:
                contract = active_agent.explore_and_map(
                    hypothesis=hyp_dict,
                    allocation_contract=alloc_dict,
                    runtime_environment=runtime_env,
                    saturation_feedback=saturation_feedback,
                )
            except Exception as agent_exc:
                if isinstance(agent_exc, CartographyMappingError):
                    failure_details = agent_exc.diagnostic.model_dump(mode="json")
                logger.warning(
                    "DataCartographerAgent exploration failed: %s", agent_exc
                )
                contract = None

        if contract is None or not contract.final_selected_fields:
            # [GUARD:FAIL_CLOSED] Fail-closed: Record cartography failure event and continue cleanly to next hypothesis (ADR-212)
            output = _with_event(
                current,
                "data_cartographer_agent",
                "DATA_CARTOGRAPHY_FAILED",
                reason=failure_details.get(
                    "reason", "LLM_SCHEMA_OR_EXPLORATION_FAILED"
                ),
                diagnostic=failure_details,
            )
            output["selected_prompt_fields"] = []
            output["data_cartography_contract"] = None
            output["cartography_context_hash"] = None
            output["candidate"] = None
            output["candidate_batch"] = []
            output["candidate_queue"] = []
            output["status"] = RunStatus.BLOCKED.value
            return dict(output)

        try:
            contract = restrict_cartography_contract(
                contract,
                active_catalog,
                [*current.excluded_field_names, *current.quarantined_fields],
            )
        except ValueError:
            failure_output: dict[str, Any] = dict(
                _with_event(
                    current,
                    "data_cartographer_agent",
                    "DATA_CARTOGRAPHY_FAILED",
                    reason="INVALID_OR_INCOMPLETE_MAPPING",
                )
            )
            failure_output.update(
                status=RunStatus.BLOCKED.value,
                selected_prompt_fields=[],
                data_cartography_contract=None,
                cartography_context_hash=None,
            )
            return failure_output

        output = _with_event(
            current,
            "data_cartographer_agent",
            "DATA_CARTOGRAPHY_COMPLETED",
            selected_fields=contract.final_selected_fields,
            concept_count=len(contract.mapped_concepts),
            grouping_field=contract.suggested_grouping_field,
        )

        # Update state: populate selected_prompt_fields directly from the authoritative contract
        output["selected_prompt_fields"] = list(contract.final_selected_fields)
        output["data_cartography_contract"] = contract.model_dump(mode="json")
        output["cartography_context_hash"] = cartography_context_identity(
            current.current_hypothesis,
            current.hypothesis_card,
            active_catalog,
            current.simulation_settings,
            [*current.excluded_field_names, *current.quarantined_fields],
        )
        if current.hypothesis_card is not None:
            intent_map = cartography_intent_map(
                contract, current.hypothesis_card, active_catalog
            )
            output["field_intent_map"] = intent_map.model_dump(mode="json")
            if not intent_map.covered_intents:
                output["status"] = RunStatus.BLOCKED.value
        if current.allocation_contract:
            merged_contract = dict(current.allocation_contract)
            merged_contract["candidate_fields"] = list(contract.final_selected_fields)
            merged_contract["allocation_candidate_fields"] = list(
                contract.final_selected_fields
            )
            output["allocation_contract"] = merged_contract

        return dict(output)

    return node
