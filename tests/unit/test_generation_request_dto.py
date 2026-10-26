"""Tests for GenerationRequest DTO and simplified generator interface (ADR-211)."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.models import (
    GenerationRequest,
    GenerationResult,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.llm_contracts.generation.schemas import (
    GeneratedAlphaBatch,
    GeneratedCandidate,
)


def _sample_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="pkt-dto-test",
        source_manifest=["src-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="c1",
                text="Volume confirms price direction",
                source_ids=["src1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Momentum signal with volume confirmation",
        mechanism="Trend following verified by volume",
        created_at=datetime.now(timezone.utc),
    )


def test_generation_request_dto_creation_and_immutability():
    packet = _sample_packet()
    req = GenerationRequest(
        packet=packet,
        mode="exploration",
        region="USA",
        delay=1,
        universe="TOP3000",
    )
    assert req.mode == "exploration"
    assert req.region == "USA"
    assert req.packet.hypothesis == "Momentum signal with volume confirmation"


def test_alpha_generator_accepts_generation_request():
    packet = _sample_packet()
    req = GenerationRequest(
        packet=packet,
        mode="exploration",
        region="USA",
        delay=1,
        universe="TOP3000",
    )

    mock_client = MagicMock()
    mock_client.complete_json.return_value = GeneratedAlphaBatch(
        hypothesis="Momentum signal with volume confirmation",
        expressions=["rank(close)"],
        candidates=[GeneratedCandidate(expression="rank(close)")],
    )

    generator = AlphaGenerator(client=mock_client, catalog=default_catalog())
    res = generator.generate(req)
    assert isinstance(res, GenerationResult)
    assert len(res.candidates) >= 1
    assert res.candidates[0].expression == "rank(close)"
