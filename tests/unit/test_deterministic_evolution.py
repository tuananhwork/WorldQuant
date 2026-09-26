from brain_research.application.generation import MCTSMutationEngine
from brain_research.domain.alpha import default_catalog
from brain_research.domain.memory import AlphaPopulation
from brain_research.graph.state import GraphStateModel, initial_state


def _population(seed: int) -> AlphaPopulation:
    pop = AlphaPopulation(
        max_population_size=20,
        random_seed=seed,
        run_id="run-1",
        iteration_id="iteration-1",
    )
    for i, expr in enumerate(
        [
            "ts_rank(sales / assets, 10)",
            "group_rank(close / open, sector)",
            "ts_decay_linear(divide(ebitda, cap), 10)",
        ]
    ):
        pop.add_individual(expr, {"sharpe": 1.2 + i * 0.1, "fitness": 0.4 + i * 0.1})
    return pop


def test_parent_selection_replays_with_same_seed_and_context():
    a = _population(17).select_parents_tournament()
    b = _population(17).select_parents_tournament()
    assert [x.candidate_id for x in a] == [x.candidate_id for x in b]


def test_parent_selection_seed_changes_valid_exploration():
    a = _population(17).select_parents_tournament()
    b = _population(18).select_parents_tournament()
    assert all(x.candidate_id for x in a + b)
    assert _population(17).selection_audit == []


def test_checkpoint_preserves_replay_seed_and_audit():
    state = initial_state(
        run_id="run-replay", iteration_id="iteration-7", random_seed=23
    )
    restored = GraphStateModel.from_state(state)
    assert restored.random_seed == 23
    assert restored.selection_audit == []


def test_mcts_replays_without_global_rng():
    engine = MCTSMutationEngine(default_catalog())
    expression = "ts_rank(sales / assets, 10)"
    assert engine.mutate(expression, iterations=20) == engine.mutate(
        expression, iterations=20
    )
