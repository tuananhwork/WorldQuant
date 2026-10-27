"""Hypothesis contract mismatches: _normalized, _event_field_keys, _expected_candidate_field_keys, _card_and_packet_mismatches and related definitions."""

from __future__ import annotations

import re
from typing import Any

from brain_research.domain.models_research import PipelineV2Mode
from brain_research.domain.run_state import (
    GraphStateModel,
    pipeline_mode_for_run,
)


def _normalized(values: Any) -> set[str]:
    """Normalize names to lowercase underscore keys for set comparison."""
    return {
        re.sub(r"[^a-z0-9]+", "_", str(value).lower()).strip("_")
        for value in (values or [])
        if str(value).strip()
    }


def _event_field_keys(catalog: Any) -> set[str]:
    """Normalized names of catalog fields flagged as event fields."""
    catalog_fields_list = getattr(catalog, "fields", None)
    if callable(catalog_fields_list):
        catalog_fields_list = catalog_fields_list()
    event_field_keys: set[str] = set()
    for f_obj in catalog_fields_list or []:
        f_name = getattr(f_obj, "name", None) or (
            f_obj.get("name") if isinstance(f_obj, dict) else None
        )
        is_ev = (
            getattr(f_obj, "is_event", False)
            if not isinstance(f_obj, dict)
            else f_obj.get("is_event", False)
        )
        if f_name and is_ev is True:
            event_field_keys.update(_normalized([f_name]))
    return event_field_keys


def _expected_candidate_field_keys(
    current: GraphStateModel, contract: dict[str, Any]
) -> set[str]:
    """Allocation fields the plan must carry: resolved, catalog-backed, non-event."""
    allocation_hint_keys = _normalized(contract.get("candidate_fields", []))
    unresolved_allocation_keys = _normalized(
        contract.get("unresolved_allocation_fields", [])
    )
    catalog_field_names: Any = getattr(current.catalog, "field_names", set())
    if callable(catalog_field_names):
        catalog_field_names = catalog_field_names()
    catalog_field_keys = _normalized(catalog_field_names)
    event_field_keys = _event_field_keys(current.catalog)
    if catalog_field_keys:
        # ``candidate_fields`` is the original opportunity vocabulary.  Only
        # names that resolve in the active catalog are required allocation
        # fields; conceptual hints and excluded event fields must not block a run.
        return (
            (allocation_hint_keys & catalog_field_keys)
            - unresolved_allocation_keys
            - event_field_keys
        )
    # Legacy checkpoints may not carry a catalog snapshot.  Preserve the
    # explicit resolved/unresolved split instead of treating every hint as
    # an exact field name.
    return allocation_hint_keys - unresolved_allocation_keys - event_field_keys


def _card_and_packet_mismatches(
    current: GraphStateModel, category_keys: set[str], keyword_keys: set[str]
) -> list[str]:
    """Contract gaps in the hypothesis card, hypothesis and research packet."""
    mismatches: list[str] = []
    hypothesis = current.current_hypothesis
    card = current.hypothesis_card
    if hypothesis is None or card is None:
        mismatches.append("ALLOCATION_CONTRACT_HYPOTHESIS_CARD_MISSING")
    else:
        missing_categories = category_keys - _normalized(card.target_categories)
        missing_hypothesis_keywords = keyword_keys - _normalized(
            hypothesis.target_field_keywords
        )
        if missing_categories:
            mismatches.append(
                "ALLOCATION_CONTRACT_CARD_CATEGORIES_MISSING:"
                + ",".join(sorted(missing_categories))
            )
        if missing_hypothesis_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_HYPOTHESIS_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_hypothesis_keywords))
            )
    packet = current.research_packet
    if packet is None:
        mismatches.append("ALLOCATION_CONTRACT_PACKET_MISSING")
    else:
        missing_packet_keywords = keyword_keys - _normalized(
            packet.target_field_keywords
        )
        if missing_packet_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_PACKET_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_packet_keywords))
            )
    return mismatches


def _plan_contract_mismatches(
    current: GraphStateModel,
    contract: dict[str, Any],
    category_keys: set[str],
    keyword_keys: set[str],
    expected_field_keys: set[str],
) -> list[str]:
    """Contract gaps between the allocation contract and the experiment plan."""
    mismatches: list[str] = []
    plan = current.experiment_plan
    plan_contract = (
        plan.parameters.get("allocation_contract", {})
        if plan is not None and isinstance(plan.parameters, dict)
        else {}
    )
    # [GUARD:SYNC_LINEAGE] If plan belongs to a different hypothesis, synchronize plan_contract with active contract
    if (
        plan is not None
        and current.current_hypothesis is not None
        and plan.hypothesis_id != current.current_hypothesis.hypothesis_id
    ):
        plan_contract = dict(contract)
    if expected_field_keys:
        plan_fields = _normalized(plan_contract.get("candidate_fields", []))
        if not plan_fields:
            mismatches.append("ALLOCATION_CONTRACT_PLAN_FIELDS_MISSING")
        else:
            missing_plan_fields = expected_field_keys - plan_fields
            if missing_plan_fields:
                mismatches.append(
                    "ALLOCATION_CONTRACT_PLAN_FIELDS_INCOMPLETE:"
                    + ",".join(sorted(missing_plan_fields))
                )
        allocation_field_values = contract.get("allocation_candidate_fields")
        if allocation_field_values is None:
            allocation_field_values = contract.get("candidate_fields", [])
        missing_allocation_fields = expected_field_keys - _normalized(
            allocation_field_values
        )
        if missing_allocation_fields:
            mismatches.append(
                "ALLOCATION_CONTRACT_ALLOCATION_FIELDS_MISSING:"
                + ",".join(sorted(missing_allocation_fields))
            )
    if plan is None or not plan_contract:
        mismatches.append("ALLOCATION_CONTRACT_PLAN_MISSING")
    else:
        missing_plan_categories = category_keys - _normalized(
            plan_contract.get("target_categories", [])
        )
        missing_plan_keywords = keyword_keys - _normalized(
            plan_contract.get("target_keywords", [])
        )
        if missing_plan_categories:
            mismatches.append(
                "ALLOCATION_CONTRACT_PLAN_CATEGORIES_MISSING:"
                + ",".join(sorted(missing_plan_categories))
            )
        if missing_plan_keywords:
            mismatches.append(
                "ALLOCATION_CONTRACT_PLAN_KEYWORDS_MISSING:"
                + ",".join(sorted(missing_plan_keywords))
            )
    return mismatches


def _allocation_contract_mismatches(current: GraphStateModel) -> list[str]:
    """Return contract violations that must block an external simulation."""

    # Shadow-mode/fixture workflows intentionally exercise routing and adapter
    # behavior without the v2 research contract.  Enforced autonomous runs
    # still take the fail-closed path below.
    if (
        pipeline_mode_for_run(current.run_id, current.pipeline_v2_mode)
        is PipelineV2Mode.SHADOW
    ):
        return []

    contract = current.allocation_contract
    if not contract:
        return []
    category_keys = _normalized(contract.get("target_categories", []) or [])
    keyword_keys = _normalized(contract.get("target_keywords", []) or [])
    return [
        *_card_and_packet_mismatches(current, category_keys, keyword_keys),
        *_plan_contract_mismatches(
            current,
            contract,
            category_keys,
            keyword_keys,
            _expected_candidate_field_keys(current, contract),
        ),
    ]
