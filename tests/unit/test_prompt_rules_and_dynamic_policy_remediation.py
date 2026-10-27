"""Unit tests for Decision 77: Prompt Debiasing and Dynamic Policy Remediation.

Verifies:
1. System prompt does not hardcode '5 to 15 day lookback' or 'Fitness above 1.0'.
2. extract_academic_math_context does not inject raw formula_patterns into prompt strings.
3. AlphaAgent._build_refinement_prompt uses dynamic policy thresholds for elite/promising alpha classification.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.context_compiler_compression import (
    extract_academic_math_context,
)
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def _sample_packet_with_patterns() -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-test-77",
        source_manifest=["manifest-77"],
        claims=[
            ResearchClaim(
                claim_id="claim-77-1",
                text="Firms with high operating cash flow relative to net income generate alpha.",
                source_ids=["src-77-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Operating cash flow accrual anomaly",
        mechanism="Cashflow accrual divergence due to earnings fixation.",
        formula_patterns=[
            "rank(ts_std_dev(min(returns, 0), 20))",
            "ts_decay_linear(volume, 5)",
        ],
        created_at=datetime.now(timezone.utc),
    )


def test_system_prompt_no_hardcoded_lookback_or_fitness() -> None:
    """System prompt must not prescribe fixed '5 to 15 day lookback' or fixed 'Fitness above 1.0'."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "test-model"
    mock_client.last_usage = {"prompt_tokens": 10.0, "completion_tokens": 10.0}

    captured_prompts: dict[str, str] = {}

    def mock_complete_json(*args: Any, **kwargs: Any) -> Any:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")
        return model_cls(
            hypothesis="Test", candidates=[GeneratedCandidate(expression="rank(close)")]
        )

    mock_client.complete_json = mock_complete_json
    custom_policy = EvaluationPolicy(version="custom-fit", min_fitness=1.50)
    generator = AlphaGenerator(client=mock_client, catalog=catalog)
    generator.generate(_sample_packet_with_patterns(), policy=custom_policy)

    sys_p = captured_prompts.get("system", "")

    assert "5 to 15 day lookback" not in sys_p, (
        "Must not prescribe 5 to 15 day lookback window"
    )
    assert "Fitness above 1.0" not in sys_p, (
        "Must not hardcode Fitness above 1.0 in system prompt"
    )


def test_extract_academic_math_context_no_raw_formula_injection() -> None:
    """extract_academic_math_context must not inject raw formula_patterns expressions into prompt."""
    packet = _sample_packet_with_patterns()
    math_context = extract_academic_math_context(packet)

    # Raw formulas must not be present in prompt strings
    assert "rank(ts_std_dev(min(returns, 0), 20))" not in math_context
    assert "ts_decay_linear(volume, 5)" not in math_context
    # Must contain economic mechanism guidance
    assert "ACADEMIC QUANTITATIVE MECHANISMS" in math_context


def test_alpha_agent_refinement_prompt_uses_dynamic_policy() -> None:
    """AlphaAgent._build_refinement_prompt must dynamically use policy thresholds."""
    agent = AlphaAgent()
    cand = AlphaCandidate(
        candidate_id="cand-1", expression="rank(close)", fingerprint="fp-1"
    )
    sim = {"metrics": {"sharpe": 1.10, "fitness": 0.90, "pnl": 100000.0}}

    # With default policy (min_sharpe=1.25, min_fitness=1.00), sharpe 1.10 is NOT elite
    custom_policy_strict = EvaluationPolicy(
        version="strict", min_sharpe=1.50, min_fitness=1.20
    )
    failed_checks = [{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}]
    sys_prompt, user_prompt = agent._build_refinement_prompt(
        cand,
        simulation=sim,
        policy=custom_policy_strict,
        failed_checks=failed_checks,
        generation_depth=2,
    )
    # Should not trigger elite refinement directive when below policy min_sharpe
    assert "MULTI_TURN_ELITE_REFINEMENT" not in user_prompt

    # With a lower hurdle policy (min_sharpe=1.00, min_fitness=0.80), sharpe 1.10 IS elite
    custom_policy_lenient = EvaluationPolicy(
        version="lenient", min_sharpe=1.00, min_fitness=0.80
    )
    sys_prompt_lenient, user_prompt_lenient = agent._build_refinement_prompt(
        cand,
        simulation=sim,
        policy=custom_policy_lenient,
        failed_checks=failed_checks,
        generation_depth=2,
    )
    assert (
        "MULTI_TURN_ELITE_REFINEMENT" in user_prompt_lenient
        or "meet or exceed policy requirements" in user_prompt_lenient
    )
