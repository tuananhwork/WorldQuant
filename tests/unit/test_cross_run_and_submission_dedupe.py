"""Unit tests for cross-run deduplication and deduplication against submitted alphas."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateStatus,
    SubmissionRecord,
    SubmissionStatus,
    utc_now,
)
from brain_research.graph.autonomous import _dedupe
from brain_research.graph.state import initial_state
from brain_research.persistence.models import Base, RunRecord
from brain_research.persistence.runtime import DomainStateRepository
from brain_research.persistence.submissions import SqlAlchemySubmissionStore


@pytest.fixture
def memory_db():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine


def test_dedupe_against_submission_operations_by_fingerprint(memory_db):
    """Verify that a candidate matching candidate_fingerprint in submission_operations is flagged as duplicate."""
    submission_store = SqlAlchemySubmissionStore(memory_db)
    repository = DomainStateRepository(memory_db)

    # Insert a submitted alpha
    submission_store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="sub-op-1",
            candidate_id=None,
            candidate_fingerprint="fp_submitted_1",
            request_hash="hash_1",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="A100",
            stage="OS",
            expression="rank(ts_decay_linear(close, 10))",
        )
    )

    # Check from a new run with matching fingerprint
    is_dup = repository.candidate_fingerprint_exists(
        run_id="run_2026",
        fingerprint="fp_submitted_1",
    )
    assert is_dup is True

    # Check non-matching fingerprint
    not_dup = repository.candidate_fingerprint_exists(
        run_id="run_2026",
        fingerprint="fp_novel_999",
    )
    assert not_dup is False


def test_dedupe_against_submission_operations_by_expression(memory_db):
    """Verify that a candidate matching expression in submission_operations is flagged as duplicate even if fingerprint differs."""
    submission_store = SqlAlchemySubmissionStore(memory_db)
    repository = DomainStateRepository(memory_db)

    expr = "rank(ts_decay_linear(close, 10))"
    submission_store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="sub-op-2",
            candidate_id=None,
            candidate_fingerprint="fp_ast_stored",
            request_hash="hash_2",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="A101",
            stage="OS",
            expression=expr,
        )
    )

    # Check with different fingerprint but identical expression
    is_dup = repository.candidate_fingerprint_exists(
        run_id="run_2026",
        fingerprint="fp_compiler_different",
        expression=expr,
    )
    assert is_dup is True

    # Check with whitespace around expression
    is_dup_ws = repository.candidate_fingerprint_exists(
        run_id="run_2026",
        fingerprint="fp_compiler_different_2",
        expression=f"  {expr}  ",
    )
    assert is_dup_ws is True

    # Novel expression
    is_not_dup = repository.candidate_fingerprint_exists(
        run_id="run_2026",
        fingerprint="fp_compiler_different_3",
        expression="rank(divide(volume, adv20))",
    )
    assert is_not_dup is False


def test_cross_run_dedupe_against_earlier_run_candidate(memory_db):
    """Verify that a candidate saved in Run 1 is flagged as duplicate when queried from Run 2."""
    repository = DomainStateRepository(memory_db)

    # Create run records in DB
    now = utc_now()
    with Session(memory_db) as session, session.begin():
        session.add(
            RunRecord(
                run_id="run_1",
                status="COMPLETED",
                policy_version="1.0.0",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )
        session.add(
            RunRecord(
                run_id="run_2",
                status="RUNNING",
                policy_version="1.0.0",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )

    # Save candidate into Run 1
    cand1 = AlphaCandidate(
        candidate_id="cand_1",
        expression="ts_decay_linear(open, 5)",
        fingerprint="fp_cand_1",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    saved = repository.save_candidate(
        run_id="run_1",
        iteration_id="iter_1",
        candidate=cand1,
    )
    assert saved is True

    # Cross-run check from Run 2 with cross_run=True (default): must detect duplicate!
    assert (
        repository.candidate_fingerprint_exists(
            run_id="run_2",
            fingerprint="fp_cand_1",
        )
        is True
    )

    # Cross-run check with expression passed
    assert (
        repository.candidate_fingerprint_exists(
            run_id="run_2",
            fingerprint="fp_cand_1",
            expression="ts_decay_linear(open, 5)",
        )
        is True
    )

    # When cross_run=False, Run 2 should NOT find it in its own run_id scope
    assert (
        repository.candidate_fingerprint_exists(
            run_id="run_2",
            fingerprint="fp_cand_1",
            cross_run=False,
        )
        is False
    )

    # Within Run 1 scope with cross_run=False, it should still find it
    assert (
        repository.candidate_fingerprint_exists(
            run_id="run_1",
            fingerprint="fp_cand_1",
            cross_run=False,
        )
        is True
    )


def test_cross_run_dedupe_by_expression_match(memory_db):
    """Verify that a candidate saved in Run 1 matches by expression even if compiler fingerprint changed."""
    repository = DomainStateRepository(memory_db)
    now = utc_now()

    with Session(memory_db) as session, session.begin():
        session.add(
            RunRecord(
                run_id="run_1",
                status="COMPLETED",
                policy_version="1.0.0",
                state_json={},
                created_at=now,
                updated_at=now,
            )
        )

    cand = AlphaCandidate(
        candidate_id="cand_expr_1",
        expression="group_rank(returns, sector)",
        fingerprint="fp_v1_hash",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    repository.save_candidate(
        run_id="run_1",
        iteration_id="iter_1",
        candidate=cand,
    )

    # In Run 2, compiler produced a different fingerprint but identical expression
    assert (
        repository.candidate_fingerprint_exists(
            run_id="run_2",
            fingerprint="fp_v2_hash",
            expression="group_rank(returns, sector)",
            cross_run=True,
        )
        is True
    )

    # With cross_run=False from Run 2, it is not found
    assert (
        repository.candidate_fingerprint_exists(
            run_id="run_2",
            fingerprint="fp_v2_hash",
            expression="group_rank(returns, sector)",
            cross_run=False,
        )
        is False
    )


def test_autonomous_dedupe_node_with_repository_duplicate_check(memory_db):
    """Verify that autonomous graph _dedupe node correctly leverages repository duplicate_check."""
    repository = DomainStateRepository(memory_db)
    submission_store = SqlAlchemySubmissionStore(memory_db)

    # 1. Store a submitted alpha in DB
    submission_store.upsert_submitted_alpha(
        SubmissionRecord(
            operation_key="sub-op-submitted",
            candidate_id=None,
            candidate_fingerprint="fp_already_submitted",
            request_hash="hash_sub",
            status=SubmissionStatus.SUCCEEDED,
            alpha_id="A_SUBMITTED",
            stage="OS",
            expression="rank(ts_argmax(high, 20))",
        )
    )

    dedupe_node = _dedupe(duplicate_check=repository.candidate_fingerprint_exists)

    # Test candidate matching submitted alpha
    cand_submitted = AlphaCandidate(
        candidate_id="cand_test_sub",
        expression="rank(ts_argmax(high, 20))",
        fingerprint="fp_already_submitted",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    state = initial_state(
        run_id="run_auto_1",
        iteration_id="iter_1",
        workflow_mode="autonomous",
        candidate=cand_submitted,
    )
    result = dedupe_node(state)
    assert result["candidate"]["status"] == CandidateStatus.DUPLICATE.value
    events = [e["event_type"] for e in result["audit_events"]]
    assert "CANDIDATE_DUPLICATE" in events

    # Test candidate matching by expression alone
    cand_matching_expr = AlphaCandidate(
        candidate_id="cand_test_expr",
        expression="rank(ts_argmax(high, 20))",
        fingerprint="fp_some_other_fingerprint",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    state2 = initial_state(
        run_id="run_auto_2",
        iteration_id="iter_1",
        workflow_mode="autonomous",
        candidate=cand_matching_expr,
    )
    result2 = dedupe_node(state2)
    assert result2["candidate"]["status"] == CandidateStatus.DUPLICATE.value

    # Test candidate that is novel
    cand_novel = AlphaCandidate(
        candidate_id="cand_novel_1",
        expression="rank(ts_argmin(low, 10))",
        fingerprint="fp_novel_12345",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    state3 = initial_state(
        run_id="run_auto_3",
        iteration_id="iter_1",
        workflow_mode="autonomous",
        candidate=cand_novel,
    )
    result3 = dedupe_node(state3)
    events3 = [e["event_type"] for e in result3["audit_events"]]
    assert "CANDIDATE_UNIQUE" in events3


def test_autonomous_dedupe_node_legacy_2_arg_check():
    """Verify that _dedupe still works with legacy 2-argument duplicate_check callables."""

    def legacy_dup_check(run_id: str, fp: str) -> bool:
        return fp == "fp_legacy_dup"

    dedupe_node = _dedupe(duplicate_check=legacy_dup_check)

    cand_dup = AlphaCandidate(
        candidate_id="cand_leg_1",
        expression="ts_sum(volume, 5)",
        fingerprint="fp_legacy_dup",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    state = initial_state(
        run_id="run_leg",
        iteration_id="iter_1",
        candidate=cand_dup,
    )
    res = dedupe_node(state)
    assert res["candidate"]["status"] == CandidateStatus.DUPLICATE.value

    cand_ok = AlphaCandidate(
        candidate_id="cand_leg_2",
        expression="ts_sum(volume, 10)",
        fingerprint="fp_legacy_ok",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    state2 = initial_state(
        run_id="run_leg",
        iteration_id="iter_1",
        candidate=cand_ok,
    )
    res2 = dedupe_node(state2)
    events = [e["event_type"] for e in res2["audit_events"]]
    assert "CANDIDATE_UNIQUE" in events


def test_batch_dedupe_does_not_block_subsequent_queued_candidates_from_same_batch():
    """Verify that candidate_queue items are not blocked as duplicates of the batch they originated from."""
    from brain_research.graph.autonomous import _static_validate

    dedupe_node = _dedupe(duplicate_check=None)

    cand1 = AlphaCandidate(
        candidate_id="cand_b1",
        expression="rank(close)",
        fingerprint="fp_b1",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    cand2 = AlphaCandidate(
        candidate_id="cand_b2",
        expression="rank(open)",
        fingerprint="fp_b2",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    cand3 = AlphaCandidate(
        candidate_id="cand_b3",
        expression="rank(high)",
        fingerprint="fp_b3",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )

    # 1. Turn 1: Initial batch dedupe
    state1 = initial_state(
        run_id="run_batch_dedupe",
        candidate=cand1,
    )
    state1["candidate_batch"] = [
        cand1.model_dump(mode="json"),
        cand2.model_dump(mode="json"),
        cand3.model_dump(mode="json"),
    ]
    state1["candidate_queue"] = [
        cand2.model_dump(mode="json"),
        cand3.model_dump(mode="json"),
    ]

    res1 = dedupe_node(state1)
    assert res1["candidate"]["candidate_id"] == "cand_b1"
    assert res1["candidate"]["status"] == CandidateStatus.STATIC_VALID.value

    # 2. Turn 2: cand2 popped from candidate_queue (as done by research_decision)
    state2 = {**state1, **res1}
    state2["candidate"] = cand2.model_dump(mode="json")
    state2["candidate_id"] = cand2.candidate_id
    state2["candidate_batch"] = []
    state2["candidate_queue"] = [cand3.model_dump(mode="json")]
    state2["next_candidate_queued"] = True

    val_res2 = _static_validate(state2)
    state2 = {**state2, **val_res2}
    res2 = dedupe_node(state2)

    # cand2 MUST NOT be marked as duplicate!
    assert res2["candidate"]["candidate_id"] == "cand_b2"
    assert res2["candidate"]["status"] == CandidateStatus.STATIC_VALID.value
    events2 = [e["event_type"] for e in res2["audit_events"]]
    assert "CANDIDATE_UNIQUE" in events2

    # 3. Turn 3: cand3 popped from candidate_queue
    state3 = {**state2, **res2}
    state3["candidate"] = cand3.model_dump(mode="json")
    state3["candidate_id"] = cand3.candidate_id
    state3["candidate_batch"] = []
    state3["candidate_queue"] = []
    state3["next_candidate_queued"] = True

    val_res3 = _static_validate(state3)
    state3 = {**state3, **val_res3}
    res3 = dedupe_node(state3)

    assert res3["candidate"]["candidate_id"] == "cand_b3"
    assert res3["candidate"]["status"] == CandidateStatus.STATIC_VALID.value
    events3 = [e["event_type"] for e in res3["audit_events"]]
    assert "CANDIDATE_UNIQUE" in events3


def test_batch_dedupe_intra_batch_duplicates():
    """Verify that duplicates within the same batch are pruned during batch deduplication."""
    dedupe_node = _dedupe(duplicate_check=None)

    cand1 = AlphaCandidate(
        candidate_id="cand_i1",
        expression="rank(close)",
        fingerprint="fp_i1",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    cand1_dup = AlphaCandidate(
        candidate_id="cand_i1_dup",
        expression="rank(close)",
        fingerprint="fp_i1",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )
    cand2 = AlphaCandidate(
        candidate_id="cand_i2",
        expression="rank(open)",
        fingerprint="fp_i2",
        status=CandidateStatus.STATIC_VALID,
        lineage=[],
    )

    state = initial_state(run_id="run_intra_dup", candidate=cand1)
    state["candidate_batch"] = [
        cand1.model_dump(mode="json"),
        cand1_dup.model_dump(mode="json"),
        cand2.model_dump(mode="json"),
    ]
    res = dedupe_node(state)

    unique_batch = res.get("candidate_batch", [])
    assert len(unique_batch) == 2
    unique_ids = [c["candidate_id"] for c in unique_batch]
    assert unique_ids == ["cand_i1", "cand_i2"]
