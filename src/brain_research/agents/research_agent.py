"""Research capability boundary: sources and provenance only."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from urllib.parse import urlparse

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research import ResearchPacketBuilder, SourceCollector
from brain_research.config import Settings
from brain_research.domain.models import ResearchPacket
from brain_research.domain.research import (
    MULTI_FACTOR_CATEGORY_SPECS,
    MultiFactorCategory,
    SourceSpec,
)


class ResearchAgent:
    """Build or resolve a cited packet without browser or submit capabilities."""

    def __init__(
        self,
        settings: Settings,
        allowed_hosts: set[str],
        *,
        artifact_store: FileArtifactStore | None = None,
        packet_builder: ResearchPacketBuilder | None = None,
    ) -> None:
        self.collector = SourceCollector(
            settings,
            allowed_hosts,
            artifact_store=artifact_store,
        )
        self.packet_builder = packet_builder or ResearchPacketBuilder()

    def get_diverse_hypotheses(self) -> dict[str, str]:
        """Return representative hypotheses across 5 multi-factor categories."""
        return {
            cat.value: spec["hypothesis_template"]
            for cat, spec in MULTI_FACTOR_CATEGORY_SPECS.items()
        }

    def build_packet(
        self,
        source_uris: Sequence[str],
        *,
        hypothesis: str,
    ) -> ResearchPacket:
        """Collect the bounded source set and assemble a replayable packet."""

        if not source_uris:
            raise ValueError("at least one research source is required")
        specs = [
            SourceSpec(
                source_id=f"source-{index + 1}",
                uri=uri,
                tier=_source_tier(uri),
                allowlisted=True,
            )
            for index, uri in enumerate(source_uris)
        ]
        artifacts = [self.collector.fetch(spec) for spec in specs]
        return self.packet_builder.build(artifacts, hypothesis=hypothesis)

    def resolve_packet(
        self,
        *,
        existing: ResearchPacket | None,
        seed: ResearchPacket | None,
        topic: str,
        provider: Callable[[str], ResearchPacket] | None = None,
        category: MultiFactorCategory | str | None = None,
    ) -> ResearchPacket | None:
        """Resolve graph input without allowing research to invoke external writes."""

        if existing is not None:
            return existing
        if seed is not None:
            return seed
        if provider is not None:
            return provider(topic)
        return None


def _source_tier(uri: str) -> str:
    """Classify an allowlisted source without trusting caller-provided labels."""

    host = (urlparse(uri).hostname or "").lower().rstrip(".")
    if host in {"platform.worldquantbrain.com", "worldquantbrain.com"}:
        return "worldquant-official"
    if host in {
        "arxiv.org",
        "export.arxiv.org",
        "nber.org",
        "www.nber.org",
        "ssrn.com",
        "papers.ssrn.com",
    }:
        return "academic-paper"
    if host in {
        "sec.gov",
        "www.sec.gov",
        "data.sec.gov",
        "api.edgarfiling.sec.gov",
    }:
        return "official-filing"
    if host in {
        "fred.stlouisfed.org",
        "api.stlouisfed.org",
        "worldbank.org",
        "api.worldbank.org",
        "oecd.org",
        "data.oecd.org",
    }:
        return "official-macro"
    return "public-allowlisted"
