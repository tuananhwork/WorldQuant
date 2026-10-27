from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.application.sources import build_research_sources
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import CandidateStatus
from brain_research.graph.nodes.hypothesis_formulation import (
    _sanitize_fallback_hypothesis_statement,
)
from brain_research.persistence.models import ResearchHypothesisRecord
from brain_research.persistence.runtime import DomainStateRepository
from brain_research.persistence.runtime_support import initialize_database


def test_hypothesis_record_stores_packet_id(tmp_path):
    db_path = tmp_path / "test.db"
    settings = Settings(database_url=f"sqlite:///{db_path}")
    engine = create_engine(settings.database_url)
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    # Save a run record first to satisfy FK if enabled
    from brain_research.domain.models_core import RunStatus

    repo.save_state(
        run_id="run-test-1",
        iteration_id="iteration-1",
        policy_version="policy-v1",
        status=RunStatus.RUNNING,
        state={},
    )

    repo.save_hypothesis(
        run_id="run-test-1",
        hypothesis_id="hyp-test-1",
        packet_id="packet-test-100",
        title="Test Title",
        statement="Test statement for hypothesis",
        status="ACTIVE",
        rationale="Test rationale",
        tags=["test_tag"],
    )

    with Session(engine) as session:
        hyp = session.get(ResearchHypothesisRecord, "hyp-test-1")
        assert hyp is not None
        assert hyp.packet_id == "packet-test-100"


def test_candidate_fingerprint_exists_cross_run(tmp_path):
    db_path = tmp_path / "test.db"
    settings = Settings(database_url=f"sqlite:///{db_path}")
    engine = create_engine(settings.database_url)
    initialize_database(engine)
    repo = DomainStateRepository(engine)

    cand1 = AlphaCandidate(
        candidate_id="cand-run1-abc",
        expression="rank(volume)",
        fingerprint="fp-unique-123456",
        status=CandidateStatus.STATIC_VALID,
    )
    repo.save_candidate(run_id="run-1", iteration_id="iter-1", candidate=cand1)

    # Check cross-run lookup from run-2
    exists_cross = repo.candidate_fingerprint_exists(
        run_id="run-2",
        fingerprint="fp-unique-123456",
        cross_run=True,
    )
    assert exists_cross is True

    # Check within run-2 only
    exists_within_run2 = repo.candidate_fingerprint_exists(
        run_id="run-2",
        fingerprint="fp-unique-123456",
        cross_run=False,
    )
    assert exists_within_run2 is False


def test_sanitize_fallback_hypothesis_statement():
    raw_arxiv_abstract = (
        "[Academic Quantitative Research via arXiv]\n"
        "- Paper 1: 'Signal Correlation, IC, and PnL Dependence' (Categories: math.ST, q-fin.PM)\n"
        "  Published: 2026-09-09T01:22:50Z\n"
        "  Abstract: Signal correlation and PnL correlation are correlations over different index sets..."
    )
    clean_title, clean_stmt = _sanitize_fallback_hypothesis_statement(
        raw_arxiv_abstract
    )
    assert "[Academic Quantitative Research via arXiv]" not in clean_stmt
    assert "Signal Correlation" in clean_title
    assert len(clean_stmt) > 10


def test_dynamic_thematic_sources_rotation():
    allowed_hosts = {"arxiv.org", "export.arxiv.org", "fred.stlouisfed.org"}
    sources_idx0 = build_research_sources(
        topic="ANALYST_CONSENSUS", allowed_hosts=allowed_hosts, iteration_index=0
    )
    sources_idx1 = build_research_sources(
        topic="ANALYST_CONSENSUS", allowed_hosts=allowed_hosts, iteration_index=1
    )

    assert len(sources_idx0) > 0
    assert len(sources_idx1) > 0
    # Different iteration index should result in different arXiv start offset or query parameters
    assert sources_idx0 != sources_idx1


def test_thematic_sources_query_and_offset_rotation():
    from brain_research.application.sources import build_research_sources

    sources_0 = build_research_sources(topic="ANALYST_SENTIMENT", iteration_index=0)
    sources_1 = build_research_sources(topic="ANALYST_SENTIMENT", iteration_index=1)
    sources_2 = build_research_sources(topic="ANALYST_SENTIMENT", iteration_index=2)

    arxiv_0 = [s for s in sources_0 if "export.arxiv.org" in s][0]
    arxiv_1 = [s for s in sources_1 if "export.arxiv.org" in s][0]
    arxiv_2 = [s for s in sources_2 if "export.arxiv.org" in s][0]

    assert arxiv_0 != arxiv_1 or arxiv_1 != arxiv_2
