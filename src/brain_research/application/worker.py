"""Long-running bounded worker for autonomous research iterations."""

from __future__ import annotations

from collections.abc import Callable
from time import sleep
from typing import Protocol
from uuid import uuid4

from brain_research.application.notifications import NotificationManager
from brain_research.config import Settings
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import GraphStateModel


class RunService(Protocol):
    """Small service surface needed by the worker and its tests."""

    @property
    def settings(self) -> Settings:
        """Return the worker settings."""

    @property
    def stop(self) -> StopSwitch:
        """Return the emergency-stop switch."""

    def run_loop(
        self,
        *,
        source_uris: list[str] | None = None,
        run_id: str | None = None,
        max_iterations: int | None = None,
    ) -> list[GraphStateModel]:
        """Run one bounded batch of iterations."""

    def close(self) -> None:
        """Release service resources."""

    def record_worker_failure(self, *, run_id: str, error_code: str) -> GraphStateModel:
        """Persist a worker-level failure outside the graph."""


class StopSwitch(Protocol):
    """The worker only needs to inspect the emergency-stop switch."""

    def is_set(self) -> bool:
        """Return whether the emergency stop is active."""


class AutonomousWorker:
    """Continuously schedule bounded runs until a safe stop condition occurs.

    Each call to ``run_loop`` remains bounded by the run policy.  The outer
    worker may continue after a successfully completed run, but stops on a
    blocked, paused, rate-limited, authentication-required, failed, or
    ambiguous result so an operator can inspect the durable evidence first.
    """

    def __init__(
        self,
        service: RunService,
        *,
        sleep_fn: Callable[[float], None] = sleep,
        notification_manager: NotificationManager | None = None,
    ) -> None:
        self.service = service
        self.sleep_fn = sleep_fn
        self.notification_manager = notification_manager

    def run_forever(
        self,
        *,
        source_uris: list[str] | None = None,
        max_cycles: int | None = None,
    ) -> list[GraphStateModel]:
        """Run successive bounded batches until stop, terminal error, or SIGINT.

        ``max_cycles`` is intended for smoke tests and controlled pilots.  In
        normal worker mode it is left unset; every individual batch is still
        bounded by the configured iteration, duration, quota, and LLM budgets.
        """
        if not self.service.settings.research_loop_enabled:
            raise RuntimeError("research loop is disabled by policy")
        if max_cycles is not None and max_cycles < 1:
            raise ValueError("max_cycles must be positive when provided")

        results: list[GraphStateModel] = []
        cycles = 0
        consecutive_failures = 0
        while max_cycles is None or cycles < max_cycles:
            if self.service.stop.is_set():
                break

            run_id = f"worker-{uuid4()}"
            try:
                batch = self.service.run_loop(
                    source_uris=source_uris,
                    run_id=run_id,
                )
            except Exception as exc:  # noqa: BLE001 - circuit breaker boundary
                cycles += 1
                consecutive_failures += 1
                error_code = f"WORKER_EXCEPTION:{type(exc).__name__}"
                results.append(
                    self.service.record_worker_failure(
                        run_id=run_id,
                        error_code=error_code,
                    )
                )
                if (
                    consecutive_failures
                    >= self.service.settings.research_worker_max_failures
                    or (max_cycles is not None and cycles >= max_cycles)
                ):
                    break
                self._sleep_bounded(
                    min(
                        self.service.settings.research_worker_backoff_seconds
                        * 2 ** (consecutive_failures - 1),
                        60,
                    )
                )
                continue
            results.extend(batch)
            cycles += 1
            consecutive_failures = 0
            if not batch or batch[-1].status != RunStatus.COMPLETED:
                break
            if max_cycles is not None and cycles >= max_cycles:
                break
            if self.service.stop.is_set():
                break
            self._sleep_bounded(self.service.settings.research_worker_interval_seconds)
        return results

    def _sleep_bounded(self, seconds: int) -> None:
        """Sleep in short chunks so emergency stop remains responsive."""
        remaining = max(0, seconds)
        while remaining and not self.service.stop.is_set():
            chunk = min(remaining, 60)
            self.sleep_fn(chunk)
            remaining -= chunk
