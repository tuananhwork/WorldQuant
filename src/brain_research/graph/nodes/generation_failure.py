"""Classification of generation failures from provider error messages."""

from __future__ import annotations

import re

_RATE_LIMITED = re.compile(r"\b429\b|rate[\s_-]?limit", re.IGNORECASE)
_AUTH_REQUIRED = re.compile(r"auth_required|authentication required", re.IGNORECASE)
_INFRASTRUCTURE = re.compile(
    r"\b(?:302|429|502|503|504)\b"
    r"|rate[\s_-]?limit|service[\s_-]?unavailable|provider[\s_-]?unavailable"
    r"|connection|timeout|timed out|auth_required|authentication required",
    re.IGNORECASE,
)


def is_rate_limited(message: str) -> bool:
    return _RATE_LIMITED.search(message) is not None


def is_auth_required(message: str) -> bool:
    return _AUTH_REQUIRED.search(message) is not None


def is_infrastructure_error(message: str) -> bool:
    return _INFRASTRUCTURE.search(message) is not None
