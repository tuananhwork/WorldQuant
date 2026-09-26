from __future__ import annotations

from brain_research.application.exploration import (
    extract_fields,
    extract_operators,
    score_expected_information_gain_per_cost,
    select_cost_aware_candidates,
)
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.memory import constraint_dominates, pareto_front


def test_cost_aware_selection_is_deterministic_and_prefers_eig_per_cost() -> None:
    items = [
        {
            "candidate_id": "expensive",
            "expression": "rank(close)",
            "expected_information_gain": 10,
            "cost": 10,
        },
        {
            "candidate_id": "cheap",
            "expression": "rank(volume)",
            "expected_information_gain": 4,
            "cost": 1,
        },
    ]
    assert score_expected_information_gain_per_cost(items[1]) == 4.0
    assert [
        x["candidate_id"] for x in select_cost_aware_candidates(items, limit=1)
    ] == ["cheap"]
    assert [
        x["candidate_id"]
        for x in select_cost_aware_candidates(list(reversed(items)), limit=1)
    ] == ["cheap"]


def test_unknown_diagnostics_do_not_fabricate_close_or_rank() -> None:
    assert extract_fields("mystery_field(mystery_value)") == []
    assert extract_operators("mystery_field(mystery_value)") == []


def test_selection_uses_active_custom_catalog_for_similarity() -> None:
    catalog = BrainCatalog(
        catalog_version="custom-selection",
        fields=[
            CatalogField(name="custom_a", category="x"),
            CatalogField(name="custom_b", category="x"),
        ],
        operators=[CatalogOperator(name="custom_op", min_args=1, max_args=1)],
    )
    items = [
        {
            "candidate_id": "same",
            "expression": "custom_op(custom_a)",
            "expected_information_gain": 1,
            "cost": 1,
        },
        {
            "candidate_id": "novel",
            "expression": "custom_op(custom_b)",
            "expected_information_gain": 1,
            "cost": 1,
        },
    ]
    selected = select_cost_aware_candidates(
        items, limit=1, existing_expressions=["custom_op(custom_a)"], catalog=catalog
    )
    assert selected[0]["candidate_id"] == "novel"


def test_pareto_front_keeps_tradeoff_and_rejects_dominated_candidate() -> None:
    low_turnover = {
        "candidate_id": "a",
        "test_sharpe": 1.0,
        "turnover": 0.1,
        "promotion_eligible": True,
    }
    high_sharpe = {
        "candidate_id": "b",
        "test_sharpe": 2.0,
        "turnover": 0.5,
        "promotion_eligible": True,
    }
    dominated = {
        "candidate_id": "c",
        "test_sharpe": 0.8,
        "turnover": 0.6,
        "promotion_eligible": True,
    }
    assert constraint_dominates(low_turnover, dominated)
    assert [
        x["candidate_id"] for x in pareto_front([low_turnover, high_sharpe, dominated])
    ] == ["a", "b"]


def test_missing_cost_and_regime_are_neutral_without_fabricated_labels() -> None:
    items = [
        {
            "candidate_id": "missing",
            "expression": "rank(close)",
            "expected_information_gain": 1,
        },
        {
            "candidate_id": "other",
            "expression": "rank(volume)",
            "expected_information_gain": 2,
            "cost": 2,
            "regime": "other",
        },
        {
            "candidate_id": "target",
            "expression": "rank(volume)",
            "expected_information_gain": 1,
            "cost": 1,
            "regime": "target",
        },
    ]
    assert score_expected_information_gain_per_cost(items[0]) == 1.0
    selected = select_cost_aware_candidates(items, regime="target")
    assert {x["candidate_id"] for x in selected} == {"missing", "target"}
    assert "regime" not in items[0]
