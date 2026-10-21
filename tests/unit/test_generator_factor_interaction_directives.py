"""Tests verifying Factor Interaction Directives and Scale Hygiene in Generation Prompts (ADR-206)."""

from __future__ import annotations

from brain_research.llm_contracts.generation.prompts import (
    GENERATION_SYSTEM_PROMPT,
    build_generation_user_prompt,
)
from brain_research.llm_contracts.generation.schemas import AlphaGenerationInput


def test_generation_system_prompt_has_interaction_and_scale_rules() -> None:
    """Verify system prompt contains debiased factor interaction, scale alignment, and sparsity awareness rules (ADR-212)."""
    assert "Factor Interaction & Sparsity Awareness" in GENERATION_SYSTEM_PROMPT
    assert "Scale & Horizon Alignment" in GENERATION_SYSTEM_PROMPT
    assert "Sub-Universe Coverage" in GENERATION_SYSTEM_PROMPT


def test_generation_user_prompt_serializes_field_specifications() -> None:
    """Verify user prompt embeds field specifications with cadence and units."""
    gen_input = AlphaGenerationInput(
        hypothesis_statement="Earnings surprises with IV term structure steepening.",
        hypothesis_id="hyp-test",
        candidate_fields=[
            "actual_eps_value_quarterly",
            "anl4_afv4_eps_mean",
            "implied_volatility_call_30",
        ],
        field_specifications={
            "actual_eps_value_quarterly": {
                "name": "actual_eps_value_quarterly",
                "cadence": "QUARTERLY",
                "unit": "DOLLAR_PER_SHARE",
            },
            "anl4_afv4_eps_mean": {
                "name": "anl4_afv4_eps_mean",
                "cadence": "ANNUAL",
                "unit": "DOLLAR_PER_SHARE",
            },
            "implied_volatility_call_30": {
                "name": "implied_volatility_call_30",
                "cadence": "DAILY",
                "subuniverse_suitability": "LARGE_CAP_ONLY",
            },
        },
    )

    prompt = build_generation_user_prompt(gen_input)
    assert "field_specifications" in prompt
    assert "QUARTERLY" in prompt
    assert "ANNUAL" in prompt
    assert "LARGE_CAP_ONLY" in prompt
