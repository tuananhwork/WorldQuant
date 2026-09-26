"""Tests for evidence-first hypothesis planning contracts."""

from datetime import datetime, timezone

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
)
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.models import EvidenceQuality, HypothesisFormulation
from brain_research.domain.research import SourceArtifact


def _packet():
    artifact = SourceArtifact(
        source_id="source-live-like",
        uri="https://example.org/research",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/plain",
        sha256="a" * 64,
        byte_size=22,
        text="Momentum and liquidity evidence.",
        evidence_quality=EvidenceQuality.CITED,
    )
    return ResearchPacketBuilder().build([artifact], "Momentum hypothesis")


def test_dossier_preserves_hash_and_assigns_stable_claim_id():
    dossier = build_evidence_dossier(_packet())

    assert dossier.claims[0].claim_id == "claim-1"
    assert dossier.claims[0].content_hash == "a" * 64
    assert dossier.source_manifest == ["a" * 64]
    assert '"claim_id": "claim-1"' in dossier.render()


def test_dossier_unknown_provider_citation_falls_back_to_dossier_claims():
    packet = _packet()
    formulation = HypothesisFormulation(
        title="Momentum",
        statement="Momentum persists.",
        rationale="Delayed information diffusion.",
        expected_direction="positive",
        holding_horizon_days=21,
        supporting_claim_ids=["claim-unknown"],
    )

    normalized = normalize_hypothesis_formulation(
        formulation, build_evidence_dossier(packet)
    )
    assert normalized.supporting_claim_ids == ["claim-1"]
    assert "claim-unknown" in normalized.assumptions


def test_dossier_redacts_formula_patterns_and_rejects_non_english_claim_text():
    packet = _packet()
    claim = packet.claims[0].model_copy(
        update={"text": "Momentum evidence supports rank(volume) persistence."}
    )
    formula_packet = packet.model_copy(
        update={"claims": [claim], "formula_patterns": ["rank(volume)"]}
    )
    dossier = build_evidence_dossier(formula_packet)
    rendered = dossier.render()

    assert "rank(volume)" not in rendered
    assert "formula patterns" not in rendered.lower()

    non_english = packet.model_copy(
        update={
            "claims": [
                packet.claims[0].model_copy(update={"text": "Tăng trưởng thanh khoản."})
            ]
        }
    )
    assert build_evidence_dossier(non_english).claims == []


def test_dossier_keeps_english_claim_with_limited_latin_diacritic() -> None:
    packet = _packet()
    english_with_diacritic = packet.model_copy(
        update={
            "claims": [
                packet.claims[0].model_copy(
                    update={"text": "Naïve sentiment baseline predicts equity returns."}
                )
            ]
        }
    )

    dossier = build_evidence_dossier(english_with_diacritic)

    assert dossier.claims
    assert "Naive" in dossier.claims[0].evidence


def test_normalizer_falls_back_when_no_cited_dossier_claim():
    formulation = HypothesisFormulation(
        title="Momentum",
        statement="Momentum persists.",
        rationale="Delayed information diffusion.",
        expected_direction="positive",
        holding_horizon_days=21,
    )

    normalized = normalize_hypothesis_formulation(
        formulation, build_evidence_dossier(_packet())
    )
    assert normalized.supporting_claim_ids == ["claim-1"]


def test_redact_balanced_formula_calls_preserves_english_parentheticals():
    from brain_research.application.hypothesis_planning import (
        _redact_balanced_formula_calls,
    )

    prose = (
        "knowledge capital investments (R&D and organizational capital embedded in SG&A) "
        "and downside tail risk (measured by a flat out-of-the-money put-call implied volatility smirk)"
    )
    redacted_prose = _redact_balanced_formula_calls(prose)
    assert redacted_prose == prose
    assert "[formula omitted]" not in redacted_prose

    formula_text = "The alpha expression is ts_decay_linear(rank(close), 10) + group_rank(volume, sector)."
    redacted_formula = _redact_balanced_formula_calls(formula_text)
    assert "[formula omitted]" in redacted_formula
    assert "ts_decay_linear" not in redacted_formula
