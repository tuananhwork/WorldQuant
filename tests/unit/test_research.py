"""Unit tests for cited source extraction and leakage-safe packet assembly."""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.research import (
    LeakagePolicyError,
    ResearchPacketBuilder,
    _research_excerpt,
)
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
    assert packet.claims[0].published_at is None


def test_packet_rejects_future_publication_date():
    from datetime import timedelta

    retrieved = datetime.now(timezone.utc)
    artifact = SourceArtifact(
        source_id="future",
        uri="https://worldquantbrain.com/alpha-examples",
        retrieved_at=retrieved,
        publication_date=retrieved + timedelta(days=1),
        content_type="text/html",
        sha256="b" * 64,
        byte_size=10,
        text="future source",
    )

    try:
        ResearchPacketBuilder().build([artifact], "future")
    except LeakagePolicyError as exc:
        assert "publication_date_after_retrieval" in str(exc)
    else:
        raise AssertionError("future publication date must be rejected")


def test_packet_preserves_replayable_source_snapshot_reference(tmp_path):
    artifact = SourceArtifact(
        source_id="official",
        uri="https://worldquantbrain.com/alpha-examples",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/html",
        sha256="c" * 64,
        byte_size=13,
        snapshot_ref="artifact://sha256/" + "d" * 64,
        text="source snapshot",
    )

    packet = ResearchPacketBuilder().build([artifact], "replay")

    assert packet.artifact_refs == ["artifact://sha256/" + "d" * 64]
