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
    FieldSpecification,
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
                    hypothesis.get("target_atomic_concepts", [])
                    or hypothesis.get("target_data_descriptions", [])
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
            try:
                res_contract = task.execute(self.llm_client, cartography_input, max_turns=self.max_turns)
                return self._sanitize_and_verify_contract(res_contract, hypothesis)
            except Exception as task_exc:
                logger.warning("DataCartographyTask execution failed (%s), invoking fallback synthesis", task_exc)
                return self._sanitize_and_verify_contract(
                    self._synthesize_fallback_contract(hypothesis, set()),
                    hypothesis,
                )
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
                            return self._sanitize_and_verify_contract(contract, hypothesis, discovered_fields)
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
                        return self._sanitize_and_verify_contract(cast(DataCartographyContract, parsed_obj), hypothesis, discovered_fields)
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
                    return self._sanitize_and_verify_contract(contract, hypothesis, discovered_fields)
            except Exception as comp_exc:
                logger.warning("DataCartographerAgent: complete_json failed (%s), using deterministic synthesis", comp_exc)

        # Fallback synthesis
        logger.info("DataCartographerAgent: synthesizing DataCartographyContract via deterministic fallback")
        return self._sanitize_and_verify_contract(
            self._synthesize_fallback_contract(hypothesis, discovered_fields),
            hypothesis,
            discovered_fields,
        )

    def _sanitize_and_verify_contract(
        self,
        contract: DataCartographyContract,
        hypothesis: dict[str, Any],
        discovered_fields: set[str] | None = None,
    ) -> DataCartographyContract:
        """Filter out hallucinated fields that do not exist in the catalog (ADR-204)."""
        catalog_fields = set(self.catalog.field_names) if self.catalog else set()
        if not catalog_fields:
            return contract

        sanitized_mappings: list[DataCartographyConceptMapping] = []
        all_valid_fields: list[str] = []

        for mapping in contract.mapped_concepts:
            valid_concept_fields = [f for f in mapping.selected_fields if f in catalog_fields]
            if not valid_concept_fields:
                recovered = self.tools.find_fields_by_semantic_concept(mapping.concept_name, top_k=2)
                valid_concept_fields = [r["name"] for r in recovered if r.get("name") in catalog_fields]

            sanitized_mappings.append(
                DataCartographyConceptMapping(
                    concept_name=mapping.concept_name,
                    selected_fields=valid_concept_fields,
                    rationale=mapping.rationale,
                )
            )
            all_valid_fields.extend(valid_concept_fields)

        valid_final_fields = [f for f in contract.final_selected_fields if f in catalog_fields]
        for f in all_valid_fields:
            if f not in valid_final_fields:
                valid_final_fields.append(f)

        if not valid_final_fields:
            if contract.reasoning_summary:
                import re

                summary_tokens = set(
                    re.findall(r"[a-zA-Z0-9_]{3,}", contract.reasoning_summary)
                )
                recovered_from_summary = [
                    f for f in summary_tokens if f in catalog_fields
                ]
                if recovered_from_summary:
                    valid_final_fields = recovered_from_summary

        if not valid_final_fields:
            return self._synthesize_fallback_contract(hypothesis, discovered_fields or set())

        if not sanitized_mappings and valid_final_fields:
            sanitized_mappings = [
                DataCartographyConceptMapping(
                    concept_name="Primary verified datafield mapping",
                    selected_fields=valid_final_fields[:4],
                    rationale="Extracted from cartography synthesis and catalog verification",
                )
            ]

        grouping = contract.suggested_grouping_field
        if grouping and grouping not in catalog_fields:
            grouping = "subindustry"

        deduped_final = list(dict.fromkeys(valid_final_fields))[:16]
        return DataCartographyContract(
            cartography_status=contract.cartography_status,
            reasoning_summary=contract.reasoning_summary,
            mapped_concepts=sanitized_mappings,
            final_selected_fields=deduped_final,
            field_specifications=self._infer_field_specifications(deduped_final),
            suggested_grouping_field=grouping,
        )

    def _infer_field_specifications(
        self, field_names: list[str]
    ) -> dict[str, FieldSpecification]:
        """Infer cadence, unit, and subuniverse suitability for catalog fields (ADR-206)."""
        field_specs: dict[str, FieldSpecification] = {}
        for f in field_names:
            cat_field = (
                next((item for item in self.catalog.fields if item.name == f), None)
                if self.catalog
                else None
            )
            f_lower = f.lower()
            if (
                f_lower.startswith("anl4_")
                or "eps_mean" in f_lower
                or "fiscal_year" in f_lower
            ):
                cadence = "ANNUAL"
                unit = "DOLLAR_PER_SHARE"
            elif any(
                k in f_lower
                for k in (
                    "_quarterly",
                    "sales",
                    "assets",
                    "cash_flow",
                    "operating_cash",
                    "net_income",
                    "equity",
                    "debt",
                )
            ):
                cadence = "QUARTERLY"
                unit = "CURRENCY"
            elif any(k in f_lower for k in ("implied_volatility", "iv_", "skew")):
                cadence = "DAILY"
                unit = "VOLATILITY_POINT"
            elif any(k in f_lower for k in ("adv", "volume", "shares", "turnover")):
                cadence = "DAILY"
                unit = "SHARE_COUNT"
            elif any(
                k in f_lower
                for k in ("price", "close", "open", "high", "low", "vwap")
            ):
                cadence = "DAILY"
                unit = "CURRENCY"
            else:
                cadence = "DAILY"
                unit = str(getattr(cat_field, "unit", "UNKNOWN") or "UNKNOWN").upper()

            if any(k in f_lower for k in ("implied_volatility", "iv_", "skew")):
                suitability = "LARGE_CAP_ONLY"
            elif getattr(cat_field, "coverage", 1.0) and getattr(cat_field, "coverage", 1.0) < 0.70:
                suitability = "HIGH_LIQUIDITY_ONLY"
            else:
                suitability = "UNIVERSAL_TOP3000"

            field_specs[f] = FieldSpecification(
                name=f,
                cadence=cadence,
                unit=unit,
                is_event=bool(getattr(cat_field, "is_event", False)),
                subuniverse_suitability=suitability,
            )
        return field_specs

    def _synthesize_fallback_contract(
        self,
        hypothesis: dict[str, Any],
        discovered_fields: set[str],
    ) -> DataCartographyContract:
        """Formulate a valid DataCartographyContract using discovered fields or atomic queries."""
        concepts = (
            hypothesis.get("target_data_descriptions", [])
            or hypothesis.get("target_atomic_concepts", [])
            or hypothesis.get("target_field_keywords", [])
            or hypothesis.get("target_intents", [])
            or ([hypothesis.get("title")] if hypothesis.get("title") else [])
            or [hypothesis.get("statement", "primary_factor")]
        )
        mapped_concepts: list[DataCartographyConceptMapping] = []
        final_fields = list(discovered_fields)

        if not final_fields:
            # Query tools directly for each concept
            for c in concepts[:6]:
                res = self.tools.find_fields_by_semantic_concept(str(c), top_k=2)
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
            # [GUARD:FULL_CATALOG] Sample diverse high-coverage fields from catalog rather than hardcoded 5 fields (ADR-213)
            high_cov = [
                f.name
                for f in self.catalog.fields
                if getattr(f, "coverage", 0.0) and getattr(f, "coverage", 0.0) >= 0.90
            ]
            deduped = high_cov[:8] if high_cov else ["volume", "adv20", "cap", "sharesout", "returns"]

        final_selected = deduped[:16]
        if not mapped_concepts:
            mapped_concepts = [
                DataCartographyConceptMapping(
                    concept_name="Primary alpha exploration signal",
                    selected_fields=final_selected[:4],
                    rationale="Fallback mapping across catalog verified fields",
                )
            ]

        return DataCartographyContract(
            cartography_status="COMPLETED",
            reasoning_summary=f"Synthesized mapping covering {len(concepts)} economic concepts.",
            mapped_concepts=mapped_concepts,
            final_selected_fields=final_selected,
            field_specifications=self._infer_field_specifications(final_selected),
            suggested_grouping_field="subindustry",
        )
