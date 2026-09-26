"""Unit tests for Dynamic Reflection in Finding Synthesis."""

from __future__ import annotations

import json
from unittest.mock import MagicMock, Mock

import pytest

from brain_research.application.analysis import FindingSynthesizer, SynthesisReflection
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    Experiment,
    ExperimentType,
    ExternalOperationStatus,
    HypothesisStatus,
    ResearchHypothesis,
    SimulationResult,
)


@pytest.fixture
def hypothesis() -> ResearchHypothesis:
    return ResearchHypothesis(
        hypothesis_id="hyp-dynamic-001",
        statement="Short-term price momentum with industry neutralization produces positive alpha",
        rationale="Overreaction in small-cap stocks gets corrected within 5 trading days",
        status=HypothesisStatus.ACTIVE,
    )


@pytest.fixture
def high_turnover_experiments(hypothesis: ResearchHypothesis) -> list[Experiment]:
    exp1 = Experiment(
        candidate=AlphaCandidate(
            candidate_id="cand-001",
            expression="ts_rank(volume, 5)",
            fingerprint="fp-001",
        ),
        simulation=SimulationResult(
            operation_key="op-001",
            candidate_id="cand-001",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.45, "turnover": 0.85, "fitness": 0.90},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-001",
            policy_version="pol-1",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER"],
        ),
        hypothesis_id=hypothesis.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )
    exp2 = Experiment(
        candidate=AlphaCandidate(
            candidate_id="cand-002",
            expression="ts_delta(close, 3)",
            fingerprint="fp-002",
        ),
        simulation=SimulationResult(
            operation_key="op-002",
            candidate_id="cand-002",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.75, "turnover": 0.90, "fitness": 0.50},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-002",
            policy_version="pol-1",
            passed=False,
            rejection_reasons=["HIGH_TURNOVER", "LOW_SHARPE"],
        ),
        hypothesis_id=hypothesis.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )
    return [exp1, exp2]


@pytest.fixture
def passed_experiments(hypothesis: ResearchHypothesis) -> list[Experiment]:
    exp = Experiment(
        candidate=AlphaCandidate(
            candidate_id="cand-pass-001",
            expression="ts_decay_linear(rank(close - open), 10)",
            fingerprint="fp-pass-001",
        ),
        simulation=SimulationResult(
            operation_key="op-pass-001",
            candidate_id="cand-pass-001",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.65, "turnover": 0.35, "fitness": 1.40},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-pass-001",
            policy_version="pol-1",
            passed=True,
            rejection_reasons=[],
        ),
        hypothesis_id=hypothesis.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )
    return [exp]


