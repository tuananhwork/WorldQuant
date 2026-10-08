"""Central registry for discovering and managing LLM tasks (ADR-197)."""

from __future__ import annotations

from typing import Any

_TASK_REGISTRY: dict[str, Any] = {}


def register_task(name: str, task: Any) -> None:
    """Register an LLM task instance."""
    _TASK_REGISTRY[name] = task


def get_task(name: str) -> Any | None:
    """Retrieve an LLM task instance by name."""
    return _TASK_REGISTRY.get(name)


def list_tasks() -> list[str]:
    """List all registered LLM task names."""
    return sorted(_TASK_REGISTRY.keys())
