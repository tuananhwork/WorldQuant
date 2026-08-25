"""Hash-chained audit event helper."""

from __future__ import annotations

import hashlib
import json

from brain_research.domain.models import AuditEvent


class AuditLedger:
    """Create tamper-evident event payloads without storing secrets."""

    def __init__(self) -> None:
        self._previous_hash = "GENESIS"

    def append(
        self,
        *,
        event_id: str,
        run_id: str,
        node: str,
        event_type: str,
        payload: dict[str, object],
    ) -> AuditEvent:
        safe_payload = {"payload": payload, "previous_hash": self._previous_hash}
        event_hash = hashlib.sha256(
            json.dumps(safe_payload, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        event = AuditEvent(
            event_id=event_id,
            run_id=run_id,
            node=node,
            event_type=event_type,
            payload={
                **payload,
                "previous_hash": self._previous_hash,
                "event_hash": event_hash,
            },
        )
        self._previous_hash = event_hash
        return event
