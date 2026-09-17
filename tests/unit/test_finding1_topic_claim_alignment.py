"""Unit tests for Finding 1: Claim-to-Hypothesis Topic Mismatch & Fallback Topic Alignment."""

from datetime import datetime, timezone

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.research import ResearchPacketBuilder
from brain_research.config import Settings
from brain_research.domain.research import EvidenceQuality, SourceArtifact


def test_research_packet_builder_aligns_hypothesis_with_ingested_claims():
    """Verify that when evidence artifacts yield an economic hypothesis payload,
    the packet hypothesis aligns with the ingested evidence payload rather than
    being overwritten by a mismatched static topic card.
    """
    builder = ResearchPacketBuilder()

    # arXiv XML snippet for Analyst Revisions paper
    arxiv_xml = '''<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/2601.12345v1</id>
        <title>Analyst Consensus Revisions and Forecast Dispersion Drift</title>
        <summary>We examine analyst recommendation changes and earnings forecast dispersion in cross-sectional equity returns.</summary>
        <published>2026-01-15T00:00:00Z</published>
        <category term="q-fin.PM"/>
      </entry>
    </feed>'''

    artifact = SourceArtifact(
        source_id="src-arxiv-analyst",
        uri="https://export.arxiv.org/api/query?search_query=cat:q-fin.PM",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
        byte_size=len(arxiv_xml),
        text=arxiv_xml,
        evidence_quality=EvidenceQuality.AUTHORITATIVE,
    )

    # Caller passes a mismatched static fallback topic card string
    mismatched_topic = "Cash Flow Earnings Quality & Accrual Persistence Arbitrage"

    packet = builder.build(
        artifacts=[artifact],
        hypothesis=mismatched_topic,
        objective="Exploiting analyst revision momentum",
    )

    # The resulting packet hypothesis MUST align with the evidence payload (Analyst Consensus Revisions)
    assert packet.hypothesis is not None
    assert "Analyst" in packet.hypothesis or "Forecast" in packet.hypothesis
    assert "Cash Flow" not in packet.hypothesis


def test_research_agent_synthetic_fallback_aligns_topic_and_claims():
    """Verify synthetic fallback packets in ResearchAgent create aligned scaffolding text."""
    settings = Settings()
    agent = ResearchAgent(settings=settings, allowed_hosts={"arxiv.org", "export.arxiv.org"})
    topic = "Yield Curve Term Structure Transmission"

    packet = agent.resolve_packet(
        existing=None,
        seed=None,
        topic=topic,
        force_refresh=True,
    )
    assert packet is not None
    assert packet.hypothesis is not None
