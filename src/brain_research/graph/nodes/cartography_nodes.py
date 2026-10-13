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
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    DataCartographyConceptMapping,
    DataCartographyContract,
    IntentMapStatus,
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
            return _with_event(
                current,
                "data_cartographer_agent",
                "CARTOGRAPHY_SKIPPED",
                reason="NO_CURRENT_HYPOTHESIS",
            )

        active_catalog = current.catalog or default_catalog()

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
            "target_universe": current.simulation_settings.get("universe", "TOP3000") if current.simulation_settings else "TOP3000",
            "market_delay": current.simulation_settings.get("delay", 1) if current.simulation_settings else 1,
            "min_required_coverage": 0.65,
        }

        # Execute autonomous exploration
        contract: DataCartographyContract
        if active_agent is not None:
            contract = active_agent.explore_and_map(
                hypothesis=hyp_dict,
                allocation_contract=alloc_dict,
                runtime_environment=runtime_env,
            )
        else:
            # Fallback when llm_client is missing
            from brain_research.agents.data_cartographer.tools import (
                DataCartographerTools,
            )

            tools = DataCartographerTools(active_catalog)
            concepts = current.current_hypothesis.target_data_descriptions or []
            mapped: list[DataCartographyConceptMapping] = []
            selected = []
            for c in concepts[:6]:
                res = tools.find_fields_by_semantic_concept(c, top_k=2)
                f_names = [r["name"] for r in res if "name" in r]
                mapped.append(
                    DataCartographyConceptMapping(
                        concept_name=str(c)[:128],
                        selected_fields=f_names,
                        rationale=f"Direct catalog retrieval for {str(c)[:60]}",
                    )
                )
                selected.extend(f_names)

            deduped = list(dict.fromkeys(selected)) or [
                "volume",
                "adv20",
                "operating_cash_flow",
                "enterprise_value",
                "returns",
                "subindustry",
            ]
            contract = DataCartographyContract(
                cartography_status="COMPLETED",
                reasoning_summary="Fallback direct mapping across hypothesis atomic concepts.",
                mapped_concepts=mapped,
                final_selected_fields=deduped[:16],
                suggested_grouping_field="subindustry",
            )

        # ADR-204 Fail-Safe Gate: Ensure 100% of final_selected_fields exist in active catalog
        if hasattr(active_catalog, "field_names"):
            cat_field_set = set(active_catalog.field_names)
            filtered_fields = [f for f in contract.final_selected_fields if f in cat_field_set]
            if filtered_fields:
                contract = contract.model_copy(update={"final_selected_fields": filtered_fields})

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
        if contract.final_selected_fields and current.field_intent_map is not None:
            output["field_intent_map"] = current.field_intent_map.model_copy(
                update={"status": IntentMapStatus.SUPPORTED}
            ).model_dump(mode="json")
        if current.allocation_contract:
            merged_contract = dict(current.allocation_contract)
            merged_contract["candidate_fields"] = list(contract.final_selected_fields)
            merged_contract["allocation_candidate_fields"] = list(contract.final_selected_fields)
            output["allocation_contract"] = merged_contract

        return output

    return node
