"""Unit tests for thematic research providers (arXiv, FRED, SEC)."""

from __future__ import annotations

import json
from datetime import datetime, timezone

from brain_research.application.research import ResearchPacketBuilder
from brain_research.application.research_packet_build import _research_excerpt
from brain_research.application.sources import (
    build_research_sources,
    extract_thematic_evidence,
)
from brain_research.application.sources_evidence import extract_economic_hypothesis
from brain_research.application.sources_parsers import (
    parse_arxiv_atom,
    parse_fred_csv,
    parse_sec_facts,
)
from brain_research.domain.models_research import ExpectedDirection, HorizonUnit
from brain_research.domain.research import EvidenceQuality, SourceArtifact

SAMPLE_ARXIV_XML = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <title>ArXiv Query</title>
  <entry>
    <id>http://arxiv.org/abs/2308.11294v1</id>
    <published>2023-08-22T09:15:43Z</published>
    <updated>2023-08-22T09:15:43Z</updated>
    <title>Network Momentum across Asset Classes</title>
    <summary>We investigate the concept of network momentum, a novel trading signal derived from momentum spillover across assets. We define the signal as ts_decay_linear(returns, 10) across supplier-customer relationships.</summary>
    <category term="q-fin.PM" scheme="http://arxiv.org/schemas/atom"/>
    <category term="cs.LG" scheme="http://arxiv.org/schemas/atom"/>
  </entry>
</feed>
"""

SAMPLE_FRED_CSV = """observation_date,T10Y2Y
2026-09-01,0.40
2026-09-02,0.40
2026-09-03,0.43
2026-09-04,0.41
"""

SAMPLE_SEC_JSON = json.dumps(
    {
        "cik": 320193,
        "entityName": "Apple Inc.",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "end": "2024-09-28",
                                "val": 391035000000,
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                            }
                        ]
                    }
                },
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {
                                "end": "2024-09-28",
                                "val": 93736000000,
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2024-11-01",
                            }
                        ]
                    }
                },
            }
        },
    }
)


def test_build_thematic_sources_momentum():
    hosts = ["export.arxiv.org", "fred.stlouisfed.org", "data.sec.gov"]
    sources = build_research_sources(topic="momentum", allowed_hosts=hosts)
    assert len(sources) >= 1
    assert any("export.arxiv.org" in s and "momentum" in s for s in sources)
    assert any("fred.stlouisfed.org" in s for s in sources)


def test_build_thematic_sources_valuation():
    hosts = ["export.arxiv.org", "fred.stlouisfed.org", "data.sec.gov"]
    sources = build_research_sources(topic="valuation", allowed_hosts=hosts)
    assert any("export.arxiv.org" in s and "valuation" in s for s in sources)
    assert any("fred.stlouisfed.org" in s for s in sources)


def test_parse_arxiv_atom():
    papers = parse_arxiv_atom(SAMPLE_ARXIV_XML)
    assert len(papers) == 1
    paper = papers[0]
    assert paper["title"] == "Network Momentum across Asset Classes"
    assert "network momentum" in paper["summary"].lower()
    assert paper["published"] == "2023-08-22T09:15:43Z"
    assert "q-fin.PM" in paper["categories"]


def test_parse_fred_csv():
    macro = parse_fred_csv(SAMPLE_FRED_CSV, series_id="T10Y2Y")
    assert macro["series_id"] == "T10Y2Y"
    assert macro["latest_date"] == "2026-09-04"
    assert macro["latest_value"] == 0.41
    assert "Normal slope" in macro["regime"] or "Spread" in macro["regime"]


def test_parse_sec_facts():
    facts = parse_sec_facts(SAMPLE_SEC_JSON)
    assert facts["entity_name"] == "Apple Inc."
    assert facts["revenues"] == 391035000000
    assert facts["net_income"] == 93736000000


def test_extract_thematic_evidence_arxiv():
    text, patterns, pub_date = extract_thematic_evidence(
        SAMPLE_ARXIV_XML, uri="http://export.arxiv.org/api/query?..."
    )
    assert "Network Momentum across Asset Classes" in text
    assert "ts_decay_linear" in text
    assert pub_date is not None
    assert pub_date.year == 2023


def test_extract_thematic_evidence_fred():
    text, patterns, pub_date = extract_thematic_evidence(
        SAMPLE_FRED_CSV, uri="https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y"
    )
    assert "FRED Macro" in text
    assert "0.41" in text
    assert pub_date is not None
    assert pub_date.year == 2026


def test_research_excerpt_with_thematic_arxiv():
    excerpt, patterns = _research_excerpt(SAMPLE_ARXIV_XML)
    assert "Network Momentum across Asset Classes" in excerpt
    assert patterns == set()


def test_extract_economic_hypothesis_arxiv():
    payload = extract_economic_hypothesis(SAMPLE_ARXIV_XML)
    assert payload is not None
    assert payload.anomaly_name == "Network Momentum across Asset Classes"
    assert "momentum" in payload.economic_mechanism.lower()
    assert payload.expected_direction == ExpectedDirection.POSITIVE
    assert payload.horizon.value == 20
    assert payload.horizon.unit == HorizonUnit.DAYS
    assert "momentum_returns" in payload.target_proxies


def test_extract_economic_hypothesis_fred():
    payload = extract_economic_hypothesis(
        SAMPLE_FRED_CSV, uri="https://fred.stlouisfed.org/graph/fredgraph.csv?id=T10Y2Y"
    )
    assert payload is not None
    assert "T10Y2Y" in payload.anomaly_name
    assert payload.expected_direction == ExpectedDirection.POSITIVE
    assert "macro_yield_curve" in payload.target_proxies


def test_packet_builder_with_thematic_artifact():
    now = datetime.now(timezone.utc)
    artifact = SourceArtifact(
        source_id="source-arxiv-1",
        uri="https://export.arxiv.org/api/query?search_query=cat:q-fin.PM",
        tier="academic-paper",
        retrieved_at=now,
        content_type="application/atom+xml",
        sha256="1" * 64,
        byte_size=len(SAMPLE_ARXIV_XML),
        publication_date=datetime(2023, 8, 22, 9, 15, 43, tzinfo=timezone.utc),
        text=SAMPLE_ARXIV_XML,
        evidence_quality=EvidenceQuality.CITED,
    )
    packet = ResearchPacketBuilder().build(
        [artifact], hypothesis="Momentum spillover across assets"
    )
    assert len(packet.claims) == 1
    assert "Network Momentum across Asset Classes" in packet.claims[0].text
    assert packet.evidence_quality == EvidenceQuality.CITED
    assert packet.hypothesis_payload is not None
    assert (
        packet.hypothesis_payload.anomaly_name
        == "Network Momentum across Asset Classes"
    )
    assert packet.expected_direction == ExpectedDirection.POSITIVE
