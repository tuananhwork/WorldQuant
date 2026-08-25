"""Unit tests for cited source extraction and leakage-safe packet assembly."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.research import ResearchPacketBuilder, _research_excerpt
from brain_research.domain.research import SourceArtifact


def test_research_excerpt_keeps_formula_evidence_from_html():
    excerpt, patterns = _research_excerpt(
        "<html><script>ignore()</script>Price reversal "
        "-group_rank(close-open, subindustry)</html>"
    )

    assert "Price reversal" in excerpt
    assert "-group_rank(close-open, subindustry)" in patterns


def test_packet_contains_source_hash_and_formula_patterns():
    artifact = SourceArtifact(
        source_id="official",
        uri="https://worldquantbrain.com/alpha-examples",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/html",
        sha256="a" * 64,
        byte_size=64,
        text="Use -group_rank(close-open, subindustry) for reversal.",
    )

    packet = ResearchPacketBuilder().build([artifact], "reversal")

    assert packet.source_manifest == ["a" * 64]
    assert packet.formula_patterns == ["-group_rank(close-open, subindustry)"]
    assert packet.claims[0].leakage_checked is True
