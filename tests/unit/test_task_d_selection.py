from __future__ import annotations

from brain_research.application.exploration import (
    score_expected_information_gain_per_cost,
    select_cost_aware_candidates,
)
from brain_research.domain.memory import constraint_dominates, pareto_front


def test_cost_aware_selection_is_deterministic_and_prefers_eig_per_cost() -> None:
    items = [
        {"candidate_id": "expensive", "expression": "rank(close)", "expected_information_gain": 10, "cost": 10},
        {"candidate_id": "cheap", "expression": "rank(volume)", "expected_information_gain": 4, "cost": 1},
    ]
    assert score_expected_information_gain_per_cost(items[1]) == 4.0
    assert [x["candidate_id"] for x in select_cost_aware_candidates(items, limit=1)] == ["cheap"]
    assert [x["candidate_id"] for x in select_cost_aware_candidates(list(reversed(items)), limit=1)] == ["cheap"]


def test_pareto_front_keeps_tradeoff_and_rejects_dominated_candidate() -> None:
    low_turnover = {"candidate_id": "a", "test_sharpe": 1.0, "turnover": 0.1, "promotion_eligible": True}
    high_sharpe = {"candidate_id": "b", "test_sharpe": 2.0, "turnover": 0.5, "promotion_eligible": True}
    dominated = {"candidate_id": "c", "test_sharpe": 0.8, "turnover": 0.6, "promotion_eligible": True}
    assert constraint_dominates(low_turnover, dominated)
    assert [x["candidate_id"] for x in pareto_front([low_turnover, high_sharpe, dominated])] == ["a", "b"]


def test_missing_cost_and_regime_are_neutral_without_fabricated_labels() -> None:
    items = [
        {"candidate_id": "missing", "expression": "rank(close)", "expected_information_gain": 1},
        {"candidate_id": "other", "expression": "rank(volume)", "expected_information_gain": 2, "cost": 2, "regime": "other"},
        {"candidate_id": "target", "expression": "rank(volume)", "expected_information_gain": 1, "cost": 1, "regime": "target"},
    ]
    assert score_expected_information_gain_per_cost(items[0]) == 1.0
    selected = select_cost_aware_candidates(items, regime="target")
    assert {x["candidate_id"] for x in selected} == {"missing", "target"}
    assert "regime" not in items[0]
