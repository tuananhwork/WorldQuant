from datetime import datetime, timezone

from brain_research.application.research import (
    ResearchPacketBuilder,
    _clean_paper_abstract_to_mechanism,
)
from brain_research.domain.research import SourceArtifact


def test_clean_paper_abstract_to_mechanism_strips_paper_params():
    raw_abstract = (
        "Large Language Model-Driven Small-Capitalization Trading: Integrating Financial News Sentiment, "
        "Macroeconomic Indicators, and Technical Signals: Large language models can extract richer signals "
        "from financial news than fixed sentiment lexicons. We study an uncertainty-aware construction that "
        "feeds model-predicted risk into portfolio allocators using GPT-4o mini, Student-t target, a 40-day "
        "holding period, achieving Sharpe 2.33 at 100 bps on Russell 2000."
    )
    cleaned = _clean_paper_abstract_to_mechanism(raw_abstract)
    assert "Student-t" not in cleaned
    assert "GPT-4o" not in cleaned
    assert "Sharpe 2.33" not in cleaned
    assert "40-day" not in cleaned
    assert "Russell 2000" not in cleaned
    assert len(cleaned) <= 350

def test_research_packet_builder_cleans_ingested_abstract():
    artifact = SourceArtifact(
        source_id="src-1",
        tier="academic-paper",
        uri="https://arxiv.org/abs/2401.00001",
        publication_date=datetime(2025, 1, 1, tzinfo=timezone.utc),
        text=(
            "<feed><entry><title>LLM Trading Study</title><summary>"
            "Large language models extract richer signals from financial news. We study an uncertainty-aware "
            "construction using GPT-4o mini, Student-t target, a 40-day holding period, achieving Sharpe 2.33 on Russell 2000."
            "</summary></entry></feed>"
        ),
        sha256="1234567890abcdef1234567890abcdef1234567890abcdef1234567890abcdef",
        retrieved_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
        content_type="application/xml",
        byte_size=200,
    )
    packet = ResearchPacketBuilder().build([artifact], hypothesis="LLM Trading Study")
    assert "Student-t" not in packet.hypothesis
    assert "GPT-4o" not in packet.hypothesis
    assert "Sharpe 2.33" not in packet.hypothesis
