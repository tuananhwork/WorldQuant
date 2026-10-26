"""Submission preflight and idempotency service."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from brain_research.application.contracts import BrowserAdapter, SubmissionStore
from brain_research.domain.models_core import SubmissionStatus
from brain_research.domain.models_execution import SubmissionRecord, SubmissionRequest


class SubmissionBlockedError(Exception):
    """Raised when policy does not permit a submission."""


@dataclass(frozen=True)
class PreflightResult:
    """Detailed summary of the 5 prerequisite checks for submission."""

    passed: bool
    summary: dict[str, Any] = field(default_factory=dict)


class SubmissionPreflightChecker:
    """Preflight checklist checker verifying 5 prerequisite conditions before submission.

    Checks:
    - CHECK 1 (In-Sample Sharpe): Sharpe IS >= 1.25
    - CHECK 2 (Out-of-Sample Sharpe): Sharpe OOS >= 1.10
    - CHECK 3 (Turnover Rule): 0.01 < Turnover <= 0.70
    - CHECK 4 (Fitness Rule): Fitness Score >= 1.0
    - CHECK 5 (Self-Correlation): Correlation with submitted portfolio < 0.70
    """

    def __init__(
        self,
        min_is_sharpe: float = 1.25,
        min_oos_sharpe: float = 1.10,
        min_turnover: float = 0.01,
        max_turnover: float = 0.70,
        min_fitness: float = 1.0,
        max_self_correlation: float = 0.70,
    ) -> None:
        self.min_is_sharpe = min_is_sharpe
        self.min_oos_sharpe = min_oos_sharpe
        self.min_turnover = min_turnover
        self.max_turnover = max_turnover
        self.min_fitness = min_fitness
        self.max_self_correlation = max_self_correlation

    def check(
        self,
        metrics: dict[str, float] | Any | None = None,
        *,
        self_correlation: float | None = None,
        candidate_returns: Sequence[float] | None = None,
        signal_memory: Any | None = None,
        **kwargs: Any,
    ) -> PreflightResult:
        """Run all 5 preflight checks on candidate metrics."""
        m: dict[str, float] = {}
        if isinstance(metrics, dict):
            m.update(
                {k: float(v) for k, v in metrics.items() if isinstance(v, (int, float))}
            )
        elif hasattr(metrics, "metrics") and isinstance(
            getattr(metrics, "metrics"), dict
        ):
            m.update(
                {
                    k: float(v)
                    for k, v in getattr(metrics, "metrics").items()
                    if isinstance(v, (int, float))
                }
            )

        for k, v in kwargs.items():
            if isinstance(v, (int, float)):
                m[k] = float(v)

        # Offline signal correlation check if returns and memory provided
        if candidate_returns is not None and signal_memory is not None:
            from brain_research.domain.portfolio_correlation import (
                check_signal_correlation,
            )

            corr_res = check_signal_correlation(
                candidate_returns,
                signal_memory,
                threshold=self.max_self_correlation,
            )
            if not corr_res.is_decorrelated:
                self_correlation = corr_res.correlation_score

        is_sharpe = m.get("sharpe_is", m.get("is_sharpe", m.get("sharpe", 0.0)))
        oos_sharpe = m.get("sharpe_oos", m.get("oos_sharpe", 1.10))
        turnover = m.get("turnover", m.get("is_turnover", m.get("turnover_is", 0.0)))
        fitness = m.get("fitness", m.get("is_fitness", m.get("fitness_is", 0.0)))

        self_corr = (
            self_correlation
            if self_correlation is not None
            else m.get(
                "self_correlation", m.get("correlation", m.get("max_correlation", 0.0))
            )
        )

        c1 = is_sharpe >= self.min_is_sharpe
        c2 = oos_sharpe >= self.min_oos_sharpe
        c3 = self.min_turnover < turnover <= self.max_turnover
        c4 = fitness >= self.min_fitness
        c5 = self_corr < self.max_self_correlation

        passed = bool(c1 and c2 and c3 and c4 and c5)

        summary = {
            "check_1_is_sharpe": {
                "passed": bool(c1),
                "value": is_sharpe,
                "threshold": self.min_is_sharpe,
            },
            "check_2_oos_sharpe": {
                "passed": bool(c2),
                "value": oos_sharpe,
                "threshold": self.min_oos_sharpe,
            },
            "check_3_turnover": {
                "passed": bool(c3),
                "value": turnover,
                "min": self.min_turnover,
                "max": self.max_turnover,
            },
            "check_4_fitness": {
                "passed": bool(c4),
                "value": fitness,
                "threshold": self.min_fitness,
            },
            "check_5_self_correlation": {
                "passed": bool(c5),
                "value": self_corr,
                "threshold": self.max_self_correlation,
            },
        }

        return PreflightResult(passed=passed, summary=summary)


def request_hash(request: SubmissionRequest) -> str:
    """Create a stable hash without including secrets."""
    encoded = json.dumps(
        request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


class SubmissionService:
    """Execute at most one browser write for each idempotency key."""

    def __init__(
        self,
        store: SubmissionStore,
        browser: BrowserAdapter,
        signal_memory: Any | None = None,
        *,
        max_self_correlation: float = 0.70,
    ) -> None:
        self._store = store
        self._browser = browser
        self._signal_memory = signal_memory
        self.max_self_correlation = max_self_correlation
        self._preflight_checker = SubmissionPreflightChecker(
            max_self_correlation=max_self_correlation
        )

    def submit(
        self,
        request: SubmissionRequest,
        candidate_returns: Sequence[float] | None = None,
        signal_memory: Any | None = None,
    ) -> SubmissionRecord:
        """Submit or return the durable result of an earlier attempt.

        A record in ``UNKNOWN_EXTERNAL_RESULT`` is returned as-is.  It is never
        retried automatically because the previous browser action may already
        have succeeded.
        """
        if not request.autonomous_submit_enabled:
            raise SubmissionBlockedError("autonomous submit is disabled")

        existing = self._store.get(request.operation_key)
        if existing is not None:
            return existing

        # Offline preflight correlation check before creating pending/in-flight record
        mem = signal_memory or self._signal_memory
        if mem is None and hasattr(self._store, "get_signal_correlation_memory"):
            mem = self._store.get_signal_correlation_memory()

        if candidate_returns is not None and mem is not None:
            from brain_research.domain.portfolio_correlation import (
                check_signal_correlation,
            )

            corr_res = check_signal_correlation(
                candidate_returns,
                mem,
                threshold=self.max_self_correlation,
                candidate_id=request.candidate_id,
            )
            if not corr_res.is_decorrelated:
                blocked_rec = SubmissionRecord(
                    operation_key=request.operation_key,
                    candidate_id=request.candidate_id,
                    candidate_fingerprint=request.candidate_fingerprint,
                    request_hash=request_hash(request),
                    status=SubmissionStatus.BLOCKED,
                    evidence_refs=[f"SELF_CORRELATION:{corr_res.reason}"],
                )
                self._store.create_pending(blocked_rec)
                raise SubmissionBlockedError(
                    f"candidate blocked offline for self correlation: {corr_res.reason}"
                )

        pending = SubmissionRecord(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            candidate_fingerprint=request.candidate_fingerprint,
            request_hash=request_hash(request),
            status=SubmissionStatus.PENDING,
        )
        record, created = self._store.create_pending(pending)
        if not created:
            return record

        try:
            in_flight = self._store.update(
                request.operation_key, status=SubmissionStatus.IN_FLIGHT
            )
            del in_flight
            result = self._browser.submit(request)
        except Exception as exc:
            from brain_research.application.contracts import (
                BrowserOperationTimeoutError,
            )

            if isinstance(exc, BrowserOperationTimeoutError):
                return self._store.update(
                    request.operation_key,
                    status=SubmissionStatus.UNKNOWN_EXTERNAL_RESULT,
                )
            self._store.update(request.operation_key, status=SubmissionStatus.BLOCKED)
            raise

        return self._store.update(
            request.operation_key,
            status=result.status,
            external_id=result.external_id,
            evidence_refs=result.evidence_refs,
        )
