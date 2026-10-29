"""Shared helpers for the adapter split modules."""

from __future__ import annotations

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from brain_research.adapters.direct_api.catalog import (
    _optional_text,
)
from brain_research.adapters.direct_api.simulation import (
    _finite_metrics,
    _metric_sets,
    _safe_checks,
)

logger = logging.getLogger(__name__)


_MAX_SLOT_RETRIES = 6


class SimulationSlotGate:
    """Process-wide cap on in-flight platform simulations.

    Research lanes and optimizer workers each hold their own adapter, so the platform's
    concurrent-simulation limit has to be enforced across all of them, not per adapter.
    """

    def __init__(self, limit: int) -> None:
        self.limit = max(1, limit)
        self._slots = threading.BoundedSemaphore(self.limit)

    @contextmanager
    def slot(
        self,
        *,
        hold_on: tuple[type[BaseException], ...] = (),
        hold_seconds: float = 0.0,
    ) -> Iterator[None]:
        """Hold one slot; on a ``hold_on`` failure keep it ``hold_seconds`` longer.

        A local timeout does not stop the platform's simulation, which keeps occupying a
        platform slot; releasing ours at once made the next POST hit the platform limit.
        """
        self._slots.acquire()
        try:
            yield
        except hold_on:
            timer = threading.Timer(hold_seconds, self._slots.release)
            timer.daemon = True
            timer.start()
            raise
        except BaseException:
            self._slots.release()
            raise
        else:
            self._slots.release()

    def try_acquire(self) -> bool:
        """Probe whether a slot is free right now (does not keep it)."""
        acquired = self._slots.acquire(blocking=False)
        if acquired:
            self._slots.release()
        return acquired


_gate_lock = threading.Lock()
_shared_gate: SimulationSlotGate | None = None


def shared_simulation_gate(limit: int) -> SimulationSlotGate:
    """The process-wide gate, created on first use with ``limit`` slots."""
    global _shared_gate
    with _gate_lock:
        if _shared_gate is None:
            _shared_gate = SimulationSlotGate(limit)
        return _shared_gate


@dataclass
class _PostRetryState:
    """Retry counters for a POST: ordinary attempts and concurrent-slot waits."""

    attempt: int = 0
    slot_retries: int = 0


def _normalize_alpha_details(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize a raw alpha payload into metrics, checks, grade and dataset ids."""
    metric_sets = _metric_sets(item)
    if not metric_sets:
        is_block = item.get("is")
        os_block = item.get("os")
        candidate_sets: dict[str, Any] = {}
        if isinstance(is_block, dict):
            candidate_sets["is"] = is_block
        if isinstance(os_block, dict):
            candidate_sets["os"] = os_block
        metric_sets = _metric_sets(candidate_sets)

    metrics = (
        metric_sets.get("train")
        or metric_sets.get("is")
        or _finite_metrics(item.get("metrics"))
    )
    is_block_data = item.get("is")
    is_dict: dict[str, Any] = is_block_data if isinstance(is_block_data, dict) else {}
    checks = _safe_checks(is_dict.get("checks") or item.get("checks"))
    grade = _optional_text(
        item.get("grade")
        or item.get("quality")
        or is_dict.get("grade")
        or is_dict.get("quality")
    )

    return {
        "metrics": metrics,
        "metric_sets": metric_sets,
        "quality_grade": grade,
        "checks": checks,
        "train_dataset_id": _optional_text(
            item.get("train_dataset_id")
            or item.get("trainDatasetId")
            or item.get("isDatasetId")
        ),
        "test_dataset_id": _optional_text(
            item.get("test_dataset_id")
            or item.get("testDatasetId")
            or item.get("osDatasetId")
        ),
        "dateSubmitted": item.get("dateSubmitted"),
        "status": item.get("status"),
        "stage": item.get("stage"),
    }
