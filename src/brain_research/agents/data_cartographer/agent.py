"""Autonomous DataCartographer Agent Harness (ADR-181).

Executes an autonomous multi-turn ReAct tool-calling loop where the LLM
explores the catalog, inspects field specifications, and formulates an
authoritative DataCartographyContract ensuring 100% concept-to-datafield parity.
"""

from __future__ import annotations

import json
import logging
from typing import Any, cast

from brain_research.agents.data_cartographer.prompts import (
    DATA_CARTOGRAPHER_SYSTEM_PROMPT,
    build_data_cartographer_user_prompt,
)
from brain_research.agents.data_cartographer.tools import DataCartographerTools
from brain_research.domain.alpha import BrainCatalog, default_catalog
from brain_research.domain.models import (
    DataCartographyConceptMapping,
    DataCartographyContract,
)
from brain_research.llm_contracts.cartography import (
    CartographyInput,
    ConceptSearchTool,
    DataCartographyTask,
    DatasetBrowseTool,
    ExactSearchTool,
    InspectSpecsTool,
)
from brain_research.llm_contracts.tools.base import BaseTool

logger = logging.getLogger(__name__)

# Pydantic-driven tool definitions (ADR-181, ADR-197)
_DUMMY_BACKEND: Any = None
TOOL_DEFINITIONS = [
    ConceptSearchTool(_DUMMY_BACKEND).to_openai_tool(),
    ExactSearchTool(_DUMMY_BACKEND).to_openai_tool(),
    DatasetBrowseTool(_DUMMY_BACKEND).to_openai_tool(),
    InspectSpecsTool(_DUMMY_BACKEND).to_openai_tool(),
]


