"""Unit tests for tag bloating guard in SynthesisReflection and prompt guidance."""

from __future__ import annotations

from brain_research.application.analysis import (
    SynthesisReflection,
    _build_reflection_prompt,
)
from brain_research.domain.models import ResearchHypothesis


def test_synthesis_reflection_truncates_and_cleans_100_tags():
    """Verify that a list of 100 tags is truncated to at most 6 clean lowercase tags."""
    raw_tags = [f"  Tag Number {i}!  " for i in range(100)]
    payload = {
        "conclusion": "Hypothesis validated based on risk-adjusted returns.",
        "confidence": 0.85,
        "evidence_summary": "Strong statistical evidence.",
        "tags": raw_tags,
        "next_actions": ["Submit candidate"],
    }

    reflection = SynthesisReflection.model_validate(payload)
    assert len(reflection.tags) <= 6
    assert reflection.tags == [
        "tag_number_0",
        "tag_number_1",
        "tag_number_2",
        "tag_number_3",
        "tag_number_4",
        "tag_number_5",
    ]

    # Direct constructor instantiation should also enforce the guard
    reflection_direct = SynthesisReflection(
        conclusion="Hypothesis validated directly.",
        tags=raw_tags,
    )
    assert len(reflection_direct.tags) <= 6
    assert reflection_direct.tags == [
        "tag_number_0",
        "tag_number_1",
        "tag_number_2",
        "tag_number_3",
        "tag_number_4",
        "tag_number_5",
    ]


def test_synthesis_reflection_preserves_and_cleans_normal_tags():
    """Verify that normal valid tags (e.g. 3 tags) are preserved, cleaned, and deduplicated."""
    tags = [
        "  Momentum Factor ",
        "volatility-shock!",
        "Momentum Factor",
        "HIGH_TURNOVER",
    ]
    reflection = SynthesisReflection(
        conclusion="Sound economic rationale observed.",
        tags=tags,
    )
    # Deduplicated and cleaned while preserving order
    assert reflection.tags == ["momentum_factor", "volatility_shock", "high_turnover"]
    assert len(reflection.tags) == 3


def test_synthesis_reflection_handles_empty_and_special_char_tags():
    """Verify empty or purely special-character tags are filtered out."""
    tags = ["   ", "###", "valid_tag", "  another tag  "]
    reflection = SynthesisReflection(
        conclusion="Sound rationale.",
        tags=tags,
    )
    assert reflection.tags == ["valid_tag", "another_tag"]


def test_synthesis_reflection_bounds_concatenated_tag_length():
    reflection = SynthesisReflection(
        conclusion="Rejected.",
        tags=["operator_misuse_" + "x" * 200],
    )

    assert len(reflection.tags) == 1
    assert len(reflection.tags[0]) <= 64


def test_build_reflection_prompt_includes_bounding_guidance():
    """Verify that _build_reflection_prompt includes explicit tag bounding guidance."""
    hypothesis = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        statement="Test hypothesis for tag bounding.",
    )
    system_prompt, _ = _build_reflection_prompt(
        hypothesis=hypothesis,
        experiments=[],
        peak_metrics={},
        failure_reasons=[],
    )

    expected_guidance = (
        '  "tags": ["tag1", "tag2"],  // 3 to 6 concise lowercase semantic tags. '
        "Do not enumerate generic keywords.\n"
    )
    assert expected_guidance in system_prompt