def test_default_behavior_without_generator(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement a: Default behavior without generator matches deterministic heuristic output."""
    # Synthesizer with generator=None (explicit) and default (implicit)
    synthesizer_implicit = FindingSynthesizer()
    synthesizer_explicit = FindingSynthesizer(generator=None)

    finding_implicit = synthesizer_implicit.synthesize(
        hypothesis, high_turnover_experiments
    )
    finding_explicit = synthesizer_explicit.synthesize(
        hypothesis, high_turnover_experiments
    )

    assert finding_implicit is not None
    assert finding_explicit is not None

    # Both must match completely
    assert finding_implicit.finding_id == finding_explicit.finding_id
    assert finding_implicit.conclusion == finding_explicit.conclusion
    assert finding_implicit.confidence == finding_explicit.confidence
    assert finding_implicit.evidence_summary == finding_explicit.evidence_summary
    assert finding_implicit.tags == finding_explicit.tags
    assert (
        finding_implicit.recommended_next_actions
        == finding_explicit.recommended_next_actions
    )
    assert (
        finding_implicit.supporting_experiments
        == finding_explicit.supporting_experiments
    )
    assert (
        finding_implicit.contradicting_experiments
        == finding_explicit.contradicting_experiments
    )

    # Verify heuristic rules for high turnover
    assert "turnover_constrained" in finding_implicit.tags
    assert "turnover" in finding_implicit.conclusion.lower()
    assert finding_implicit.confidence == 0.75
    assert any("HIGH_TURNOVER" in f for f in finding_implicit.failure_patterns)


def test_no_experiments_returns_none(hypothesis: ResearchHypothesis) -> None:
    """Empty experiment list returns None regardless of generator."""
    synthesizer_none = FindingSynthesizer()
    mock_gen = MagicMock()
    synthesizer_gen = FindingSynthesizer(generator=mock_gen)

    assert synthesizer_none.synthesize(hypothesis, []) is None
    assert synthesizer_gen.synthesize(hypothesis, []) is None
    mock_gen.reflect.assert_not_called()


def test_mocked_llm_reflection_with_model(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement b: When generator is provided and returns a valid reflection model,

    ResearchFinding contains the dynamic insight.
    """
    mock_generator = MagicMock()
    mock_reflection = SynthesisReflection(
        conclusion="Dynamic insight: Short-term signals suffer from microstructure noise in small caps.",
        confidence=0.89,
        evidence_summary="Analysis across 2 formulations revealed high bid-ask bounce penalty.",
        tags=["microstructure_noise", "liquidity_regime", "dynamic_reflection"],
        next_actions=[
            "Switch universe to large-cap (TOP500) to alleviate turnover friction",
            "Introduce volume-weighted entry filter",
        ],
    )
    mock_generator.reflect.return_value = mock_reflection

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    assert finding.conclusion == mock_reflection.conclusion
    assert finding.confidence == 0.89
    assert finding.evidence_summary == mock_reflection.evidence_summary
    assert finding.tags == mock_reflection.tags
    assert finding.recommended_next_actions == mock_reflection.next_actions
    assert finding.hypothesis_id == hypothesis.hypothesis_id
    # Underlying experiment attribution remains accurate
    assert len(finding.failure_patterns) >= 1


def test_mocked_llm_reflection_with_dict(
    hypothesis: ResearchHypothesis,
    passed_experiments: list[Experiment],
) -> None:
    """Requirement b: Generator returning dict with dynamic reflection data."""
    mock_generator = MagicMock()
    mock_generator.reflect.return_value = {
        "conclusion": "Dynamic validation: Decay window of 10 days perfectly captures weekly reversal cycles.",
        "confidence": 0.92,
        "evidence_summary": "1 experiment passed with outstanding Sharpe 1.65 and Turnover 0.35.",
        "tags": ["validated_hypothesis", "weekly_reversal", "low_turnover"],
        "recommended_next_actions": [
            "Proceed to sub-universe robustness sweep across EUR/ASIA regions"
        ],
    }

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, passed_experiments)

    assert finding is not None
    assert "weekly reversal cycles" in finding.conclusion
    assert finding.confidence == 0.92
    assert "weekly_reversal" in finding.tags
    assert finding.recommended_next_actions == [
        "Proceed to sub-universe robustness sweep across EUR/ASIA regions"
    ]


