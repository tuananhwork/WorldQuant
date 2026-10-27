"""Qualification, feedback, and source-horizon integrity at public seams."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.application.hypothesis_planning import (
    build_evidence_dossier,
    normalize_hypothesis_formulation,
)
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.graph.nodes.evaluation_nodes_support import (
    build_evaluation_reflection_feedback,
)
from brain_research.llm_contracts.hypothesis import HypothesisFormulation
from brain_research.llm_contracts.synthesis.schemas import SynthesisReflection


def test_subuniverse_feedback_does_not_claim_concentration() -> None:
    feedback = build_evaluation_reflection_feedback(
        "rank(close)",
        metrics={"longCount": 1000, "shortCount": 1000},
        rejection_reasons=["LOW_SUB_UNIVERSE_SHARPE"],
    )
    assert "portfolio weight concentration" not in feedback
    assert "sub-universe" in feedback.lower()


def test_failed_fitness_is_not_qualification_or_hypothesis_validation() -> None:
    from brain_research.domain.models_research import ResearchHypothesis

    generator = MagicMock()
    generator.reflect.return_value = SynthesisReflection(
        conclusion="Observed candidate failed qualification.",
        confidence=0.3,
    )
    candidate = AlphaCandidate(
        candidate_id="promising",
        expression="rank(close)",
        fingerprint="promising",
        hypothesis_id="price",
    )
    experiment = CandidateExperiment(
        candidate=candidate,
        metrics={"sharpe": 1.4, "fitness": 0.8, "turnover": 0.05},
        evaluation=EvaluationDecision(
            candidate_id="promising",
            policy_version="test",
            passed=False,
            rejection_reasons=["LOW_FITNESS"],
        ),
    )
    FindingSynthesizer(generator=generator).synthesize(
        ResearchHypothesis(hypothesis_id="price", statement="Price persistence"),
        [experiment],
    )
    metrics = generator.reflect.call_args.kwargs["peak_metrics"]
    assert metrics["has_passed"] is False
    assert metrics["supporting_count"] == 0


def test_packet_horizon_without_payload_requires_change_justification() -> None:
    from brain_research.domain.models_research import Horizon, ResearchPacket

    packet = ResearchPacket(
        packet_id="source",
        horizon=Horizon(value=30, unit="days"),
        source_manifest=["synthetic://price"],
        claims=[
            {
                "claim_id": "price",
                "text": "Price persistence",
                "source_ids": ["source"],
                "as_of": datetime.now(timezone.utc),
                "leakage_checked": True,
            }
        ],
        hypothesis="Price persistence",
        created_at=datetime.now(timezone.utc),
    )
    dossier = build_evidence_dossier(packet)
    proposal = HypothesisFormulation(
        title="Price",
        statement="Price persistence",
        rationale="Delayed diffusion",
        holding_horizon_days=40,
    )
    with pytest.raises(ValueError, match="Horizon change requires"):
        normalize_hypothesis_formulation(proposal, dossier)


def test_horizon_change_cannot_reuse_stale_falsification_window() -> None:
    from brain_research.domain.models_research import (
        FalsificationCriterion,
        Horizon,
        ResearchPacket,
    )
    from brain_research.graph.nodes.hypothesis_formulation import (
        _build_hypothesis_from_formulation,
    )

    packet = ResearchPacket(
        packet_id="window",
        source_manifest=["synthetic://price"],
        claims=[
            {
                "claim_id": "price",
                "text": "Price persistence",
                "source_ids": ["source"],
                "as_of": datetime.now(timezone.utc),
                "leakage_checked": True,
            }
        ],
        hypothesis="Price persistence",
        created_at=datetime.now(timezone.utc),
        horizon=Horizon(value=30, unit="days"),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe", operator="<", threshold=1.0, window="30d"
            )
        ],
    )
    proposal = HypothesisFormulation(
        title="Price",
        statement="Price persistence",
        rationale="Delayed diffusion",
        holding_horizon_days=40,
        horizon_change_reason="Longer diffusion is proposed",
    )
    with pytest.raises(ValueError, match="falsification window"):
        _build_hypothesis_from_formulation(
            proposal, goal_id="goal", packet=packet, tags=[]
        )


@pytest.mark.parametrize(
    "conclusion",
    [
        "Performance is driven entirely by annual operating spread.",
        "Five out of six trials failed Fitness.",
        "Hypothesis validated despite missing measurements.",
    ],
)
def test_unverified_causal_or_quantitative_model_claims_are_not_admitted_to_memory(
    conclusion: str,
) -> None:
    from brain_research.domain.models_research import ResearchHypothesis

    generator = MagicMock()
    generator.reflect.return_value = SynthesisReflection(
        conclusion=conclusion, confidence=0.99
    )
    candidate = AlphaCandidate(
        candidate_id="observed",
        expression="rank(close)",
        hypothesis_id="price",
        fingerprint="observed",
    )
    experiment = CandidateExperiment(
        candidate=candidate,
        metrics={"sharpe": 0.02},
        evaluation=EvaluationDecision(
            candidate_id="observed",
            policy_version="test",
            passed=False,
            rejection_reasons=["LOW_FITNESS"],
        ),
    )
    finding = FindingSynthesizer(generator=generator).synthesize(
        ResearchHypothesis(hypothesis_id="price", statement="Price persistence"),
        [experiment],
    )
    assert finding is not None
    assert conclusion not in finding.conclusion
    assert "mechanism_unverified" in finding.tags
