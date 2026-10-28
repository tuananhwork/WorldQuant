"""Local checkpoints stay readable and shrink for large, repetitive graph state."""

from __future__ import annotations

import pickle

from brain_research.persistence.checkpoint import PickleCheckpointSerializer


def _large_state() -> dict[str, object]:
    fields = [
        {"name": f"field_{i}", "description": "daily price volume statistic " * 6}
        for i in range(2000)
    ]
    return {"catalog": {"fields": fields}, "status": "RUNNING"}


def test_round_trip_preserves_state() -> None:
    serde = PickleCheckpointSerializer()
    state = _large_state()

    assert serde.loads_typed(serde.dumps_typed(state)) == state


def test_checkpoint_blob_is_much_smaller_than_raw_pickle() -> None:
    serde = PickleCheckpointSerializer()
    state = _large_state()

    _, blob = serde.dumps_typed(state)

    assert len(blob) * 4 < len(pickle.dumps(state))


def test_uncompressed_rows_written_earlier_remain_readable() -> None:
    serde = PickleCheckpointSerializer()
    state = _large_state()

    legacy = ("pickle", pickle.dumps(state, protocol=pickle.HIGHEST_PROTOCOL))

    assert serde.loads_typed(legacy) == state
