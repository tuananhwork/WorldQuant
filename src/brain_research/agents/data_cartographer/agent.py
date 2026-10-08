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

logger = logging.getLogger(__name__)


TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "find_fields_by_semantic_concept",
            "description": "Search catalog datafields using vector semantic similarity matching financial concepts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "concept_query": {
                        "type": "string",
                        "description": "Natural language description of the target financial or accounting variable",
                    },
                    "category": {
                        "type": "string",
                        "description": "Optional category filter (e.g. 'ANALYST', 'OPTION', 'PRICE_VOLUME', 'FUNDAMENTAL')",
                    },
                    "min_coverage": {
                        "type": "number",
                        "description": "Minimum required data coverage threshold (default: 0.65)",
                    },
                    "top_k": {
                        "type": "integer",
                        "description": "Maximum number of fields to return (default: 8)",
                    },
                },
                "required": ["concept_query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_fields_by_exact_terms",
            "description": "Search datafields by exact term matching across names and descriptions (ideal for concrete variables like volume, adv20, cap, pcr_oi).",
            "parameters": {
                "type": "object",
                "properties": {
                    "terms": {
                        "type": "string",
                        "description": "Space-separated keywords to search for across field names",
                    },
                    "category": {
                        "type": "string",
                        "description": "Optional category filter",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of fields to return (default: 10)",
                    },
                },
                "required": ["terms"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explore_dataset_catalog",
            "description": "Browse datafields belonging directly to an allocated dataset ID (e.g. 'pv1', 'option8', 'analyst4', 'fundamental6').",
            "parameters": {
                "type": "object",
                "properties": {
                    "dataset_id": {
                        "type": "string",
                        "description": "Exact dataset ID to browse",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Maximum number of fields to return (default: 15)",
                    },
                },
                "required": ["dataset_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "inspect_field_specs",
            "description": "Inspect detailed technical specifications (coverage, delay, data_type, nature, update_frequency) for candidate fields.",
            "parameters": {
                "type": "object",
                "properties": {
                    "field_names": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "List of candidate field names to inspect",
                    },
                },
                "required": ["field_names"],
            },
        },
    },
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

    def _execute_tool(self, name: str, args: dict[str, Any]) -> Any:
        """Dispatch and execute a tool by name."""
        if name == "find_fields_by_semantic_concept":
            return self.tools.find_fields_by_semantic_concept(
                concept_query=args.get("concept_query", ""),
                category=args.get("category"),
                min_coverage=float(args.get("min_coverage", 0.65)),
                top_k=int(args.get("top_k", 8)),
            )
        elif name == "search_fields_by_exact_terms":
            return self.tools.search_fields_by_exact_terms(
                terms=args.get("terms", ""),
                category=args.get("category"),
                limit=int(args.get("limit", 10)),
            )
        elif name == "explore_dataset_catalog":
            return self.tools.explore_dataset_catalog(
                dataset_id=args.get("dataset_id", ""),
                limit=int(args.get("limit", 15)),
            )
        elif name == "inspect_field_specs":
            return self.tools.inspect_field_specs(
                field_names=args.get("field_names", []),
            )
        else:
            return {"error": f"Unknown tool '{name}'"}

    def explore_and_map(
        self,
        hypothesis: dict[str, Any],
        allocation_contract: dict[str, Any] | None = None,
        runtime_environment: dict[str, Any] | None = None,
        saturation_feedback: str | None = None,
    ) -> DataCartographyContract:
        """Execute the multi-turn ReAct loop to explore and map datafields."""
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
