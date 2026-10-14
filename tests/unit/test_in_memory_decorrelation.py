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
    res = check_in_memory_decorrelation(candidate_fields, history, max_allowed_jaccard=0.60)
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
    res = check_in_memory_decorrelation(candidate_fields, history, max_allowed_jaccard=0.60)
    assert res.passed is True
    assert res.max_jaccard_similarity == 0.0
