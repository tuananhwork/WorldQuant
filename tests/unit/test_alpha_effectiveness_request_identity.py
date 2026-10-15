"""Regression tests for canonical simulation request identity."""

from __future__ import annotations

import copy

from brain_research.domain.transformations import (
    canonical_simulation_request_identity,
    is_noop_simulation_request,
)


def test_identity_is_stable_for_ast_and_setting_equivalents() -> None:
    baseline_settings = {
        "decay": 10,
        "neutralization": "SUBINDUSTRY",
        "region": "USA",
    }
    equivalent_settings = {
        "region": "USA",
        "neutralization": "subindustry",
        "decay": "10",
    }

    assert canonical_simulation_request_identity(
        "rank(close)", baseline_settings
    ) == canonical_simulation_request_identity("rank( close )", equivalent_settings)


def test_signal_wrappers_are_not_assumed_equivalent_to_portfolio_settings() -> None:
    baseline_settings = {"decay": 10, "neutralization": "SUBINDUSTRY"}
    candidate_settings = copy.deepcopy(baseline_settings)

    assert not is_noop_simulation_request(
        baseline_expression="rank(close)",
        baseline_settings=baseline_settings,
        candidate_expression=(
            "group_neutralize(ts_decay_linear(rank(close), 10), subindustry)"
        ),
        candidate_settings=candidate_settings,
    )


def test_meaningful_decay_and_neutralization_changes_are_not_noop() -> None:
    baseline_settings = {"decay": 10, "neutralization": "SUBINDUSTRY"}

    assert not is_noop_simulation_request(
        baseline_expression="rank(close)",
        baseline_settings=baseline_settings,
        candidate_expression="ts_decay_linear(rank(close), 5)",
        candidate_settings=baseline_settings,
    )
    assert not is_noop_simulation_request(
        baseline_expression="rank(close)",
        baseline_settings=baseline_settings,
        candidate_expression="group_neutralize(rank(close), sector)",
        candidate_settings={"decay": 10, "neutralization": "SECTOR"},
    )


def test_identity_does_not_mutate_settings() -> None:
    baseline_settings = {"decay": 4, "neutralization": "SUBINDUSTRY"}
    candidate_settings = {"decay": 4, "neutralization": "SUBINDUSTRY"}
    baseline_snapshot = copy.deepcopy(baseline_settings)
    candidate_snapshot = copy.deepcopy(candidate_settings)

    is_noop_simulation_request(
        baseline_expression="rank(close)",
        baseline_settings=baseline_settings,
        candidate_expression="ts_decay_linear(rank(close), 10)",
        candidate_settings=candidate_settings,
    )

    assert baseline_settings == baseline_snapshot
    assert candidate_settings == candidate_snapshot
