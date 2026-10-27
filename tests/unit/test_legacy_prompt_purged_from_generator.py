"""Tests verifying legacy prompt overrides are purged from generator (ADR-208)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation.generator import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.generation.schemas import (
    GeneratedAlphaBatch,
    GeneratedCandidate,
)


def test_generator_does_not_override_with_legacy_multiplication_prompt() -> None:
    """Verify generator passes system_prompt=None so AlphaGenerationTask uses GENERATION_SYSTEM_PROMPT."""
    catalog = default_catalog()
    mock_client = MagicMock()
    mock_client.current_model_name = "gemini-3.8-flash-high"
    mock_client.last_usage = {"prompt_tokens": 100.0, "completion_tokens": 50.0}

    captured_inputs = []

    def mock_complete_json(*args, **kwargs):
        captured_inputs.append(kwargs)
        return GeneratedAlphaBatch(
            hypothesis="Test hypothesis",
            candidates=[
                GeneratedCandidate(
                    expression="group_neutralize(rank(close), subindustry)"
                )
            ],
        )

    mock_client.complete_json = mock_complete_json
    generator = AlphaGenerator(client=mock_client, catalog=catalog)

    packet = ResearchPacket(
        packet_id="pkt-prompt-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="test claim",
                source_ids=["src1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Test hypothesis on price return.",
        mechanism="Test economic mechanism.",
        created_at=datetime.now(timezone.utc),
    )

    generator.generate(packet=packet)

    assert len(captured_inputs) >= 1
    system_prompt = captured_inputs[0].get("system", "")

    # Must NOT contain the legacy prescriptive prompt telling LLM to avoid addition and use multiplicative interaction
    assert "avoid unweighted add" not in system_prompt.lower()
    assert "add(rank_a, rank_b)" not in system_prompt
    assert "multiply(group_rank, group_rank)" not in system_prompt
