"""Service to synchronize submitted alphas from WorldQuant BRAIN API into local durable storage."""

from __future__ import annotations

import hashlib
import logging

logger = logging.getLogger(__name__)


def _compute_str_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
