"""Browser capability boundary for simulation, reconciliation, and submit."""

from __future__ import annotations

from collections.abc import Sequence

from brain_research.application.contracts import BrowserAdapter
from brain_research.domain.models import (
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
)


class BrowserAgent(BrowserAdapter):
    """Expose only the allowlisted browser adapter methods to the graph."""

    def __init__(self, adapter: BrowserAdapter) -> None:
        self.adapter = adapter

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        return self.adapter.simulate(request)

    def simulate_batch(
        self,
        requests: Sequence[SimulationRequest],
        *,
        max_workers: int | None = None,
    ) -> list[SimulationResult]:
        if not requests:
            return []
        if hasattr(self.adapter, "simulate_batch"):
            try:
                res = getattr(self.adapter, "simulate_batch")(
                    requests, max_workers=max_workers
                )
            except TypeError:
                res = getattr(self.adapter, "simulate_batch")(requests)
            if res is not None:
                return list(res)
        return [self.adapter.simulate(req) for req in requests]

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        return self.adapter.submit(request)
