"""Unit tests for Phase 1: Research memory dict amnesia remediation in research synthesis."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.application.research_synthesis import (
    PureLLMResearchGenerator,
    compact_research_memory_summary,
)
from brain_research.config import Settings
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models_research import ResearchFinding, ResearchHypothesis


def test_compact_research_memory_summary_supports_dict_payload() -> None:
    """Verify compact_research_memory_summary extracts hypotheses and findings when memory is a dict."""
    mem_dict: dict[str, Any] = {
        "hypotheses": [
            {
                "hypothesis_id": "hyp-001",
                "statement": "Firms with high accruals underperform.",
            }
        ],
        "findings": [
            {
                "finding_id": "find-001",
                "hypothesis_id": "hyp-001",
                "conclusion": "Options IV skew fails due to extreme sparsity in Top 3000.",
                "failure_patterns": ["LOW_SUB_UNIVERSE_SHARPE", "CONCENTRATED_WEIGHT"],
            },
            {
                "finding_id": "find-002",
                "hypothesis_id": "hyp-001",
                "conclusion": "Operating cash flow yield to cap demonstrates persistent alpha.",
                "failure_patterns": [],
            },
        ],
        "submitted_alpha_exprs": ["group_neutralize(rank(cashflow_op), subindustry)"],
        "promising_alphas": ["cand-123"],
    }

    summary = compact_research_memory_summary(mem_dict)

    assert summary["hypotheses_count"] == 1
    assert len(summary["recent_hypotheses"]) == 1
    assert summary["recent_hypotheses"][0]["hypothesis_id"] == "hyp-001"
    assert "high accruals" in summary["recent_hypotheses"][0]["statement"]

    assert len(summary["key_findings"]) >= 1
    # Check that falsified_mechanisms are identified and extracted
    assert "falsified_mechanisms" in summary
    assert len(summary["falsified_mechanisms"]) >= 1
    assert any("sparsity" in m.lower() for m in summary["falsified_mechanisms"])


def test_compact_research_memory_summary_supports_domain_model() -> None:
    """Verify compact_research_memory_summary also works seamlessly with ResearchMemory model."""
    mem = ResearchMemory(
        hypotheses=[
            ResearchHypothesis(
                hypothesis_id="hyp-002",
                title="Cash Flow Momentum",
                statement="Cash flow momentum generates cross-sectional spread.",
                rationale="Rational underreaction to fundamental drift.",
            )
        ],
        findings=[
            ResearchFinding(
                finding_id="find-003",
                hypothesis_id="hyp-002",
                conclusion="Short-dated volatility smile fails due to market maker inventory noise.",
                failure_patterns=["LOW_SHARPE"],
            )
        ],
    )

    summary = compact_research_memory_summary(mem)

    assert summary["hypotheses_count"] == 1
    assert len(summary["recent_hypotheses"]) == 1
    assert summary["recent_hypotheses"][0]["hypothesis_id"] == "hyp-002"
    assert "falsified_mechanisms" in summary
    assert len(summary["falsified_mechanisms"]) >= 1


def test_build_research_prompt_injects_falsified_mechanisms_from_dict() -> None:
    """Verify build_research_prompt renders FALSIFIED PRIOR MECHANISMS into the user prompt."""
    generator = PureLLMResearchGenerator(client=MagicMock(), settings=Settings())
    mem_dict: dict[str, Any] = {
        "findings": [
            {
                "finding_id": "find-001",
                "hypothesis_id": "hyp-001",
                "conclusion": "The empirical coupling of 30-day put-call implied volatility skew with sell-side EPS revision velocity fails in US TOP3000.",
                "failure_patterns": ["LOW_SUB_UNIVERSE_SHARPE", "CONCENTRATED_WEIGHT"],
            }
        ]
    }

    _, user_prompt = generator.build_research_prompt(
        topic="VOLATILITY_SKEW",
        memory=mem_dict,
    )

    assert (
        "FALSIFIED PRIOR MECHANISMS (Negative Falsifications to Strictly Avoid):"
        in user_prompt
    )
    assert "put-call implied volatility skew" in user_prompt
    assert "ANTI-REPETITION MANDATE:" in user_prompt


def test_synthesize_pure_llm_packet_converts_dict_memory_to_research_memory() -> None:
    """Verify synthesize_pure_llm_packet parses a raw dict into a valid ResearchMemory."""
    from brain_research.agents.research_agent import ResearchAgent
    from brain_research.application.research_synthesis import LLMResearchIdea

    mock_generator = MagicMock()
    mock_generator.generate_idea.return_value = LLMResearchIdea(
        anomaly_name="Test Anomaly",
        factor_category="MOMENTUM",
        economic_rationale="Rational momentum underreaction.",
        market_mechanism="Institutional lag",
        target_categories=["PRICE VOLUME"],
        target_field_keywords=["returns"],
        holding_horizon_days=20,
    )

    agent = ResearchAgent(
        settings=Settings(),
        allowed_hosts=set(),
        research_generator=mock_generator,
    )

    mem_dict: dict[str, Any] = {
        "hypotheses": [{"hypothesis_id": "h-1", "statement": "Test hyp"}],
        "findings": [
            {"finding_id": "f-1", "hypothesis_id": "h-1", "conclusion": "Test finding"}
        ],
    }

    packet = agent.synthesize_pure_llm_packet(
        topic="MOMENTUM",
        memory=mem_dict,
    )

    assert packet is not None
    # Verify that the generator was called with a ResearchMemory object, not a raw dict
    assert mock_generator.generate_idea.called
    call_kwargs = mock_generator.generate_idea.call_args[1]
    passed_mem = call_kwargs.get("memory")
    assert isinstance(passed_mem, ResearchMemory)
    assert len(passed_mem.hypotheses) == 1
    assert passed_mem.hypotheses[0].hypothesis_id == "h-1"
