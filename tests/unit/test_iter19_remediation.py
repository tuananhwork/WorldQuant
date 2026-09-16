"""Unit tests for Iteration 19 Remediation.

Tests:
1. Academic Math Context Preservation from Research Packet to LLM Prompt.
2. Trivial Parameter Mutation Trap Prevention (has_inner_subtree_mutation).
3. Safe Denominator Prompt Directives (preventing UNCONSTRAINED_DIVIDE at Event #101).
"""

from datetime import datetime, timezone

from brain_research.agents.alpha_agent import (
    AlphaAgent,
    _generate_inner_subtree_and_window_mutations,
    has_inner_subtree_mutation,
)
from brain_research.application.context_compiler import (
    SAFE_DENOMINATOR_PROMPT_DIRECTIVE,
    build_safe_denominator_directive,
    compress_research_evidence,
    extract_academic_math_context,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket


def make_sample_packet(
    formula_patterns: list[str] | None = None,
    hypothesis: str = "Downside volatility asymmetry predicts stock returns.",
) -> ResearchPacket:
    return ResearchPacket(
        packet_id="packet-iter19-test",
        source_manifest=["arxiv:2401.12345"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Downside semivariance ts_std_dev(min(returns, 0), window) measures downside risk asymmetry.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        formula_patterns=formula_patterns or ["ts_std_dev(min(returns, 0), 20)"],
        created_at=datetime.now(timezone.utc),
        mechanism="Downside return semivariance premium compensation mechanism.",
    )


def test_academic_math_context_extraction():
    """Verify extract_academic_math_context preserves quantitative formulas and academic operators."""
    packet = make_sample_packet(formula_patterns=["ts_std_dev(min(returns, 0), 20)"])
    math_ctx = extract_academic_math_context(packet)

    assert "ACADEMIC MATHEMATICAL FORMULAS & QUANTITATIVE OPERATORS:" in math_ctx
    assert "ts_std_dev(min(returns, 0), 20)" in math_ctx
    assert "Downside Semivariance" in math_ctx or "Academic Math Preservation Directive" in math_ctx


def test_compress_research_evidence_structure():
    """Verify compress_research_evidence retains structured research insights."""
    packet = make_sample_packet()
    compressed = compress_research_evidence(packet)

    assert "STRUCTURED RESEARCH INSIGHT:" in compressed
    assert "Economic Mechanism:" in compressed
    assert "Empirical Claim:" in compressed


def test_has_inner_subtree_mutation():
    """Verify has_inner_subtree_mutation distinguishes trivial window parameter tweaks from core structural mutations."""
    orig = "ts_decay_linear(returns, 5)"

    # Trivial window adjustments -> False
    assert not has_inner_subtree_mutation(orig, "ts_decay_linear(returns, 20)")
    assert not has_inner_subtree_mutation(orig, "ts_decay_linear(returns, 15)")

    # Trivial scalar tweak -> False
    assert not has_inner_subtree_mutation("add(returns, 0.01)", "add(returns, 0.05)")

    # Core operator swap -> True
    assert has_inner_subtree_mutation(orig, "ts_mean(returns, 5)")

    # Field change -> True
    assert has_inner_subtree_mutation(orig, "ts_decay_linear(close, 5)")

    # Inner subtree addition -> True
    assert has_inner_subtree_mutation(orig, "ts_decay_linear(rank(returns), 20)")
    assert has_inner_subtree_mutation("divide(close, open)", "divide(close, add(abs(open), 0.001))")


def test_generate_inner_subtree_and_window_mutations_forbid_trivial():
    """Verify _generate_inner_subtree_and_window_mutations filters out pure window tweaks when forbid_trivial_window_only is True."""
    orig = "ts_decay_linear(returns, 5)"
    all_muts = _generate_inner_subtree_and_window_mutations(orig, forbid_trivial_window_only=False)
    sub_muts = _generate_inner_subtree_and_window_mutations(orig, forbid_trivial_window_only=True)

    # all_muts should include "ts_decay_linear(returns, 20)"
    assert any("ts_decay_linear(returns, 20)" in m for m in all_muts)

    # sub_muts should ONLY include operator changes like "ts_mean(returns, 5)", never pure window changes
    assert not any(m == "ts_decay_linear(returns, 20)" for m in sub_muts)
    assert any("ts_mean" in m for m in sub_muts)


def test_alpha_agent_mutate_expression_forbids_trivial_on_negative_pnl():
    """Verify AlphaAgent.mutate_expression enforces inner subtree mutation when negative PnL is reported."""
    catalog = default_catalog()
    agent = AlphaAgent(generator=None, catalog=catalog)
    orig = "ts_decay_linear(returns, 5)"

    mutations = agent.mutate_expression(
        orig,
        rejection_reasons=["NEGATIVE_PNL", "LOW_SHARPE"],
        limit=5,
    )

    # Ensure no returned mutation is a pure window tweak
    for mut in mutations:
        assert has_inner_subtree_mutation(orig, mut), f"Trivial parameter mutation found in negative PnL response: {mut}"


def test_safe_denominator_prompt_directive():
    """Verify SAFE_DENOMINATOR_PROMPT_DIRECTIVE is present and required in generation system prompts."""
    assert SAFE_DENOMINATOR_PROMPT_DIRECTIVE in build_safe_denominator_directive()
    assert "MANDATORY SAFE DENOMINATOR PROTECTION" in SAFE_DENOMINATOR_PROMPT_DIRECTIVE
    assert "add(abs(denom), 0.001)" in SAFE_DENOMINATOR_PROMPT_DIRECTIVE or "max(abs(denom), 0.001)" in SAFE_DENOMINATOR_PROMPT_DIRECTIVE


def test_generation_system_prompt_remediation():
    """Verify AlphaGenerator system prompt includes safe denominator directives and academic math context, and excludes old anti-guard line."""
    class DummyClient:
        pass

    catalog = default_catalog()
    generator = AlphaGenerator(client=DummyClient(), catalog=catalog)
    packet = make_sample_packet(formula_patterns=["ts_std_dev(min(returns, 0), 20)"])

    sys_prompt = generator._build_system_prompt(packet, prompt_fields=["returns", "close"])

    # Must contain safe denominator directive
    assert "MANDATORY SAFE DENOMINATOR PROTECTION" in sys_prompt
    assert "add(abs(denom), 0.001)" in sys_prompt or "max(abs(denom), 0.001)" in sys_prompt

    # Must contain academic math context
    assert "ACADEMIC MATHEMATICAL FORMULAS & QUANTITATIVE OPERATORS:" in sys_prompt
    assert "ts_std_dev(min(returns, 0), 20)" in sys_prompt

    # Must NOT contain old anti-guard directive
    assert "Never insert arbitrary numerical smoothing constants or ungrounded scalar shifts as denominator guards" not in sys_prompt
