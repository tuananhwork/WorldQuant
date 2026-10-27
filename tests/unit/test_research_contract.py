"""Contract and no-fake-evidence tests for research hypotheses."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from brain_research.application.research import ResearchPacketBuilder
from brain_research.application.research_packet_build import LeakagePolicyError
from brain_research.domain.models_research import (
    EvidenceQuality,
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisContract,
    ResearchHypothesis,
)
from brain_research.domain.research import SourceArtifact
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent


def _artifact(quality: EvidenceQuality = EvidenceQuality.CITED) -> SourceArtifact:
    return SourceArtifact(
        source_id="source-1",
        uri="synthetic://fallback"
        if quality == EvidenceQuality.SYNTHETIC_FALLBACK
        else "https://example.org/paper",
        tier="synthetic-fallback"
        if quality == EvidenceQuality.SYNTHETIC_FALLBACK
        else "paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="text/plain",
        sha256="a" * 64,
        byte_size=4,
        text="documented mechanism",
        evidence_quality=quality,
    )


def _contract() -> HypothesisContract:
    return HypothesisContract(
        mechanism="risk compensation creates delayed continuation",
        expected_direction=ExpectedDirection.POSITIVE,
        horizon=Horizon(value=5, unit=HorizonUnit.DAYS),
        conditioning=["liquid equities"],
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=0.0, window="holdout"
            )
        ],
        provenance_refs=["source-1"],
    )


def test_contract_is_typed_and_propagated_without_becoming_evidence():
    packet = ResearchPacketBuilder().build(
        [_artifact()], "testable hypothesis", contract=_contract()
    )

    assert packet.has_falsifiable_contract
    assert packet.mechanism == "risk compensation creates delayed continuation"
    assert packet.provenance_refs == ["source-1"]
    assert packet.evidence_quality == EvidenceQuality.CITED
    assert packet.sufficient_for_promotion


def test_legacy_hypothesis_has_no_inferred_contract():
    hypothesis = ResearchHypothesis(hypothesis_id="legacy", statement="old statement")

    assert not hypothesis.has_falsifiable_contract
    assert hypothesis.mechanism is None
    assert hypothesis.provenance_refs == []


def test_contract_requires_falsification_criterion():
    with pytest.raises(ValidationError):
        HypothesisContract(
            mechanism="mechanism",
            expected_direction=ExpectedDirection.NEGATIVE,
            horizon={"value": 1, "unit": "days"},
            falsification_criteria=[],
        )


def test_missing_contract_fields_remain_exploration_only():
    hypothesis = ResearchHypothesis(
        hypothesis_id="missing",
        statement="unverified claim",
        status="EXPLORATION_ONLY",
    )
    assert not hypothesis.has_falsifiable_contract
    assert hypothesis.status.value == "EXPLORATION_ONLY"


def test_invalid_direction_and_horizon_are_rejected():
    with pytest.raises(ValidationError):
        HypothesisContract(
            mechanism="mechanism",
            expected_direction="up",
            horizon={"value": 0, "unit": "days"},
            falsification_criteria=[
                {
                    "metric": "sharpe",
                    "operator": "<",
                    "threshold": 0,
                    "window": "holdout",
                }
            ],
        )


def test_graph_marks_legacy_packet_exploration_only_and_audits_reason():
    packet = ResearchPacketBuilder().build(
        [_artifact()], "legacy claim", auto_contract=False
    )
    state = initial_state()
    state["research_packet"] = packet.model_dump(mode="json")

    output = _hypothesis_agent(state)
    hypothesis = output["current_hypothesis"]
    events = output["audit_events"]
    event = events[-1]

    assert hypothesis["status"] == "EXPLORATION_ONLY"
    assert hypothesis["mechanism"] is None
    assert hypothesis["falsification_criteria"] == []
    assert event["payload"]["contract_complete"] is False
    assert event["payload"]["evidence_eligible"] is False
    assert event["payload"]["reason"] == "INCOMPLETE_FALSIFIABLE_CONTRACT"


def test_synthetic_fallback_never_upgrades_or_mixes_with_cited_evidence():
    packet = ResearchPacketBuilder().build(
        [_artifact(EvidenceQuality.SYNTHETIC_FALLBACK)], "explore", contract=_contract()
    )

    assert packet.evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK
    assert packet.claims[0].evidence_quality == EvidenceQuality.SYNTHETIC_FALLBACK
    assert not packet.sufficient_for_promotion


def test_future_dated_source_is_rejected_before_claim_assembly():
    artifact = _artifact().model_copy(
        update={"publication_date": datetime.now(timezone.utc).replace(year=2099)}
    )

    with pytest.raises(LeakagePolicyError, match="publication_date_after_retrieval"):
        ResearchPacketBuilder().build([artifact], "future")
