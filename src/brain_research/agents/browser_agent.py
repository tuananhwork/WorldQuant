"""Browser capability boundary for simulation, reconciliation, and submit."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from brain_research.application.contracts import BrowserAdapter
from brain_research.domain.models_execution import (
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
)


class BrowserAgent(BrowserAdapter):
    """Expose only the allowlisted browser adapter methods to the graph."""

    def __init__(self, adapter: BrowserAdapter) -> None:
        self.adapter = adapter

    @property
    def simulation_cache(self) -> Any | None:
        """Expose simulation cache if provided by the adapter."""
        return getattr(self.adapter, "simulation_cache", None)

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        return self.adapter.simulate(request)

    # Read-only self-correlation sources used by the evaluation gate. Without them the
    # gate saw neither the platform check nor the local estimate (always UNAVAILABLE).
    def fetch_alpha_check(self, alpha_id: str) -> dict[str, Any]:
        fetch = getattr(self.adapter, "fetch_alpha_check", None)
        return fetch(alpha_id) if callable(fetch) else {}

    def local_self_correlation(self, alpha_id: str) -> tuple[float, str | None] | None:
        local = getattr(self.adapter, "local_self_correlation", None)
        return local(alpha_id) if callable(local) else None

    def daily_pnl_ready(self, alpha_id: str) -> bool | None:
        ready = getattr(self.adapter, "daily_pnl_ready", None)
        return ready(alpha_id) if callable(ready) else None

    def simulate_batch(
        self,
        requests: Sequence[SimulationRequest],
        settings: dict[str, Any] | None = None,
        max_concurrency: int | None = None,
        *,
        max_workers: int | None = None,
    ) -> list[SimulationResult]:
        if not requests:
            return []
        res = self.adapter.simulate_batch(
            requests,
            settings=settings,
            max_concurrency=max_concurrency,
            max_workers=max_workers,
        )
        return list(res)

    def check_submission(
        self,
        alpha_id: str,
        client: Any = None,
        poll_pending: bool = True,
        timeout: float | None = None,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        if hasattr(self.adapter, "check_submission"):
            res = getattr(self.adapter, "check_submission")(
                alpha_id,
                client=client,
                poll_pending=poll_pending,
                timeout=timeout,
                poll_interval=poll_interval,
            )
            return dict(res) if isinstance(res, dict) else {}
        return {}

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        return self.adapter.submit(request)
