"""Unit tests for Fitness Dynamics and Horizon Lookback Prompt Guidance (ADR 128)."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import (
    AlphaGenerator,
    GeneratedAlphaBatch,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
    ResearchClaim,
    ResearchPacket,
    StrategicDecisionType,
    StrategicDirective,
    SynthesisReflectionDecision,
)


def _make_test_packet() -> ResearchPacket:
    claim = ResearchClaim(
        claim_id="claim-fitness-1",
        text="Cashflow per share estimate revisions and trading volume dynamics",
        source_ids=["src-1"],
        as_of=datetime.now(timezone.utc),
        leakage_checked=True,
    )
    return ResearchPacket(
        packet_id="pkt-fitness-test",
        source_manifest=["src-1"],
        hypothesis="Cashflow per share estimate revisions and trading volume dynamics",
        mechanism="Institutional underreaction to persistent cashflow revisions.",
        target_categories=["ANALYST", "FUNDAMENTAL", "PRICE_VOLUME"],
        target_field_keywords=["operating_income", "sales", "volume", "cap"],
        claims=[claim],
        created_at=datetime.now(timezone.utc),
        context_snapshot_hash=hashlib.sha256(b"fitness-test").hexdigest(),
    )


def test_alpha_generator_system_prompt_contains_fitness_dynamics():
    """Verify that AlphaGenerator system prompt explains Fitness dynamics mathematically

    and guides lookback window selection without hardcoding sample formulas.
    """
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Cashflow estimate revisions momentum",
        expressions=[
            "group_neutralize(ts_decay_linear(group_rank(ts_delta(operating_income, 20), subindustry), 15), subindustry)"
        ],
    )

    generator = AlphaGenerator(catalog=catalog, client=mock_client)
    packet = _make_test_packet()

    generator.generate(packet=packet)

    call_args = mock_client.complete_json.call_args
    system_prompt = call_args.kwargs.get("system") or call_args[1].get("system", "")

    # 1. Must contain mathematical intuition for Fitness dynamics
    assert "FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING:" in system_prompt
    assert "sqrt(" in system_prompt or "square root" in system_prompt.lower()
    assert "Turnover" in system_prompt or "turnover" in system_prompt

    # 2. Must guide lookback windows matching economic update frequency (10-30 days for accounting/forecasts)
    assert "10-30 days" in system_prompt or "10 to 30 days" in system_prompt or "medium lookback" in system_prompt.lower()

    # 3. Must NOT hardcode any sample formula (Zero Sample Alpha Rule)
    assert "rank(close)" not in system_prompt
    assert "ts_delta(close, 5)" not in system_prompt


def test_alpha_refiner_system_prompt_contains_fitness_and_lookback_guidance():
    """Verify that AlphaAgent (Modeler Refiner) prompt guides Fitness and lookback balancing."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.complete_json.return_value = AlphaRefinementResponse(
        economic_analysis="Expanded lookback window to 20 days and decay to 15 days to reduce turnover",
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="group_neutralize(ts_decay_linear(group_rank(divide(ts_delta(operating_income, 20), max(abs(cap), 1000)), subindustry), 15), subindustry)",
                rationale="Lower turnover increases Fitness",
            )
        ],
    )

    agent = AlphaAgent(catalog=catalog, client=mock_client)
    parent = AlphaCandidate(
        candidate_id="cand-test-parent",
        expression="group_neutralize(ts_decay_linear(group_rank(divide(ts_delta(operating_income, 5), max(abs(cap), 1000)), subindustry), 5), subindustry)",
        fingerprint=hashlib.sha256(b"cand-parent").hexdigest(),
    )

    decision = SynthesisReflectionDecision(
        economic_diagnosis="Short lookback window caused excessive turnover (35%), capping Fitness at 0.65",
        chosen_decision=StrategicDecisionType.DEEP_REFINE,
        target_candidate_id=parent.candidate_id,
        confidence_score=0.9,
        strategic_directives=[
            StrategicDirective(
                action="Expand delta lookback to 20 days and decay to 15 days to lower turnover below 10%",
                intended_improvement="Fitness and Turnover",
            )
        ],
    )

    agent.refine_with_strategic_directive(decision=decision, target_candidate=parent)

    call_args = mock_client.complete_json.call_args
    user_prompt = call_args.kwargs.get("user") or call_args[1].get("user", "")
    system_prompt = call_args.kwargs.get("system") or call_args[1].get("system", "")
    all_prompt = f"{system_prompt}\n{user_prompt}"

    assert "FITNESS DYNAMICS & MULTI-DAY HORIZON BALANCING" in all_prompt
    assert "10-30 days" in all_prompt
