"""Autonomous DataCartographer Agent Harness (ADR-181).

Executes an autonomous multi-turn ReAct tool-calling loop where the LLM
explores the catalog, inspects field specifications, and formulates an
authoritative DataCartographyContract ensuring 100% concept-to-datafield parity.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, cast

from pydantic import BaseModel, ConfigDict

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


def _norm_concept(text: str | None) -> str:
    """Normalize a concept string for punctuation-, case-, and whitespace-invariant comparison."""
    if not text:
        return ""
    clean = re.sub(r"[^a-zA-Z0-9\s]+", " ", str(text).lower())
    return " ".join(clean.split())


# Pydantic-driven tool definitions (ADR-181, ADR-197)
_DUMMY_BACKEND: Any = None
TOOL_DEFINITIONS = [
    ConceptSearchTool(_DUMMY_BACKEND).to_openai_tool(),
    ExactSearchTool(_DUMMY_BACKEND).to_openai_tool(),
    DatasetBrowseTool(_DUMMY_BACKEND).to_openai_tool(),
    InspectSpecsTool(_DUMMY_BACKEND).to_openai_tool(),
]


class CartographyDiagnostic(BaseModel):
    model_config = ConfigDict(frozen=True)

    reason: str = "INVALID_CATALOG_MAPPING"
    invalid_fields: list[str]
    concepts: list[str]
    catalog_version: str


class CartographyMappingError(RuntimeError):
    def __init__(self, diagnostic: CartographyDiagnostic) -> None:
        self.diagnostic = diagnostic
        super().__init__(
            "Data cartography failed without a verified mapping: "
            + diagnostic.model_dump_json()
        )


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
        if hasattr(self.llm_client, "chat_turn") and callable(
            getattr(self.llm_client, "chat_turn")
        ):
            cartography_input = CartographyInput(
                hypothesis_statement=str(hypothesis.get("statement", "")),
                anomaly_name=str(
                    hypothesis.get("anomaly_name", hypothesis.get("title", ""))
                ),
                target_concepts=list(
                    hypothesis.get("target_atomic_concepts", [])
                    or hypothesis.get("target_data_descriptions", [])
                ),
                target_categories=list(hypothesis.get("target_categories", [])),
                target_proxies=list(hypothesis.get("target_proxies", [])),
                allocation_contract=dict(allocation_contract or {}),
                saturation_feedback=saturation_feedback,
                **(runtime_environment or {}),
            )
            task = DataCartographyTask(
                tools=list(self.tool_instances.values()),
            )
            try:
                res_contract = task.execute(
                    self.llm_client, cartography_input, max_turns=self.max_turns
                )
            except Exception as task_exc:
                raise RuntimeError(
                    "Data cartography failed without a verified mapping"
                ) from task_exc
            try:
                return self._sanitize_and_verify_contract(res_contract, hypothesis)
            except CartographyMappingError as mapping_error:
                suggested_fields: list[str] = []
                for prev_map in res_contract.mapped_concepts:
                    for prev_fname in prev_map.selected_fields:
                        if (
                            prev_fname
                            and prev_fname in self.catalog.field_names
                            and prev_fname not in suggested_fields
                        ):
                            suggested_fields.append(prev_fname)
                for prev_fname in res_contract.final_selected_fields:
                    if (
                        prev_fname
                        and prev_fname in self.catalog.field_names
                        and prev_fname not in suggested_fields
                    ):
                        suggested_fields.append(prev_fname)
                for concept in mapping_error.diagnostic.concepts:
                    try:
                        hits = self.tools.find_fields_by_semantic_concept(
                            concept, top_k=8
                        )
                        for h in hits:
                            fname = h.get("name")
                            if (
                                fname
                                and fname in self.catalog.field_names
                                and fname not in suggested_fields
                            ):
                                suggested_fields.append(fname)
                    except Exception:
                        logger.debug(
                            "Suppressed exception in explore_and_map()", exc_info=True
                        )
                        pass
                    try:
                        exact_hits = self.tools.search_fields_by_exact_terms(
                            concept, limit=8
                        )
                        for eh in exact_hits:
                            fname = eh.get("name")
                            if (
                                fname
                                and fname in self.catalog.field_names
                                and fname not in suggested_fields
                            ):
                                suggested_fields.append(fname)
                    except Exception:
                        logger.debug(
                            "Suppressed exception in explore_and_map()", exc_info=True
                        )
                        pass

                verified_sample = (
                    sorted(suggested_fields[:80])
                    if suggested_fields
                    else sorted(list(self.catalog.field_names)[:80])
                )

                corrected = self.llm_client.complete_json(
                    system=DATA_CARTOGRAPHER_SYSTEM_PROMPT,
                    user=json.dumps(
                        {
                            "hypothesis": hypothesis,
                            "previous_mapping": res_contract.model_dump(mode="json"),
                            "diagnostic": mapping_error.diagnostic.model_dump(
                                mode="json"
                            ),
                            "verified_fields": verified_sample,
                            "instruction": (
                                "The previous mapping used unverified or invalid fields: "
                                f"{mapping_error.diagnostic.invalid_fields}. "
                                "Retain all already-verified fields for valid concepts, and replace invalid fields "
                                "EXCLUSIVELY using the provided verified_fields list above. "
                                "Every mapped concept MUST use real verified catalog fields. "
                                "Each required target concept MUST appear as its own mapped concept "
                                "using its exact concept_name string; do not paraphrase, merge or extend it."
                            ),
                        }
                    ),
                    response_model=DataCartographyContract,
                    temperature=0.1,
                )
                try:
                    corrected = DataCartographyContract.model_validate(corrected)
                except ValueError as exc:
                    raise mapping_error from exc
                preserved_mappings = list(res_contract.mapped_concepts)
                if mapping_error.diagnostic.reason == "MISSING_ATOMIC_MEASUREMENTS":
                    # Only concepts named in the hypothesis are binding; a paraphrased
                    # or merged concept name is replaced by the exact required name.
                    required_norms = {
                        _norm_concept(c)
                        for c in hypothesis.get("target_atomic_concepts") or []
                        if c
                    }
                    preserved_mappings = [
                        m
                        for m in preserved_mappings
                        if _norm_concept(m.concept_name) in required_norms
                    ]
                previous_norm_set = {
                    _norm_concept(m.concept_name)
                    for m in preserved_mappings
                    if m.concept_name
                }
                corrected_norm_set = {
                    _norm_concept(m.concept_name)
                    for m in corrected.mapped_concepts
                    if m.concept_name
                }
                if not previous_norm_set <= corrected_norm_set:
                    raise mapping_error
                for previous in preserved_mappings:
                    prev_norm = _norm_concept(previous.concept_name)
                    replacement_fields = {
                        field
                        for mapping in corrected.mapped_concepts
                        if _norm_concept(mapping.concept_name) == prev_norm
                        for field in mapping.selected_fields
                    }
                    verified_dependencies = (
                        set(previous.selected_fields) & self.catalog.field_names
                    )
                    composite_keywords = {
                        "margin",
                        "ratio",
                        "dispersion",
                        "dso",
                        "dpo",
                        "spread",
                    }
                    is_composite = any(
                        re.search(rf"\b{k}\b", prev_norm, re.IGNORECASE)
                        for k in composite_keywords
                    )
                    if (
                        not verified_dependencies <= replacement_fields
                        or not replacement_fields
                        or (
                            is_composite
                            and len(replacement_fields)
                            < len(set(previous.selected_fields))
                        )
                    ):
                        raise mapping_error
                return self._sanitize_and_verify_contract(corrected, hypothesis)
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

        logger.info(
            "DataCartographerAgent: starting autonomous exploration for hypothesis: %s",
            hypothesis.get("title"),
        )

        discovered_fields: set[str] = set()

        for turn in range(self.max_turns):
            try:
                # 1. First try calling LLM with tool definitions if supported by client
                raw_client = getattr(self.llm_client, "_client", self.llm_client)
                model_name = getattr(
                    self.llm_client, "model_name", "gemini-3.8-flash-high"
                )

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

                            logger.info(
                                "DataCartographerAgent [Turn %d]: LLM invoked tool %s with %s",
                                turn + 1,
                                fn_name,
                                fn_args,
                            )
                            result = self._execute_tool(fn_name, fn_args)
                            if fn_name == "inspect_field_specs" and isinstance(
                                result, list
                            ):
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
                                    "content": json.dumps(
                                        result[:10]
                                        if isinstance(result, list)
                                        else result
                                    ),
                                }
                            )
                        continue
                    elif msg.get("content"):
                        content = str(msg.get("content") or "").strip()
                        try:
                            clean_json = (
                                content.strip().strip("`").removeprefix("json").strip()
                            )
                            contract = DataCartographyContract.model_validate_json(
                                clean_json
                            )
                            logger.info(
                                "DataCartographerAgent: autonomous exploration finalized contract with %d fields",
                                len(contract.final_selected_fields),
                            )
                            return self._sanitize_and_verify_contract(
                                contract, hypothesis, discovered_fields
                            )
                        except Exception:
                            logger.debug(
                                "Suppressed exception in explore_and_map()",
                                exc_info=True,
                            )
                            pass

                # 2. Structured completion fallback matching DataCartographyContract
                if hasattr(self.llm_client, "beta") and hasattr(
                    self.llm_client.beta, "chat"
                ):
                    structured_resp = self.llm_client.beta.chat.completions.parse(
                        model=model_name,
                        messages=messages,
                        response_format=DataCartographyContract,
                        temperature=0.2,
                    )
                    parsed_obj = structured_resp.choices[0].message.parsed
                    if (
                        parsed_obj
                        and isinstance(parsed_obj, DataCartographyContract)
                        and parsed_obj.final_selected_fields
                    ):
                        return self._sanitize_and_verify_contract(
                            cast(DataCartographyContract, parsed_obj),
                            hypothesis,
                            discovered_fields,
                        )
            except Exception as loop_exc:
                logger.warning(
                    "DataCartographerAgent [Turn %d]: error during tool turn (%s)",
                    turn + 1,
                    loop_exc,
                )
                break

        # Use complete_json if available on llm_client to formulate authoritative DataCartographyContract
        if hasattr(self.llm_client, "complete_json"):
            try:
                # Pre-discover candidate fields for all atomic concepts using tools
                concepts = hypothesis.get(
                    "target_data_descriptions", []
                ) or hypothesis.get("target_atomic_concepts", [])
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
                    logger.info(
                        "DataCartographerAgent: successfully formulated contract via complete_json with %d fields",
                        len(contract.final_selected_fields),
                    )
                    return self._sanitize_and_verify_contract(
                        contract, hypothesis, discovered_fields
                    )
            except Exception as comp_exc:
                logger.warning(
                    "DataCartographerAgent: complete_json failed (%s), using deterministic synthesis",
                    comp_exc,
                )

        # Fallback synthesis
        logger.info(
            "DataCartographerAgent: synthesizing DataCartographyContract via deterministic fallback"
        )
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

        invalid_fields = sorted(
            set(contract.final_selected_fields) - catalog_fields
            | {
                name
                for mapping in contract.mapped_concepts
                for name in mapping.selected_fields
                if name not in catalog_fields
            }
        )
        if invalid_fields:
            raise CartographyMappingError(
                CartographyDiagnostic(
                    invalid_fields=invalid_fields,
                    concepts=[
                        mapping.concept_name
                        for mapping in contract.mapped_concepts
                        if set(mapping.selected_fields) & set(invalid_fields)
                    ],
                    catalog_version=self.catalog.catalog_version,
                )
            )

        if not contract.mapped_concepts and not contract.final_selected_fields:
            raise RuntimeError("No verified concept mapping; cartography fails closed")

        required_raw = (
            hypothesis.get("target_atomic_concepts")
            or hypothesis.get("target_concepts")
            or hypothesis.get("target_data_descriptions")
            or []
        )
        required_norm_map = {
            _norm_concept(c): c for c in required_raw if c and _norm_concept(c)
        }
        mapped_norm_set = {
            _norm_concept(mapping.concept_name)
            for mapping in contract.mapped_concepts
            if mapping.concept_name
        }
        missing_norm_keys = set(required_norm_map.keys()) - mapped_norm_set
        if missing_norm_keys:
            missing_concepts = sorted(required_norm_map[k] for k in missing_norm_keys)
            raise CartographyMappingError(
                CartographyDiagnostic(
                    reason="MISSING_ATOMIC_MEASUREMENTS",
                    invalid_fields=[],
                    concepts=missing_concepts,
                    catalog_version=self.catalog.catalog_version,
                )
            )

        sanitized_mappings: list[DataCartographyConceptMapping] = []
        all_valid_fields: list[str] = []

        for mapping in contract.mapped_concepts:
            valid_concept_fields = [
                f for f in mapping.selected_fields if f in catalog_fields
            ]
            if len(valid_concept_fields) != len(mapping.selected_fields):
                raise RuntimeError(
                    f"Incomplete verified fields for concept: {mapping.concept_name}"
                )

            sanitized_mappings.append(
                DataCartographyConceptMapping(
                    concept_name=mapping.concept_name,
                    selected_fields=valid_concept_fields,
                    rationale=mapping.rationale,
                )
            )
            all_valid_fields.extend(valid_concept_fields)

        valid_final_fields = [
            f for f in contract.final_selected_fields if f in catalog_fields
        ]
        for f in all_valid_fields:
            if f not in valid_final_fields:
                valid_final_fields.append(f)

        if not valid_final_fields:
            return self._synthesize_fallback_contract(
                hypothesis, discovered_fields or set()
            )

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
        if any(
            not set(mapping.selected_fields) <= set(deduped_final)
            for mapping in sanitized_mappings
        ):
            raise RuntimeError("Selected field limit would discard mapped concepts")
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
            # Catalog metadata is authoritative; lexical guesses are not evidence.
            cov = (
                float(getattr(cat_field, "coverage", 1.0) or 1.0) if cat_field else 1.0
            )
            is_evt = bool(getattr(cat_field, "is_event", False)) if cat_field else False
            is_sparse = cov < 0.70 or is_evt
            field_specs[f] = FieldSpecification(
                name=f,
                cadence=str(cat_field.update_frequency or "UNKNOWN")
                if cat_field
                else "UNKNOWN",
                unit=str(cat_field.unit or "UNKNOWN") if cat_field else "UNKNOWN",
                is_event=is_evt,
                subuniverse_suitability="UNKNOWN",
                coverage=cov,
                is_sparse=is_sparse,
            )
        return field_specs

    def _synthesize_fallback_contract(
        self,
        hypothesis: dict[str, Any],
        discovered_fields: set[str],
    ) -> DataCartographyContract:
        """Never convert retrieval hits into an asserted economic mapping."""
        raise RuntimeError("No verified concept mapping; cartography fails closed")
