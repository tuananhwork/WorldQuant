"""Research capability boundary: sources and provenance only."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from urllib.parse import urlparse

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research import (
    ResearchPacketBuilder,
    SourceCollector,
)
from brain_research.config import Settings
from brain_research.domain.manager import FactorTheme
from brain_research.domain.models import EvidenceQuality, ResearchPacket
from brain_research.domain.research import (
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
        hypotheses: Mapping[str, str] | None = None,
    ) -> None:
        self.collector = SourceCollector(
            settings,
            allowed_hosts,
            artifact_store=artifact_store,
        )
        self.packet_builder = packet_builder or ResearchPacketBuilder()
        self._hypotheses = dict(hypotheses) if hypotheses is not None else {}
        self._seen_uris: set[str] = set()
        self._seen_titles: set[str] = set()

    def get_diverse_hypotheses(
        self,
        hypotheses: Mapping[str, str] | None = None,
    ) -> dict[str, str]:
        """Return explicit caller hypotheses or an empty mapping without fixed priors."""
        if hypotheses is not None:
            return dict(hypotheses)
        return dict(self._hypotheses)

    def build_packet(
        self,
        source_uris: Sequence[str],
        *,
        hypothesis: str,
        contract: HypothesisContract | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        selected_index: int | None = None,
        theme: FactorTheme | str | None = None,
        rejection_reasons: Iterable[str] | None = None,
        objective: str | None = None,
        packet_id: str | None = None,
        hypothesis_id: str | None = None,
        lineage_id: str | None = None,
        call_id: str | None = None,
        iteration_id: str | None = None,
    ) -> ResearchPacket:
        """Collect the bounded source set and assemble a replayable packet."""

        normalized_rejections = tuple(str(reason) for reason in (rejection_reasons or ()) if str(reason).strip())
        if len(normalized_rejections) >= 2 and theme is not None:
            theme = FactorTheme.VOLUME_LIQUIDITY if str(theme) != FactorTheme.VOLUME_LIQUIDITY.value else FactorTheme.QUALITY_PROFITABILITY

        seen_set = {str(s).strip().lower() for s in (seen_ids or ()) if s}
        seen_set.update(self._seen_uris)

        effective_uris = [
            uri for uri in (source_uris or [])
            if str(uri).strip().lower() not in seen_set
        ]
        if not effective_uris and source_uris:
            effective_uris = list(source_uris)

        for u in effective_uris:
            self._seen_uris.add(str(u).strip().lower())

        specs = [
            SourceSpec(
                source_id=f"source-{index + 1}",
                uri=uri,
                tier=_source_tier(uri),
                allowlisted=True,
            )
            for index, uri in enumerate(effective_uris)
        ]
        has_academic_source = any(spec.tier == "academic-paper" for spec in specs)
        artifacts: list[SourceArtifact] = []
        for spec in specs:
            try:
                artifact = self.collector.fetch(spec)
                artifacts.append(artifact)
            except Exception as exc:
                logger.warning(
                    "Skipping source %s due to fetch error: %s", spec.uri, exc
                )

        effective_seen_titles = list(set(seen_titles or ()) | self._seen_titles)
        if selected_index is None:
            seed_key = f"{packet_id}:{hypothesis_id}:{call_id}:{iteration_id}:{hypothesis}:{len(self._seen_titles)}"
            selected_index = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)

        if artifacts:
            academic_success = any(a.tier == "academic-paper" for a in artifacts)
            try:
                packet = self.packet_builder.build(
                    artifacts,
                    hypothesis=hypothesis,
                    contract=contract,
                    seen_titles=effective_seen_titles,
                    seen_ids=seen_ids,
                    selected_index=selected_index,
                    requested_sources_count=len(specs),
                    has_academic_source=has_academic_source,
                    academic_success=academic_success,
                    theme=theme,
                    objective=objective,
                    packet_id=packet_id,
                    hypothesis_id=hypothesis_id,
                    lineage_id=lineage_id,
                    call_id=call_id,
                    iteration_id=iteration_id,
                )
                if packet.hypothesis_payload and packet.hypothesis_payload.anomaly_name:
                    self._seen_titles.add(packet.hypothesis_payload.anomaly_name.strip().lower())
                elif packet.hypothesis:
                    self._seen_titles.add(packet.hypothesis[:100].strip().lower())
                return packet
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
        return self.packet_builder.build(
            [fallback_artifact],
            hypothesis=hypothesis,
            contract=contract,
            theme=theme,
            objective=objective,
            packet_id=packet_id,
            hypothesis_id=hypothesis_id,
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
        )

    def resolve_packet(
        self,
        *,
        existing: ResearchPacket | None,
        seed: ResearchPacket | None,
        topic: str,
        provider: Callable[[str], ResearchPacket] | None = None,
        category: MultiFactorCategory | str | None = None,
        force_refresh: bool = False,
        rejection_reasons: list[str] | None = None,
    ) -> ResearchPacket | None:
        """Resolve graph input without allowing research to invoke external writes."""

        topic_changed = False
        if existing is not None and topic:
            existing_hyp = str(getattr(existing, "hypothesis", "") or "").strip().lower()
            top_lower = topic.strip().lower()
            if existing_hyp and top_lower and top_lower not in existing_hyp and existing_hyp not in top_lower:
                topic_changed = True

        has_rejections = bool(rejection_reasons)
        should_refresh = existing is None or force_refresh or topic_changed or has_rejections

        if should_refresh and provider is not None:
            fresh_packet = provider(topic)
            if fresh_packet is not None:
                return fresh_packet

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
        "quantpedia.com",
        "www.quantpedia.com",
        "alpha-architect.com",
        "www.alpha-architect.com",
        "quantconnect.com",
        "www.quantconnect.com",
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
        "bankofengland.co.uk",
        "www.bankofengland.co.uk",
        "ecb.europa.eu",
        "www.ecb.europa.eu",
        "federalreserve.gov",
        "www.federalreserve.gov",
        "eia.gov",
        "www.eia.gov",
        "api.eia.gov",
        "usda.gov",
        "www.usda.gov",
    }:
        return "official-macro"
    return "public-allowlisted"
