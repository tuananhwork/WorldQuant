"""Local SQLite checkpointer factory; production can inject PostgreSQL saver."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from langgraph.checkpoint.sqlite import SqliteSaver


@contextmanager
def sqlite_checkpointer(path: str) -> Iterator[SqliteSaver]:
    """Open and initialize a durable local checkpointer."""

    with SqliteSaver.from_conn_string(path) as saver:
        saver.setup()
        yield saver
