"""Iteration helpers split from workflow."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def next_iteration_id(current_iteration_id: str | None) -> str:
    """Increment iteration ID safely (e.g. 'iteration-1' -> 'iteration-2')."""
    if not current_iteration_id:
        return "iteration-1"
    if (
        "-" in current_iteration_id
        and current_iteration_id.rsplit("-", 1)[-1].isdigit()
    ):
        prefix, num_str = current_iteration_id.rsplit("-", 1)
        return f"{prefix}-{int(num_str) + 1}"
    if current_iteration_id.isdigit():
        return f"iteration-{int(current_iteration_id) + 1}"
    return f"{current_iteration_id}-iter"
