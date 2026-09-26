"""Unit tests for research paper deduplication and rotation in extract_economic_hypothesis."""

from brain_research.application.thematic_research import extract_economic_hypothesis

SAMPLE_ARXIV_ATOM_FEED = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>ArXiv Query Results</title>
  <entry>
    <id>http://arxiv.org/abs/2608.00001v1</id>
    <title>Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, Macroeconomic Indicators, and Technical Signals</title>
    <summary>Abstract 1: LLM sentiment trading signals for equity market anomalies.</summary>
    <published>2026-08-01T12:00:00Z</published>
    <link href="http://arxiv.org/abs/2608.00001v1" rel="alternate" type="text/html"/>
  </entry>
  <entry>
    <id>http://arxiv.org/abs/2608.00002v1</id>
    <title>Paper 2: Accrual Persistence and Earnings Quality Signal</title>
    <summary>Abstract 2: Accruals and earnings quality for cross-sectional alpha.</summary>
    <published>2026-08-02T12:00:00Z</published>
    <link href="http://arxiv.org/abs/2608.00002v1" rel="alternate" type="text/html"/>
  </entry>
</feed>
"""


def test_extract_economic_hypothesis_rotates_by_selected_index():
    """Verify that selected_index rotates through paper pool safely using modulo arithmetic."""
    payload_0 = extract_economic_hypothesis(SAMPLE_ARXIV_ATOM_FEED, selected_index=0)
    payload_1 = extract_economic_hypothesis(SAMPLE_ARXIV_ATOM_FEED, selected_index=1)
    payload_3 = extract_economic_hypothesis(
        SAMPLE_ARXIV_ATOM_FEED, selected_index=3
    )  # 3 % 2 = 1

    assert payload_0 is not None
    assert payload_1 is not None
    assert payload_3 is not None

    assert "Large Language Model" in payload_0.anomaly_name
    assert "Paper 2" in payload_1.anomaly_name
    assert "Paper 2" in payload_3.anomaly_name


def test_extract_economic_hypothesis_skips_truncated_seen_titles():
    """Verify that paper matching a truncated seen_titles entry (e.g. 60 chars) is correctly skipped."""
    truncated_title = "Large Language Model-Driven Small-Capitalization Trading: In"
    seen_titles = {truncated_title}
    payload = extract_economic_hypothesis(
        SAMPLE_ARXIV_ATOM_FEED, seen_titles=seen_titles, selected_index=0
    )

    assert payload is not None
    assert "Paper 2" in payload.anomaly_name
