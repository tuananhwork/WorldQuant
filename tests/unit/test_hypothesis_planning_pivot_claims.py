"""Unit tests for hypothesis planning claim normalization and pivot handling."""

from datetime import datetime, timezone

import pytest

from brain_research.application.hypothesis_planning import (
    EvidenceDossier,
    build_evidence_dossier,
    normalize_hypothesis_formulation,
)
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.models_research import EvidenceQuality
from brain_research.domain.research import SourceArtifact
from brain_research.llm_contracts.hypothesis import HypothesisFormulation


def _sample_packet(claim_count: int = 1):
    artifacts = []
    for i in range(claim_count):
        artifacts.append(
            SourceArtifact(
                source_id=f"source-{i + 1}",
                uri=f"https://example.org/research-{i + 1}",
                tier="academic-paper",
                retrieved_at=datetime.now(timezone.utc),
                content_type="text/plain",
                sha256=f"{i + 1}" * 64,
                byte_size=25,
                text=f"Evidence text for claim {i + 1}.",
                evidence_quality=EvidenceQuality.CITED,
            )
        )
    return ResearchPacketBuilder().build(artifacts, "Test research hypothesis")


def test_valid_dossier_claims_pass_as_before():
    """Valid dossier claims pass through and keep existing behavior."""
    packet = _sample_packet(claim_count=2)
    dossier = build_evidence_dossier(packet)
    assert len(dossier.claims) == 2
    valid_ids = [dossier.claims[0].claim_id]

    formulation = HypothesisFormulation(
        title="Momentum Strategy",
        statement="Cross-sectional momentum persists across holding horizon.",
        rationale="Delayed information diffusion drives multi-week momentum.",
        expected_direction="positive",
        holding_horizon_days=20,
        supporting_claim_ids=valid_ids,
        assumptions=["liquid large-caps"],
    )

    normalized = normalize_hypothesis_formulation(formulation, dossier)
    assert normalized.supporting_claim_ids == valid_ids
    assert normalized.assumptions == ["liquid large-caps"]
    assert normalized.expected_direction == "positive"
    assert (
        normalized.rationale
        == "Delayed information diffusion drives multi-week momentum."
    )


def test_unverified_external_citations_cannot_become_dossier_support():
    """A reference string is not a retrieved claim."""
    packet = _sample_packet(claim_count=2)
    dossier = build_evidence_dossier(packet)

    external_citations = ["arxiv:2105.08123", "ssrn:3459102"]
    formulation = HypothesisFormulation(
        title="Pivoted Machine Learning Signal",
        statement="Non-linear tree ensembles predict short-term return reversals.",
        rationale="Microstructure order flow imbalance and non-linear interactions.",
        expected_direction="positive",
        holding_horizon_days=5,
        supporting_claim_ids=external_citations,
        assumptions=["intraday data availability"],
    )

    with pytest.raises(ValueError, match="Unknown supporting claim IDs"):
        normalize_hypothesis_formulation(formulation, dossier)


def test_partial_unknown_citations_are_rejected_without_silent_filtering():
    """A valid citation must not hide an invalid citation in the same proposal."""
    packet = _sample_packet(claim_count=2)
    dossier = build_evidence_dossier(packet)

    mixed_citations = [dossier.claims[0].claim_id, "arxiv:2105.08123"]
    formulation = HypothesisFormulation(
        title="Hybrid Signal",
        statement="Hybrid momentum and sentiment factor.",
        rationale="Attention-driven price overreaction.",
        expected_direction="positive",
        holding_horizon_days=10,
        supporting_claim_ids=mixed_citations,
    )

    with pytest.raises(ValueError, match="Unknown supporting claim IDs"):
        normalize_hypothesis_formulation(formulation, dossier)


def test_empty_supporting_claim_ids_remain_uncited():
    """Missing citation must not manufacture source support."""
    packet = _sample_packet(claim_count=2)
    dossier = build_evidence_dossier(packet)

    formulation = HypothesisFormulation(
        title="Default Fallback Signal",
        statement="Default hypothesis statement.",
        rationale="Economic intuition without explicit claim citation.",
        expected_direction="positive",
        holding_horizon_days=20,
        supporting_claim_ids=[],
    )

    normalized = normalize_hypothesis_formulation(formulation, dossier)
    assert normalized.supporting_claim_ids == []


def test_empty_dossier_claims_allows_formulation_to_proceed():
    """When dossier has no claims at all, formulation proceeds with whatever claim IDs were provided."""
    empty_dossier = EvidenceDossier(
        dossier_id="empty-dossier",
        evidence_quality=EvidenceQuality.CITED,
        source_manifest=[],
        claims=[],
        data_intents=[],
    )

    # 1. With external citation
    formulation_with_ext = HypothesisFormulation(
        title="Pivoted Hypothesis",
        statement="Pivoted statement without dossier claims.",
        rationale="Novel mechanism from external literature.",
        expected_direction="positive",
        holding_horizon_days=15,
        supporting_claim_ids=["arxiv:2301.00001"],
    )
    with pytest.raises(ValueError, match="Unknown supporting claim IDs"):
        normalize_hypothesis_formulation(formulation_with_ext, empty_dossier)

    # 2. With empty claim_ids
    formulation_empty = HypothesisFormulation(
        title="Empty Claims Hypothesis",
        statement="Statement without claims.",
        rationale="Economic rationale.",
        expected_direction="positive",
        holding_horizon_days=15,
        supporting_claim_ids=[],
    )
    normalized_empty = normalize_hypothesis_formulation(
        formulation_empty, empty_dossier
    )
    assert normalized_empty.supporting_claim_ids == []
