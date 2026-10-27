"""Tests for evidence-first hypothesis planning contracts."""

from datetime import datetime, timezone

import pytest

from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
)
from brain_research.application.research import ResearchPacketBuilder
from brain_research.domain.models_research import EvidenceQuality
from brain_research.domain.research import SourceArtifact
from brain_research.llm_contracts.hypothesis import HypothesisFormulation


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
    packet = _packet()
    dossier = build_evidence_dossier(packet)

    assert dossier.claims[0].claim_id == packet.claims[0].claim_id
    assert dossier.claims[0].content_hash == "a" * 64
    assert dossier.source_manifest == ["a" * 64]
    assert packet.claims[0].claim_id in dossier.render()


def test_dossier_unknown_provider_citation_is_rejected():
    packet = _packet()
    formulation = HypothesisFormulation(
        title="Momentum",
        statement="Momentum persists.",
        rationale="Delayed information diffusion.",
        expected_direction="positive",
        holding_horizon_days=21,
        supporting_claim_ids=["claim-unknown"],
    )

    with pytest.raises(ValueError, match="Unknown supporting claim IDs"):
        normalize_hypothesis_formulation(formulation, build_evidence_dossier(packet))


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


def test_normalizer_does_not_invent_support_when_no_cited_dossier_claim():
    formulation = HypothesisFormulation(
        title="Momentum",
        statement="Momentum persists.",
        rationale="Delayed information diffusion.",
        expected_direction="positive",
        holding_horizon_days=20,
    )

    normalized = normalize_hypothesis_formulation(
        formulation, build_evidence_dossier(_packet())
    )
    assert normalized.supporting_claim_ids == []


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


def test_source_horizon_drift_requires_explicit_justification():
    from brain_research.domain.models_research import ResearchHypothesisPayload

    packet = _packet().model_copy(
        update={
            "hypothesis_payload": ResearchHypothesisPayload(
                anomaly_name="Momentum",
                economic_mechanism="Delayed diffusion",
                horizon={"value": 25, "unit": "days"},
            )
        }
    )
    dossier = build_evidence_dossier(packet)
    proposal = HypothesisFormulation(
        title="Momentum",
        statement="Momentum persists",
        rationale="Diffusion",
        holding_horizon_days=21,
    )
    with pytest.raises(ValueError, match="Horizon change requires"):
        normalize_hypothesis_formulation(proposal, dossier)
    justified = HypothesisFormulation.model_validate(
        {
            **proposal.model_dump(),
            "horizon_change_reason": "Test sensitivity at a shorter forward window",
        }
    )
    normalized = normalize_hypothesis_formulation(justified, dossier)
    assert normalized.holding_horizon_days == 21
    assert any(
        "25 days -> 21 days" in assumption for assumption in normalized.assumptions
    )
    assert packet.hypothesis_payload.horizon.value == 25
