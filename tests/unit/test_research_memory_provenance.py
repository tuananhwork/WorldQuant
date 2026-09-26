"""Unit test for loading paper provenance and anomaly_name in load_research_memory."""

from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.persistence.models import (
    Base,
    ResearchHypothesisRecord,
    ResearchPacketRecord,
    RunRecord,
)
from brain_research.persistence.runtime import DomainStateRepository


def test_load_research_memory_includes_packet_anomaly_name_and_provenance():
    """Verify load_research_memory populates anomaly_name and provenance_refs from linked research_packets."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add(
            RunRecord(
                run_id="run-1",
                created_at=now,
                updated_at=now,
                status="RUNNING",
                policy_version="p1",
            )
        )
        session.add(
            ResearchPacketRecord(
                packet_id="pkt-1",
                run_id="run-1",
                source_manifest=["hash-source-1", "hash-source-2"],
                packet_json={
                    "hypothesis_payload": {
                        "anomaly_name": "ArXiv Paper 1 Title",
                        "source_citation": "arXiv: Citation 1",
                    }
                },
                packet_hash="hash-1",
                as_of=now,
            )
        )
        session.add(
            ResearchHypothesisRecord(
                hypothesis_id="hyp-1",
                run_id="run-1",
                packet_id="pkt-1",
                title="Short Title",
                statement="Statement 1",
                status="ACTIVE",
                created_at=now,
                updated_at=now,
            )
        )
        session.commit()

    repo = DomainStateRepository(engine)
    memory_data = repo.load_research_memory()

    hyps = memory_data.get("hypotheses", [])
    assert len(hyps) == 1
    h = hyps[0]
    assert h.get("anomaly_name") == "ArXiv Paper 1 Title"
    assert h.get("source_citation") == "arXiv: Citation 1"
    assert "hash-source-1" in h.get("provenance_refs", [])
