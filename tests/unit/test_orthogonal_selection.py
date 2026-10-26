from __future__ import annotations

from brain_research.application.exploration import (
    select_cost_aware_candidates,
)


def test_selection_rewards_portfolio_distance_and_filters_duplicates() -> None:
    selected = select_cost_aware_candidates(
        [
            {
                "candidate_id": "dup",
                "expression": "rank(close)",
                "expected_information_gain": 100.0,
            },
            {
                "candidate_id": "orthogonal",
                "expression": "ts_mean(volume, 20)",
                "expected_information_gain": 1.0,
            },
        ],
        existing_expressions=["rank(close)"],
        limit=1,
    )
    assert selected[0]["candidate_id"] == "orthogonal"
