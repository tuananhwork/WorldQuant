"""Tests verifying RefinementInput carries operator signatures and cadence metadata (ADR-205)."""

from __future__ import annotations

import json

from brain_research.llm_contracts.refinement.prompts import (
    build_refinement_user_prompt,
)
from brain_research.llm_contracts.refinement.schemas import (
    RefinementInput,
)


def test_refinement_input_carries_operator_signatures_and_cadence() -> None:
    """Verify that operator signatures, forbidden motifs, and cadence are serialized into user prompt."""
    payload = RefinementInput(
        candidate_id="cand-123",
        expression="group_neutralize(rank(close), subindustry)",
        directive="Eliminate concentrated weight and condition with liquidity filter.",
        forbidden_motifs=["multiply(group_rank, group_rank)"],
        operator_signatures={
            "trade_when": "trade_when(condition, alpha, exit)",
            "ts_decay_linear": "ts_decay_linear(x, d)",
        },
        field_cadences={
            "cash_flow_from_operations": "quarterly",
            "volume": "daily",
        },
        allowed_operators=["trade_when", "ts_decay_linear", "group_neutralize"],
        thematic_fields=["cash_flow_from_operations", "volume"],
        grouping_fields=["subindustry"],
    )

    user_prompt_str = build_refinement_user_prompt(payload)
    data = json.loads(user_prompt_str)

    assert "forbidden_motifs" in data
    assert "multiply(group_rank, group_rank)" in data["forbidden_motifs"]

    cat_ctx = data["available_catalog_context"]
    assert "operator_signatures" in cat_ctx
    assert "trade_when" in cat_ctx["operator_signatures"]
    assert "field_cadences" in cat_ctx
    assert cat_ctx["field_cadences"]["cash_flow_from_operations"] == "quarterly"
