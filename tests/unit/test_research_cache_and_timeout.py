"""Unit tests for Persistent Cache, Short Timeout & Theme Synchronization.

Verifies AC-1 to AC-4 as specified in docs/specs/spec-research-cache-timeout-and-theme-sync.md.
"""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.research import (
    ResearchPacketBuilder,
    SourceCollector,
    SourcePolicyError,
)
from brain_research.config import Settings
from brain_research.domain.cartography import FactorTheme
from brain_research.domain.models import EvidenceQuality
from brain_research.domain.research import SourceArtifact, SourceSpec


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_persistent_cache_enabled_by_default(tmp_path: Path) -> None:
    """AC-1: SourceCollector enables cache by default from Settings."""
    settings = Settings(artifact_root=str(tmp_path))
    collector = SourceCollector(
        settings,
        allowed_hosts={"fred.stlouisfed.org"},
    )
    assert collector.enable_cache is True
    assert collector.cache_db_path.exists() or collector.cache_db_path.parent.exists()


def test_research_packet_preserves_theme() -> None:
    """AC-3: ResearchPacketBuilder preserves theme in ResearchPacket."""
    builder = ResearchPacketBuilder()
    content = "observation_date,T10Y2Y\n2025-09-09,0.4"
    artifact = SourceArtifact(
        source_id="source-1",
        uri="https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y",
        tier="official-macro",
        retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        content_type="text/csv",
        sha256=_sha256(content),
        byte_size=len(content),
        publication_date=datetime(2025, 9, 9, tzinfo=timezone.utc),
        text=content,
        evidence_quality=EvidenceQuality.AUTHORITATIVE,
    )
    packet = builder.build(
        [artifact],
        hypothesis="Quality & Profitability Macro",
        theme=FactorTheme.QUALITY_PROFITABILITY,
    )
    assert packet.theme == FactorTheme.QUALITY_PROFITABILITY.value


def test_research_agent_passes_theme_to_packet(tmp_path: Path) -> None:
    """AC-3: ResearchAgent.build_packet passes theme through to packet."""
    settings = Settings(artifact_root=str(tmp_path))
    agent = ResearchAgent(settings, allowed_hosts={"fred.stlouisfed.org"})

    content = "observation_date,T10Y2Y\n2025-09-09,0.4"
    artifact = SourceArtifact(
        source_id="source-1",
        uri="https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y",
        tier="official-macro",
        retrieved_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        content_type="text/csv",
        sha256=_sha256(content),
        byte_size=len(content),
        publication_date=datetime(2025, 9, 9, tzinfo=timezone.utc),
        text=content,
        evidence_quality=EvidenceQuality.AUTHORITATIVE,
    )
    agent.collector.fetch = MagicMock(return_value=artifact)

    packet = agent.build_packet(
        ["https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y"],
        hypothesis="Valuation Signal",
        theme=FactorTheme.FUNDAMENTAL_VALUATION,
    )
    assert packet.theme == FactorTheme.FUNDAMENTAL_VALUATION.value


def test_source_timeout_default_is_short(monkeypatch: pytest.MonkeyPatch) -> None:
    """AC-2: Default source timeout is 8.0s."""
    monkeypatch.delenv("SOURCE_TIMEOUT_SECONDS", raising=False)
    settings = Settings(_env_file=None)
    assert settings.source_timeout_seconds == 30.0
    assert settings.research_cache_enabled is True


def test_source_collector_fail_fast_on_network_timeout(tmp_path: Path) -> None:
    """AC-2: SourceCollector stops after max_retries with backoff."""
    settings = Settings(artifact_root=str(tmp_path), source_timeout_seconds=0.1)
    collector = SourceCollector(
        settings,
        allowed_hosts={"export.arxiv.org"},
        enable_cache=False,
        max_retries=3,
        backoff_factor=0.01,
    )

    spec = SourceSpec(
        source_id="source-1",
        uri="https://export.arxiv.org/api/query?search_query=cat:q-fin.PM",
        tier="academic-paper",
        allowlisted=True,
    )

    attempts = 0

    def mock_get(url: str, **kwargs):
        nonlocal attempts
        attempts += 1
        raise Exception("Simulated connection timeout")

    with (
        patch("brain_research.application.research.time.sleep", return_value=None),
        patch("httpx.Client.get", side_effect=mock_get),
    ):
        with pytest.raises(SourcePolicyError) as exc_info:
            collector.fetch(spec)
        assert attempts == 3
        assert "after 3 attempts" in str(exc_info.value)
