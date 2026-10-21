"""Unit tests for ADR-188: Objective Fitness-Turnover Tradeoff & Dynamic Safe Denominator Prompting.

Verifies:
1. format_failed_checks_with_economic_cues generates an objective mathematical tradeoff diagnostic for LOW_FITNESS.
2. The diagnostic dynamically reflects the current candidate's turnover from scorecard without hardcoded numbers.
3. AlphaGenerator system prompt includes explicit dynamic safe denominator guidance.
4. Conforms 100% with LLM_PROMPT_RULES.md (no sample alphas, no prescriptive code, pure English).
"""

from brain_research.application.generation.feedback import lint_prompt_compliance
from brain_research.application.generation.generator import AlphaGenerator
from brain_research.domain.alpha import (
    _extract_failed_checks_and_cues,
    default_catalog,
)
from brain_research.domain.models import ResearchClaim, ResearchPacket, utc_now


def test_low_fitness_economic_cue_includes_turnover_tradeoff_dynamically():
    """Diagnostic for LOW_FITNESS must explain the mathematical Fitness-Turnover relationship using dynamic metrics."""
    failed_checks = [{"name": "LOW_FITNESS", "result": "FAIL"}]
    scorecard = {
        "fitness": 0.77,
        "turnover": 0.584,
        "sharpe": 1.72,
    }

    cues = _extract_failed_checks_and_cues(
        scorecard=scorecard,
        rejection_reasons=["LOW_FITNESS"],
        failed_checks_raw=failed_checks,
    )

    assert len(cues) >= 1
    cue = cues[0]
    assert cue["check_name"] == "LOW_FITNESS"
    diag = cue["economic_diagnostic"]

    # 1. Must explain the formulaic tradeoff
    assert (
        "Fitness = Sharpe * sqrt(|Annualized_Returns| / max(Turnover, 0.125))" in diag
    )
    # 2. Must dynamically inject observed turnover from the current scorecard (58.4%)
    assert "58.4%" in diag or "0.58" in diag
    # 3. Must be generic and trade-off focused, not prescriptive code
    assert "ts_decay_linear(x, 10)" not in diag
    assert "rank(" not in diag

    # 4. Must pass prompt compliance linting (100% pure standard English, no sample alphas)
    violations = lint_prompt_compliance(diag)
    assert not violations, f"Prompt compliance violations found: {violations}"


def test_generator_prompt_includes_dynamic_safe_denominator_guidance():
    """AlphaGenerator system prompt must instruct safe lower-bounding for division ratios."""
    catalog = default_catalog()
    generator = AlphaGenerator(client=None, catalog=catalog)
    packet = ResearchPacket(
        packet_id="pkt-test-adr188",
        title="Test Packet",
        hypothesis="Hypothesis statement",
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
        target_categories=["Fundamental", "Price Volume"],
        created_at=utc_now(),
    )
    prompt_fields = ["cap", "cashflow_op"]

    sys_prompt = generator._build_system_prompt(packet, prompt_fields)

    assert "MANDATORY SAFE DENOMINATOR PROTECTION:" in sys_prompt
    assert "bound its denominator away from zero" in sys_prompt

    violations = lint_prompt_compliance(sys_prompt)
    assert not violations, f"Prompt compliance violations: {violations}"
