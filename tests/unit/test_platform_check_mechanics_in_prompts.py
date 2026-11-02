"""The LLM sees how the platform computes its submission checks (official documentation).

Since 2026-10-29, 46% of evaluations failed LOW_SUB_UNIVERSE_SHARPE and 32% failed
CONCENTRATED_WEIGHT, while the prompts described neither check: the sub-universe limit scales
with the alpha's own Sharpe, and the weight test also fails on days when few instruments hold
weight. Every number in the rendered block comes from ``domain.platform_checks`` or the policy.
"""

from __future__ import annotations

import re

from brain_research.application.dynamic_diagnostic import build_simulation_diagnostics
from brain_research.domain.models_execution import DiagnosticCategory
from brain_research.domain.platform_checks import (
    MAX_SINGLE_INSTRUMENT_WEIGHT,
    SELF_CORRELATION_SHARPE_MARGIN,
    SUB_UNIVERSE_SHARPE_FACTOR,
    sub_universe_sharpe_limit,
    submission_minima,
    universe_size,
)
from brain_research.llm_contracts.constraints import (
    PolicyRequirements,
    render_platform_checks,
)
from brain_research.llm_contracts.generation.prompts import (
    build_generation_system_prompt,
)
from brain_research.llm_contracts.generation.schemas import AlphaGenerationInput
from brain_research.llm_contracts.refinement.prompts import (
    build_refinement_system_prompt,
)
from brain_research.llm_contracts.strategist.prompts import (
    build_strategist_system_prompt,
)

POLICY = PolicyRequirements(min_sharpe=1.25, min_fitness=1.0, max_self_correlation=0.6)
HEADER = "PLATFORM SUBMISSION CHECKS"


def _numbers(text: str) -> set[float]:
    return {float(n) for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text)}


def test_every_number_in_the_checks_block_comes_from_the_domain_or_the_policy() -> None:
    block = render_platform_checks(POLICY, delay=0)
    minima = submission_minima(0)
    assert minima is not None

    allowed = {
        SUB_UNIVERSE_SHARPE_FACTOR,
        MAX_SINGLE_INSTRUMENT_WEIGHT * 100,
        SELF_CORRELATION_SHARPE_MARGIN * 100,
        0.6,
        minima.sharpe,
        minima.fitness,
        0.0,
    }
    assert _numbers(block) <= allowed


def test_delay_minima_follow_the_simulation_delay() -> None:
    d0 = submission_minima(0)
    d1 = submission_minima(1)
    assert d0 is not None and d1 is not None
    assert d0.sharpe > d1.sharpe and d0.fitness > d1.fitness
    assert (
        f"Delay-0 platform minima: Sharpe above {d0.sharpe:g}"
        in render_platform_checks(POLICY, delay=0)
    )
    assert "Delay-" not in render_platform_checks(POLICY)


def test_the_sub_universe_limit_scales_with_the_alpha_sharpe() -> None:
    size = universe_size("TOP3000")
    sub = universe_size("TOP1000")
    assert size == 3000 and sub == 1000

    low = sub_universe_sharpe_limit(1.0, size, sub)
    high = sub_universe_sharpe_limit(2.0, size, sub)
    assert high == 2 * low
    assert universe_size("ILLIQUID_MINVOL1M") is None


def test_generation_refinement_and_strategist_prompts_carry_the_checks() -> None:
    prompts = [
        build_generation_system_prompt(
            AlphaGenerationInput(
                hypothesis_statement="h", policy=POLICY, market_delay=1
            )
        ),
        build_refinement_system_prompt(POLICY),
        build_strategist_system_prompt(),
    ]
    for prompt in prompts:
        assert HEADER in prompt
        assert "Sub-universe test" in prompt and "Weight test" in prompt


def _cue_messages(checks: list[dict[str, object]], scorecard: dict[str, float]) -> dict:
    out: dict[DiagnosticCategory, str] = {}
    for feedback in build_simulation_diagnostics(checks, scorecard):
        out[feedback.category] = " ".join(c.message for c in feedback.cues)
    return out


def test_a_weight_failure_names_the_day_and_the_weight_it_reached() -> None:
    cues = _cue_messages(
        [
            {
                "name": "CONCENTRATED_WEIGHT",
                "result": "FAIL",
                "date": "2022-01-25",
                "limit": 0.1,
                "value": 0.144308,
            }
        ],
        {"sharpe": 1.6, "fitness": 1.1},
    )

    message = cues[DiagnosticCategory.CONCENTRATED_WEIGHT]
    assert "2022-01-25" in message and "14.4%" in message


def test_a_sub_universe_failure_explains_that_the_limit_follows_the_alpha_sharpe() -> (
    None
):
    cues = _cue_messages(
        [
            {
                "name": "LOW_SUB_UNIVERSE_SHARPE",
                "result": "FAIL",
                "limit": 0.79,
                "value": 0.52,
            }
        ],
        {"sharpe": 1.82, "fitness": 1.2},
    )

    message = cues[DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE]
    assert "0.52" in message and "0.79" in message and "1.82" in message


def test_delay_zero_presets_under_delay_one_thresholds_are_flagged() -> None:
    from brain_research.domain.platform_checks import thresholds_below_platform_minima

    assert thresholds_below_platform_minima(1.25, 1.0, [1]) == []
    flagged = thresholds_below_platform_minima(1.25, 1.0, [1, 0])
    assert len(flagged) == 2 and all(w.startswith("delay 0") for w in flagged)
