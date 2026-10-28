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
from brain_research.domain.models_research import EvidenceQuality, ResearchPacket
from brain_research.domain.research import (
    HypothesisContract,
    MultiFactorCategory,
    SourceArtifact,
    SourceSpec,
)

logger = logging.getLogger(__name__)


class _PacketAssembly:
    """Method-object form of `ResearchAgent.build_packet`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ResearchAgent") -> None:
        self.owner = owner

    def run(
        self,
        source_uris: Sequence[str],
        *,
        hypothesis: str,
        contract: HypothesisContract | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        selected_index: int | None = None,
        topic: str | None = None,
        rejection_reasons: Iterable[str] | None = None,
        objective: str | None = None,
        packet_id: str | None = None,
        hypothesis_id: str | None = None,
        lineage_id: str | None = None,
        call_id: str | None = None,
        iteration_id: str | None = None,
    ) -> ResearchPacket:
        self.source_uris = source_uris
        self.hypothesis = hypothesis
        self.contract = contract
        self.seen_titles = seen_titles
        self.seen_ids = seen_ids
        self.selected_index = selected_index
        self.topic = topic
        self.rejection_reasons = rejection_reasons
        self.objective = objective
        self.packet_id = packet_id
        self.hypothesis_id = hypothesis_id
        self.lineage_id = lineage_id
        self.call_id = call_id
        self.iteration_id = iteration_id
        self._choose_source_uris()

        self._fetch_artifacts()

        early = self._build_from_artifacts()
        if early is not None:
            return early

        self.seed_hash = hashlib.sha256(
            f"{self.hypothesis}:{self.iteration_id}:{len(self.owner._seen_titles)}:{self.topic}".encode()
        ).hexdigest()[:8]
        self.fallback_text = (
            f"Synthetic fallback exploration scaffold [iter={self.iteration_id or self.seed_hash}]; "
            f"NOT external research evidence. Hypothesis context: {self.hypothesis}. "
            f"Novelty seed: {self.seed_hash}."
        )
        self.fallback_bytes = self.fallback_text.encode("utf-8")
        self.now = datetime.now(timezone.utc)
        self.fallback_artifact = SourceArtifact(
            source_id="source-fallback",
            uri="synthetic://research-fallback",
            tier="synthetic-fallback",
            retrieved_at=self.now,
            content_type="text/plain",
            sha256=hashlib.sha256(self.fallback_bytes).hexdigest(),
            byte_size=len(self.fallback_bytes),
            publication_date=None,
            text=self.fallback_text,
            evidence_quality=EvidenceQuality.SYNTHETIC_FALLBACK,
        )
        return self.owner.packet_builder.build(
            [self.fallback_artifact],
            hypothesis=self.hypothesis,
            contract=self.contract,
            topic=self.topic,
            objective=self.objective,
            packet_id=self.packet_id,
            hypothesis_id=self.hypothesis_id,
            lineage_id=self.lineage_id,
            call_id=self.call_id,
            iteration_id=self.iteration_id,
        )

    def _choose_source_uris(self) -> None:
        """Choose unseen source URIs, generating novel thematic ones when none are given."""
        self.owner.load_seen_memory(
            seen_titles=self.seen_titles, seen_ids=self.seen_ids, load_db=False
        )
        self.seen_set = {str(s).strip().lower() for s in (self.seen_ids or ()) if s}
        self.seen_set.update(self.owner._seen_uris)

        self.effective_uris = [
            uri
            for uri in (self.source_uris or [])
            if str(uri).strip().lower() not in self.seen_set
        ]
        if not self.effective_uris:
            try:
                from brain_research.application.sources import (
                    build_research_sources,
                )

                self.start_offset = max(20, (self.owner._retrigger_count * 20) % 200)
                self.novel_uris = build_research_sources(
                    topic=self.topic,
                    hypothesis=self.hypothesis,
                    start_index=self.start_offset,
                    max_results=3,
                )
                self.effective_uris = [
                    u
                    for u in self.novel_uris
                    if str(u).strip().lower() not in self.seen_set
                ]
                if not self.effective_uris:
                    self.effective_uris = self.novel_uris
            except Exception as exc:
                logger.warning("Failed to generate novel thematic URIs: %s", exc)
                self.effective_uris = list(self.source_uris or [])

        for u in self.effective_uris:
            self.owner._seen_uris.add(str(u).strip().lower())

    def _fetch_artifacts(self) -> None:
        """Fetch every source spec, skipping the ones that fail."""
        self.specs = [
            SourceSpec(
                source_id=f"source-{index + 1}",
                uri=uri,
                tier=_source_tier(uri),
                allowlisted=True,
            )
            for index, uri in enumerate(self.effective_uris)
        ]
        self.has_academic_source = any(
            spec.tier == "academic-paper" for spec in self.specs
        )
        self.artifacts: list[SourceArtifact] = []
        for spec in self.specs:
            try:
                self.artifact = self.owner.collector.fetch(spec)
                self.artifacts.append(self.artifact)
            except Exception as exc:
                logger.warning(
                    "Skipping source %s due to fetch error: %s", spec.uri, exc
                )

    def _build_from_artifacts(self) -> ResearchPacket | None:
        """Build the packet from fetched artifacts when it carries a hypothesis."""
        self.effective_seen_titles = list(
            set(self.seen_titles or ()) | self.owner._seen_titles
        )
        if self.selected_index is None:
            self.seed_key = f"{self.packet_id}:{self.hypothesis_id}:{self.call_id}:{self.iteration_id}:{self.hypothesis}:{len(self.owner._seen_titles)}"
            self.selected_index = int(
                hashlib.sha256(self.seed_key.encode("utf-8")).hexdigest()[:8], 16
            )

        if self.artifacts:
            self.academic_success = any(
                a.tier == "academic-paper" for a in self.artifacts
            )
            try:
                self.packet = self.owner.packet_builder.build(
                    self.artifacts,
                    hypothesis=self.hypothesis,
                    contract=self.contract,
                    seen_titles=self.effective_seen_titles,
                    seen_ids=self.seen_ids,
                    selected_index=self.selected_index,
                    requested_sources_count=len(self.specs),
                    has_academic_source=self.has_academic_source,
                    academic_success=self.academic_success,
                    topic=self.topic,
                    objective=self.objective,
                    packet_id=self.packet_id,
                    hypothesis_id=self.hypothesis_id,
                    lineage_id=self.lineage_id,
                    call_id=self.call_id,
                    iteration_id=self.iteration_id,
                )
                if (
                    self.packet.hypothesis_payload
                    and self.packet.hypothesis_payload.anomaly_name
                ):
                    self.owner._seen_titles.add(
                        self.packet.hypothesis_payload.anomaly_name.strip().lower()
                    )
                elif self.packet.hypothesis:
                    self.owner._seen_titles.add(
                        self.packet.hypothesis[:100].strip().lower()
                    )
                return self.packet
            except Exception as exc:
                logger.warning("Failed to build packet from fetched artifacts: %s", exc)
        return None


class _PacketResolution:
    """Method-object form of `ResearchAgent.resolve_packet`: locals become attributes, phases become methods."""

    def __init__(self, owner: "ResearchAgent") -> None:
        self.owner = owner

    def run(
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
        self.existing = existing
        self.seed = seed
        self.topic = topic
        self.provider = provider
        self.category = category
        self.force_refresh = force_refresh
        self.rejection_reasons = rejection_reasons
        self.memory = memory
        self.seen_titles = seen_titles
        self.seen_uris = seen_uris
        self.goal = goal
        self.catalog = catalog
        self.owner.load_seen_memory(
            memory=self.memory, seen_titles=self.seen_titles, seen_uris=self.seen_uris
        )

        self._detect_refresh_need()

        # Respect explicit seed packet if passed without rejection/refresh
        if (
            self.seed is not None
            and self.existing is None
            and not self.force_refresh
            and not self.has_rejections
            and not self.topic_changed
        ):
            return self.seed

        # Pure-LLM Research Priority (Single Source of Truth inside LangGraph node)
        self.mode = getattr(self.owner.settings, "research_engine_mode", "pure_llm")
        if self.mode == "pure_llm":
            early = self._synthesize_pure_llm()
            if early is not None:
                return early

            # Fail-Closed enforcement: Never fallback to external paper fetching in pure_llm mode
            if (
                self.existing is not None
                and not self.force_refresh
                and not self.has_rejections
            ):
                return self.existing
            return None

        # Non-pure_llm legacy branch (paper_fetch / hybrid)
        early = self._refresh_from_sources()
        if early is not None:
            return early

        if self.existing is not None:
            return self.existing
        if self.seed is not None:
            return self.seed
        if self.provider is not None:
            return self.provider(self.topic)
        return None

    def _detect_refresh_need(self) -> None:
        """Decide whether the existing packet must be refreshed."""
        self.topic_changed = False
        if self.existing is not None and self.topic:
            self.existing_hyp = (
                str(getattr(self.existing, "hypothesis", "") or "").strip().lower()
            )
            self.top_lower = self.topic.strip().lower()
            if (
                self.existing_hyp
                and self.top_lower
                and self.top_lower not in self.existing_hyp
                and self.existing_hyp not in self.top_lower
            ):
                self.topic_changed = True

        self.has_rejections = bool(self.rejection_reasons)
        self.should_refresh = (
            self.existing is None
            or self.force_refresh
            or self.topic_changed
            or self.has_rejections
        )

    def _synthesize_pure_llm(self) -> ResearchPacket | None:
        """Synthesize a packet with the pure-LLM generator, retrying on failure."""
        if (
            self.should_refresh or self.existing is None
        ) and self.owner.research_generator is not None:
            self.max_retries = 3
            for self.attempt in range(self.max_retries):
                try:
                    self.pure_packet = self.owner.synthesize_pure_llm_packet(
                        topic=self.topic
                        or (str(self.category) if self.category else None),
                        goal=self.goal,
                        memory=self.memory,
                        catalog=self.catalog,
                    )
                    if self.pure_packet is not None:
                        return self.pure_packet
                except Exception as exc:
                    logger.warning(
                        "Pure LLM research synthesis attempt %d/%d failed: %s",
                        self.attempt + 1,
                        self.max_retries,
                        exc,
                    )
                    if self.attempt == self.max_retries - 1:
                        logger.error("All Pure LLM research synthesis attempts failed.")
        return None

    def _refresh_from_sources(self) -> ResearchPacket | None:
        """Refresh from the provider or newly discovered sources."""
        if self.should_refresh:
            if self.provider is not None:
                self.fresh_packet = self.provider(self.topic)
                if self.fresh_packet is not None:
                    return self.fresh_packet

            if self.existing is not None or self.force_refresh or self.has_rejections:
                self.owner._retrigger_count += 1
                self.start_offset = (self.owner._retrigger_count * 20) % 200
                try:
                    from brain_research.application.sources import (
                        build_research_sources,
                    )

                    self.topic_arg = (
                        (str(self.category) if self.category else None)
                        or self.topic
                        or None
                    )
                    self.novel_uris = build_research_sources(
                        topic=self.topic_arg,
                        hypothesis=self.topic or None,
                        start_index=self.start_offset,
                        max_results=3,
                        rejection_reasons=self.rejection_reasons,
                    )
                    if self.novel_uris:
                        self.fresh_packet = self.owner.build_packet(
                            self.novel_uris,
                            hypothesis=self.topic or "Novel Quantitative Signal",
                            topic=self.topic_arg,
                            rejection_reasons=self.rejection_reasons,
                        )
                        if self.fresh_packet is not None:
                            return self.fresh_packet
                except Exception as exc:
                    logger.warning(
                        "Failed to build refreshed packet on re-trigger: %s", exc
                    )
        return None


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
        for title in seen_titles or ():
            self._remember_title(title)
        for uri in seen_uris or ():
            if uri and isinstance(uri, str) and uri.strip():
                self._seen_uris.add(uri.strip().lower())
        for seen_id in seen_ids or ():
            self._remember_reference(seen_id)

        mem_dict = self._memory_as_dict(memory, load_db)
        if mem_dict:
            self._absorb_hypotheses(mem_dict)
            self._absorb_findings(mem_dict)
            self._absorb_experiments(mem_dict)

    def _remember_title(self, value: object, limit: int | None = None) -> None:
        """Record a non-empty string as a seen title (optionally truncated first)."""
        if value and isinstance(value, str) and value.strip():
            text = value[:limit] if limit is not None else value
            self._seen_titles.add(text.strip().lower())

    def _remember_reference(self, value: object) -> None:
        """Record a URL as a seen URI and any other string as a seen title."""
        if not (value and isinstance(value, str) and value.strip()):
            return
        ref = value.strip().lower()
        if ref.startswith(("http://", "https://")):
            self._seen_uris.add(ref)
        else:
            self._seen_titles.add(ref)

    @staticmethod
    def _memory_as_dict(memory: Any | None, load_db: bool) -> dict[str, Any] | None:
        """Memory as a dict from the given object, else from the database when allowed."""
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
                from brain_research.persistence.runtime import DomainStateRepository
                from brain_research.persistence.runtime_support import (
                    create_runtime_engine,
                )

                engine = create_runtime_engine(load_settings())
                loaded = DomainStateRepository(engine).load_research_memory(limit=100)
                if isinstance(loaded, dict):
                    mem_dict = loaded
            except Exception as exc:
                logger.debug("Could not load research memory in ResearchAgent: %s", exc)
        return mem_dict

    def _absorb_hypotheses(self, mem_dict: dict[str, Any]) -> None:
        for h in mem_dict.get("hypotheses", []):
            if not isinstance(h, dict):
                continue
            for key in ("title", "statement", "anomaly_name", "source_citation"):
                self._remember_title(h.get(key))
            for ref in h.get("provenance_refs") or []:
                self._remember_reference(ref)

    def _absorb_findings(self, mem_dict: dict[str, Any]) -> None:
        for f in mem_dict.get("findings", []):
            if not isinstance(f, dict):
                continue
            for key in ("hypothesis_statement", "evidence_summary", "anomaly_name"):
                self._remember_title(f.get(key))

    def _absorb_experiments(self, mem_dict: dict[str, Any]) -> None:
        for exp in mem_dict.get("experiments", []):
            if not isinstance(exp, dict):
                continue
            pkt = exp.get("research_packet") or exp.get("packet")
            if not isinstance(pkt, dict):
                continue
            self._remember_title(pkt.get("hypothesis"), limit=100)
            for claim in pkt.get("claims") or []:
                if not isinstance(claim, dict):
                    continue
                self._remember_title(claim.get("text"), limit=100)
                for src_id in claim.get("source_ids") or []:
                    if isinstance(src_id, str) and src_id.startswith("http"):
                        self._seen_uris.add(src_id.strip().lower())
            for manifest in pkt.get("source_manifest") or []:
                if isinstance(manifest, dict):
                    uri = manifest.get("uri")
                    if uri and isinstance(uri, str) and uri.strip():
                        self._seen_uris.add(uri.strip().lower())

    def build_packet(
        self,
        source_uris: Sequence[str],
        *,
        hypothesis: str,
        contract: HypothesisContract | None = None,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        selected_index: int | None = None,
        topic: str | None = None,
        rejection_reasons: Iterable[str] | None = None,
        objective: str | None = None,
        packet_id: str | None = None,
        hypothesis_id: str | None = None,
        lineage_id: str | None = None,
        call_id: str | None = None,
        iteration_id: str | None = None,
    ) -> ResearchPacket:
        """Collect the bounded source set and assemble a replayable packet."""
        return _PacketAssembly(self).run(
            source_uris=source_uris,
            hypothesis=hypothesis,
            contract=contract,
            seen_titles=seen_titles,
            seen_ids=seen_ids,
            selected_index=selected_index,
            topic=topic,
            rejection_reasons=rejection_reasons,
            objective=objective,
            packet_id=packet_id,
            hypothesis_id=hypothesis_id,
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
        )

    def synthesize_pure_llm_packet(
        self,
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
        raw_topic = topic or ""
        topic_str = str(raw_topic).strip()
        if topic_str.upper() in ("GENERAL QUANTITATIVE FACTOR", "NONE"):
            topic_str = ""
        from brain_research.domain.memory import ResearchMemory

        mem_obj: ResearchMemory | None = None
        if isinstance(memory, ResearchMemory):
            mem_obj = memory
        elif isinstance(memory, dict) and memory:
            mem_obj = ResearchMemory.from_payload(memory)
        else:
            self_mem = getattr(self, "memory", None)
            if isinstance(self_mem, ResearchMemory):
                mem_obj = self_mem
        dedup = self.research_deduplicator
        if dedup is None:
            from brain_research.application.research_dedup import (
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
        idea, dedup_result = dedup.generate_orthogonal_idea(
            generator=self.research_generator,
            topic=topic_str or None,
            goal=goal,
            memory=mem_obj or memory,
            experiments=effective_exps,
        )
        if not dedup_result.is_unique:
            # [GUARD:DEDUP_EXHAUSTED] Retries ran out; the closest idea is used, so
            # make the repeated thesis visible instead of silently accepting it.
            logger.warning(
                "Accepting research idea '%s' after %s dedup attempts: similarity %.2f "
                "to '%s' exceeds the uniqueness threshold",
                idea.anomaly_name,
                dedup.max_retries,
                dedup_result.max_similarity,
                dedup_result.matched_title,
            )
        return assemble_research_packet_from_llm_idea(
            idea,
            catalog=catalog or getattr(self.research_generator, "catalog", None),
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
            topic=topic_str or idea.factor_category,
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
        return _PacketResolution(self).run(
            existing=existing,
            seed=seed,
            topic=topic,
            provider=provider,
            category=category,
            force_refresh=force_refresh,
            rejection_reasons=rejection_reasons,
            memory=memory,
            seen_titles=seen_titles,
            seen_uris=seen_uris,
            goal=goal,
            catalog=catalog,
        )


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
