"""Allowlisted source collection and deterministic research packet assembly."""

from __future__ import annotations

import hashlib
import html
import ipaddress
import re
import socket
from datetime import datetime, timezone
from urllib.parse import urlparse
from uuid import uuid4

import httpx

from brain_research.application.artifacts import FileArtifactStore
from brain_research.config import Settings
from brain_research.domain.research import (
    EvidenceQuality,
    HypothesisContract,
    ResearchClaim,
    ResearchPacket,
    SourceArtifact,
    SourceSpec,
)


class SourcePolicyError(Exception):
    """Raised when a source violates the allowlist or network policy."""


class LeakagePolicyError(Exception):
    """Raised when source provenance cannot pass the look-ahead policy."""


class SourceCollector:
    """Fetch bounded public sources while preventing private-network access."""

    def __init__(
        self,
        settings: Settings,
        allowed_hosts: set[str],
        *,
        artifact_store: FileArtifactStore | None = None,
    ) -> None:
        self.settings = settings
        self.allowed_hosts = {host.lower().rstrip(".") for host in allowed_hosts}
        self.artifact_store = artifact_store

    def fetch(self, source: SourceSpec) -> SourceArtifact:
        if not source.allowlisted:
            raise SourcePolicyError(f"source is not allowlisted: {source.source_id}")
        parsed = urlparse(source.uri)
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in {"https", "http"} or host not in self.allowed_hosts:
            raise SourcePolicyError(f"source host is not allowlisted: {source.uri}")
        if _host_resolves_private(host):
            raise SourcePolicyError(f"source resolves to a private address: {host}")
        try:
            with httpx.Client(
                timeout=min(3.0, self.settings.source_timeout_seconds),
                follow_redirects=True,
                headers={"User-Agent": "WorldQuantBrainResearch/0.1"},
            ) as client:
                response = client.get(source.uri)
                response.raise_for_status()
                content = response.content
        except Exception as exc:
            raise SourcePolicyError(
                f"failed to fetch source {source.uri}: {exc}"
            ) from exc
        if len(content) > self.settings.source_max_bytes:
            raise SourcePolicyError("source exceeds configured maximum size")
        snapshot_ref = (
            self.artifact_store.put_bytes(
                content,
                media_type=response.headers.get(
                    "content-type", "application/octet-stream"
                ).split(";", 1)[0],
            )
            if self.artifact_store is not None
            else None
        )
        return SourceArtifact(
            source_id=source.source_id,
            uri=source.uri,
            tier=source.tier,
            retrieved_at=datetime.now(timezone.utc),
            content_type=response.headers.get(
                "content-type", "application/octet-stream"
            ).split(";", 1)[0],
            sha256=hashlib.sha256(content).hexdigest(),
            byte_size=len(content),
            publication_date=source.publication_date,
            snapshot_ref=snapshot_ref,
            text=content.decode("utf-8", errors="replace"),
            evidence_quality=(EvidenceQuality.AUTHORITATIVE if source.tier.startswith(("worldquant-", "official-")) else EvidenceQuality.CITED),
        )


class ResearchPacketBuilder:
    """Build a cited packet without allowing uncited model assertions."""

    def build(
        self,
        artifacts: list[SourceArtifact],
        hypothesis: str,
        *,
        contract: HypothesisContract | None = None,
    ) -> ResearchPacket:
        if not artifacts:
            raise ValueError("at least one source artifact is required")
        claims: list[ResearchClaim] = []
        formula_patterns: set[str] = set()
        for artifact in artifacts:
            excerpt, patterns = _research_excerpt(artifact.text)
            formula_patterns.update(patterns)
            leakage_reasons = _leakage_reasons(artifact)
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
                    as_of=artifact.publication_date or artifact.retrieved_at,
                    published_at=artifact.publication_date,
                    leakage_checked=True,
                    leakage_reasons=[],
                    evidence_quality=artifact.evidence_quality,
                )
            )
        return ResearchPacket(
            packet_id=str(uuid4()),
            source_manifest=[artifact.sha256 for artifact in artifacts],
            artifact_refs=[
                artifact.snapshot_ref
                for artifact in artifacts
                if artifact.snapshot_ref is not None
            ],
            claims=claims,
            hypothesis=hypothesis,
            formula_patterns=sorted(formula_patterns),
            created_at=datetime.now(timezone.utc),
            evidence_quality=(
                EvidenceQuality.SYNTHETIC_FALLBACK
                if any(a.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK for a in artifacts)
                else (EvidenceQuality.AUTHORITATIVE if all(a.tier.startswith(("worldquant-", "official-")) for a in artifacts) else EvidenceQuality.CITED)
            ),
            fallback_reason=("no authoritative source artifact was fetched; synthetic fallback used" if any(a.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK for a in artifacts) else None),
            mechanism=contract.mechanism if contract else None,
            expected_direction=contract.expected_direction if contract else None,
            horizon=contract.horizon if contract else None,
            conditioning=list(contract.conditioning) if contract else [],
            falsification_criteria=list(contract.falsification_criteria) if contract else [],
            provenance_refs=list(contract.provenance_refs) if contract else [],
        )


def _extract_formula_patterns(text: str) -> set[str]:
    patterns = set()
    # Extract function-shaped expressions generically; do not maintain a named operator allowlist.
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
            elif char in "\n<>":
                break
        if depth == 0 and end > open_paren_idx:
            expr = text[start:end].strip()
            if expr:
                patterns.add(expr)
    return patterns


def _research_excerpt(text: str) -> tuple[str, set[str]]:
    """Extract readable bounded text and formula-shaped evidence from HTML."""

    without_scripts = re.sub(
        r"<(script|style)\b[^>]*>.*?</\1>", " ", text, flags=re.I | re.S
    )
    plain = html.unescape(re.sub(r"<[^>]+>", " ", without_scripts))
    plain = re.sub(r"\s+", " ", plain).strip()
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
    if artifact.evidence_quality != EvidenceQuality.SYNTHETIC_FALLBACK and not artifact.uri.startswith(("https://", "http://")):
        reasons.append("unsupported_source_scheme")
    if artifact.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK and not artifact.uri.startswith("synthetic://"):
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
