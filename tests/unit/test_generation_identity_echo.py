"""A garbled identity echo from the LLM must not discard a valid batch."""

from unittest.mock import MagicMock

from brain_research.application.generation.generator import AlphaGenerator
from brain_research.application.generation.models import GeneratedAlphaBatch
from brain_research.domain.alpha import default_catalog
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate

FIELDS = ["returns", "volume", "open", "close"]


def _packet() -> MagicMock:
    packet = MagicMock()
    packet.hypothesis = "Test alpha hypothesis"
    packet.claims = []
    packet.source_manifest = None
    packet.formula_patterns = []
    packet.mechanism = ""
    packet.conditioning = []
    packet.target_field_keywords = []
    packet.target_categories = []
    packet.target_horizon_days = None
    packet.packet_id = "pkt-echo"
    packet.hypothesis_id = "hyp-echo"
    packet.lineage_id = "lineage-echo"
    return packet


def _generate(batch: GeneratedAlphaBatch):
    client = MagicMock()
    client.complete_json.return_value = batch
    generator = AlphaGenerator(client=client, catalog=default_catalog())
    return generator.generate(
        packet=_packet(),
        select_prompt_fields_fn=lambda *args, **kwargs: list(FIELDS),
    )


def test_mismatched_identity_echo_keeps_valid_candidates() -> None:
    result = _generate(
        GeneratedAlphaBatch(
            hypothesis="Test alpha hypothesis",
            candidates=[GeneratedCandidate(expression="rank(returns)")],
            lineage_id="lineage-garbled",
            hypothesis_id="hyp-garbled",
        )
    )

    assert len(result.candidates) == 1


def test_exact_identity_echo_keeps_valid_candidates() -> None:
    result = _generate(
        GeneratedAlphaBatch(
            hypothesis="Test alpha hypothesis",
            candidates=[GeneratedCandidate(expression="rank(returns)")],
            lineage_id="lineage-echo",
            hypothesis_id="hyp-echo",
        )
    )

    assert len(result.candidates) == 1
