"""Secret-free local notifications for operator-visible terminal states."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


class LocalNotificationSink:
    """Append compact JSONL notifications without persisting sensitive state."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def emit(
        self,
        *,
        run_id: str,
        status: str,
        event_type: str,
        candidate_id: str | None = None,
    ) -> None:
        payload = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "run_id": run_id,
            "status": status,
            "event_type": event_type,
            "candidate_id": candidate_id,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, sort_keys=True) + "\n")
