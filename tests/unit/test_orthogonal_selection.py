from __future__ import annotations

from brain_research.application.evaluator import LocalCorrelationProxy
from brain_research.application.exploration import (
    PortfolioOrthogonalityFilter,
    select_cost_aware_candidates,
)


def test_structural_duplicates_are_removed_and_empty_portfolio_is_permissive() -> None:
    filt = PortfolioOrthogonalityFilter()
    candidates = [
        {"expression": "rank(close)", "candidate_id": "dup"},
        {"expression": "ts_mean(volume, 20)", "candidate_id": "new"},
    ]
    kept = filt.filter_structural_duplicates(candidates, ["rank(close)"])
    assert [item["candidate_id"] for item in kept] == ["new"]
    assert filt.filter_structural_duplicates(candidates, []) == candidates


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


def test_local_pnl_correlation_rejects_at_or_above_068() -> None:
    proxy = LocalCorrelationProxy({"os-alpha": [1, 2, 3, 4, 5]})
    passed, corr, alpha_id = proxy.verify_pnl_correlation([1, 2, 3, 4, 5])
    assert not passed
    assert corr >= 0.68
    assert alpha_id == "os-alpha"


def test_local_pnl_correlation_allows_empty_os_portfolio() -> None:
    assert LocalCorrelationProxy().verify_pnl_correlation([1, 2, 3]) == (
        True,
        0.0,
        None,
    )
