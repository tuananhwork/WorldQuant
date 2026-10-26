"""Unit tests for Research Memory store and ranked retrieval."""

from __future__ import annotations


def test_compute_match_score_returns_zero_on_no_intersection():
    from brain_research.domain.memory import _compute_match_score

    score = _compute_match_score({"foo", "bar"}, {"baz", "qux"})
    assert score == 0.0
