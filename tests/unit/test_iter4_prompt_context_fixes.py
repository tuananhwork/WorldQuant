from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.application.generation import AlphaGenerator
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import CanonicalHypothesisCard, EvidenceQuality, ResearchHypothesis, ResearchPacket
from brain_research.domain.research import SourceArtifact
from unittest.mock import MagicMock
from datetime import datetime, timezone

def test_field_intent_mapper_filters_currency_and_code_fields():
    mapper = FieldIntentMapper(default_catalog(), mode="enforced")
    cands = mapper._candidates("analyst_estimates")
    names = [c[0].name for c in cands]
    assert not any(name.endswith("_currency") or name.endswith("_code") for name in names), "Currency/code fields must be excluded from proxy candidates"


def test_field_intent_mapper_resolves_target_price_and_disagreement():
    mapper = FieldIntentMapper(default_catalog(), mode="enforced")
    cands_tp = mapper._candidates("target_price")
    names_tp = [c[0].name for c in cands_tp]
    assert len(names_tp) > 0, "target_price should resolve to numeric proxy fields"
    assert any("target_price" in n or "estimate" in n or "revision" in n for n in names_tp)

    cands_dis = mapper._candidates("disagreement")
    names_dis = [c[0].name for c in cands_dis]
    assert len(names_dis) > 0, "disagreement should resolve to dispersion/stddev fields"


def test_generation_preserves_rich_prompt_fields_palette():
    catalog = default_catalog()
    mock_llm = MagicMock()
    generator = AlphaGenerator(client=mock_llm, catalog=catalog)

    art = SourceArtifact(
        source_id="art-1",
        uri="https://export.arxiv.org/abs/2301.00001",
        tier="academic-paper",
        retrieved_at=datetime.now(timezone.utc),
        content_type="application/atom+xml",
        sha256="0" * 64,
        byte_size=100,
        text="<feed>mock academic feed text</feed>",
        evidence_quality=EvidenceQuality.CITED,
    )

    from brain_research.application.research import ResearchPacketBuilder
    packet = ResearchPacketBuilder().build([art], "Target Price Revision Velocity")

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-400",
        packet_id=packet.packet_id,
        goal_id="goal-1",
        statement="Target price revision velocity predicts stock momentum",
        mechanism="Target price revision momentum",
        lineage_id="hyp-400",
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet, target_region="USA", target_universe="TOP3000")

    mock_batch = MagicMock()
    mock_batch.expressions = ["rank(returns)"]
    mock_llm.complete_json.return_value = mock_batch

    res = generator.generate(packet=packet, hypothesis_card=card, llm_client=mock_llm)
    call_args = mock_llm.complete_json.call_args
    assert call_args is not None
    user_prompt = call_args.kwargs.get("user", "")
    assert "Allowed fields:" in user_prompt
    # Check that allowed fields has more than 2 fields
    allowed_line = next(line for line in user_prompt.splitlines() if line.startswith("Allowed fields:"))
    field_count = len(allowed_line.split(","))
    assert field_count >= 5, f"Allowed fields should contain at least 5 fields, got {field_count}: {allowed_line}"
