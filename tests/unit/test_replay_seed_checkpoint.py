from brain_research.domain.run_state import GraphStateModel, initial_state


def test_checkpoint_preserves_replay_seed_and_audit():
    state = initial_state(
        run_id="run-replay", iteration_id="iteration-7", random_seed=23
    )
    restored = GraphStateModel.from_state(state)
    assert restored.random_seed == 23
    assert restored.selection_audit == []
