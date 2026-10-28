"""Allowlisted source collection and deterministic research packet assembly."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import random
import socket
import sqlite3
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.research_packet_build import (
    _PacketBuild,
)
from brain_research.application.tracing_core import LangfuseTracer
from brain_research.application.tracing_names import OBS_RESEARCH_FETCH_SOURCE
from brain_research.config import Settings
from brain_research.domain.research import (
    EvidenceQuality,
    HypothesisContract,
    ResearchPacket,
    SourceArtifact,
    SourceSpec,
)

logger = logging.getLogger(__name__)


class SourcePolicyError(Exception):
    """Raised when a source violates the allowlist or network policy."""


def _get_ttl_seconds(uri: str) -> int:
    """Return default TTL for source URIs."""
    lower = uri.lower()
    if "arxiv.org" in lower:
        return 86400  # 24 hours
    if "fred.stlouisfed.org" in lower:
        return 43200  # 12 hours
    if "sec.gov" in lower:
        return 604800  # 7 days
    return 86400


class _SourceFetch:
    """Method-object form of `SourceCollector.fetch`: locals become attributes, phases become methods."""

    def __init__(self, owner: "SourceCollector") -> None:
        self.owner = owner
        self.content: bytes | None = None

    def run(self, source: SourceSpec) -> SourceArtifact:
        self.source = source
        self.started_at = time.perf_counter()
        self.cache_hit = False
        with LangfuseTracer.trace_span(
            OBS_RESEARCH_FETCH_SOURCE,
            input_data={
                "source_id": self.source.source_id,
                "uri": self.source.uri,
                "tier": self.source.tier,
            },
            error_output=lambda exc: {
                "source_id": self.source.source_id,
                "uri": self.source.uri,
                "status": "FAILED",
                "cache_hit": self.cache_hit,
                "latency_ms": round((time.perf_counter() - self.started_at) * 1000, 3),
                "byte_size": 0,
                "error": str(exc),
            },
        ) as self.obs:
            self._check_fetch_policy()

            self._download()

            self._build_artifact()
            if self.obs is not None and hasattr(self.obs, "update"):
                try:
                    self.obs.update(
                        output={
                            "source_id": self.artifact.source_id,
                            "uri": self.artifact.uri,
                            "status": "SUCCEEDED",
                            "cache_hit": self.cache_hit,
                            "latency_ms": round(
                                (time.perf_counter() - self.started_at) * 1000, 3
                            ),
                            "content_type": self.artifact.content_type,
                            "byte_size": self.artifact.byte_size,
                            "sha256": self.artifact.sha256,
                            "evidence_quality": getattr(
                                self.artifact.evidence_quality,
                                "value",
                                str(self.artifact.evidence_quality),
                            ),
                        }
                    )
                except Exception:
                    logger.debug("Suppressed exception in fetch()", exc_info=True)
                    pass
            return self.artifact

    def _check_fetch_policy(self) -> None:
        """Reject non-allowlisted, PDF, non-HTTP, disallowed or private hosts."""
        if not self.source.allowlisted:
            raise SourcePolicyError(
                f"source is not allowlisted: {self.source.source_id}"
            )
        self.parsed = urlparse(self.source.uri)
        if self.parsed.path.lower().endswith(".pdf"):
            raise SourcePolicyError(
                "Binary PDF sources are rejected; use lean metadata APIs."
            )
        self.host = (self.parsed.hostname or "").lower().rstrip(".")
        if (
            self.parsed.scheme not in {"https", "http"}
            or self.host not in self.owner.allowed_hosts
        ):
            raise SourcePolicyError(
                f"source host is not allowlisted: {self.source.uri}"
            )
        if _host_resolves_private(self.host):
            raise SourcePolicyError(
                f"source resolves to a private address: {self.host}"
            )

    def _download(self) -> None:
        """Load the source from cache or download it with retries."""
        self.cached = self.owner._get_from_cache(self.source.uri)
        if self.cached is not None:
            self.cache_hit = True
            self.content, self.content_type_str = self.cached
        else:
            self.last_exc: Exception | None = None
            self.content = None
            self.content_type_str = "application/octet-stream"
            for self.attempt in range(max(1, self.owner.max_retries)):
                if "arxiv.org" in self.host:
                    self.elapsed = (
                        time.time() - SourceCollector._last_arxiv_fetch_timestamp
                    )
                    if self.elapsed < 3.0:
                        time.sleep(3.0 - self.elapsed)
                    SourceCollector._last_arxiv_fetch_timestamp = time.time()
                    self.owner._last_arxiv_fetch_timestamp = (
                        SourceCollector._last_arxiv_fetch_timestamp
                    )

                try:
                    with httpx.Client(
                        http2=True,
                        timeout=float(self.owner.settings.source_timeout_seconds),
                        follow_redirects=True,
                        headers={
                            "User-Agent": "WorldQuantBrainResearch/0.1 (research@worldquantbrain.com; quantitative-research)",
                            "Accept": "application/atom+xml, application/xml, text/xml, */*",
                        },
                    ) as self.client:
                        self.response = self.client.get(self.source.uri)
                        self.response.raise_for_status()
                        self.content_type_header = self.response.headers.get(
                            "content-type", ""
                        ).lower()
                        if (
                            "application/pdf" in self.content_type_header
                            or "application/octet-stream" in self.content_type_header
                        ):
                            raise SourcePolicyError(
                                "Binary PDF sources are rejected; use lean metadata APIs."
                            )
                        self.content = self.response.content
                        self.content_type_str = self.response.headers.get(
                            "content-type", "application/octet-stream"
                        ).split(";", 1)[0]
                        self.owner._save_to_cache(
                            self.source.uri, self.content_type_str, self.content
                        )
                        break
                except SourcePolicyError:
                    raise
                except Exception as exc:
                    self.last_exc = exc
                    if self.attempt < self.owner.max_retries - 1:
                        self.jitter = (
                            random.uniform(0.1, 0.5)
                            if self.owner.backoff_factor < 0.5
                            else random.uniform(0.5, 1.5)
                        )
                        time.sleep(
                            self.owner.backoff_factor * (2**self.attempt) + self.jitter
                        )
            if self.content is None:
                raise SourcePolicyError(
                    f"failed to fetch source {self.source.uri} after {self.owner.max_retries} attempts: {self.last_exc}"
                ) from self.last_exc

    def _build_artifact(self) -> None:
        """Check the size limit, snapshot the bytes and build the artifact."""
        assert self.content is not None
        if len(self.content) > self.owner.settings.source_max_bytes:
            raise SourcePolicyError("source exceeds configured maximum size")
        self.snapshot_ref = (
            self.owner.artifact_store.put_bytes(
                self.content,
                media_type=self.content_type_str,
            )
            if self.owner.artifact_store is not None
            else None
        )
        self.artifact = SourceArtifact(
            source_id=self.source.source_id,
            uri=self.source.uri,
            tier=self.source.tier,
            retrieved_at=datetime.now(timezone.utc),
            content_type=self.content_type_str,
            sha256=hashlib.sha256(self.content).hexdigest(),
            byte_size=len(self.content),
            publication_date=self.source.publication_date,
            snapshot_ref=self.snapshot_ref,
            text=self.content.decode("utf-8", errors="replace"),
            evidence_quality=(
                EvidenceQuality.AUTHORITATIVE
                if self.source.tier.startswith(("worldquant-", "official-"))
                else EvidenceQuality.CITED
            ),
        )


class SourceCollector:
    """Fetch bounded public sources while preventing private-network access with resilient caching & backoff."""

    _last_arxiv_fetch_timestamp: float = 0.0

    def __init__(
        self,
        settings: Settings,
        allowed_hosts: set[str],
        *,
        artifact_store: FileArtifactStore | None = None,
        cache_db_path: str | Path | None = None,
        enable_cache: bool | None = None,
        max_retries: int = 3,
        backoff_factor: float = 0.05,
    ) -> None:
        self.settings = settings
        self.allowed_hosts = {host.lower().rstrip(".") for host in allowed_hosts}
        self.artifact_store = artifact_store
        self.enable_cache = (
            enable_cache
            if enable_cache is not None
            else settings.research_cache_enabled
        )
        self.max_retries = max_retries
        self.backoff_factor = backoff_factor
        self._last_arxiv_fetch_timestamp = SourceCollector._last_arxiv_fetch_timestamp
        self.cache_db_path = (
            Path(cache_db_path)
            if cache_db_path
            else (
                Path(getattr(settings, "artifact_root", "data"))
                / "research_cache.sqlite"
            )
        )
        if self.enable_cache:
            self._init_cache_db()

    def _init_cache_db(self) -> None:
        try:
            self.cache_db_path.parent.mkdir(parents=True, exist_ok=True)
            with sqlite3.connect(str(self.cache_db_path), timeout=5.0) as conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS source_cache (
                        uri_hash TEXT PRIMARY KEY,
                        uri TEXT NOT NULL,
                        content_type TEXT NOT NULL,
                        byte_size INTEGER NOT NULL,
                        content_bytes BLOB NOT NULL,
                        fetched_at_iso TEXT NOT NULL,
                        ttl_seconds INTEGER NOT NULL
                    )
                    """
                )
                conn.commit()
        except Exception as exc:
            logger.warning(
                "Failed to initialize SQLite source cache at %s: %s",
                self.cache_db_path,
                exc,
            )

    def _get_from_cache(self, uri: str) -> tuple[bytes, str] | None:
        if not self.enable_cache:
            return None
        try:
            uri_hash = hashlib.sha256(uri.encode("utf-8")).hexdigest()
            with sqlite3.connect(str(self.cache_db_path), timeout=5.0) as conn:
                cursor = conn.execute(
                    "SELECT content_bytes, content_type, fetched_at_iso, ttl_seconds FROM source_cache WHERE uri_hash = ?",
                    (uri_hash,),
                )
                row = cursor.fetchone()
                if row:
                    content_bytes, content_type, fetched_at_iso, ttl_seconds = row
                    fetched_at = datetime.fromisoformat(fetched_at_iso)
                    now = datetime.now(timezone.utc)
                    if (now - fetched_at).total_seconds() < ttl_seconds:
                        return content_bytes, content_type
        except Exception as exc:
            logger.warning("Failed reading from source cache: %s", exc)
        return None

    def _save_to_cache(self, uri: str, content_type: str, content: bytes) -> None:
        if not self.enable_cache:
            return
        try:
            uri_hash = hashlib.sha256(uri.encode("utf-8")).hexdigest()
            ttl = _get_ttl_seconds(uri)
            now_iso = datetime.now(timezone.utc).isoformat()
            with sqlite3.connect(str(self.cache_db_path), timeout=5.0) as conn:
                conn.execute(
                    """
                    INSERT OR REPLACE INTO source_cache
                    (uri_hash, uri, content_type, byte_size, content_bytes, fetched_at_iso, ttl_seconds)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (uri_hash, uri, content_type, len(content), content, now_iso, ttl),
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Failed saving to source cache: %s", exc)

    def fetch(self, source: SourceSpec) -> SourceArtifact:
        return _SourceFetch(self).run(source=source)


class ResearchPacketBuilder:
    """Build a cited packet without allowing uncited model assertions."""

    def build(
        self,
        artifacts: list[SourceArtifact],
        hypothesis: str,
        *,
        contract: HypothesisContract | None = None,
        auto_contract: bool = True,
        seen_titles: Iterable[str] | None = None,
        seen_ids: Iterable[str] | None = None,
        selected_index: int | None = None,
        requested_sources_count: int | None = None,
        has_academic_source: bool = False,
        academic_success: bool = True,
        topic: Any = None,
        objective: str | None = None,
        packet_id: str | None = None,
        hypothesis_id: str | None = None,
        lineage_id: str | None = None,
        call_id: str | None = None,
        iteration_id: str | None = None,
    ) -> ResearchPacket:
        return _PacketBuild(self).run(
            artifacts=artifacts,
            hypothesis=hypothesis,
            contract=contract,
            auto_contract=auto_contract,
            seen_titles=seen_titles,
            seen_ids=seen_ids,
            selected_index=selected_index,
            requested_sources_count=requested_sources_count,
            has_academic_source=has_academic_source,
            academic_success=academic_success,
            topic=topic,
            objective=objective,
            packet_id=packet_id,
            hypothesis_id=hypothesis_id,
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
        )


def _host_resolves_private(host: str) -> bool:
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror as exc:
        raise SourcePolicyError(f"cannot resolve source host: {host}") from exc
    for address in addresses:
        parsed = ipaddress.ip_address(address)
        if (
            parsed.is_private
            or parsed.is_loopback
            or parsed.is_link_local
            or parsed.is_reserved
        ):
            return True
    return False
