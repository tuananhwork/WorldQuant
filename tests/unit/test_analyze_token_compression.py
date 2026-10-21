"""Tests for Analyze Token Compression and Finding Reflection Prompt hygiene (ADR-205)."""

from __future__ import annotations

from brain_research.llm_contracts.synthesis.prompts import (
    build_finding_reflection_user_prompt,
)
from brain_research.llm_contracts.synthesis.schemas import (
    CompactExperimentSignal,
    FindingReflectionInput,
)


def test_compact_experiment_signal_and_bounded_prompt_length() -> None:
    """Verify that FindingReflectionInput bounds user prompt to well below 3,000 characters."""
    # Simulate bulky experiments that previously blew up to 125k characters
    mock_exps = [
        CompactExperimentSignal(
            experiment_id=f"exp-bulk-{i}",
            expression=f"group_neutralize(ts_decay_linear(rank(close), {10 + i}), subindustry)",
            sharpe=0.54 + i * 0.05,
            fitness=0.18 + i * 0.02,
            turnover=0.25,
            failed_checks=["LOW_SUB_UNIVERSE_SHARPE", "CONCENTRATED_WEIGHT"],
            passed=False,
        )
        for i in range(10)
    ]

    finding_input = FindingReflectionInput(
        hypothesis_statement="Within the US TOP3000 universe, equities with high cashflow diverge from skew.",
        experiments=mock_exps,
        peak_metrics={"sharpe": 0.54, "fitness": 0.18},
        failure_reasons=[
            "LOW_SUB_UNIVERSE_SHARPE (0.20 < 0.23)",
            "CONCENTRATED_WEIGHT",
        ],
        candidate_expression="group_neutralize(ts_decay_linear(rank(close), 10), subindustry)",
    )

    user_prompt = build_finding_reflection_user_prompt(finding_input)

    # Large experiment histories must fit the 3,000-character context budget.
    assert len(user_prompt) < 3000
    assert "exp-bulk-0" in user_prompt
    assert "LOW_SUB_UNIVERSE_SHARPE" in user_prompt
