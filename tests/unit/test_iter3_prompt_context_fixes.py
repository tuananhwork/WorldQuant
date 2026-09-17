from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.generation import AlphaGenerator
from brain_research.application.thematic_research import (
    _is_single_stock_equity_relevant,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    EvidenceQuality,
    ResearchHypothesis,
)
from brain_research.domain.research import SourceArtifact


def test_non_alpha_paper_filtered():
    paper_osha = {"title": "OSHA Inspections and Workplace Injury Rates", "summary": "Study of OSHA safety enforcement."}
    assert not _is_single_stock_equity_relevant(paper_osha), "OSHA paper should be filtered out"

    paper_quant = {"title": "Earnings Surprise Momentum", "summary": "Post-earnings announcement drift in equities."}
    assert _is_single_stock_equity_relevant(paper_quant), "Quantitative earnings paper should be kept"


def test_allowed_context_fields_includes_subindustry():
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
    packet = ResearchPacketBuilder().build([art], "Analyst sentiment momentum")

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-300",
        packet_id=packet.packet_id,
        goal_id="goal-1",
        statement="Analyst revisions drive returns",
        mechanism="Analyst momentum",
        lineage_id="hyp-300",
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp, packet=packet, target_region="USA", target_universe="TOP3000")

    mock_batch = MagicMock()
    mock_batch.expressions = ["group_neutralize(returns, subindustry)"]
    mock_llm.complete_json.return_value = mock_batch

    policy = EvaluationPolicy(version="v1", min_sharpe=1.25, min_fitness=1.0, max_turnover=0.7)

    res = generator.generate(packet=packet, hypothesis_card=card, llm_client=mock_llm, policy=policy)
    assert len(res.candidates) > 0, "Candidate with group_neutralize(returns, subindustry) should be allowed"
    assert res.candidates[0].expression in ["group_neutralize(returns, subindustry)", "group_neutralize(returns,subindustry)"]
