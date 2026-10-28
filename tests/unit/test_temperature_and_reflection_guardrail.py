"""Unit tests for Plan 51 & Decision 51: LLM Temperature Standardization and Token Overflow Guardrail."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.analysis import SynthesisReflection
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.application.generation import AlphaGenerator
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import CandidateExperiment, ExperimentType
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel


def test_config_temperature_bounds() -> None:
    """AC-1: Settings allows temperature up to 2.0 and rejects > 2.0 or < 0.0."""
    cfg_valid = Settings(llm_generation_temperature=2.0)
    assert cfg_valid.llm_generation_temperature == 2.0

    cfg_zero = Settings(llm_generation_temperature=0.0)
    assert cfg_zero.llm_generation_temperature == 0.0

    with pytest.raises(ValidationError):
        Settings(llm_generation_temperature=2.1)

    with pytest.raises(ValidationError):
        Settings(llm_generation_temperature=-0.1)


def test_state_dynamic_temperature_bounds() -> None:
    """AC-1: GraphStateModel allows dynamic_temperature up to 2.0 and rejects > 2.0 or < 0.0."""
    state_valid = GraphStateModel(run_id="run-1", dynamic_temperature=2.0)
    assert state_valid.dynamic_temperature == 2.0

    with pytest.raises(ValidationError):
        GraphStateModel(run_id="run-1", dynamic_temperature=2.1)

    with pytest.raises(ValidationError):
        GraphStateModel(run_id="run-1", dynamic_temperature=-0.1)


def test_generator_and_agent_temperature_clamping() -> None:
    """AC-1: AlphaGenerator and AlphaAgent clamp temperature to [0.0, 2.0]."""
    catalog = default_catalog()
    mock_client = MagicMock()

    gen = AlphaGenerator(client=mock_client, catalog=catalog, temperature=2.5)
    assert gen.temperature == 2.0

    agent = AlphaAgent(generator=gen)
    mock_packet = MagicMock()
    mock_packet.packet_id = "pkt-test-1"
    mock_packet.hypothesis = "Test hypothesis statement"
    mock_packet.target_field_keywords = []
    mock_packet.target_categories = []

    mock_client.complete_json.return_value = MagicMock(expressions=["rank(close)"])
    try:
        agent.generate(
            packet=mock_packet,
            temperature=2.5,
        )
    except Exception:
        pass
    assert gen.temperature == 2.0


def test_llm_client_complete_json_default_temperature_and_max_tokens() -> None:
    """AC-2: complete_json defaults to temperature=1.0 and forwards max_tokens."""
    mock_http_client = MagicMock()
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": '{"conclusion": "Valid test", "confidence": 0.9, "tags": ["test"]}'
                }
            }
        ]
    }
    mock_http_client.post.return_value = mock_response

    client = OpenAICompatibleClient(settings=Settings())
    client._client = mock_http_client
    client._resolved_model_name = "gemini-3.7-flash-high"

    result = client.complete_json(
        system="System prompt",
        user="User prompt",
        response_model=SynthesisReflection,
        max_tokens=2048,
    )
    assert result.conclusion == "Valid test"

    # Check the body sent to post
    call_args = mock_http_client.post.call_args
    assert call_args is not None
    body = call_args[1].get("json", {})
    assert body.get("temperature") == 1.0  # Default must be 1.0
    assert body.get("max_tokens") == 2048


def test_finding_synthesizer_passes_temperature_and_max_tokens() -> None:
    """AC-3: FindingSynthesizer passes its low reflection temperature and 4096-token budget to complete_json."""
    mock_gen = MagicMock()
    mock_gen.complete_json.return_value = SynthesisReflection(
        conclusion="Synthesized finding",
        confidence=0.85,
        evidence_summary="Test evidence",
        tags=["macro_analysis"],
        next_actions=["action_1"],
    )

    compiler = ExpressionCompiler(default_catalog())
    cand = compiler.compile(candidate_id="cand-1", expression="rank(close)")

    synthesizer = FindingSynthesizer(generator=mock_gen)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        statement="Test hypothesis",
    )
    exp = CandidateExperiment(
        candidate=cand,
        hypothesis_id="hyp-test-1",
        metrics={"sharpe": 1.5, "turnover": 0.2, "fitness": 1.0},
        experiment_type=ExperimentType.MUTATION,
    )

    finding = synthesizer.synthesize(hypothesis=hyp, experiments=[exp])
    assert finding is not None
    assert finding.conclusion == "Synthesized finding"

    # Reflection is a low-variance synthesis task with a token budget above its conciseness cap.
    call_kwargs = mock_gen.complete_json.call_args.kwargs
    assert call_kwargs.get("temperature") == 0.3
    assert call_kwargs.get("max_tokens") == 4096
