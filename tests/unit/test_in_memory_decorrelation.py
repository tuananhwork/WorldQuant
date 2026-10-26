"""Unit tests for check_in_memory_decorrelation (ADR-215)."""

from __future__ import annotations

from brain_research.domain.decorrelation import check_in_memory_decorrelation


def test_decorrelation_empty_inputs_passes() -> None:
    """Verify empty candidate or empty history always passes."""
    res = check_in_memory_decorrelation([], [])
    assert res.passed is True
    assert res.max_jaccard_similarity == 0.0

    res2 = check_in_memory_decorrelation(["close", "volume"], [])
    assert res2.passed is True


def test_decorrelation_high_similarity_blocked() -> None:
    """Verify candidate sharing too many fields with prior alpha is blocked."""
    history = [
        {"id": "ALPHA_001", "fields": ["close", "volume", "adv20", "open"]},
    ]
    # 3 out of 4 fields identical -> Jaccard = 3 / 4 = 0.75 > 0.60
    candidate_fields = ["close", "volume", "adv20"]
    res = check_in_memory_decorrelation(
        candidate_fields, history, max_allowed_jaccard=0.60
    )
    assert res.passed is False
    assert res.max_jaccard_similarity == 0.75
    assert res.correlated_alpha_id == "ALPHA_001"
    assert "adv20" in res.conflicting_fields


def test_decorrelation_orthogonal_fields_passes() -> None:
    """Verify candidate with distinct fields passes decorrelation pre-check."""
    history = [
        {"id": "ALPHA_001", "fields": ["close", "volume", "adv20"]},
    ]
    candidate_fields = ["fnd6_ebitda", "fnd6_sales", "anl4_eps_est"]
    res = check_in_memory_decorrelation(
        candidate_fields, history, max_allowed_jaccard=0.60
    )
    assert res.passed is True
    assert res.max_jaccard_similarity == 0.0


def test_decorrelation_extracts_from_expression_object() -> None:
    """Verify check_in_memory_decorrelation extracts fields from SubmissionRecord or object with expression."""
    from brain_research.domain.models_core import SubmissionStatus
    from brain_research.domain.models_execution import SubmissionRecord

    rec = SubmissionRecord(
        operation_key="op-1",
        candidate_fingerprint="fp1",
        request_hash="req1",
        status=SubmissionStatus.SUCCEEDED,
        alpha_id="ALPHA_OS_99",
        expression="group_neutralize(rank(ts_decay_linear(divide(capex, depre_amort), 10)), subindustry)",
    )
    # Candidate uses capex, depre_amort, and subindustry
    candidate_fields = ["capex", "depre_amort", "subindustry"]
    res = check_in_memory_decorrelation(
        candidate_fields, [rec], max_allowed_jaccard=0.60
    )
    # Jaccard should be 1.0 (subindustry excluded from both sides)
    assert res.passed is False
    assert res.max_jaccard_similarity == 1.0
    assert res.correlated_alpha_id == "ALPHA_OS_99"
    assert "capex" in res.conflicting_fields
    assert "depre_amort" in res.conflicting_fields


def test_decorrelation_from_string_expression() -> None:
    """Verify string expressions in submitted list are parsed properly."""
    history = [
        "group_neutralize(subtract(rank(volume), rank(returns)), industry)",
    ]
    candidate_fields = ["volume", "returns", "industry"]
    res = check_in_memory_decorrelation(
        candidate_fields, history, max_allowed_jaccard=0.60
    )
    assert res.passed is False
    assert res.max_jaccard_similarity == 1.0
    assert "volume" in res.conflicting_fields
    assert "returns" in res.conflicting_fields
    assert "industry" not in res.conflicting_fields
