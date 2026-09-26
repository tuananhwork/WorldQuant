from __future__ import annotations

import random

from brain_research.application.exploration import AdaptiveExplorationPolicy
from brain_research.domain.memory import AlphaPopulation


def _metrics(test_sharpe: float, turnover: float) -> dict[str, float]:
    return {
        "train_sharpe": 1.0,
        "train_fitness": 1.0,
        "test_sharpe": test_sharpe,
        "test_fitness": 1.0,
        "stability": 1.0,
        "margin": 1.0,
        "turnover": turnover,
        "drawdown": 0.1,
        "train_test_gap": 0.1,
        "self_correlation": 0.1,
        "complexity": 0.1,
    }


def test_production_selectors_are_invoked(monkeypatch) -> None:
    policy = AdaptiveExplorationPolicy()
    called = {"exploration": False, "pareto": False}
    from brain_research.application import exploration
    from brain_research.domain import memory

    original_selector = exploration.select_cost_aware_candidates
    original_front = memory.pareto_front

    def selector(*args, **kwargs):
        called["exploration"] = True
        return original_selector(*args, **kwargs)

    def front(*args, **kwargs):
        called["pareto"] = True
        return original_front(*args, **kwargs)

    monkeypatch.setattr(exploration, "select_cost_aware_candidates", selector)
    monkeypatch.setattr(memory, "pareto_front", front)
    assert policy.select_next_candidate(
        ["rank(close)", "rank(volume)"], random.Random(0)
    )
    population = AlphaPopulation()
    population.add_individual("rank(close)", _metrics(1.0, 0.2), candidate_id="a")
    population.add_individual("rank(volume)", _metrics(0.9, 0.3), candidate_id="b")
    population.ranked_individuals()
    assert called == {"exploration": True, "pareto": True}


def test_production_selector_ties_are_deterministic() -> None:
    policy = AdaptiveExplorationPolicy()
    pool = ["rank(close)", "rank(volume)"]
    assert policy.select_next_candidate(
        pool, random.Random(1)
    ) == policy.select_next_candidate(pool, random.Random(99))
    population = AlphaPopulation()
    population.add_individual("a", _metrics(1.0, 0.2), candidate_id="z")
    population.add_individual("b", _metrics(1.0, 0.2), candidate_id="a")
    assert [x.candidate_id for x in population.ranked_individuals()] == ["a", "z"]


def test_pareto_exploration_does_not_bypass_authoritative_promotion_gate() -> None:
    population = AlphaPopulation()
    population.add_individual(
        "incomplete", {"test_sharpe": 99.0}, candidate_id="proxy-winner"
    )
    population.add_individual(
        "complete", _metrics(1.0, 0.2), candidate_id="authoritative"
    )

    best = population.get_best_individual()
    assert best is not None
    assert best.candidate_id == "authoritative"
    assert [item.candidate_id for item in population.promotion_candidates()] == [
        "authoritative"
    ]
