"""Unit tests for ADR-184: Directional Polarity Parity & Anti-Multiplicative Rank Collapse.

Verifies:
1. System prompt includes objective Simulator execution polarity rules (Long top scores, Short bottom scores).
2. System prompt includes Quantile Space Conservation & Anti-Degeneracy mathematical primitives.
3. Conforms 100% with LLM_PROMPT_RULES.md (English-only, no sample alphas, no prescriptive code).
"""

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import ResearchClaim, ResearchPacket, utc_now


def _build_test_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-test-adr184",
        title="Variance Risk Premium Anomaly",
        hypothesis="Idiosyncratic variance risk premium dislocation predicts underperformance.",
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
        target_categories=["Option", "Price Volume"],
        created_at=utc_now(),
    )


def test_system_prompt_includes_simulator_polarity_convention():
    """System prompt must clarify that Simulator Longs top decile and Shorts bottom decile."""
    catalog = default_catalog()
    generator = AlphaGenerator(client=None, catalog=catalog)
    packet = _build_test_packet()
    prompt_fields = ["implied_volatility_call_30", "volume", "cap"]

    sys_prompt = generator._build_system_prompt(packet, prompt_fields)

    # 1. Must contain directional convention
    assert "SIMULATOR PORTFOLIO EXECUTION & POLARITY CONVENTION:" in sys_prompt
    assert "HIGHEST algebraic signal scores" in sys_prompt
    assert "LOWEST algebraic signal scores" in sys_prompt

    # 2. Must be 100% compliant with prompt rules
    violations = lint_prompt_compliance(sys_prompt)
    assert not violations, f"Prompt compliance violations: {violations}"


def test_system_prompt_includes_quantile_multiplication_conservation():
    """System prompt must include quantile algebra principles warning against multi-rank product collapse."""
    catalog = default_catalog()
    generator = AlphaGenerator(client=None, catalog=catalog)
    packet = _build_test_packet()
    prompt_fields = ["implied_volatility_call_30", "volume", "cap"]

    sys_prompt = generator._build_system_prompt(packet, prompt_fields)

    # 1. Must contain quantile algebra guidance
    assert "QUANTILE SPACE CONSERVATION & ANTI-DEGENERACY:" in sys_prompt
    assert "Product Degeneracy Warning:" in sys_prompt

    # 2. Must be 100% compliant with prompt rules
    violations = lint_prompt_compliance(sys_prompt)
    assert not violations, f"Prompt compliance violations: {violations}"
