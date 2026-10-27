"""Ports for external services.

Adapters implement these protocols; graph nodes depend on the protocols and
therefore remain testable without a live browser, LLM, or database server.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any, Protocol

from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import (
    SimulationRequest,
    SimulationResult,
    SubmissionRecord,
    SubmissionRequest,
)

LeaseRenewer = Callable[[], None]


class BrowserOperationTimeoutError(Exception):
    """Raised when an external browser operation has no reconciled result."""

    def __init__(
        self,
        operation_key: str,
        message: str = "browser operation timed out",
    ) -> None:
        super().__init__(f"{message}: {operation_key}")
        self.operation_key = operation_key


class BrowserContractError(Exception):
    """Raised when a browser response violates the adapter contract."""


class BrowserAuthenticationRequiredError(BrowserContractError):
    """Raised when the active browser session is no longer authenticated."""


class BrowserAdapter(Protocol):
    """Allowlisted browser operations used by the graph."""

    def simulate(self, request: SimulationRequest) -> SimulationResult:
        """Run/read/reconcile a simulation without submitting an alpha."""

    def simulate_batch(
        self,
        requests: Sequence[SimulationRequest],
        settings: dict[str, Any] | None = None,
        max_concurrency: int | None = None,
        *,
        max_workers: int | None = None,
    ) -> list[SimulationResult]:
        """Run/read/reconcile multiple simulations concurrently or sequentially."""

    def check_submission(
        self,
        alpha_id: str,
        client: Any = None,
        poll_pending: bool = True,
        timeout: float | None = None,
        poll_interval: float = 3.0,
    ) -> dict[str, Any]:
        """Check alpha submission criteria via /check endpoint before submitting."""

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
        """Submit only after the graph has completed policy preflight."""


class SimulationStore(Protocol):
    """Durable idempotency boundary for browser simulation operations."""

    def get_simulation(self, operation_key: str) -> SimulationResult | None:
        """Return a prior simulation reservation/result, if any."""

    def reserve_simulation(
        self,
        *,
        operation_key: str,
        candidate_id: str,
        settings: dict[str, str],
    ) -> tuple[SimulationResult, bool]:
        """Reserve once; return ``(record, created)`` atomically."""

    def complete_simulation(self, result: SimulationResult) -> SimulationResult:
        """Reconcile a reserved simulation result durably."""


class SubmissionStore(Protocol):
    """Atomic idempotency store for external submission operations."""

    def get(self, operation_key: str) -> SubmissionRecord | None:
        """Return the existing operation, if any."""

    def create_pending(self, record: SubmissionRecord) -> tuple[SubmissionRecord, bool]:
        """Create once; return ``(record, created)`` atomically."""

    def update(
        self,
        operation_key: str,
        *,
        status: SubmissionStatus,
        external_id: str | None = None,
        evidence_refs: Sequence[str] = (),
        **kwargs: Any,
    ) -> SubmissionRecord:
        """Update the durable operation state."""

    def list_submitted(self) -> list[SubmissionRecord]:
        """Return all known submitted alpha operations."""
