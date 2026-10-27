"""Task-specific tests for research evidence provenance and safety gates."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from brain_research.agents.research_agent import ResearchAgent
from brain_research.application.promotion import PromotionService
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    CandidateStatus,
    EvidenceProvenance,
    ExecutionMode,
    ExternalOperationStatus,
    FitnessMode,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import EvidenceQuality, ResearchPacket
from brain_research.domain.promotion import AlphaPromotionPolicy, PromotionStage
from brain_research.domain.research import SourceArtifact
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.decision_promotion import _submit_preflight_full
from brain_research.graph.nodes.research_nodes import _research_agent


class _FailingCollector:
    def fetch(self, _spec):
        raise RuntimeError("network unavailable")


def _fallback_packet() -> ResearchPacket:
    agent = ResearchAgent(Settings(), {"example.org"})
    agent.collector = _FailingCollector()
    return agent.build_packet(
        ["https://example.org/paper"], hypothesis="explore reversal"
    )


def _passed_evaluation() -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id="candidate-1",
        policy_version="policy-1",
        passed=True,
        status=CandidateStatus.EVALUATED,
        scorecard={"sharpe": 2.0, "fitness": 1.0, "turnover": 0.1},
        provenance=EvidenceProvenance.AUTHORITATIVE,
        metrics_source="worldquant_api",
        fitness_mode=FitnessMode.EMPIRICAL,
        train_dataset_id="train-1",
        test_dataset_id="test-1",
    )


def test_fallback_is_typed_non_promotable_but_exploration_continues() -> None:
    packet = _fallback_packet()
    assert packet.evidence_quality is EvidenceQuality.SYNTHETIC_FALLBACK
    assert packet.sufficient_for_promotion is False
    assert packet.fallback_reason

    explored = _research_agent(None, packet)(
        initial_state(run_id="run-explore", workflow_mode="autonomous")
    )
    assert explored["research_packet"]["evidence_quality"] == "synthetic_fallback"
    # The research node accepts fallback for exploration; it does not emit a block.
    assert explored["research_packet"]["fallback_reason"]


def test_fallback_is_rejected_by_promotion_with_auditable_reason() -> None:
    decision = PromotionService().certify_candidate(
        candidate=AlphaCandidate(
            candidate_id="candidate-1", expression="rank(close)", fingerprint="fp-1"
        ),
        evaluation=_passed_evaluation(),
        research_packet=_fallback_packet(),
    )
    assert decision.stage is PromotionStage.REJECTED
    assert decision.promoted is False
    assert (
        "INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK"
        in decision.rejection_reasons
    )


def test_fallback_is_blocked_at_submit_preflight_and_audit_has_no_secrets() -> None:
    packet = _fallback_packet()
    state = initial_state(
        run_id="run-submit",
        workflow_mode="autonomous",
        policy={
            "version": "policy-1",
            "autonomous_submit_enabled": True,
            "submit_contract_verified": True,
            "browser_automation_enabled": True,
        },
    )
    state.update(
        {
            "research_packet": packet.model_dump(mode="json"),
            "evaluation": _passed_evaluation().model_dump(mode="json"),
            "simulation": SimulationResult(
                operation_key="sim-1",
                candidate_id="candidate-fixture",
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.SIMULATED,
                metrics={"sharpe": 2.0},
                evidence_refs=["artifact://simulation/1"],
            ).model_dump(mode="json"),
        }
    )
    result = _submit_preflight_full(state)
    assert result["status"] == "BLOCKED"
    event = result["audit_events"][-1]
    assert event["event_type"] == "SUBMISSION_BLOCKED"
    assert (
        event["payload"]["reason"]
        == "INSUFFICIENT_RESEARCH_EVIDENCE:SYNTHETIC_FALLBACK"
    )
    assert event["payload"]["evidence_quality"] == "synthetic_fallback"
    assert "password" not in str(event).lower()
    assert "token" not in str(event).lower()
    assert "cookie" not in str(event).lower()


def test_fallback_cannot_claim_publication_or_fake_as_of() -> None:
    packet = _fallback_packet()
    claim = packet.claims[0]
    assert claim.evidence_quality is EvidenceQuality.SYNTHETIC_FALLBACK
    assert claim.published_at is None
    assert claim.as_of.tzinfo is not None
    assert (
        claim.as_of == claim.published_at
        if claim.published_at is not None
        else claim.as_of
    )
    assert packet.source_manifest == [packet.source_manifest[0]]
    assert packet.artifact_refs == []
    assert "synthetic://" not in packet.source_manifest[0]


def test_real_source_provenance_remains_cited_and_unknown_legacy_is_explorable() -> (
    None
):
    retrieved = datetime(2024, 1, 2, tzinfo=timezone.utc)
    artifact = SourceArtifact(
        source_id="paper-1",
        uri="https://example.org/paper",
        tier="academic-paper",
        retrieved_at=retrieved,
        content_type="text/plain",
        sha256="a" * 64,
        byte_size=12,
        publication_date=datetime(2023, 12, 1, tzinfo=timezone.utc),
        text="documented market finding",
        evidence_quality=EvidenceQuality.CITED,
    )
    from brain_research.application.research import ResearchPacketBuilder

    packet = ResearchPacketBuilder().build([artifact], "test")
    assert packet.evidence_quality is EvidenceQuality.CITED
    assert packet.claims[0].evidence_quality is EvidenceQuality.CITED
    assert packet.claims[0].published_at == artifact.publication_date

    legacy = packet.model_copy(update={"evidence_quality": EvidenceQuality.UNKNOWN})
    assert legacy.sufficient_for_promotion is True


def test_promotion_rejects_missing_or_derived_holdout_even_with_passing_metrics() -> (
    None
):
    candidate = AlphaCandidate(
        candidate_id="candidate-1", expression="rank(close)", fingerprint="fp-1"
    )
    decision = PromotionService().certify_candidate(
        candidate=candidate, evaluation=_passed_evaluation()
    )
    assert decision.promoted is False
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in decision.rejection_reasons


def _strict_promotion_evaluation(**updates: object) -> EvaluationDecision:
    base = _passed_evaluation().model_copy(
        update={
            "metric_sets": {
                "train": {"sharpe": 2.0, "fitness": 1.0},
                "test": {"sharpe": 1.5, "fitness": 0.8},
            },
            "metrics_source": "worldquant_api",
            "provenance": EvidenceProvenance.AUTHORITATIVE,
            "fitness_mode": FitnessMode.EMPIRICAL,
            "train_dataset_id": "train-1",
            "test_dataset_id": "test-1",
            **updates,
        }
    )
    return base


def _promotion_without_optional_gates(evaluation: EvaluationDecision):
    return PromotionService(
        AlphaPromotionPolicy(require_robustness=False, require_portfolio_novelty=False)
    ).certify_candidate(
        candidate=AlphaCandidate(
            candidate_id="candidate-1", expression="rank(close)", fingerprint="fp-1"
        ),
        evaluation=evaluation,
    )


@pytest.mark.parametrize(
    "updates",
    [
        {"metric_sets": {}},
        {"train_dataset_id": None},
        {"test_dataset_id": None},
        {"train_dataset_id": "same", "test_dataset_id": "same"},
        {"metrics_source": "local_proxy"},
        {"fitness_mode": FitnessMode.STRUCTURAL_PROXY},
    ],
)
def test_strict_promotion_rejects_incomplete_or_non_authoritative_evidence(
    updates: dict[str, object],
) -> None:
    decision = _promotion_without_optional_gates(
        _strict_promotion_evaluation(**updates)
    )
    assert decision.promoted is False
    assert decision.stage is PromotionStage.REJECTED
    assert "MISSING_AUTHORITATIVE_DISTINCT_HOLDOUT" in decision.rejection_reasons


def test_strict_promotion_accepts_authoritative_empirical_distinct_holdout() -> None:
    decision = _promotion_without_optional_gates(_strict_promotion_evaluation())
    assert decision.promoted is True
    assert decision.stage is PromotionStage.PROMOTED


def test_structural_proxy_cannot_be_simulation_evidence() -> None:
    with pytest.raises(ValidationError, match="STRUCTURAL_PROXY"):
        SimulationResult(
            operation_key="proxy-op",
            candidate_id="candidate-1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            provenance=EvidenceProvenance.STRUCTURAL_PROXY,
            fitness_mode=FitnessMode.STRUCTURAL_PROXY,
            metrics={"fitness": 0.9},
        )
