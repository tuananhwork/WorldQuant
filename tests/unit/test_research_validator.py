"""Unit tests for ResearchValidator and ResearchValidationResult.

Decisions: docs/decisions/59-research-validator-and-hypothesis-refusal-architecture.md
"""

from __future__ import annotations

from datetime import datetime, timezone

from brain_research.application.hypothesis_planning import EvidenceDossier
from brain_research.application.pipeline_contracts import (
    ResearchValidator,
)
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.research import SourceArtifact


def test_research_validator_absent_packet():
    validator = ResearchValidator()
    result = validator.validate(None)
    assert result.status == "FAIL"
    assert "absent" in result.reason
    assert result.evidence_dossier is None


def test_research_validator_valid_packet():
    artifact = SourceArtifact(
        source_id="academic",
        uri="https://arxiv.org/abs/2609.00001",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/html",
        sha256="a" * 64,
        byte_size=128,
        text="Analyst target price revisions predict 20-day excess returns with significant Sharpe ratio.",
    )
    packet = ResearchPacketBuilder().build([artifact], hypothesis="analyst revisions")
    validator = ResearchValidator()
    result = validator.validate(packet)
    assert result.status == "PASS"
    assert result.validated_claims_count >= 1
    assert isinstance(result.evidence_dossier, EvidenceDossier)
    assert len(result.evidence_dossier.claims) >= 1