def test_mocked_llm_reflection_with_complete_json(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement b: Generator using complete_json interface (e.g. OpenAICompatibleClient)."""
    mock_client = MagicMock()
    mock_client.complete_json.return_value = SynthesisReflection(
        conclusion="Dynamic reflection from client: Volume spikes decay rapidly.",
        confidence=0.82,
        evidence_summary="Observed 2 experiments with turnover > 0.80.",
        tags=["volume_spike_decay", "high_friction"],
        next_actions=["Apply ts_rank with 20-day window"],
    )

    synthesizer = FindingSynthesizer(generator=mock_client)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    assert "Volume spikes decay rapidly" in finding.conclusion
    assert finding.confidence == 0.82
    assert "volume_spike_decay" in finding.tags
    assert finding.recommended_next_actions == ["Apply ts_rank with 20-day window"]
    mock_client.complete_json.assert_called_once()


def test_mocked_llm_reflection_with_json_string(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement b: Generator returning JSON string (including markdown fences)."""
    raw_payload = {
        "conclusion": "Dynamic reflection from JSON: Alpha capacity is severely constrained by trading cost.",
        "confidence": 0.85,
        "evidence_summary": "Turnover exceeded limits in all experiments.",
        "tags": ["capacity_constrained"],
        "next_actions": ["Test portfolio optimization with transaction cost penalty"],
    }
    markdown_json = f"```json\n{json.dumps(raw_payload)}\n```"

    mock_generator = Mock(return_value=markdown_json)
    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    assert "Alpha capacity is severely constrained" in finding.conclusion
    assert finding.confidence == 0.85
    assert "capacity_constrained" in finding.tags


def test_fallback_on_llm_timeout(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement c: When generator raises TimeoutError, it falls back seamlessly to deterministic heuristics."""
    mock_generator = MagicMock()
    mock_generator.reflect.side_effect = TimeoutError(
        "Provider request timed out after 30s"
    )

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    # Must not raise an error
    assert finding is not None
    # Must match deterministic heuristic output
    expected = FindingSynthesizer(generator=None).synthesize(
        hypothesis, high_turnover_experiments
    )
    assert expected is not None
    assert finding.conclusion == expected.conclusion
    assert finding.confidence == expected.confidence
    assert finding.tags == expected.tags
    assert finding.recommended_next_actions == expected.recommended_next_actions


def test_fallback_on_llm_schema_error(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement c: When generator raises schema/validation error, falls back to deterministic heuristics."""
    mock_generator = MagicMock()
    mock_generator.reflect.side_effect = ValueError(
        "Malformed schema: missing required fields"
    )

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    expected = FindingSynthesizer(generator=None).synthesize(
        hypothesis, high_turnover_experiments
    )
    assert expected is not None
    assert finding.conclusion == expected.conclusion
    assert finding.confidence == expected.confidence
    assert finding.tags == expected.tags


def test_fallback_on_llm_network_exception(
    hypothesis: ResearchHypothesis,
    passed_experiments: list[Experiment],
) -> None:
    """Requirement c: When generator raises generic network/runtime exception, falls back to deterministic heuristics."""
    mock_generator = MagicMock()
    mock_generator.reflect.side_effect = ConnectionError(
        "Failed to connect to LLM proxy at http://127.0.0.1:8000"
    )

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, passed_experiments)

    assert finding is not None
    expected = FindingSynthesizer(generator=None).synthesize(
        hypothesis, passed_experiments
    )
    assert expected is not None
    assert finding.conclusion == expected.conclusion
    assert "validated_hypothesis" in finding.tags
    assert finding.confidence == expected.confidence


def test_fallback_on_unconfigured_mock(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Requirement c: When generator is an unconfigured mock returning recursive mocks,

    it detects invalid mock output and falls back to deterministic heuristics.
    """
    mock_generator = (
        MagicMock()
    )  # neither return_value nor reflect specifically configured

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    expected = FindingSynthesizer(generator=None).synthesize(
        hypothesis, high_turnover_experiments
    )
    assert expected is not None
    assert finding.conclusion == expected.conclusion
    assert finding.confidence == expected.confidence


def test_mocked_llm_reflection_with_alpha_generator_instance(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """AlphaGenerator instance delegates dynamic reflection to its client.complete_json."""
    mock_client = MagicMock()
    mock_reflection = SynthesisReflection(
        conclusion="Dynamic insight from AlphaGenerator: High turnover requires longer decay window.",
        confidence=0.88,
        evidence_summary="Sub-component ts_rank(volume, 5) generates 85% turnover.",
        tags=["alpha_generator_reflection", "turnover_smoothing"],
        next_actions=["Apply ts_decay_linear with window 10"],
    )
    mock_client.complete_json.return_value = mock_reflection

    generator = AlphaGenerator(client=mock_client, catalog=default_catalog())
    synthesizer = FindingSynthesizer(generator=generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    assert finding.conclusion == mock_reflection.conclusion
    assert finding.confidence == 0.88
    assert finding.evidence_summary == mock_reflection.evidence_summary
    assert finding.tags == mock_reflection.tags
    assert finding.recommended_next_actions == mock_reflection.next_actions
    mock_client.complete_json.assert_called_once()


def test_mocked_llm_reflection_with_mock_generator_having_client(
    hypothesis: ResearchHypothesis,
    high_turnover_experiments: list[Experiment],
) -> None:
    """Mock generator with a client attribute delegates to client.complete_json."""
    mock_generator = MagicMock()
    mock_generator.client.complete_json.return_value = SynthesisReflection(
        conclusion="Reflection via mock.client.complete_json.",
        confidence=0.84,
        evidence_summary="Summary.",
        tags=["client_reflection"],
        next_actions=["Action 1"],
    )

    synthesizer = FindingSynthesizer(generator=mock_generator)
    finding = synthesizer.synthesize(hypothesis, high_turnover_experiments)

    assert finding is not None
    assert finding.conclusion == "Reflection via mock.client.complete_json."
    assert finding.confidence == 0.84
    mock_generator.client.complete_json.assert_called_once()
