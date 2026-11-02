"""The live hypothesis planner prompts come from the contract and carry no typed vocabulary.

They used to be built inline in the graph node, overriding the contract, and carried topic
priming (sentiment / borrow / analyst "dual forces"), a ratio vocabulary (roic, roe,
gross_margin, ...) and a typed list of banned domains (LLM_PROMPT_RULES principles 2-4,
ADR-220). Categories and intents now come only from the active catalog.
"""

from __future__ import annotations

import re

import pytest

from brain_research.llm_contracts.hypothesis.prompts import (
    build_continuation_user_prompt,
    build_pivot_user_prompt,
    build_planner_system_prompt,
)
from brain_research.llm_contracts.hypothesis.schemas import HypothesisFormulation

CATEGORIES = ["FUNDAMENTAL", "PRICE_VOLUME"]
INTENTS = ["operating_cash_flow", "total_assets"]
TYPED_VOCABULARY = (
    "roic",
    "gross_margin",
    "asset_turnover",
    "13F",
    "Insider",
    "T10Y2Y",
    "Securities Lending",
    "borrow dynamics",
    "Informed Directional Pressure",
)


@pytest.mark.parametrize("pivot", [True, False])
def test_planner_system_prompt_lists_only_catalog_categories_and_intents(
    pivot: bool,
) -> None:
    prompt = build_planner_system_prompt(
        pivot=pivot,
        universe="TOP3000",
        region="USA",
        catalog_categories=CATEGORIES,
        catalog_intents=INTENTS,
    )

    for word in TYPED_VOCABULARY:
        assert word.lower() not in prompt.lower()
    assert all(c in prompt for c in CATEGORIES) and all(i in prompt for i in INTENTS)


def test_the_output_keys_are_the_schema_fields_the_model_writes() -> None:
    prompt = build_planner_system_prompt(
        pivot=False,
        universe="TOP3000",
        region="USA",
        catalog_categories=CATEGORIES,
        catalog_intents=INTENTS,
    )
    keys = re.search(r"exactly these keys: ([a-z_, ]+)\.", prompt)
    assert keys is not None

    listed = {k.strip() for k in keys.group(1).split(",")}
    expected = set(HypothesisFormulation.model_fields) - {
        "lineage_id",
        "context_snapshot_hash",
    }
    assert listed == expected


def test_pivot_user_prompt_carries_the_rejected_hypothesis_and_its_diagnostics() -> (
    None
):
    prompt = build_pivot_user_prompt(
        universe="TOP3000",
        region="USA",
        claims_context="",
        allocation_context="",
        policy_context="",
        historical_memory_context="",
        catalog_categories=CATEGORIES,
        previous_statement="Accruals predict returns.",
        previous_mechanism="Earnings quality.",
        previous_criteria="Sharpe below policy",
        diagnostic_lines=["- Diagnostic Culprits: field_a"],
    )

    assert "Accruals predict returns." in prompt
    assert "- Diagnostic Culprits: field_a" in prompt


def test_continuation_user_prompt_lists_prior_hypotheses_to_avoid() -> None:
    prompt = build_continuation_user_prompt(
        anomaly_name="Accrual anomaly",
        allocation_context="",
        historical_memory_context="",
        catalog_intents=INTENTS,
        claims_summary="[c1] claim",
        policy_context="",
        prior_hypotheses=["'Old': old statement"],
    )

    assert "DO NOT REPEAT" in prompt and "- 'Old': old statement" in prompt
    assert (
        build_continuation_user_prompt(
            anomaly_name="a",
            allocation_context="",
            historical_memory_context="",
            catalog_intents=[],
            claims_summary="",
            policy_context="",
            prior_hypotheses=[],
        ).count("DO NOT REPEAT")
        == 0
    )
