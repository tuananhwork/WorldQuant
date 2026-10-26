"""Allowlisted source collection and deterministic research packet assembly."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import logging
import random
import re
import socket
import sqlite3
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from uuid import uuid4

import httpx

from brain_research.application.artifacts import FileArtifactStore
from brain_research.application.sources import (
    extract_economic_hypothesis,
    extract_thematic_evidence,
)
from brain_research.application.tracing import LangfuseTracer
from brain_research.config import Settings
from brain_research.domain.catalog_data import BRAIN_OPERATORS_CATALOG
from brain_research.domain.research import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisContract,
    ResearchClaim,
    ResearchHypothesisPayload,
    ResearchPacket,
    SourceArtifact,
    SourceSpec,
)

logger = logging.getLogger(__name__)


class SourcePolicyError(Exception):
    """Raised when a source violates the allowlist or network policy."""


class LeakagePolicyError(Exception):
    """Raised when source provenance cannot pass the look-ahead policy."""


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
            else getattr(settings, "research_cache_enabled", False)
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
        started_at = time.perf_counter()
        cache_hit = False
        with LangfuseTracer.trace_span(
            "research:fetch_source",
            input_data={
                "source_id": source.source_id,
                "uri": source.uri,
                "tier": source.tier,
            },
            error_output=lambda exc: {
                "source_id": source.source_id,
                "uri": source.uri,
                "status": "FAILED",
                "cache_hit": cache_hit,
                "latency_ms": round((time.perf_counter() - started_at) * 1000, 3),
                "byte_size": 0,
                "error": str(exc),
            },
        ) as obs:
            if not source.allowlisted:
                raise SourcePolicyError(
                    f"source is not allowlisted: {source.source_id}"
                )
            parsed = urlparse(source.uri)
            if parsed.path.lower().endswith(".pdf"):
                raise SourcePolicyError(
                    "Binary PDF sources are rejected; use lean metadata APIs."
                )
            host = (parsed.hostname or "").lower().rstrip(".")
            if parsed.scheme not in {"https", "http"} or host not in self.allowed_hosts:
                raise SourcePolicyError(f"source host is not allowlisted: {source.uri}")
            if _host_resolves_private(host):
                raise SourcePolicyError(f"source resolves to a private address: {host}")

            cached = self._get_from_cache(source.uri)
            if cached is not None:
                cache_hit = True
                content, content_type_str = cached
            else:
                last_exc: Exception | None = None
                content = None
                content_type_str = "application/octet-stream"
                for attempt in range(max(1, self.max_retries)):
                    if "arxiv.org" in host:
                        elapsed = (
                            time.time() - SourceCollector._last_arxiv_fetch_timestamp
                        )
                        if elapsed < 3.0:
                            time.sleep(3.0 - elapsed)
                        SourceCollector._last_arxiv_fetch_timestamp = time.time()
                        self._last_arxiv_fetch_timestamp = (
                            SourceCollector._last_arxiv_fetch_timestamp
                        )

                    try:
                        with httpx.Client(
                            http2=True,
                            timeout=float(self.settings.source_timeout_seconds),
                            follow_redirects=True,
                            headers={
                                "User-Agent": "WorldQuantBrainResearch/0.1 (research@worldquantbrain.com; quantitative-research)",
                                "Accept": "application/atom+xml, application/xml, text/xml, */*",
                            },
                        ) as client:
                            response = client.get(source.uri)
                            response.raise_for_status()
                            content_type_header = response.headers.get(
                                "content-type", ""
                            ).lower()
                            if (
                                "application/pdf" in content_type_header
                                or "application/octet-stream" in content_type_header
                            ):
                                raise SourcePolicyError(
                                    "Binary PDF sources are rejected; use lean metadata APIs."
                                )
                            content = response.content
                            content_type_str = response.headers.get(
                                "content-type", "application/octet-stream"
                            ).split(";", 1)[0]
                            self._save_to_cache(source.uri, content_type_str, content)
                            break
                    except SourcePolicyError:
                        raise
                    except Exception as exc:
                        last_exc = exc
                        if attempt < self.max_retries - 1:
                            jitter = (
                                random.uniform(0.1, 0.5)
                                if self.backoff_factor < 0.5
                                else random.uniform(0.5, 1.5)
                            )
                            time.sleep(self.backoff_factor * (2**attempt) + jitter)
                if content is None:
                    raise SourcePolicyError(
                        f"failed to fetch source {source.uri} after {self.max_retries} attempts: {last_exc}"
                    ) from last_exc

            assert content is not None
            if len(content) > self.settings.source_max_bytes:
                raise SourcePolicyError("source exceeds configured maximum size")
            snapshot_ref = (
                self.artifact_store.put_bytes(
                    content,
                    media_type=content_type_str,
                )
                if self.artifact_store is not None
                else None
            )
            artifact = SourceArtifact(
                source_id=source.source_id,
                uri=source.uri,
                tier=source.tier,
                retrieved_at=datetime.now(timezone.utc),
                content_type=content_type_str,
                sha256=hashlib.sha256(content).hexdigest(),
                byte_size=len(content),
                publication_date=source.publication_date,
                snapshot_ref=snapshot_ref,
                text=content.decode("utf-8", errors="replace"),
                evidence_quality=(
                    EvidenceQuality.AUTHORITATIVE
                    if source.tier.startswith(("worldquant-", "official-"))
                    else EvidenceQuality.CITED
                ),
            )
            if obs is not None and hasattr(obs, "update"):
                try:
                    obs.update(
                        output={
                            "source_id": artifact.source_id,
                            "uri": artifact.uri,
                            "status": "SUCCEEDED",
                            "cache_hit": cache_hit,
                            "latency_ms": round(
                                (time.perf_counter() - started_at) * 1000, 3
                            ),
                            "content_type": artifact.content_type,
                            "byte_size": artifact.byte_size,
                            "sha256": artifact.sha256,
                            "evidence_quality": getattr(
                                artifact.evidence_quality,
                                "value",
                                str(artifact.evidence_quality),
                            ),
                        }
                    )
                except Exception:
                    logger.debug("Suppressed exception in fetch()", exc_info=True)
                    pass
            return artifact


_ARXIV_CATEGORY_TARGETS: dict[str, tuple[str, ...]] = {
    "q-fin.PM": ("Price Volume", "Technical"),
    "q-fin.TR": ("Price Volume", "Liquidity"),
    "q-fin.RM": ("Volatility", "Price Volume"),
}


def _research_target_metadata(
    artifacts: list[SourceArtifact],
) -> tuple[list[str], list[str]]:
    """Derive bounded routing metadata from cited arXiv content only."""
    categories: list[str] = []
    keywords: list[str] = []
    keyword_candidates = (
        "momentum",
        "reversal",
        "trend",
        "liquidity",
        "volume",
        "volatility",
        "risk",
        "valuation",
        "earnings",
        "profitability",
        "sentiment",
        "microstructure",
    )
    for artifact in artifacts:
        if artifact.tier == "academic-paper" and "<feed" in artifact.text:
            for category in re.findall(
                r'<category[^>]+term=["\']([^"\']+)', artifact.text
            ):
                for target in _ARXIV_CATEGORY_TARGETS.get(category, ()):
                    if target not in categories:
                        categories.append(target)
        plain = clean_research_text(artifact.text).lower()
        for keyword in keyword_candidates:
            if keyword in plain and keyword not in keywords:
                keywords.append(keyword)

    if not categories and artifacts:
        plain_text = " ".join(clean_research_text(a.text).lower() for a in artifacts)
        cat_map = {
            "momentum": ["momentum"],
            "reversal": ["momentum"],
            "sentiment": ["sentiment"],
            "earnings": ["analyst_estimates"],
            "analyst": ["analyst_estimates"],
            "volatility": ["volatility"],
            "liquidity": ["volume_liquidity"],
            "volume": ["volume_liquidity"],
            "valuation": ["fundamental"],
            "profitability": ["fundamental"],
            "leverage": ["fundamental"],
            "macro": ["macro"],
            "yield": ["macro"],
        }
        for kw, mapped_cats in cat_map.items():
            if kw in plain_text:
                for c in mapped_cats:
                    if c not in categories:
                        categories.append(c)
        if not categories:
            categories = ["fundamental", "momentum"]

    return categories[:16], keywords[:32]


def canonical_source_url(uri: str) -> str:
    """Normalize a source URL for stable citation identity."""
    parsed = urlparse(uri)
    query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)))
    return urlunparse(
        (
            parsed.scheme.lower(),
            (parsed.hostname or "").lower(),
            parsed.path or "/",
            parsed.params,
            query,
            "",
        )
    )


def topic_objective_alignment(topic: str, objective: str) -> bool:
    """Require meaningful lexical overlap between research topic and objective."""
    topic_terms = set(re.findall(r"[a-z0-9]+", topic.lower()))
    objective_terms = set(re.findall(r"[a-z0-9]+", objective.lower()))
    return bool(topic_terms & objective_terms)


_topic_objective_alignment = topic_objective_alignment


def _clean_paper_abstract_to_mechanism(text: str) -> str:
    """Summarize raw paper abstract into a concise 1-2 sentence economic mechanism statement."""
    if not text or len(text.strip()) == 0:
        return ""
    cleaned = re.sub(
        r"(?i)\b(?:sharpe|information ratio|fitness|turnover|cagr|annualized return|bps|basis points)\s*[:=]?\s*[-+]?\d+(?:\.\d+)?%?",
        "",
        text,
    )
    cleaned = re.sub(
        r"(?i)\b(?:student-t|gpt-4o(?:-mini)?|russell\s*\d+|s&p\s*\d+|crsp|taq|\d+-day holding period|\d+\s*bps)\b",
        "",
        cleaned,
    )
    cleaned = re.sub(
        r"(?i)\b(?:we study|we evaluate|we examine|in this paper|the paper|authors?|recent work has explored|our findings? show|we propose|we demonstrate)\b[^.!?]*[.!?]?",
        "",
        cleaned,
    )
    raw_sentences = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if len(s.strip()) > 8
    ]
    if not raw_sentences:
        cleaned_fallback = re.sub(r"\s+", " ", cleaned).strip()
        return cleaned_fallback[:250] if cleaned_fallback else text[:250]
    mechanism = " ".join(raw_sentences[:2]).strip()
    mechanism = re.sub(r"\s+", " ", mechanism)
    if len(mechanism) > 350:
        mechanism = mechanism[:350].rsplit(" ", 1)[0] + "."
    return mechanism or text[:250]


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
        if not artifacts:
            raise ValueError("at least one source artifact is required")
        claims: list[ResearchClaim] = []
        formula_patterns: set[str] = set()
        hypothesis_payload: ResearchHypothesisPayload | None = None
        for artifact in artifacts:
            excerpt, patterns = _research_excerpt(
                artifact.text,
                uri=artifact.uri,
                seen_titles=seen_titles,
                seen_ids=seen_ids,
            )
            formula_patterns.update(patterns)
            if hypothesis_payload is None:
                hypothesis_payload = extract_economic_hypothesis(
                    artifact.text,
                    uri=artifact.uri,
                    selected_index=selected_index,
                    seen_titles=seen_titles,
                    seen_ids=seen_ids,
                )
            pub_date = artifact.publication_date
            if pub_date is None:
                _, _, extracted_pub = extract_thematic_evidence(
                    artifact.text,
                    uri=artifact.uri,
                    seen_titles=seen_titles,
                    seen_ids=seen_ids,
                )
                if extracted_pub is not None and extracted_pub <= artifact.retrieved_at:
                    pub_date = extracted_pub
            leakage_reasons = _leakage_reasons(
                artifact.model_copy(update={"publication_date": pub_date})
            )
            if leakage_reasons:
                raise LeakagePolicyError(
                    f"source {artifact.source_id} failed leakage policy: "
                    + "; ".join(leakage_reasons)
                )
            claims.append(
                ResearchClaim(
                    claim_id=str(uuid4()),
                    text=excerpt or f"Source available: {artifact.uri}",
                    source_ids=[artifact.source_id],
                    source_tier=artifact.tier,
                    as_of=pub_date or artifact.retrieved_at,
                    published_at=pub_date,
                    leakage_checked=True,
                    leakage_reasons=[],
                    evidence_quality=artifact.evidence_quality,
                    locators=[f"char:0-{min(len(artifact.text), 512)}"],
                    content_hash=artifact.sha256,
                )
            )

        raw_eff_hyp = (
            hypothesis_payload.anomaly_name
            if hypothesis_payload
            and hypothesis_payload.anomaly_name
            and not any(
                a.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK
                for a in artifacts
            )
            else (
                hypothesis
                or (
                    hypothesis_payload.anomaly_name
                    if hypothesis_payload and hypothesis_payload.anomaly_name
                    else None
                )
            )
        )
        eff_hypothesis = (
            _clean_paper_abstract_to_mechanism(raw_eff_hyp)
            if raw_eff_hyp
            else raw_eff_hyp
        )
        if objective and not (
            _topic_objective_alignment(hypothesis, objective)
            or (
                eff_hypothesis and _topic_objective_alignment(eff_hypothesis, objective)
            )
        ):
            raise ValueError("research hypothesis alignment failed for objective")

        if contract is None and auto_contract:
            default_mech = (
                hypothesis_payload.economic_mechanism
                if hypothesis_payload and hypothesis_payload.economic_mechanism
                else (
                    hypothesis
                    or "Cross-sectional alpha signal exploiting market anomaly with risk-adjusted hurdle"
                )
            )
            default_exp_dir = (
                hypothesis_payload.expected_direction
                if hypothesis_payload and hypothesis_payload.expected_direction
                else ExpectedDirection.POSITIVE
            )
            default_horizon = (
                hypothesis_payload.horizon
                if hypothesis_payload and hypothesis_payload.horizon
                else Horizon(value=20, unit=HorizonUnit.DAYS)
            )
            default_conditioning = (
                list(hypothesis_payload.target_proxies)
                if hypothesis_payload and hypothesis_payload.target_proxies
                else []
            )
            default_criteria = [
                FalsificationCriterion(
                    metric="sharpe",
                    operator="<",
                    threshold=1.25,
                    window="in-sample",
                ),
                FalsificationCriterion(
                    metric="turnover",
                    operator=">",
                    threshold=0.70,
                    window="in-sample",
                ),
            ]
            contract = HypothesisContract(
                mechanism=default_mech[:8192],
                expected_direction=default_exp_dir,
                horizon=default_horizon,
                conditioning=default_conditioning[:64],
                falsification_criteria=default_criteria,
                provenance_refs=[artifact.sha256 for artifact in artifacts][:128],
            )

        if hypothesis_payload is None and contract is not None:
            hypothesis_payload = ResearchHypothesisPayload(
                anomaly_name=(hypothesis or "Cross-sectional alpha anomaly")[:256],
                economic_mechanism=contract.mechanism[:4096],
                expected_direction=contract.expected_direction,
                horizon=contract.horizon,
                target_proxies=list(contract.conditioning)[:32],
                source_citation="Hypothesis contract",
            )

        target_categories, target_field_keywords = _research_target_metadata(artifacts)
        mech = contract.mechanism if contract else None
        exp_dir = contract.expected_direction if contract else None
        horiz = contract.horizon if contract else None
        from brain_research.application.hypothesis_planning import (
            _UNSUPPORTED_INTENT_MARKERS,
        )

        cond = [
            c
            for c in (list(contract.conditioning) if contract else [])
            if not any(
                marker in str(c).lower() for marker in _UNSUPPORTED_INTENT_MARKERS
            )
        ]
        falsif = list(contract.falsification_criteria) if contract else []
        prov = list(contract.provenance_refs) if contract else []

        if any(
            a.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK for a in artifacts
        ):
            eq = EvidenceQuality.SYNTHETIC_FALLBACK
            fb_reason = (
                "no authoritative source artifact was fetched; synthetic fallback used"
            )
        elif has_academic_source and not academic_success:
            eq = EvidenceQuality.DEGRADED
            fb_reason = "primary academic research source failed to fetch; research packet is degraded"
        elif (
            requested_sources_count is not None
            and len(artifacts) < requested_sources_count
        ):
            eq = EvidenceQuality.PARTIAL_CITED
            fb_reason = f"partial retrieval ({len(artifacts)}/{requested_sources_count} sources succeeded)"
        elif all(a.tier.startswith(("worldquant-", "official-")) for a in artifacts):
            eq = EvidenceQuality.AUTHORITATIVE
            fb_reason = None
        else:
            eq = EvidenceQuality.CITED
            fb_reason = None

        raw_eff_hyp = (
            hypothesis_payload.anomaly_name
            if hypothesis_payload
            and hypothesis_payload.anomaly_name
            and not any(
                a.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK
                for a in artifacts
            )
            else (
                hypothesis
                or (
                    hypothesis_payload.anomaly_name
                    if hypothesis_payload and hypothesis_payload.anomaly_name
                    else None
                )
            )
        )
        eff_hypothesis = (
            _clean_paper_abstract_to_mechanism(raw_eff_hyp)
            if raw_eff_hyp
            else raw_eff_hyp
        )
        eff_hypothesis_str = (
            eff_hypothesis
            or hypothesis
            or "Cross-sectional alpha signal exploiting market anomaly"
        )
        target_descs = [mech[:256]] if mech else ([eff_hypothesis_str[:256]])
        pkt_title = (
            hypothesis_payload.anomaly_name
            if hypothesis_payload and hypothesis_payload.anomaly_name
            else hypothesis
        )[:256]
        pkt_abstract = (
            hypothesis_payload.economic_mechanism
            if hypothesis_payload and hypothesis_payload.economic_mechanism
            else (claims[0].text if claims else hypothesis)
        )[:4096]
        clean_mech = _clean_paper_abstract_to_mechanism(mech) if mech else None

        return ResearchPacket(
            packet_id=packet_id or str(uuid4()),
            source_manifest=[artifact.sha256 for artifact in artifacts],
            artifact_refs=[
                artifact.snapshot_ref
                for artifact in artifacts
                if artifact.snapshot_ref is not None
            ],
            claims=claims,
            hypothesis=eff_hypothesis_str,
            formula_patterns=sorted(formula_patterns),
            created_at=datetime.now(timezone.utc),
            evidence_quality=eq,
            fallback_reason=fb_reason,
            title=pkt_title,
            abstract=pkt_abstract,
            mechanism=clean_mech,
            expected_direction=exp_dir,
            horizon=horiz,
            conditioning=cond,
            falsification_criteria=falsif,
            provenance_refs=prov,
            hypothesis_payload=hypothesis_payload,
            target_categories=target_categories,
            target_field_keywords=target_field_keywords,
            target_data_descriptions=target_descs,
            requested_sources_count=requested_sources_count or len(artifacts),
            successful_sources_count=len(artifacts),
            topic=str(topic.value if hasattr(topic, "value") else topic)
            if topic
            else None,
            source_urls={a.source_id: canonical_source_url(a.uri) for a in artifacts},
            claim_source_map={c.claim_id: list(c.source_ids) for c in claims},
            hypothesis_id=hypothesis_id,
            lineage_id=lineage_id,
            call_id=call_id,
            iteration_id=iteration_id,
        )


# Tier 1: Non-content HTML tags stripped completely along with their inner text
NON_CONTENT_TAGS_PATTERN: re.Pattern[str] = re.compile(
    r"<(script|style|nav|header|footer|aside|form|svg|noscript)\b[^>]*>.*?</\1>",
    re.IGNORECASE | re.DOTALL,
)

HTML_TAGS_PATTERN: re.Pattern[str] = re.compile(r"<[^>]+>")

# Tier 2: Targeted disclaimer and boilerplate regex patterns
ARXIV_BOILERPLATE_PATTERNS: list[str] = [
    r"arXiv\.org\s+e-Print\s+archive(?:\.\.\.|\.|\s)*",
    r"Materials\s+on\s+this\s+site\s+are\s+not\s+peer-reviewed\s+by\s+arXiv.*?(?:\.\.\.|\.|\n|\Z)",
    r"arXiv\s+Operational\s+Status.*?(?:\.\.\.|\.|\n|\Z)",
    r"arXivLabs:\s+experimental\s+projects\s+with\s+community\s+collaborators.*?(?:\.\.\.|\.|\n|\Z)",
    r"Cornell\s+University\s+We\s+gratefully\s+acknowledge\s+support.*?(?:\.\.\.|\.|\n|\Z)",
    r"Contact\s+arXiv.*?(?:\.\.\.|\.|\n|\Z)",
    r"Submission\s+history.*?(?:\.\.\.|\.|\n|\Z)",
]

SEC_BOILERPLATE_PATTERNS: list[str] = [
    r"SEC\.gov\s*\|\s*Home",
    r"Skip\s+to\s+(?:search\s+field|main\s+content)(?:\.\.\.|\.|\s)*",
    r"Secure\s+\.gov\s+websites\s+use\s+HTTPS(?:\.\.\.|\.|\s)*",
    r"A\s+lock\s+\(A\s+locked\s+padlock\)\s+or\s+https://\s+means\s+you've\s+safely\s+connected.*?(?:website\.|\.\.\.|\n|\Z|(?<=\s)\.(?=\s)|\.$)",
    r"(?:An\s+)?Official\s+website\s+of\s+the\s+United\s+States\s+government.*?(?:\.\.\.|\.|\n|\Z)",
    r"Here's\s+how\s+you\s+know.*?(?:\.\.\.|\.|\n|\Z)",
    r"Share\s+sensitive\s+information\s+only\s+on\s+official,\s+secure\s+websites.*?(?:\.\.\.|\.|\n|\Z)",
]

GENERAL_WEB_NOISE_PATTERNS: list[str] = [
    r"Source\s+available:\s*https?://\S+",
    r"Source\s+available:[^.\n]*?(?:\.\s|\n|\Z)",
    r"Skip\s+to\s+(?:main\s+)?content[^.\n]*?(?:\.\s|\n|\Z)",
    r"Cookie(?:s)?\s+(?:policy|settings|notice)[^.\n]*?(?:\.\s|\n|\Z)",
    r"All\s+rights\s+reserved[^.\n]*?(?:\.\s|\n|\Z)",
    r"Terms\s+of\s+(?:use|service)[^.\n]*?(?:\.\s|\n|\Z)",
    r"Privacy\s+policy[^.\n]*?(?:\.\s|\n|\Z)",
    r"Sign\s+(?:in|up|out)[^.\n]*?(?:\.\s|\n|\Z)",
    r"Subscribe\s+to[^.\n]*?(?:\.\s|\n|\Z)",
    r"Share\s+this\s+article[^.\n]*?(?:\.\s|\n|\Z)",
    r"Download\s+PDF[^.\n]*?(?:\.\s|\n|\Z)",
    r"(?:hello\s+all|we\s+hope\s+you\s+had\s+a\s+great|welcome\s+to\s+(?:our|the)\s+newsletter|happy\s+monday|hope\s+everyone\s+is\s+doing\s+well).*?(?:\.\.\.|\.|\n|\Z)",
]

ALL_BOILERPLATE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in (
        ARXIV_BOILERPLATE_PATTERNS
        + SEC_BOILERPLATE_PATTERNS
        + GENERAL_WEB_NOISE_PATTERNS
    )
]

QUANT_MATH_OPERATORS: frozenset[str] = frozenset(
    {op["name"].lower() for op in BRAIN_OPERATORS_CATALOG}
    | {
        "rank",
        "corr",
        "correlation",
        "covariance",
        "cov",
        "mean",
        "sum",
        "stddev",
        "std_dev",
        "min",
        "max",
        "abs",
        "log",
        "ln",
        "exp",
        "sign",
        "decay",
        "delta",
        "delay",
        "product",
        "quantile",
        "zscore",
        "neutralize",
        "trade_when",
        "scale",
        "norm",
        "normalize",
        "diff",
        "pct_change",
        "var",
        "variance",
    }
)

FALSE_FORMULA_NOUNS: frozenset[str] = frozenset(
    {
        "organizer",
        "author",
        "researcher",
        "editor",
        "contributor",
        "participant",
        "investor",
        "company",
        "firm",
        "stock",
        "asset",
        "model",
        "factor",
        "variable",
        "section",
        "figure",
        "table",
        "equation",
        "reference",
        "note",
        "item",
        "index",
        "column",
        "row",
    }
)

PLURAL_GRAMMATICAL_RE: re.Pattern[str] = re.compile(
    r"^[-+]?[A-Za-z_][A-Za-z0-9_]*\((?:s|es|d|ed|t)\)$", re.IGNORECASE
)

CALC_OPERATOR_CHARS: frozenset[str] = frozenset("+-*/^%")


def clean_research_text(text: str) -> str:
    """Sanitize research text by stripping non-content tags and web disclaimers."""
    if not text:
        return ""
    # Tier 1: HTML DOM & Structure Strip
    without_non_content = NON_CONTENT_TAGS_PATTERN.sub(" ", text)
    plain = HTML_TAGS_PATTERN.sub(" ", without_non_content)
    plain = html.unescape(plain)

    # Tier 2: Targeted Boilerplate & Disclaimer Stripper
    for pat in ALL_BOILERPLATE_PATTERNS:
        plain = pat.sub(" ", plain)

    # Tier 3: Whitespace & density normalization
    return re.sub(r"\s+", " ", plain).strip()


def _is_valid_formula_pattern(expr: str) -> bool:
    """Validate extracted formula string against quant structural heuristics."""
    if not (4 <= len(expr) <= 120):
        return False
    if "\n" in expr or "<" in expr or ">" in expr:
        return False
    # Reject expressions containing non-printable or non-ASCII characters to avoid binary junk
    if any(ord(c) < 32 or ord(c) > 126 for c in expr):
        return False
    if PLURAL_GRAMMATICAL_RE.match(expr):
        return False

    first_paren = expr.find("(")
    if first_paren == -1 or not expr.endswith(")"):
        return False

    fn_name = expr[:first_paren].lstrip("-+").strip()
    inside = expr[first_paren + 1 : -1].strip()

    if not fn_name or not inside:
        return False

    fn_lower = fn_name.lower()
    if fn_lower in FALSE_FORMULA_NOUNS:
        return False

    # Criterion 1: BrainCatalog or standard quant operator
    is_quant_op = fn_lower in QUANT_MATH_OPERATORS or fn_lower.startswith(
        ("ts_", "group_", "vec_", "inst_")
    )

    # Criterion 2: Contains calculation operators (+, -, *, /, ^, %, ==, <=, >=)
    has_calc_op = any(ch in inside for ch in CALC_OPERATOR_CHARS) or any(
        op in inside for op in ("==", "<=", ">=")
    )

    # Criterion 3: Contains >= 2 comma-separated parameters
    has_comma = "," in inside

    return is_quant_op or has_calc_op or has_comma


def _extract_formula_patterns(text: str) -> set[str]:
    """Extract formula-shaped expressions validated against quant heuristics."""
    if not text or "\x00" in text or "%PDF-" in text:
        return set()
    patterns = set()
    func_re = re.compile(r"[-+]?[A-Za-z_][A-Za-z0-9_]*\(", re.I)
    for match in func_re.finditer(text):
        start = match.start()
        open_paren_idx = match.end() - 1
        depth = 0
        end = open_paren_idx
        for i in range(open_paren_idx, min(len(text), open_paren_idx + 240)):
            char = text[i]
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0:
                    end = i + 1
                    break
            elif char in "\n<>" or ord(char) < 32 or ord(char) > 126:
                break
        if depth == 0 and end > open_paren_idx:
            expr = text[start:end].strip()
            if _is_valid_formula_pattern(expr):
                patterns.add(expr)
    return patterns


def _research_excerpt(
    text: str,
    uri: str = "",
    seen_titles: Iterable[str] | None = None,
    seen_ids: Iterable[str] | None = None,
) -> tuple[str, set[str]]:
    """Extract readable bounded text and formula-shaped evidence from APIs or HTML."""
    thematic_text, thematic_patterns, _ = extract_thematic_evidence(
        text, uri=uri, seen_titles=seen_titles, seen_ids=seen_ids
    )
    if thematic_text != text:
        formula_context = (
            " Formula patterns: " + "; ".join(sorted(thematic_patterns))
            if thematic_patterns
            else ""
        )
        return (thematic_text[:6_000] + formula_context)[:8_192], thematic_patterns

    plain = clean_research_text(text)
    patterns = _extract_formula_patterns(plain)
    formula_context = (
        " Formula patterns: " + "; ".join(sorted(patterns)) if patterns else ""
    )
    return (plain[:6_000] + formula_context)[:8_192], patterns


def _leakage_reasons(artifact: SourceArtifact) -> list[str]:
    """Apply bounded provenance checks before a claim enters the packet."""

    reasons: list[str] = []
    pub_date = artifact.publication_date
    if pub_date is not None:
        if pub_date.tzinfo is None:
            pub_date = pub_date.replace(tzinfo=timezone.utc)
        if pub_date > artifact.retrieved_at:
            reasons.append("publication_date_after_retrieval")
    if (
        artifact.evidence_quality != EvidenceQuality.SYNTHETIC_FALLBACK
        and not artifact.uri.startswith(("https://", "http://"))
    ):
        reasons.append("unsupported_source_scheme")
    if (
        artifact.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK
        and not artifact.uri.startswith("synthetic://")
    ):
        reasons.append("synthetic_source_uri_must_be_explicit")
    if not artifact.sha256 or len(artifact.sha256) != 64:
        reasons.append("missing_source_hash")
    return reasons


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
