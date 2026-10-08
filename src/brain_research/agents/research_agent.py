"""Research capability boundary: sources and provenance only."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import datetime, timezone
from typing import Any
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
        seen_titles: Iterable[str] | None = None,
        seen_uris: Iterable[str] | None = None,
        memory: Any | None = None,
        load_memory_on_init: bool = True,
        research_generator: Any | None = None,
        research_deduplicator: Any | None = None,
    ) -> None:
        self.settings = settings
        self.collector = SourceCollector(
            settings,
            allowed_hosts,
            artifact_store=artifact_store,
        )
        self.packet_builder = packet_builder or ResearchPacketBuilder()
        self._hypotheses = dict(hypotheses) if hypotheses is not None else {}
        self._seen_uris: set[str] = set()
        self._seen_titles: set[str] = set()
        self._retrigger_count: int = 0
        self.research_generator = research_generator
        self.research_deduplicator = research_deduplicator
        self.load_seen_memory(
            memory=memory,
            seen_titles=seen_titles,
            seen_uris=seen_uris,
            load_db=load_memory_on_init,
        )

    def load_seen_memory(
        self,
        memory: Any | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_uris: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        load_db: bool = True,
    ) -> None:
        """Load seen paper titles and URIs from ResearchMemory, explicit iterables, or DB."""
        if seen_titles:
            for t in seen_titles:
                if t and isinstance(t, str) and t.strip():
                    self._seen_titles.add(t.strip().lower())
        if seen_uris:
            for u in seen_uris:
                if u and isinstance(u, str) and u.strip():
                    self._seen_uris.add(u.strip().lower())
        if seen_ids:
            for s in seen_ids:
                if s and isinstance(s, str) and s.strip():
                    if s.strip().startswith("http://") or s.strip().startswith(
                        "https://"
                    ):
                        self._seen_uris.add(s.strip().lower())
                    else:
                        self._seen_titles.add(s.strip().lower())

        mem_dict: dict[str, Any] | None = None
        if memory is not None and hasattr(memory, "model_dump"):
            try:
                mem_dict = memory.model_dump(mode="json")
            except Exception:
                mem_dict = None
        elif isinstance(memory, dict):
            mem_dict = memory

        if mem_dict is None and load_db:
            try:
                from brain_research.config import load_settings
                from brain_research.persistence.runtime import (
                    DomainStateRepository,
                    create_runtime_engine,
                )

                settings = load_settings()
                engine = create_runtime_engine(settings)
                repo = DomainStateRepository(engine)
                loaded = repo.load_research_memory(limit=100)
                if isinstance(loaded, dict):
                    mem_dict = loaded
            except Exception as exc:
                logger.debug("Could not load research memory in ResearchAgent: %s", exc)

        if mem_dict:
            for h in mem_dict.get("hypotheses", []):
                if isinstance(h, dict):
                    for key in (
                        "title",
                        "statement",
                        "anomaly_name",
                        "source_citation",
                    ):
                        val = h.get(key)
                        if val and isinstance(val, str) and val.strip():
                            self._seen_titles.add(val.strip().lower())
                    for ref in h.get("provenance_refs") or []:
                        if isinstance(ref, str) and ref.strip():
                            ref_str = ref.strip().lower()
                            if ref_str.startswith("http://") or ref_str.startswith(
                                "https://"
                            ):
                                self._seen_uris.add(ref_str)
                            else:
                                self._seen_titles.add(ref_str)

            for f in mem_dict.get("findings", []):
                if isinstance(f, dict):
                    for key in (
                        "hypothesis_statement",
                        "evidence_summary",
                        "anomaly_name",
                    ):
                        val = f.get(key)
                        if val and isinstance(val, str) and val.strip():
                            self._seen_titles.add(val.strip().lower())

            for exp in mem_dict.get("experiments", []):
                if isinstance(exp, dict):
                    pkt = exp.get("research_packet") or exp.get("packet")
                    if isinstance(pkt, dict):
                        hyp = pkt.get("hypothesis")
                        if hyp and isinstance(hyp, str) and hyp.strip():
                            self._seen_titles.add(hyp[:100].strip().lower())
                        for claim in pkt.get("claims") or []:
                            if isinstance(claim, dict):
                                text = claim.get("text")
                                if text and isinstance(text, str) and text.strip():
                                    self._seen_titles.add(text[:100].strip().lower())
                                for src_id in claim.get("source_ids") or []:
                                    if isinstance(src_id, str) and src_id.startswith(
                                        "http"
                                    ):
                                        self._seen_uris.add(src_id.strip().lower())
                        for manifest in pkt.get("source_manifest") or []:
                            if isinstance(manifest, dict):
                                uri = manifest.get("uri")
                                if uri and isinstance(uri, str) and uri.strip():
                                    self._seen_uris.add(uri.strip().lower())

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

        self.load_seen_memory(seen_titles=seen_titles, seen_ids=seen_ids, load_db=False)
        normalized_rejections = tuple(
            str(reason) for reason in (rejection_reasons or ()) if str(reason).strip()
        )
        if len(normalized_rejections) >= 2 and theme is not None:
            all_themes = list(FactorTheme)
            curr_str = theme.value if isinstance(theme, FactorTheme) else str(theme)
            alt_themes = [t for t in all_themes if t.value != curr_str]
            theme = alt_themes[0] if alt_themes else FactorTheme.QUALITY_PROFITABILITY

        seen_set = {str(s).strip().lower() for s in (seen_ids or ()) if s}
        seen_set.update(self._seen_uris)

        effective_uris = [
            uri
            for uri in (source_uris or [])
            if str(uri).strip().lower() not in seen_set
        ]
        if not effective_uris:
            try:
                from brain_research.application.thematic_research import (
                    build_thematic_sources,
                )

                start_offset = max(20, (self._retrigger_count * 20) % 200)
                novel_uris = build_thematic_sources(
                    theme=theme,
                    hypothesis=hypothesis,
                    start_index=start_offset,
                    max_results=3,
                )
                effective_uris = [
                    u for u in novel_uris if str(u).strip().lower() not in seen_set
                ]
                if not effective_uris:
                    effective_uris = novel_uris
            except Exception as exc:
                logger.warning("Failed to generate novel thematic URIs: %s", exc)
                effective_uris = list(source_uris or [])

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
            selected_index = int(
                hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16
            )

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
                    self._seen_titles.add(
                        packet.hypothesis_payload.anomaly_name.strip().lower()
                    )
                elif packet.hypothesis:
                    self._seen_titles.add(packet.hypothesis[:100].strip().lower())
                return packet
            except Exception as exc:
                logger.warning("Failed to build packet from fetched artifacts: %s", exc)

        seed_hash = hashlib.sha256(
            f"{hypothesis}:{iteration_id}:{len(self._seen_titles)}:{theme}".encode()
        ).hexdigest()[:8]
        fallback_text = (
            f"Synthetic fallback exploration scaffold [iter={iteration_id or seed_hash}, theme={theme or 'DYNAMIC_MULTI_FACTOR'}]; "
            f"NOT external research evidence. Hypothesis context: {hypothesis}. "
            f"Novelty seed: {seed_hash}."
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

    def synthesize_pure_llm_packet(
        self,
        theme: str | None = None,
        topic: str | None = None,
        goal: Any | None = None,
        memory: Any | None = None,
        catalog: Any | None = None,
        lineage_id: str | None = None,
        call_id: str | None = None,
        iteration_id: str | None = None,
    ) -> ResearchPacket | None:
        """Synthesize orthogonal research packet via PureLLMResearchGenerator and SemanticResearchDeduplicator."""
        if self.research_generator is None:
            return None
        theme_str = str(
            getattr(theme, "value", None)
            or theme
            or topic
            or "General Quantitative Factor"
        )
        from brain_research.domain.memory import ResearchMemory

        mem_obj = (
            memory
            if isinstance(memory, ResearchMemory)
            else (
                getattr(self, "memory", None)
                if isinstance(getattr(self, "memory", None), ResearchMemory)
                else None
            )
        )
        dedup = self.research_deduplicator
        if dedup is None:
            from brain_research.application.research_synthesis import (
                SemanticResearchDeduplicator,
            )

            dedup = SemanticResearchDeduplicator(
                memory=mem_obj,
                threshold=getattr(
                    self.settings, "research_semantic_dedup_threshold", 0.78
                ),
                max_retries=getattr(self.settings, "research_max_dedup_retries", 4),
            )

        from brain_research.application.research_synthesis import (
            assemble_research_packet_from_llm_idea,
        )

        effective_exps = getattr(mem_obj, "experiments", None) if mem_obj else None
        idea, _ = dedup.generate_orthogonal_idea(
            generator=self.research_generator,
            theme=theme_str,
            goal=goal,
            memory=mem_obj or memory,
            experiments=effective_exps,
        )
        return assemble_research_packet_from_llm_idea(
            idea,
            catalog=catalog or getattr(self.research_generator, "catalog", None),
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
            theme=theme_str,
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
        memory: Any | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_uris: Iterable[str] | None = None,
        goal: Any | None = None,
        catalog: Any | None = None,
    ) -> ResearchPacket | None:
        """Resolve graph input without allowing research to invoke external writes."""
        self.load_seen_memory(
            memory=memory, seen_titles=seen_titles, seen_uris=seen_uris
        )

        topic_changed = False
        if existing is not None and topic:
            existing_hyp = (
                str(getattr(existing, "hypothesis", "") or "").strip().lower()
            )
            top_lower = topic.strip().lower()
            if (
                existing_hyp
                and top_lower
                and top_lower not in existing_hyp
                and existing_hyp not in top_lower
            ):
                topic_changed = True

        has_rejections = bool(rejection_reasons)
        should_refresh = (
            existing is None or force_refresh or topic_changed or has_rejections
        )

        # Respect explicit seed packet if passed without rejection/refresh
        if (
            seed is not None
            and existing is None
            and not force_refresh
            and not has_rejections
            and not topic_changed
        ):
            return seed

        # Pure-LLM Research Priority (Single Source of Truth inside LangGraph node)
        mode = getattr(self.settings, "research_engine_mode", "pure_llm")
        if mode == "pure_llm":
            if (
                should_refresh or existing is None
            ) and self.research_generator is not None:
                max_retries = 3
                for attempt in range(max_retries):
                    try:
                        pure_packet = self.synthesize_pure_llm_packet(
                            theme=category or topic,
                            topic=topic,
                            goal=goal,
                            memory=memory,
                            catalog=catalog,
                        )
                        if pure_packet is not None:
                            return pure_packet
                    except Exception as exc:
                        logger.warning(
                            "Pure LLM research synthesis attempt %d/%d failed: %s",
                            attempt + 1,
                            max_retries,
                            exc,
                        )
                        if attempt == max_retries - 1:
                            logger.error(
                                "All Pure LLM research synthesis attempts failed."
                            )

            # Fail-Closed enforcement: Never fallback to external paper fetching in pure_llm mode
            if existing is not None and not force_refresh and not has_rejections:
                return existing
            return None

        # Non-pure_llm legacy branch (paper_fetch / hybrid)
        if should_refresh:
            if provider is not None:
                fresh_packet = provider(topic)
                if fresh_packet is not None:
                    return fresh_packet

            if existing is not None or force_refresh or has_rejections:
                self._retrigger_count += 1
                start_offset = (self._retrigger_count * 20) % 200
                try:
                    from brain_research.application.thematic_research import (
                        build_thematic_sources,
                    )

                    theme_arg = category or topic or None
                    novel_uris = build_thematic_sources(
                        theme=theme_arg,
                        hypothesis=topic or None,
                        start_index=start_offset,
                        max_results=3,
                        rejection_reasons=rejection_reasons,
                    )
                    if novel_uris:
                        fresh_packet = self.build_packet(
                            novel_uris,
                            hypothesis=topic or "Novel Quantitative Signal",
                            theme=theme_arg,
                            rejection_reasons=rejection_reasons,
                        )
                        if fresh_packet is not None:
                            return fresh_packet
                except Exception as exc:
                    logger.warning(
                        "Failed to build refreshed packet on re-trigger: %s", exc
                    )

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
