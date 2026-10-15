"""Tests verifying Horizon Seam Alignment across Research -> Hypothesis -> Prompt (ADR-207)."""

from __future__ import annotations

from brain_research.llm_contracts.hypothesis.prompts import (
    HYPOTHESIS_SYSTEM_PROMPT,
    build_hypothesis_user_prompt,
)
from brain_research.llm_contracts.hypothesis.schemas import HypothesisInput


def test_hypothesis_system_prompt_emphasizes_structural_horizon() -> None:
    """Source horizon must not be silently replaced by a fixed lookback range."""
    assert "15 to 30 trading days" not in HYPOTHESIS_SYSTEM_PROMPT


def test_hypothesis_input_carries_target_holding_horizon_days() -> None:
    """Verify that HypothesisInput carries and propagates target_holding_horizon_days into user prompt."""
    hyp_input = HypothesisInput(
        target_universe="TOP3000",
        target_region="USA",
        category="PRICE_MOMENTUM_REVERSAL",
        category_guidance="Options skew steepening against analyst revisions.",
        target_holding_horizon_days=25,
    )

    assert hyp_input.target_holding_horizon_days == 25
    prompt = build_hypothesis_user_prompt(hyp_input)
    assert "25 trading days" in prompt
    assert "calibrate multi-factor lookbacks to 15-30 days" not in prompt
