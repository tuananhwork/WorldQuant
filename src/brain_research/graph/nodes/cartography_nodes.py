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

from brain_research.agents.data_cartographer.agent import DataCartographerAgent
from brain_research.application.cartography_context import (
    cartography_context_identity,
    cartography_intent_map,
)
from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.models import (
    DataCartographyContract,
    RunStatus,
)
from brain_research.graph.nodes.common import _with_event, typed_node
from brain_research.graph.state import GraphState, GraphStateModel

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
            "target_universe": current.simulation_settings.get("universe", "TOP3000") if current.simulation_settings else "TOP3000",
            "market_delay": current.simulation_settings.get("delay", 1) if current.simulation_settings else 1,
            "min_required_coverage": 0.65,
        }
        if current.hypothesis_card is not None:
            hyp_dict["target_atomic_concepts"] = list(current.hypothesis_card.required_intents)

        # Execute autonomous exploration
        contract: DataCartographyContract | None = None
        if active_agent is not None:
            try:
                contract = active_agent.explore_and_map(
                    hypothesis=hyp_dict,
                    allocation_contract=alloc_dict,
                    runtime_environment=runtime_env,
                )
            except Exception as agent_exc:
                logger.warning("DataCartographerAgent exploration failed: %s", agent_exc)
                contract = None

        if contract is None or not contract.final_selected_fields:
            # [GUARD:FAIL_CLOSED] Fail-closed: Record cartography failure event and continue cleanly (ADR-212)
            output = _with_event(
                current,
                "data_cartographer_agent",
                "DATA_CARTOGRAPHY_FAILED",
                reason="LLM_SCHEMA_OR_EXPLORATION_FAILED",
            )
            output["selected_prompt_fields"] = []
            output["data_cartography_contract"] = None
            output["cartography_context_hash"] = None
            output["status"] = RunStatus.BLOCKED.value
            return dict(output)

        # ADR-204 Fail-Safe Gate: Ensure 100% of final_selected_fields exist in active catalog
        if hasattr(active_catalog, "field_names"):
            cat_field_set = set(active_catalog.field_names)
            filtered_fields = [f for f in contract.final_selected_fields if f in cat_field_set]
            contract = contract.model_copy(update={"final_selected_fields": filtered_fields})

        # [GUARD:QUARANTINE] Purge quarantined fields from cartographer output
        quarantined = {str(f).strip().lower() for f in (current.quarantined_fields or [])}
        if quarantined and contract.final_selected_fields:
            sanitized_fields = [
                f for f in contract.final_selected_fields if str(f).strip().lower() not in quarantined
            ]
            contract = contract.model_copy(update={"final_selected_fields": sanitized_fields})

        excluded = {name.lower() for name in current.excluded_field_names}
        fields = [name for name in contract.final_selected_fields if name.lower() not in excluded]
        mapped = [mapping.model_copy(update={"selected_fields": [name for name in mapping.selected_fields if name in fields]})
                  for mapping in contract.mapped_concepts
                  if any(name in fields for name in mapping.selected_fields)]
        if not fields or len(mapped) != len(contract.mapped_concepts) or contract.cartography_status != "COMPLETED":
            failure_output: dict[str, Any] = dict(_with_event(current, "data_cartographer_agent", "DATA_CARTOGRAPHY_FAILED", reason="INVALID_OR_INCOMPLETE_MAPPING"))
            failure_output.update(status=RunStatus.BLOCKED.value, selected_prompt_fields=[], data_cartography_contract=None, cartography_context_hash=None)
            return failure_output
        contract = contract.model_copy(update={"final_selected_fields": fields, "mapped_concepts": mapped})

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
            current.current_hypothesis, current.hypothesis_card, active_catalog,
            current.simulation_settings, [*current.excluded_field_names, *current.quarantined_fields],
        )
        if current.hypothesis_card is not None:
            intent_map = cartography_intent_map(contract, current.hypothesis_card)
            output["field_intent_map"] = intent_map.model_dump(mode="json")
            if intent_map.missing_intents:
                output["status"] = RunStatus.BLOCKED.value
        if current.allocation_contract:
            merged_contract = dict(current.allocation_contract)
            merged_contract["candidate_fields"] = list(contract.final_selected_fields)
            merged_contract["allocation_candidate_fields"] = list(contract.final_selected_fields)
            output["allocation_contract"] = merged_contract

        return dict(output)

    return node
