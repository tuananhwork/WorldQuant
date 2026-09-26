"""Unit tests for Group B1 Debiasing Issues (ISSUE-04 & ISSUE-12)."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.dynamic_diagnostic import (
    build_simulation_diagnostics,
    format_diagnostic_cues_for_prompt,
)
from brain_research.application.generation import (
    AlphaGenerator,
    _format_compact_experiment_feedback,
    lint_prompt_compliance,
)
from brain_research.application.thematic_research import (
    build_thematic_sources,
    extract_economic_hypothesis,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import ResearchClaim, ResearchPacket


def test_issue_04_dynamic_diagnostic_thresholds() -> None:
    """Verify build_simulation_diagnostics extracts thresholds dynamically from EvaluationPolicy."""
    custom_policy = EvaluationPolicy(
        version="b1-custom",
        min_sharpe=2.0,
        min_fitness=1.5,
        max_turnover=0.40,
        max_concentration=0.05,
    )
    scorecard = {"sharpe": 1.2, "turnover": 0.50, "fitness": 0.8, "weight": 0.08}
    diagnostics = build_simulation_diagnostics(
        checks=[], scorecard=scorecard, policy=custom_policy
    )

    assert len(diagnostics) > 0
    formatted = format_diagnostic_cues_for_prompt(diagnostics)
    assert "Delta:" in formatted
    assert "TURNOVER: Observed 0.5000 vs Threshold 0.4000 (Delta: +0.1000)" in formatted
    assert "SHARPE: Observed 1.2000 vs Threshold 2.0000 (Delta: -0.8000)" in formatted


def test_issue_04_no_prescriptive_magic_numbers_in_system_prompt() -> None:
    """Verify system prompt contains no hardcoded ts_regression, magic numbers, or prescriptive text."""
    catalog = default_catalog()
    mock_client = MagicMock()
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    packet = ResearchPacket(
        packet_id="pkt-b1-1",
        source_manifest=["src-b1"],
        claims=[
            ResearchClaim(
                claim_id="claim-b1-1",
                text="Debiased system prompt verification claim",
                source_ids=["src-b1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Testing debiased system prompt",
        created_at=datetime.now(timezone.utc),
    )

    sys_prompt = generator._build_system_prompt(packet, ["close", "volume"])

    # Check no hardcoded ts_regression lag magic numbers (e.g. 1 or 5)
    assert "(e.g. 1 or 5)" not in sys_prompt
    assert "ts_regression" not in sys_prompt

    # Check lint compliance
    violations = lint_prompt_compliance(sys_prompt)
    assert violations == [], f"Prompt violations found: {violations}"


def test_issue_04_compact_feedback_delta_formatting() -> None:
    """Verify compact feedback reports objective observed vs threshold metric deltas."""
    feedback = _format_compact_experiment_feedback(
        expr="rank(close)",
        sharpe=0.8,
        turnover=0.90,
        fitness=0.5,
        reasons=["HIGH_TURNOVER"],
        sim_status="FAILED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "delta +0.2000" in feedback or "exceeds" in feedback
    assert "temporal smoothing" in feedback


def test_issue_12_dynamic_paper_keyword_mapping() -> None:
    """Verify thematic_research supports dynamic paper keyword mapping and custom queries."""
    # Test custom queries override
    custom_q = {"custom_theme": "cat:q-fin.PM AND (orderflow OR microstructure)"}
    sources = build_thematic_sources(theme="custom_theme", custom_queries=custom_q)
    assert "orderflow" in sources[0]

    # Test dynamic keywords override
    sources_kw = build_thematic_sources(
        theme=None, dynamic_keywords=["cashflow", "accruals"]
    )
    assert "cashflow" in sources_kw[0] and "accruals" in sources_kw[0]

    # Test dynamic hypothesis keyword extraction
    sources_hyp = build_thematic_sources(
        theme=None, hypothesis="Corporate governance and board diversity anomaly"
    )
    assert "governance" in sources_hyp[0] or "diversity" in sources_hyp[0]


def test_issue_12_extract_economic_hypothesis_custom_keywords() -> None:
    """Verify extract_economic_hypothesis maps custom keywords dynamically."""
    arxiv_xml = """<feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <title>Board Diversity and Earnings Quality</title>
        <summary>We examine corporate governance, board diversity, and ESG disclosures.</summary>
        <published>2026-01-15T00:00:00Z</published>
        <id>http://arxiv.org/abs/2601.12345</id>
      </entry>
    </feed>"""

    res = extract_economic_hypothesis(
        text=arxiv_xml,
        custom_keyword_map={
            "governance": "governance_score",
            "diversity": "board_diversity",
        },
        dynamic_keywords=["esg"],
    )
    assert res is not None
    assert (
        "governance_score" in res.target_proxies
        or "board_diversity" in res.target_proxies
        or "esg" in res.target_proxies
    )
