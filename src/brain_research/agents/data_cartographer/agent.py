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

from pydantic import BaseModel, ConfigDict, ValidationError

from brain_research.agents.data_cartographer.prompts import (
    DATA_CARTOGRAPHER_SYSTEM_PROMPT,
    build_data_cartographer_user_prompt,
)
from brain_research.agents.data_cartographer.tools import DataCartographerTools
from brain_research.domain.alpha import default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog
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


class _CartographyExploration:
    """Method-object form of `DataCartographerAgent.explore_and_map`: locals become attributes, phases become methods."""

    def __init__(self, owner: "DataCartographerAgent") -> None:
        self.owner = owner
        self.tool_loop_stopped = False

    def run(
        self,
        hypothesis: dict[str, Any],
        allocation_contract: dict[str, Any] | None = None,
        runtime_environment: dict[str, Any] | None = None,
        saturation_feedback: str | None = None,
    ) -> DataCartographyContract:
        self.hypothesis = hypothesis
        self.allocation_contract = allocation_contract
        self.runtime_environment = runtime_environment
        self.saturation_feedback = saturation_feedback
        early = self._structured_exploration()
        if early is not None:
            return early
        self.initial_user_prompt = build_data_cartographer_user_prompt(
            hypothesis=self.hypothesis,
            allocation_contract=self.allocation_contract,
            runtime_environment=self.runtime_environment,
            saturation_feedback=self.saturation_feedback,
        )

        self.messages = [
            {"role": "system", "content": DATA_CARTOGRAPHER_SYSTEM_PROMPT},
            {"role": "user", "content": self.initial_user_prompt},
        ]

        logger.info(
            "DataCartographerAgent: starting autonomous exploration for hypothesis: %s",
            self.hypothesis.get("title"),
        )

        self.discovered_fields: set[str] = set()

        for self.turn in range(self.owner.max_turns):
            contract = self._run_tool_turn()
            if contract is not None:
                return contract
            if self.tool_loop_stopped:
                break

        # Use complete_json if available on llm_client to formulate authoritative DataCartographyContract
        early = self._complete_json_contract()
        if early is not None:
            return early

        # Fallback synthesis
        logger.info(
            "DataCartographerAgent: synthesizing DataCartographyContract via deterministic fallback"
        )
        return self.owner._sanitize_and_verify_contract(
            self.owner._synthesize_fallback_contract(
                self.hypothesis, self.discovered_fields
            ),
            self.hypothesis,
            self.discovered_fields,
        )

    def _execute_tool_calls(self) -> None:
        """Execute the requested tool calls and feed their results back."""
        for self.tc in self.tool_calls:
            self.fn = self.tc.get("function", {})
            self.fn_name = self.fn.get("name", "")
            try:
                self.fn_args = json.loads(self.fn.get("arguments", "{}"))
            except Exception:
                self.fn_args = {}

            logger.info(
                "DataCartographerAgent [Turn %d]: LLM invoked tool %s with %s",
                self.turn + 1,
                self.fn_name,
                self.fn_args,
            )
            self.result = self.owner._execute_tool(self.fn_name, self.fn_args)
            if self.fn_name == "inspect_field_specs" and isinstance(self.result, list):
                for self.spec in self.result:
                    if self.spec.get("is_valid_catalog_field"):
                        self.discovered_fields.add(self.spec["name"])
            elif isinstance(self.result, list):
                for self.item in self.result:
                    if isinstance(self.item, dict) and "name" in self.item:
                        self.discovered_fields.add(self.item["name"])

            self.messages.append(
                {
                    "role": "tool",
                    "tool_call_id": self.tc.get("id", f"call_{self.turn}"),
                    "content": json.dumps(
                        self.result[:10]
                        if isinstance(self.result, list)
                        else self.result
                    ),
                }
            )

    def _finalize_from_content(self) -> DataCartographyContract | None:
        """Parse a final contract from the assistant message content."""
        self.content = str(self.msg.get("content") or "").strip()
        self.clean_json = self.content.strip().strip("`").removeprefix("json").strip()
        try:
            self.contract = DataCartographyContract.model_validate_json(self.clean_json)
        except ValidationError:
            logger.info(
                "DataCartographerAgent: final message is not a valid contract; "
                "falling back to structured completion",
                exc_info=True,
            )
            return None
        logger.info(
            "DataCartographerAgent: autonomous exploration finalized contract with %d fields",
            len(self.contract.final_selected_fields),
        )
        # Mapping failures are fail-closed signals and must propagate.
        return self.owner._sanitize_and_verify_contract(
            self.contract, self.hypothesis, self.discovered_fields
        )

    def _structured_fallback(self) -> DataCartographyContract | None:
        """Fallback to structured completion parsing of the contract."""
        if hasattr(self.owner.llm_client, "beta") and hasattr(
            self.owner.llm_client.beta, "chat"
        ):
            self.structured_resp = self.owner.llm_client.beta.chat.completions.parse(
                model=self.model_name,
                messages=self.messages,
                response_format=DataCartographyContract,
                temperature=0.2,
            )
            self.parsed_obj = self.structured_resp.choices[0].message.parsed
            if (
                self.parsed_obj
                and isinstance(self.parsed_obj, DataCartographyContract)
                and self.parsed_obj.final_selected_fields
            ):
                return self.owner._sanitize_and_verify_contract(
                    cast(DataCartographyContract, self.parsed_obj),
                    self.hypothesis,
                    self.discovered_fields,
                )
        return None

    def _run_tool_turn(self) -> DataCartographyContract | None:
        """Run one tool-calling turn; a verified contract ends the exploration."""
        try:
            # 1. First try calling LLM with tool definitions if supported by client
            self.raw_client = getattr(
                self.owner.llm_client, "_client", self.owner.llm_client
            )
            self.model_name = getattr(
                self.owner.llm_client, "model_name", "gemini-3.8-flash-high"
            )

            # 1. Native HTTP tool-calling loop (ADR-181)
            self.req_body = {
                "model": self.model_name,
                "messages": self.messages,
                "tools": TOOL_DEFINITIONS,
                "tool_choice": "auto",
                "temperature": 0.2,
            }
            self.http_resp = self.raw_client.post(
                "/chat/completions", json=self.req_body
            )
            if self.http_resp.status_code == 200:
                self.data = self.http_resp.json()
                self.choice = self.data.get("choices", [{}])[0]
                self.msg = self.choice.get("message", {})
                self.tool_calls = self.msg.get("tool_calls")

                if self.tool_calls:
                    self.messages.append(self.msg)
                    self._execute_tool_calls()
                    return None
                elif self.msg.get("content"):
                    early = self._finalize_from_content()
                    if early is not None:
                        return early

            # 2. Structured completion fallback matching DataCartographyContract
            early = self._structured_fallback()
            if early is not None:
                return early
        except Exception as loop_exc:
            logger.warning(
                "DataCartographerAgent [Turn %d]: error during tool turn (%s)",
                self.turn + 1,
                loop_exc,
            )
            self.tool_loop_stopped = True
        return None

    def _run_cartography_task(self) -> None:
        """Run the data cartography task over the hypothesis and allocation."""
        self.cartography_input = CartographyInput(
            hypothesis_statement=str(self.hypothesis.get("statement", "")),
            anomaly_name=str(
                self.hypothesis.get("anomaly_name", self.hypothesis.get("title", ""))
            ),
            target_concepts=list(
                self.hypothesis.get("target_atomic_concepts", [])
                or self.hypothesis.get("target_data_descriptions", [])
            ),
            required_intents=[
                str(intent) for intent in self.hypothesis.get("required_intents") or []
            ],
            target_categories=list(self.hypothesis.get("target_categories", [])),
            target_proxies=list(self.hypothesis.get("target_proxies", [])),
            allocation_contract=dict(self.allocation_contract or {}),
            saturation_feedback=self.saturation_feedback,
            **(self.runtime_environment or {}),
        )
        self.task = DataCartographyTask(
            tools=list(self.owner.tool_instances.values()),
        )
        try:
            self.res_contract = self.task.execute(
                self.owner.llm_client,
                self.cartography_input,
                max_turns=self.owner.max_turns,
            )
        except Exception as task_exc:
            raise RuntimeError(
                "Data cartography failed without a verified mapping"
            ) from task_exc

    def _collect_suggested_fields(self, mapping_error: CartographyMappingError) -> None:
        """Collect catalog-verified field suggestions for the failed concepts."""
        self.suggested_fields: list[str] = []
        for self.prev_map in self.res_contract.mapped_concepts:
            for self.prev_fname in self.prev_map.selected_fields:
                if (
                    self.prev_fname
                    and self.prev_fname in self.owner.catalog.field_names
                    and self.prev_fname not in self.suggested_fields
                ):
                    self.suggested_fields.append(self.prev_fname)
        for self.prev_fname in self.res_contract.final_selected_fields:
            if (
                self.prev_fname
                and self.prev_fname in self.owner.catalog.field_names
                and self.prev_fname not in self.suggested_fields
            ):
                self.suggested_fields.append(self.prev_fname)
        for self.concept in mapping_error.diagnostic.concepts:
            try:
                self.hits = self.owner.tools.find_fields_by_semantic_concept(
                    self.concept, top_k=8
                )
                for self.h in self.hits:
                    self.fname = self.h.get("name")
                    if (
                        self.fname
                        and self.fname in self.owner.catalog.field_names
                        and self.fname not in self.suggested_fields
                    ):
                        self.suggested_fields.append(self.fname)
            except Exception:
                logger.warning(
                    "DataCartographerAgent: field suggestion lookup failed for %r",
                    self.concept,
                    exc_info=True,
                )
            try:
                self.exact_hits = self.owner.tools.search_fields_by_exact_terms(
                    self.concept, limit=8
                )
                for self.eh in self.exact_hits:
                    self.fname = self.eh.get("name")
                    if (
                        self.fname
                        and self.fname in self.owner.catalog.field_names
                        and self.fname not in self.suggested_fields
                    ):
                        self.suggested_fields.append(self.fname)
            except Exception:
                logger.warning(
                    "DataCartographerAgent: field suggestion lookup failed for %r",
                    self.concept,
                    exc_info=True,
                )

        self.verified_sample = (
            sorted(self.suggested_fields[:80])
            if self.suggested_fields
            else sorted(list(self.owner.catalog.field_names)[:80])
        )

    def _request_correction(self, mapping_error: CartographyMappingError) -> None:
        """Ask the LLM for a corrected contract using the verified suggestions."""
        self.corrected = self.owner.llm_client.complete_json(
            system=DATA_CARTOGRAPHER_SYSTEM_PROMPT,
            user=json.dumps(
                {
                    "hypothesis": self.hypothesis,
                    "previous_mapping": self.res_contract.model_dump(mode="json"),
                    "diagnostic": mapping_error.diagnostic.model_dump(mode="json"),
                    "verified_fields": self.verified_sample,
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
            self.corrected = DataCartographyContract.model_validate(self.corrected)
        except ValueError as exc:
            raise mapping_error from exc

    def _preserve_valid_mappings(self, mapping_error: CartographyMappingError) -> None:
        """Carry over previously valid mappings into the corrected contract."""
        self.preserved_mappings = list(self.res_contract.mapped_concepts)
        if mapping_error.diagnostic.reason == "MISSING_ATOMIC_MEASUREMENTS":
            # Only concepts named in the hypothesis are binding; a paraphrased
            # or merged concept name is replaced by the exact required name.
            self.required_norms = {
                _norm_concept(c)
                for c in self.hypothesis.get("target_atomic_concepts") or []
                if c
            }
            self.preserved_mappings = [
                m
                for m in self.preserved_mappings
                if _norm_concept(m.concept_name) in self.required_norms
            ]
        self.previous_norm_set = {
            _norm_concept(m.concept_name)
            for m in self.preserved_mappings
            if m.concept_name
        }
        self.corrected_norm_set = {
            _norm_concept(m.concept_name)
            for m in self.corrected.mapped_concepts
            if m.concept_name
        }
        if not self.previous_norm_set <= self.corrected_norm_set:
            raise mapping_error
        for self.previous in self.preserved_mappings:
            self.prev_norm = _norm_concept(self.previous.concept_name)
            self.replacement_fields = {
                field
                for mapping in self.corrected.mapped_concepts
                if _norm_concept(mapping.concept_name) == self.prev_norm
                for field in mapping.selected_fields
            }
            self.verified_dependencies = (
                set(self.previous.selected_fields) & self.owner.catalog.field_names
            )
            self.composite_keywords = {
                "margin",
                "ratio",
                "dispersion",
                "dso",
                "dpo",
                "spread",
            }
            self.is_composite = any(
                re.search(rf"\b{k}\b", self.prev_norm, re.IGNORECASE)
                for k in self.composite_keywords
            )
            if (
                not self.verified_dependencies <= self.replacement_fields
                or not self.replacement_fields
                or (
                    self.is_composite
                    and len(self.replacement_fields)
                    < len(set(self.previous.selected_fields))
                )
            ):
                raise mapping_error

    def _structured_exploration(self) -> DataCartographyContract | None:
        """Try the structured chat turn with verification feedback before manual tool loops."""
        if hasattr(self.owner.llm_client, "chat_turn") and callable(
            getattr(self.owner.llm_client, "chat_turn")
        ):
            self._run_cartography_task()
            try:
                return self.owner._sanitize_and_verify_contract(
                    self.res_contract, self.hypothesis
                )
            except CartographyMappingError as mapping_error:
                self._collect_suggested_fields(mapping_error)

                self._request_correction(mapping_error)
                self._preserve_valid_mappings(mapping_error)
                return self.owner._sanitize_and_verify_contract(
                    self.corrected, self.hypothesis
                )
        return None

    def _complete_json_contract(self) -> DataCartographyContract | None:
        """Formulate the contract from discovered candidates via complete_json."""
        if hasattr(self.owner.llm_client, "complete_json"):
            try:
                # Pre-discover candidate fields for all atomic concepts using tools
                self.concepts = self.hypothesis.get(
                    "target_data_descriptions", []
                ) or self.hypothesis.get("target_atomic_concepts", [])
                self.candidate_pool: list[dict[str, Any]] = []
                for c in self.concepts[:8]:
                    self.res = self.owner.tools.find_fields_by_semantic_concept(
                        c, top_k=4
                    )
                    for self.r in self.res:
                        if not any(
                            cp["name"] == self.r["name"] for cp in self.candidate_pool
                        ):
                            self.candidate_pool.append(self.r)

                self.discovery_text = "\n".join(
                    f"- {c['name']} [category={c.get('category')}, dataset={c.get('dataset_id')}, coverage={c.get('coverage')}, description={c.get('description')}]"
                    for c in self.candidate_pool[:25]
                )
                self.user_msg = (
                    f"{self.initial_user_prompt}\n\n"
                    f"DISCOVERED CANDIDATE CATALOG FIELDS FOR MAPPING:\n{self.discovery_text}\n\n"
                    "Select and map the best verified datafields for each economic concept. "
                    "Return strictly matching DataCartographyContract."
                )
                self.raw_contract = self.owner.llm_client.complete_json(
                    system=DATA_CARTOGRAPHER_SYSTEM_PROMPT,
                    user=self.user_msg,
                    response_model=DataCartographyContract,
                    temperature=0.2,
                )
                self.contract = cast(DataCartographyContract, self.raw_contract)
                if self.contract and self.contract.final_selected_fields:
                    logger.info(
                        "DataCartographerAgent: successfully formulated contract via complete_json with %d fields",
                        len(self.contract.final_selected_fields),
                    )
                    return self.owner._sanitize_and_verify_contract(
                        self.contract, self.hypothesis, self.discovered_fields
                    )
            except Exception as comp_exc:
                logger.warning(
                    "DataCartographerAgent: complete_json failed (%s), using deterministic synthesis",
                    comp_exc,
                )
        return None


class _ContractSanitizer:
    """Method-object form of `DataCartographerAgent._sanitize_and_verify_contract`: locals become attributes, phases become methods."""

    def __init__(self, owner: "DataCartographerAgent") -> None:
        self.owner = owner

    def run(
        self,
        contract: DataCartographyContract,
        hypothesis: dict[str, Any],
        discovered_fields: set[str] | None = None,
    ) -> DataCartographyContract:
        self.contract = contract
        self.hypothesis = hypothesis
        self.discovered_fields = discovered_fields
        early = self._verify_catalog_membership()
        if early is not None:
            return early

        self._verify_required_concepts()

        early = self._sanitize_mappings()
        if early is not None:
            return early

        self.grouping = self.contract.suggested_grouping_field
        if self.grouping and self.grouping not in self.catalog_fields:
            self.grouping = "subindustry"

        self.deduped_final = list(dict.fromkeys(self.valid_final_fields))[:16]
        if any(
            not set(mapping.selected_fields) <= set(self.deduped_final)
            for mapping in self.sanitized_mappings
        ):
            raise RuntimeError("Selected field limit would discard mapped concepts")
        return DataCartographyContract(
            cartography_status=self.contract.cartography_status,
            reasoning_summary=self.contract.reasoning_summary,
            mapped_concepts=self.sanitized_mappings,
            final_selected_fields=self.deduped_final,
            field_specifications=self.owner._infer_field_specifications(
                self.deduped_final
            ),
            suggested_grouping_field=self.grouping,
        )

    def _verify_catalog_membership(self) -> DataCartographyContract | None:
        """Reject hallucinated fields; pass the contract through without a catalog."""
        self.catalog_fields = (
            set(self.owner.catalog.field_names) if self.owner.catalog else set()
        )
        if not self.catalog_fields:
            return self.contract

        self.invalid_fields = sorted(
            set(self.contract.final_selected_fields) - self.catalog_fields
            | {
                name
                for mapping in self.contract.mapped_concepts
                for name in mapping.selected_fields
                if name not in self.catalog_fields
            }
        )
        if self.invalid_fields:
            raise CartographyMappingError(
                CartographyDiagnostic(
                    invalid_fields=self.invalid_fields,
                    concepts=[
                        mapping.concept_name
                        for mapping in self.contract.mapped_concepts
                        if set(mapping.selected_fields) & set(self.invalid_fields)
                    ],
                    catalog_version=self.owner.catalog.catalog_version,
                )
            )

        if (
            not self.contract.mapped_concepts
            and not self.contract.final_selected_fields
        ):
            raise RuntimeError("No verified concept mapping; cartography fails closed")
        return None

    def _verify_required_concepts(self) -> None:
        """Require every atomic concept of the hypothesis to be mapped."""
        self.required_raw = (
            self.hypothesis.get("target_atomic_concepts")
            or self.hypothesis.get("target_concepts")
            or self.hypothesis.get("target_data_descriptions")
            or []
        )
        self.required_norm_map = {
            _norm_concept(c): c for c in self.required_raw if c and _norm_concept(c)
        }
        self.mapped_norm_set = {
            _norm_concept(mapping.concept_name)
            for mapping in self.contract.mapped_concepts
            if mapping.concept_name
        }
        self.missing_norm_keys = (
            set(self.required_norm_map.keys()) - self.mapped_norm_set
        )
        if self.missing_norm_keys:
            self.missing_concepts = sorted(
                self.required_norm_map[k] for k in self.missing_norm_keys
            )
            raise CartographyMappingError(
                CartographyDiagnostic(
                    reason="MISSING_ATOMIC_MEASUREMENTS",
                    invalid_fields=[],
                    concepts=self.missing_concepts,
                    catalog_version=self.owner.catalog.catalog_version,
                )
            )

    def _sanitize_mappings(self) -> DataCartographyContract | None:
        """Drop uncatalogued fields from the mappings; fall back when none remain."""
        self.sanitized_mappings: list[DataCartographyConceptMapping] = []
        self.all_valid_fields: list[str] = []

        for mapping in self.contract.mapped_concepts:
            self.valid_concept_fields = [
                f for f in mapping.selected_fields if f in self.catalog_fields
            ]
            if len(self.valid_concept_fields) != len(mapping.selected_fields):
                raise RuntimeError(
                    f"Incomplete verified fields for concept: {mapping.concept_name}"
                )

            self.sanitized_mappings.append(
                DataCartographyConceptMapping(
                    concept_name=mapping.concept_name,
                    selected_fields=self.valid_concept_fields,
                    rationale=mapping.rationale,
                )
            )
            self.all_valid_fields.extend(self.valid_concept_fields)

        self.valid_final_fields = [
            f for f in self.contract.final_selected_fields if f in self.catalog_fields
        ]
        for f in self.all_valid_fields:
            if f not in self.valid_final_fields:
                self.valid_final_fields.append(f)

        if not self.valid_final_fields:
            return self.owner._synthesize_fallback_contract(
                self.hypothesis, self.discovered_fields or set()
            )

        if not self.sanitized_mappings and self.valid_final_fields:
            self.sanitized_mappings = [
                DataCartographyConceptMapping(
                    concept_name="Primary verified datafield mapping",
                    selected_fields=self.valid_final_fields[:4],
                    rationale="Extracted from cartography synthesis and catalog verification",
                )
            ]
        return None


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
        return _CartographyExploration(self).run(
            hypothesis=hypothesis,
            allocation_contract=allocation_contract,
            runtime_environment=runtime_environment,
            saturation_feedback=saturation_feedback,
        )

    def _sanitize_and_verify_contract(
        self,
        contract: DataCartographyContract,
        hypothesis: dict[str, Any],
        discovered_fields: set[str] | None = None,
    ) -> DataCartographyContract:
        """Filter out hallucinated fields that do not exist in the catalog (ADR-204)."""
        return _ContractSanitizer(self).run(
            contract=contract,
            hypothesis=hypothesis,
            discovered_fields=discovered_fields,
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
