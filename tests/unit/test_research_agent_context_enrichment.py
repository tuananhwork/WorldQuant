"""Unit tests for Research Agent Context Enrichment and ADR-218 Theme Residue Purge."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.application.research_synthesis import (
    PureLLMResearchGenerator,
    compact_research_memory_summary,
)
from brain_research.config import Settings


def test_compact_research_memory_summary_preserves_full_text_without_truncation() -> None:
    """Verify hypothesis statements, findings, and falsified mechanisms are NOT truncated at 200/250 chars."""
    long_statement = (
        "Firms exhibiting severe decoupling between operating cash flow generation and top-line sales growth "
        "while equity analysts sustain optimistic revenue consensus experience persistent cross-sectional "
        "underperformance across liquid US equities over multi-month holding periods due to delayed inventory adjustments."
    )
    long_failed_finding = (
        "Interacting fundamental earnings revision velocity and accrual quality with downside option skew "
        "and put-call open interest fails to capture dealer hedging unwinds within US TOP3000 equities. "
        "The horizon mismatch between multi-week fundamental drift and high-frequency delta hedging unwinds "
        "completely dilutes cross-sectional predictability."
    )
    long_positive_finding = (
        "Operating cash flow yield relative to enterprise value demonstrates persistent risk-adjusted excess returns "
        "that remain orthogonal to standard momentum and short-term reversal factors across the broader market."
    )

    mem_dict: dict[str, Any] = {
        "hypotheses": [
            {
                "hypothesis_id": "hyp-001",
                "statement": long_statement,
            }
        ],
        "findings": [
            {
                "finding_id": "find-001",
                "conclusion": long_failed_finding,
                "failure_patterns": ["LOW_SUB_UNIVERSE_SHARPE"],
            },
            {
                "finding_id": "find-002",
                "conclusion": long_positive_finding,
                "failure_patterns": [],
            },
        ],
    }

    summary = compact_research_memory_summary(mem_dict)

    # 1. Statement must be preserved in full (len > 250)
    assert len(summary["recent_hypotheses"]) == 1
    statement_out = summary["recent_hypotheses"][0]["statement"]
    assert statement_out == long_statement
    assert len(statement_out) > 250

    # 2. Falsified mechanism must be preserved in full (len > 300)
    assert len(summary["falsified_mechanisms"]) == 1
    falsified_out = summary["falsified_mechanisms"][0]
    assert falsified_out == long_failed_finding
    assert len(falsified_out) > 300

    # 3. Positive key finding must be preserved in full
    assert len(summary["key_findings"]) == 1
    key_finding_out = summary["key_findings"][0]
    assert key_finding_out == long_positive_finding
    assert len(key_finding_out) > 200


def test_compact_research_memory_summary_enforces_exclusive_partitioning() -> None:
    """Verify findings are exclusively partitioned: falsified findings go to falsified_mechanisms ONLY,

    and never duplicate into key_findings.
    """
    mem_dict: dict[str, Any] = {
        "findings": [
            {
                "finding_id": "find-fail-1",
                "conclusion": "Option skew fails due to rapid arbitrage in US TOP200.",
                "failure_patterns": ["LOW_SHARPE"],
            },
            {
                "finding_id": "find-fail-2",
                "conclusion": "Combining put-call skew fails to predict cash equity moves.",
                "failure_patterns": [],
            },
            {
                "finding_id": "find-pass-1",
                "conclusion": "Deferred revenue velocity provides persistent quarterly drift.",
                "failure_patterns": [],
            },
        ],
    }

    summary = compact_research_memory_summary(mem_dict)

    # Failed findings must only be in falsified_mechanisms
    assert len(summary["falsified_mechanisms"]) == 2
    assert any("Option skew fails" in m for m in summary["falsified_mechanisms"])
    assert any("Combining put-call skew fails" in m for m in summary["falsified_mechanisms"])

    # Key findings must ONLY contain positive / non-falsified findings
    assert len(summary["key_findings"]) == 1
    assert "Deferred revenue velocity" in summary["key_findings"][0]

    # Crucial check: zero intersection between key_findings and falsified_mechanisms
    intersection = set(summary["key_findings"]) & set(summary["falsified_mechanisms"])
    assert len(intersection) == 0


def test_compact_research_memory_summary_filters_boilerplate_lineage_hypotheses() -> None:
    """Verify hypotheses with placeholder lineage text are filtered out in favor of informative ones."""
    mem_dict: dict[str, Any] = {
        "hypotheses": [
            {
                "hypothesis_id": "hyp-real-1",
                "statement": "Real hypothesis 1: Cash flow prepayments outperform receivables.",
            },
            {
                "hypothesis_id": "hyp-junk-1",
                "statement": "Historical experiment hypothesis lineage hyp-junk-1.",
            },
            {
                "hypothesis_id": "hyp-junk-2",
                "statement": "Historical experiment hypothesis lineage hyp-junk-2.",
            },
            {
                "hypothesis_id": "hyp-real-2",
                "statement": "Real hypothesis 2: Inventory turnover divergence signals margin compression.",
            },
        ],
    }

    summary = compact_research_memory_summary(mem_dict, max_hypotheses=3)

    # Should retain hyp-real-1 and hyp-real-2, filtering out the 2 junk ones
    hyp_ids = [h["hypothesis_id"] for h in summary["recent_hypotheses"]]
    assert "hyp-junk-1" not in hyp_ids
    assert "hyp-junk-2" not in hyp_ids
    assert "hyp-real-1" in hyp_ids
    assert "hyp-real-2" in hyp_ids


def test_build_research_prompt_renders_experiment_datafields_for_anti_anchoring() -> None:
    """Verify build_research_prompt displays primary datafields for each experiment in PRIOR PERFORMANCE SIGNALS."""
    generator = PureLLMResearchGenerator(client=MagicMock(), settings=Settings())

    experiments = [
        {
            "experiment_id": "exp-test-01",
            "candidate_id": "cand-01",
            "expression": "group_neutralize(divide(cash, add(revenue, 1)), subindustry)",
            "metrics": {"sharpe": 1.52, "fitness": 1.09},
            "passed": True,
            "rejection_reasons": [],
        },
        {
            "experiment_id": "exp-test-02",
            "candidate_id": "cand-02",
            "expression": "ts_decay_linear(group_rank(volume, sector), 10)",
            "metrics": {"sharpe": 0.35, "fitness": 0.12},
            "passed": False,
            "rejection_reasons": ["LOW_SHARPE"],
        },
    ]

    _, user_prompt = generator.build_research_prompt(
        experiments=experiments,
    )

    assert "PRIOR PERFORMANCE SIGNALS (TOP PERFORMERS & FAILURES):" in user_prompt
    assert "exp-test-01" in user_prompt
    assert "exp-test-02" in user_prompt
    # The prompt must display the datafields used so the Anti-Anchoring directive is actionable
    assert "Fields=" in user_prompt
    assert "cash" in user_prompt
    assert "revenue" in user_prompt
    assert "volume" in user_prompt


def test_research_agent_purges_legacy_theme_references_per_adr218() -> None:
    """Verify research synthesis and research agent do not use 'General Quantitative Factor' fallback."""
    from brain_research.agents.research_agent import ResearchAgent

    mock_generator = MagicMock()
    mock_generator.generate_idea.return_value = MagicMock(
        anomaly_name="Test",
        factor_category="ACCELERATION",
        economic_rationale="Test rationale",
        market_mechanism="Test mechanism",
        target_categories=["FUNDAMENTAL"],
        target_field_keywords=["revenue"],
        target_data_descriptions=["Sales"],
        holding_horizon_days=20,
        expected_direction="POSITIVE",
    )
    mock_dedup = MagicMock()
    mock_dedup.generate_orthogonal_idea.return_value = (
        mock_generator.generate_idea.return_value,
        MagicMock(is_unique=True, max_similarity=0.1),
    )

    agent = ResearchAgent(
        settings=Settings(),
        allowed_hosts=set(),
        research_generator=mock_generator,
        research_deduplicator=mock_dedup,
    )

    # When no topic or theme is supplied, it must not default to 'General Quantitative Factor'
    agent.synthesize_pure_llm_packet(topic=None, theme=None)
    call_kwargs = mock_dedup.generate_orthogonal_idea.call_args[1]
    passed_topic = call_kwargs.get("topic") or call_kwargs.get("theme")
    assert passed_topic != "General Quantitative Factor"

    # In generator metadata, topic is used instead of theme
    mock_client = MagicMock()
    mock_client.complete_json.return_value = MagicMock()
    generator = PureLLMResearchGenerator(client=mock_client, settings=Settings())

    generator.generate_idea(topic="accounting_accruals")
    call_kwargs = mock_client.complete_json.call_args[1]
    metadata = call_kwargs.get("metadata", {})

    assert metadata.get("theme") != "General Quantitative Factor"
    assert "topic" in metadata
    assert metadata["topic"] == "accounting_accruals"
