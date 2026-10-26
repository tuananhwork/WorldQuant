"""Tests for ADR-176: Restore Pure LLM Formula Sovereignty & De-bias Generation Prompt.

Verifies:
1. Zero AST Mutation: generator does NOT call stabilize_unstable_denominators or mutate expressions.
2. De-biased Prompts: system prompt does not contain prescriptive formulas like max(abs(denom), 1.0) or rank(denom).
3. Expanded AST Depth: AST depth limit in prompt is 8.
4. Objective Unconstrained Divisor Feedback: feedback.py reports objective diagnostic when UNCONSTRAINED_DIVIDE occurs.
"""

from unittest.mock import MagicMock

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.application.generation.feedback_prior import (
    _format_compact_experiment_feedback,
)
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.ast.stabilizers import stabilize_unstable_denominators
from brain_research.domain.models_core import utc_now
from brain_research.domain.models_research import ResearchClaim, ResearchPacket


def test_stabilize_unstable_denominators_is_pure_passthrough():
    """Expression must be returned 100% untouched to preserve LLM formula sovereignty."""
    raw_expr = "divide(volume, cap)"
    result = stabilize_unstable_denominators(raw_expr)
    assert result == raw_expr, f"Expected passthrough without mutation, got: {result}"


def test_system_prompt_has_expanded_ast_depth_and_no_prescriptive_denominators():
    """System prompt must allow AST depth 8 and must NOT prescribe specific formula syntax."""
    catalog = default_catalog()
    client = MagicMock()
    client.model_name = "test-model"
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = ResearchPacket(
        packet_id="pkt-test-prompt",
        title="Test Title",
        hypothesis="Test Hypothesis",
        source_manifest=["source1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="claim",
                source_ids=["source1"],
                source_tier="academic",
                as_of=utc_now(),
                leakage_checked=True,
            )
        ],
        created_at=utc_now(),
    )

    system_prompt = generator.build_system_prompt(packet)

    # 1. AST depth limit is rendered from the validator constant
    from brain_research.domain.expression_limits import MAX_AST_DEPTH

    assert f"AST depth <= {MAX_AST_DEPTH}" in system_prompt

    # 2. Must NOT contain prescriptive formula syntax
    assert "max(abs(denom)" not in system_prompt
    assert "never divide by raw cap" not in system_prompt
    assert (
        "Combine factors additively rather than multiplying ranks" not in system_prompt
    )

    # 3. Must be 100% compliant with prompt rules
    violations = lint_prompt_compliance(system_prompt)
    assert not violations, f"Prompt compliance violations: {violations}"


def test_unconstrained_divide_feedback_is_objective_and_not_prescriptive():
    """Feedback for UNCONSTRAINED_DIVIDE must report objective diagnostic without prescribing operators."""
    feedback = _format_compact_experiment_feedback(
        expr="divide(volume, cap)",
        sharpe=0.50,
        turnover=0.20,
        fitness=0.30,
        reasons=["UNCONSTRAINED_DIVIDE"],
        sim_status="FAILED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.00,
        is_positive=False,
    )

    assert "Unconstrained Divisor" in feedback
    assert "Diagnostic:" in feedback
    assert "mathematically bounded" in feedback

    violations = lint_prompt_compliance(feedback)
    assert not violations, f"Prompt compliance violations: {violations}"
