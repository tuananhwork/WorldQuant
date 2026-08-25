"""Unit tests for cited source extraction and leakage-safe packet assembly."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import brain_research.application.research as research_module
from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research import (
    LeakagePolicyError,
    ResearchPacketBuilder,
    SourceCollector,
    SourcePolicyError,
    _research_excerpt,
)
from brain_research.config import Settings
from brain_research.domain.research import SourceArtifact, SourceSpec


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
    assert packet.claims[0].source_tier == "unknown"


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


def test_source_collector_snapshots_bounded_allowlisted_content(monkeypatch, tmp_path):
    class Response:
        content = b"<html>public source</html>"
        headers = {"content-type": "text/html; charset=utf-8"}

        def raise_for_status(self):
            return None

    class Client:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def get(self, _uri):
            return Response()

    monkeypatch.setattr(research_module.httpx, "Client", Client)
    monkeypatch.setattr(
        research_module, "_host_resolves_private", lambda _host: False
    )
    collector = SourceCollector(
        Settings(
            source_max_bytes=2_000,
            artifact_root=tmp_path / "artifacts",
        ),
        {"example.org"},
        artifact_store=FileArtifactStore(tmp_path / "artifacts"),
    )

    artifact = collector.fetch(
        SourceSpec(
            source_id="example",
            uri="https://example.org/paper",
            tier="paper",
            allowlisted=True,
        )
    )

    assert artifact.content_type == "text/html"
    assert artifact.byte_size == len(Response.content)
    assert artifact.snapshot_ref is not None
    assert artifact.tier == "paper"


def test_source_collector_rejects_non_allowlisted_host(tmp_path):
    collector = SourceCollector(Settings(), {"example.org"})

    with pytest.raises(SourcePolicyError, match="not allowlisted"):
        collector.fetch(
            SourceSpec(
                source_id="private",
                uri="https://not-allowed.example/paper",
                tier="paper",
            )
        )


def test_source_collector_rejects_source_without_allowlist_attestation(tmp_path):
    collector = SourceCollector(Settings(), {"example.org"})

    with pytest.raises(SourcePolicyError, match="not allowlisted"):
        collector.fetch(
            SourceSpec(
                source_id="unattested",
                uri="https://example.org/paper",
                tier="paper",
                allowlisted=False,
            )
        )
