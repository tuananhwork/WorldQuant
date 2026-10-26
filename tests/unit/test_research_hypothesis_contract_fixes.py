from datetime import datetime, timezone

import pytest

from brain_research.application.research import ResearchPacketBuilder
from brain_research.application.research_packet_build import topic_objective_alignment
from brain_research.domain.models_research import EvidenceQuality
from brain_research.domain.research import SourceArtifact


def artifact() -> SourceArtifact:
    return SourceArtifact(
        source_id="s1",
        uri="https://example.org/paper?b=2&a=1",
        tier="paper",
        retrieved_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
        content_type="text/plain",
        sha256="a" * 64,
        byte_size=4,
        text="Momentum mechanism evidence",
        evidence_quality=EvidenceQuality.CITED,
    )


def test_packet_contains_canonical_source_mapping_and_locators():
    packet = ResearchPacketBuilder().build([artifact()], "momentum mechanism")
    assert packet.source_urls == {"s1": "https://example.org/paper?a=1&b=2"}
    assert packet.claim_source_map[packet.claims[0].claim_id] == ["s1"]
    assert packet.claims[0].content_hash == "a" * 64
    assert packet.claims[0].locators


def test_topic_objective_alignment_gate_fails_closed():
    assert topic_objective_alignment("profitability persistence", "profitability")
    assert not topic_objective_alignment("analyst sentiment", "profitability")


def test_build_packet_rejects_misaligned_objective():
    with pytest.raises(ValueError, match="alignment"):
        ResearchPacketBuilder().build(
            [artifact()], "analyst sentiment", objective="profitability"
        )
