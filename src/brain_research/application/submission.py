"""Submission preflight and idempotency service."""

from __future__ import annotations

import hashlib
import json

from brain_research.application.contracts import BrowserAdapter, SubmissionStore
from brain_research.domain.models import (
    SubmissionRecord,
    SubmissionRequest,
    SubmissionStatus,
)


class SubmissionBlockedError(Exception):
    """Raised when policy does not permit a submission."""


def request_hash(request: SubmissionRequest) -> str:
    """Create a stable hash without including secrets."""

    encoded = json.dumps(
        request.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


class SubmissionService:
    """Execute at most one browser write for each idempotency key."""

    def __init__(self, store: SubmissionStore, browser: BrowserAdapter) -> None:
        self._store = store
        self._browser = browser

    def submit(self, request: SubmissionRequest) -> SubmissionRecord:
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
