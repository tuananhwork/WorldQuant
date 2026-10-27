"""Pipeline mode helpers split from pipeline_intent_mapper."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def normalize_pipeline_mode(mode: object | None, *, default: str = "enforced") -> str:
    """Normalize rollout labels without allowing unknown modes to bypass gates."""

    normalized = str(mode or default).strip().lower()
    if normalized in {"live", "production", "real"}:
        return "enforced"
    if normalized in {"shadow", "canary", "enforced"}:
        return normalized
    return "enforced"
