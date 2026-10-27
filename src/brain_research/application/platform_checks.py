"""Fresh platform checks for a simulated alpha, merged into the stored simulation checks."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

SELF_CORRELATION = "SELF_CORRELATION"


@dataclass(frozen=True)
class PlatformCheckSnapshot:
    """Checks to persist for an alpha plus the platform's self-correlation verdict."""

    checks: list[dict[str, Any]]
    self_correlation: float | None = None
    self_correlation_failed: bool = False


def refresh_platform_checks(
    browser: Any | None, alpha_id: str | None, stored_checks: list[dict[str, Any]]
) -> PlatformCheckSnapshot:
    """Overlay the platform's current checks on the stored ones.

    [FALLBACK:PLATFORM_CHECKS_UNAVAILABLE] Missing browser, network failure or an empty reply
    leaves the stored checks untouched; the platform enforces correlation again on submit.
    """
    fetch = getattr(browser, "fetch_alpha_check", None)
    if not callable(fetch) or not alpha_id:
        return PlatformCheckSnapshot(checks=list(stored_checks))
    try:
        remote: dict[str, dict[str, Any]] = fetch(alpha_id)
    except Exception as exc:
        logger.warning("Platform checks unavailable for alpha %s: %s", alpha_id, exc)
        return PlatformCheckSnapshot(checks=list(stored_checks))
    if not remote:
        return PlatformCheckSnapshot(checks=list(stored_checks))

    merged = [dict(remote.get(str(c.get("name")), c)) for c in stored_checks]
    known = {str(c.get("name")) for c in stored_checks}
    merged.extend(dict(c) for name, c in remote.items() if name not in known)

    verdict = remote.get(SELF_CORRELATION, {})
    value = verdict.get("value")
    return PlatformCheckSnapshot(
        checks=merged,
        self_correlation=float(value) if isinstance(value, (int, float)) else None,
        self_correlation_failed=verdict.get("result") == "FAIL",
    )
