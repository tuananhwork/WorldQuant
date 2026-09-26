"""Task-specific tests for multi-objective AlphaPopulation fitness."""

from __future__ import annotations

from brain_research.domain.memory import (
    AlphaPopulation,
    compute_multi_objective_fitness,
)


def _metrics(**overrides: float) -> dict[str, float]:
    metrics = {
        "train_sharpe": 2.0,
        "train_fitness": 1.2,
        "test_sharpe": 1.4,
        "test_fitness": 1.2,
        "stability": 0.9,
        "margin": 0.8,
        "turnover": 0.2,
        "drawdown": 0.1,
        "train_test_gap": 0.2,
        "self_correlation": 0.1,
        "complexity": 0.2,
    }
    metrics.update(overrides)
    return metrics


def test_holdout_metrics_dominate_train_metrics() -> None:
    """A stronger holdout result outranks a stronger training-only result."""
    strong_train = _metrics(
        train_sharpe=3.0, train_fitness=3.0, test_sharpe=0.5, test_fitness=0.4
    )
    strong_test = _metrics(
        train_sharpe=0.1, train_fitness=0.1, test_sharpe=1.5, test_fitness=1.4
    )

    low_test_score, _, _, _ = compute_multi_objective_fitness(strong_train)
    high_test_score, _, _, _ = compute_multi_objective_fitness(strong_test)

    assert high_test_score > low_test_score


def test_missing_metrics_penalize_exploration_and_fail_closed_promotion() -> None:
    complete = _metrics()
    incomplete = dict(complete)
    del incomplete["test_fitness"]
    del incomplete["self_correlation"]

    complete_score, _, complete_eligible, complete_missing = (
        compute_multi_objective_fitness(complete)
    )
    incomplete_score, _, incomplete_eligible, incomplete_missing = (
        compute_multi_objective_fitness(incomplete)
    )

    assert complete_eligible is True
    assert complete_missing == []
    assert incomplete_eligible is False
    assert incomplete_score < complete_score
    assert incomplete_missing == ["test.fitness", "self_correlation"]


def test_risk_and_complexity_penalties_reduce_score() -> None:
    clean_score, _, _, _ = compute_multi_objective_fitness(_metrics())
    penalized_score, components, _, _ = compute_multi_objective_fitness(
        _metrics(
            turnover=1.2,
            drawdown=0.9,
            train_test_gap=1.0,
            self_correlation=0.95,
            complexity=1.8,
        )
    )

    assert penalized_score < clean_score
    assert components["turnover_penalty"] == 1.2
    assert components["drawdown_penalty"] == 0.9
    assert components["gap_penalty"] == 1.0
    assert components["self_correlation_penalty"] == 0.95
    assert components["complexity_penalty"] == 1.8


def test_population_ranking_is_deterministic_and_promotion_filters_missing_data() -> (
    None
):
    population = AlphaPopulation()
    population.add_individual("alpha_a", _metrics(test_sharpe=1.5), candidate_id="z-id")
    population.add_individual("alpha_b", _metrics(test_sharpe=1.5), candidate_id="a-id")
    population.add_individual(
        "alpha_incomplete", {"test_sharpe": 2.0}, candidate_id="missing-id"
    )

    assert [item.candidate_id for item in population.ranked_individuals()] == [
        "a-id",
        "z-id",
        "missing-id",
    ]
    assert [item.candidate_id for item in population.promotion_candidates()] == [
        "a-id",
        "z-id",
    ]
    assert population.get_best_individual() is not None
    assert population.get_best_individual().candidate_id == "a-id"
