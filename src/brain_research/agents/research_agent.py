"""Research capability boundary: sources and provenance only."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from urllib.parse import urlparse

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research import ResearchPacketBuilder, SourceCollector
from brain_research.config import Settings
from brain_research.domain.models import EvidenceQuality, ResearchPacket
from brain_research.domain.research import (
    MULTI_FACTOR_CATEGORY_SPECS,
    HypothesisContract,
    MultiFactorCategory,
    SourceArtifact,
    SourceSpec,
)

logger = logging.getLogger(__name__)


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
        contract: HypothesisContract | None = None,
    ) -> ResearchPacket:
        """Collect the bounded source set and assemble a replayable packet."""

        specs = [
            SourceSpec(
                source_id=f"source-{index + 1}",
                uri=uri,
                tier=_source_tier(uri),
                allowlisted=True,
            )
            for index, uri in enumerate(source_uris or [])
        ]
        artifacts: list[SourceArtifact] = []
        for spec in specs:
            try:
                artifact = self.collector.fetch(spec)
                artifacts.append(artifact)
            except Exception as exc:
                logger.warning(
                    "Skipping source %s due to fetch error: %s", spec.uri, exc
                )

        if artifacts:
            try:
                return self.packet_builder.build(artifacts, hypothesis=hypothesis, contract=contract)
            except Exception as exc:
                logger.warning("Failed to build packet from fetched artifacts: %s", exc)

        fallback_text = (
            "Synthetic fallback exploration scaffold; NOT external research evidence. "
            f"Hypothesis context: {hypothesis}"
        )
        fallback_bytes = fallback_text.encode("utf-8")
        now = datetime.now(timezone.utc)
        fallback_artifact = SourceArtifact(
            source_id="source-fallback",
            uri="synthetic://research-fallback",
            tier="synthetic-fallback",
            retrieved_at=now,
            content_type="text/plain",
            sha256=hashlib.sha256(fallback_bytes).hexdigest(),
            byte_size=len(fallback_bytes),
            publication_date=None,
            text=fallback_text,
            evidence_quality=EvidenceQuality.SYNTHETIC_FALLBACK,
        )
        return self.packet_builder.build([fallback_artifact], hypothesis=hypothesis, contract=contract)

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
