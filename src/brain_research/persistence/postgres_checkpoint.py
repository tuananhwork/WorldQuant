"""Production PostgreSQL checkpointer factory."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.postgres import PostgresSaver


@contextmanager
def postgres_checkpointer(connection_string: str) -> Iterator[PostgresSaver]:
    """Open and initialize the durable production checkpointer."""

    with PostgresSaver.from_conn_string(connection_string) as saver:
        saver.setup()
        yield saver
