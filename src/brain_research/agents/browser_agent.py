"""Browser capability boundary for simulation, reconciliation, and submit."""

from __future__ import annotations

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

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        return self.adapter.submit(request)
