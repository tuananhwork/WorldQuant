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
import re
from collections import Counter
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
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphState, GraphStateModel, bound_errors
from brain_research.graph.nodes.common import _with_event, typed_node
from brain_research.graph.operation_keys import _run_budget_expired
from brain_research.llm_contracts.cartography import DataCartographyContract

logger = logging.getLogger(__name__)


def _submitted_field_counts(current: GraphStateModel) -> Counter[str]:
    """Lower-cased field names used by submitted OS alphas, with alpha counts."""
    mem = current.research_memory
    submitted_pool: list[Any] = []
    if hasattr(mem, "submitted_alphas") and mem.submitted_alphas:
        submitted_pool = list(mem.submitted_alphas)
    elif isinstance(mem, dict) and mem.get("submitted_alphas"):
        submitted_pool = list(mem["submitted_alphas"])

    counts: Counter[str] = Counter()
    for sa in submitted_pool:
        fields = (
            sa.get("fields", []) if isinstance(sa, dict) else getattr(sa, "fields", [])
        )
        counts.update(
            {f.strip().lower() for f in fields if isinstance(f, str) and f.strip()}
        )
    return counts


def _memory_expressions(current: GraphStateModel) -> list[str]:
    """Expressions of experiments recorded in cross-run research memory."""
    mem = current.research_memory
    raw = (
        mem.get("experiments", [])
        if isinstance(mem, dict)
        else getattr(mem, "experiments", [])
    )
    expressions: list[str] = []
    for exp in raw or []:
        expr = (
            exp.get("expression")
            if isinstance(exp, dict)
            else getattr(exp, "expression", None)
        )
        if isinstance(expr, str) and expr:
            expressions.append(expr)
    return expressions


def _explored_field_counts(
    current: GraphStateModel, catalog_fields: set[str]
) -> Counter[str]:
    """How many experiments (this run and memory) used each catalog field."""
    expressions = {
        exp.candidate.expression
        for exp in current.experiments
        if exp.candidate is not None and exp.candidate.expression
    }
    expressions.update(_memory_expressions(current))
    counts: Counter[str] = Counter()
    for expression in expressions:
        counts.update(
            {
                t
                for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expression)
                if t in catalog_fields
            }
        )
    return counts


_FEEDBACK_FIELD_LIMIT = 12


def _saturation_feedback(
    current: GraphStateModel, catalog_fields: set[str] | None = None
) -> str | None:
    """[GUARD:CARTOGRAPHY_DIVERSITY_INJECTION] Saturation and forbidden-field feedback."""
    parts: list[str] = []
    os_counts = _submitted_field_counts(current)
    if os_counts:
        ranked = sorted(os_counts, key=lambda name: (-os_counts[name], name))
        parts.append(
            f"Saturated / Highly Utilized Fields across submitted alphas: "
            f"{', '.join(ranked[:15])}. Where the economic hypothesis permits, "
            "prioritize orthogonal catalog fields with adequate cross-sectional "
            "coverage to avoid self-correlation."
        )
    explored = _explored_field_counts(current, catalog_fields or set())
    if explored:
        ranked = sorted(explored, key=lambda name: (-explored[name], name))
        listing = ", ".join(
            f"{name} ({explored[name]})" for name in ranked[:_FEEDBACK_FIELD_LIMIT]
        )
        parts.append(
            "Fields already used by earlier experiments in this research "
            f"(field and experiment count): {listing}."
        )
    restricted = sorted({*current.excluded_field_names, *current.quarantined_fields})
    if restricted:
        parts.append(
            "Forbidden fields (excluded or quarantined; the mapping is rejected if "
            f"it uses any): {', '.join(restricted)}."
        )
    return " ".join(parts) or None