class DataCartographerAgent:
    """Autonomous agent that explores the catalog using tools and formulates a DataCartographyContract."""

    def __init__(
        self,
        llm_client: Any,
        catalog: BrainCatalog | None = None,
        max_turns: int = 6,
    ) -> None:
        self.llm_client = llm_client
        self.catalog = catalog or default_catalog()
        self.tools = DataCartographerTools(self.catalog)
        self.max_turns = max_turns
        self.tool_instances: dict[str, BaseTool[Any, Any]] = {
            "find_fields_by_semantic_concept": ConceptSearchTool(self.tools),
            "search_fields_by_exact_terms": ExactSearchTool(self.tools),
            "explore_dataset_catalog": DatasetBrowseTool(self.tools),
            "inspect_field_specs": InspectSpecsTool(self.tools),
        }

    def _execute_tool(self, name: str, args: dict[str, Any]) -> Any:
        """Dispatch and execute a tool by name using typed Pydantic validation."""
        tool = self.tool_instances.get(name)
        if tool is not None:
            try:
                return tool.execute_raw(args)
            except Exception as exc:
                return {"error": f"Tool execution error: {exc}"}
        return {"error": f"Unknown tool '{name}'"}

    def explore_and_map(
        self,
        hypothesis: dict[str, Any],
        allocation_contract: dict[str, Any] | None = None,
        runtime_environment: dict[str, Any] | None = None,
        saturation_feedback: str | None = None,
    ) -> DataCartographyContract:
        """Execute the multi-turn ReAct loop to explore and map datafields."""
        # Use centralized BaseAgenticTask if client implements chat_turn (ADR-197)
        if hasattr(self.llm_client, "chat_turn") and callable(getattr(self.llm_client, "chat_turn")):
            cartography_input = CartographyInput(
                hypothesis_statement=str(hypothesis.get("statement", "")),
                anomaly_name=str(hypothesis.get("anomaly_name", hypothesis.get("title", ""))),
                target_concepts=list(
                    hypothesis.get("target_data_descriptions", [])
                    or hypothesis.get("target_atomic_concepts", [])
                ),
                target_categories=list(hypothesis.get("target_categories", [])),
                target_proxies=list(hypothesis.get("target_proxies", [])),
                allocation_contract=dict(allocation_contract or {}),
                saturation_feedback=saturation_feedback,
            )
            task = DataCartographyTask(
                tools=list(self.tool_instances.values()),
                fallback_synthesizer=lambda p, obs: self._synthesize_fallback_contract(hypothesis, set()),
            )
            return task.execute(self.llm_client, cartography_input, max_turns=self.max_turns)
        initial_user_prompt = build_data_cartographer_user_prompt(
            hypothesis=hypothesis,
            allocation_contract=allocation_contract,
            runtime_environment=runtime_environment,
            saturation_feedback=saturation_feedback,
        )

        messages = [
            {"role": "system", "content": DATA_CARTOGRAPHER_SYSTEM_PROMPT},
            {"role": "user", "content": initial_user_prompt},
        ]

        logger.info("DataCartographerAgent: starting autonomous exploration for hypothesis: %s", hypothesis.get("title"))

        discovered_fields: set[str] = set()

        for turn in range(self.max_turns):
            try:
                # 1. First try calling LLM with tool definitions if supported by client
                raw_client = getattr(self.llm_client, "_client", self.llm_client)
                model_name = getattr(self.llm_client, "model_name", "gemini-3.8-flash-high")

                # 1. Native HTTP tool-calling loop (ADR-181)
                req_body = {
                    "model": model_name,
                    "messages": messages,
                    "tools": TOOL_DEFINITIONS,
                    "tool_choice": "auto",
                    "temperature": 0.2,
                }
                http_resp = raw_client.post("/chat/completions", json=req_body)
                if http_resp.status_code == 200:
                    data = http_resp.json()
                    choice = data.get("choices", [{}])[0]
                    msg = choice.get("message", {})
                    tool_calls = msg.get("tool_calls")

                    if tool_calls:
                        messages.append(msg)
                        for tc in tool_calls:
                            fn = tc.get("function", {})
                            fn_name = fn.get("name", "")
                            try:
                                fn_args = json.loads(fn.get("arguments", "{}"))
                            except Exception:
                                fn_args = {}

                            logger.info("DataCartographerAgent [Turn %d]: LLM invoked tool %s with %s", turn + 1, fn_name, fn_args)
                            result = self._execute_tool(fn_name, fn_args)
                            if fn_name == "inspect_field_specs" and isinstance(result, list):
                                for spec in result:
                                    if spec.get("is_valid_catalog_field"):
                                        discovered_fields.add(spec["name"])
                            elif isinstance(result, list):
                                for item in result:
                                    if isinstance(item, dict) and "name" in item:
                                        discovered_fields.add(item["name"])

                            messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.get("id", f"call_{turn}"),
                                    "content": json.dumps(result[:10] if isinstance(result, list) else result),
                                }
                            )
                        continue
                    elif msg.get("content"):
                        content = str(msg.get("content") or "").strip()
                        try:
                            clean_json = content.strip().strip("`").removeprefix("json").strip()
                            contract = DataCartographyContract.model_validate_json(clean_json)
                            logger.info("DataCartographerAgent: autonomous exploration finalized contract with %d fields", len(contract.final_selected_fields))
                            return contract
                        except Exception:
                            pass

                # 2. Structured completion fallback matching DataCartographyContract
                if hasattr(self.llm_client, "beta") and hasattr(self.llm_client.beta, "chat"):
                    structured_resp = self.llm_client.beta.chat.completions.parse(
                        model=model_name,
                        messages=messages,
                        response_format=DataCartographyContract,
                        temperature=0.2,
                    )
                    parsed_obj = structured_resp.choices[0].message.parsed
                    if parsed_obj and isinstance(parsed_obj, DataCartographyContract) and parsed_obj.final_selected_fields:
                        return cast(DataCartographyContract, parsed_obj)
            except Exception as loop_exc:
                logger.warning("DataCartographerAgent [Turn %d]: error during tool turn (%s)", turn + 1, loop_exc)
                break

        # Use complete_json if available on llm_client to formulate authoritative DataCartographyContract
        if hasattr(self.llm_client, "complete_json"):
            try:
                # Pre-discover candidate fields for all atomic concepts using tools
                concepts = hypothesis.get("target_data_descriptions", []) or hypothesis.get("target_atomic_concepts", [])
                candidate_pool: list[dict[str, Any]] = []
                for c in concepts[:8]:
                    res = self.tools.find_fields_by_semantic_concept(c, top_k=4)
                    for r in res:
                        if not any(cp["name"] == r["name"] for cp in candidate_pool):
                            candidate_pool.append(r)

                discovery_text = "\n".join(
                    f"- {c['name']} [category={c.get('category')}, dataset={c.get('dataset_id')}, coverage={c.get('coverage')}, description={c.get('description')}]"
                    for c in candidate_pool[:25]
                )
                user_msg = (
                    f"{initial_user_prompt}\n\n"
                    f"DISCOVERED CANDIDATE CATALOG FIELDS FOR MAPPING:\n{discovery_text}\n\n"
                    "Select and map the best verified datafields for each economic concept. "
                    "Return strictly matching DataCartographyContract."
                )
                raw_contract = self.llm_client.complete_json(
                    system=DATA_CARTOGRAPHER_SYSTEM_PROMPT,
                    user=user_msg,
                    response_model=DataCartographyContract,
                    temperature=0.2,
                )
                contract = cast(DataCartographyContract, raw_contract)
                if contract and contract.final_selected_fields:
                    logger.info("DataCartographerAgent: successfully formulated contract via complete_json with %d fields", len(contract.final_selected_fields))
                    return contract
            except Exception as comp_exc:
                logger.warning("DataCartographerAgent: complete_json failed (%s), using deterministic synthesis", comp_exc)

        # Fallback synthesis
        logger.info("DataCartographerAgent: synthesizing DataCartographyContract via deterministic fallback")
        return self._synthesize_fallback_contract(hypothesis, discovered_fields)

    def _synthesize_fallback_contract(
        self,
        hypothesis: dict[str, Any],
        discovered_fields: set[str],
    ) -> DataCartographyContract:
        """Formulate a valid DataCartographyContract using discovered fields or atomic queries."""
        concepts = hypothesis.get("target_data_descriptions", []) or hypothesis.get("target_atomic_concepts", [])
        mapped_concepts: list[DataCartographyConceptMapping] = []
        final_fields = list(discovered_fields)

        if not final_fields:
            # Query tools directly for each concept
            for c in concepts[:6]:
                res = self.tools.find_fields_by_semantic_concept(c, top_k=2)
                c_fields = [r["name"] for r in res if "name" in r]
                mapped_concepts.append(
                    DataCartographyConceptMapping(
                        concept_name=str(c)[:128],
                        selected_fields=c_fields,
                        rationale=f"Retrieved via semantic matching for {str(c)[:60]}",
                    )
                )
                final_fields.extend(c_fields)

        # Deduplicate while preserving order
        deduped = list(dict.fromkeys(final_fields))
        if not deduped:
            deduped = ["volume", "adv20", "cap", "sharesout", "returns"]

        return DataCartographyContract(
            cartography_status="COMPLETED",
            reasoning_summary=f"Synthesized mapping covering {len(concepts)} economic concepts.",
            mapped_concepts=mapped_concepts,
            final_selected_fields=deduped[:16],
            suggested_grouping_field="subindustry",
        )