def _explore(
    current: GraphStateModel,
    active_agent: DataCartographerAgent | None,
    catalog_fields: set[str] | None = None,
) -> tuple[DataCartographyContract | None, dict[str, Any]]:
    """Run the autonomous exploration; returns (contract, failure diagnostic)."""
    if active_agent is None or current.current_hypothesis is None:
        return None, {}
    hyp_dict = current.current_hypothesis.model_dump(mode="json")
    settings = current.simulation_settings or {}
    runtime_env = {
        "target_region": settings.get("region", "USA"),
        "target_universe": settings.get("universe", "TOP3000"),
        "market_delay": settings.get("delay", 1),
        "min_required_coverage": 0.65,
    }
    if current.hypothesis_card is not None and not hyp_dict.get("target_concepts"):
        hyp_dict["target_concepts"] = list(current.hypothesis_card.required_intents)
    if current.hypothesis_card is not None:
        hyp_dict["required_intents"] = list(current.hypothesis_card.required_intents)
    try:
        contract = active_agent.explore_and_map(
            hypothesis=hyp_dict,
            allocation_contract=current.allocation_contract or {},
            runtime_environment=runtime_env,
            saturation_feedback=_saturation_feedback(current, catalog_fields),
        )
    except Exception as agent_exc:
        logger.warning("DataCartographerAgent exploration failed: %s", agent_exc)
        diagnostic = (
            agent_exc.diagnostic.model_dump(mode="json")
            if isinstance(agent_exc, CartographyMappingError)
            else {}
        )
        return None, diagnostic
    return contract, {}


def _failure_output(
    current: GraphStateModel, reason: str, diagnostic: dict[str, Any] | None = None
) -> dict[str, Any]:
    """[GUARD:FAIL_CLOSED] Record cartography failure and block the hypothesis (ADR-212)."""
    extra: dict[str, Any] = {} if diagnostic is None else {"diagnostic": diagnostic}
    output: dict[str, Any] = dict(
        _with_event(
            current,
            "data_cartographer_agent",
            "DATA_CARTOGRAPHY_FAILED",
            reason=reason,
            **extra,
        )
    )
    output.update(
        status=RunStatus.BLOCKED.value,
        selected_prompt_fields=[],
        data_cartography_contract=None,
        cartography_context_hash=None,
    )
    return output


def _success_output(
    current: GraphStateModel,
    hypothesis: ResearchHypothesis,
    contract: DataCartographyContract,
    active_catalog: Any,
) -> dict[str, Any]:
    """Populate state from the authoritative cartography contract."""
    restricted = [*current.excluded_field_names, *current.quarantined_fields]
    output: dict[str, Any] = dict(
        _with_event(
            current,
            "data_cartographer_agent",
            "DATA_CARTOGRAPHY_COMPLETED",
            selected_fields=contract.final_selected_fields,
            concept_count=len(contract.mapped_concepts),
            grouping_field=contract.suggested_grouping_field,
        )
    )
    output["selected_prompt_fields"] = list(contract.final_selected_fields)
    output["data_cartography_contract"] = contract.model_dump(mode="json")
    output["cartography_context_hash"] = cartography_context_identity(
        hypothesis,
        current.hypothesis_card,
        active_catalog,
        current.simulation_settings,
        restricted,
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
    return output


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
        active_agent = agent
        if active_agent is None and llm_client is not None:
            active_agent = DataCartographerAgent(
                llm_client=llm_client, catalog=active_catalog, max_turns=6
            )

        contract, failure_details = _explore(
            current, active_agent, {f.name for f in active_catalog.fields}
        )
        if contract is None or not contract.final_selected_fields:
            failed = _failure_output(
                current,
                failure_details.get("reason", "LLM_SCHEMA_OR_EXPLORATION_FAILED"),
                failure_details,
            )
            failed.update(candidate=None, candidate_batch=[], candidate_queue=[])
            return failed

        try:
            contract = restrict_cartography_contract(
                contract,
                active_catalog,
                [*current.excluded_field_names, *current.quarantined_fields],
            )
        except ValueError:
            return _failure_output(current, "INVALID_OR_INCOMPLETE_MAPPING")
        return _success_output(
            current, current.current_hypothesis, contract, active_catalog
        )

    return node
