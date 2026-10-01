"""Utility functions and dynamic dataset field helpers for alpha agent submodules."""

from __future__ import annotations

import hashlib
import re
from typing import Any

import httpx


def _is_timeout_error(exc: BaseException) -> bool:
    """Check if exception represents a network, socket, or provider timeout."""
    if isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        return True
    cause = getattr(exc, "__cause__", None)
    if cause and isinstance(cause, (TimeoutError, httpx.TimeoutException)):
        return True
    exc_type = type(exc).__name__.lower()
    cause_type = type(cause).__name__.lower() if cause else ""
    if "timeout" in exc_type or "timeout" in cause_type:
        return True
    msg = str(exc).lower()
    cause_msg = str(cause).lower() if cause else ""
    return (
        "readtimeout" in msg
        or "readtimeout" in cause_msg
        or "timed out" in msg
        or "timed out" in cause_msg
        or "timeout" in msg
        or "timeout" in cause_msg
    )


def _safe_candidate_id(
    base_id: str | None = None,
    action: str = "cand",
    extra: str = "",
    max_len: int = 48,
) -> str:
    """Generate a safe bounded candidate ID."""
    clean_root = "cand"
    if base_id:
        clean_root = re.split(
            r"-(?:jump|plan|opt|rob|cross|cr\d+|refine|smut|inv|mut)", base_id
        )[0][:12]
        clean_root = re.sub(r"[^a-zA-Z0-9_]", "", clean_root) or "cand"
    seed_str = f"{base_id}_{action}_{extra}"
    entropy_hash = hashlib.sha256(seed_str.encode("utf-8")).hexdigest()[:8]
    action_tag = action[:6]
    candidate_id = f"{clean_root}-{action_tag}-{entropy_hash}"
    if len(candidate_id) > max_len:
        candidate_id = candidate_id[:max_len]
    return candidate_id


def _get_dynamic_dataset_fields() -> frozenset[str]:
    try:
        from brain_research.domain.alpha import default_catalog

        return frozenset(f.name for f in default_catalog().fields)
    except Exception:
        return frozenset()


EXTENDED_DATASET_FIELDS: frozenset[str] = _get_dynamic_dataset_fields()

_MUTATION_FEEDBACK_MAX_CHARS = 2048
_MUTATION_FEEDBACK_MAX_ITEMS = 8
_MUTATION_FEEDBACK_ITEM_MAX_CHARS = 256


def _bound_feedback_items(values: list[str] | None) -> list[str]:
    """Normalize analysis feedback before it reaches mutation heuristics."""

    if not values:
        return []
    bounded: list[str] = []
    for value in values:
        item = str(value).strip()[:_MUTATION_FEEDBACK_ITEM_MAX_CHARS]
        if item and item not in bounded:
            bounded.append(item)
        if len(bounded) >= _MUTATION_FEEDBACK_MAX_ITEMS:
            break
    return bounded


def sanitize_lineage(lineage: Any) -> list[str]:
    """Ensure candidate.lineage array only contains candidate IDs and brief action codes <= 128 chars.
    Strips raw diagnostic feedback text (ANALYZE_FEEDBACK, reflection_feedback, long prose)
    to prevent context rot.
    """
    clean: list[str] = []
    if not lineage:
        return clean
    for item in lineage:
        if not item or not isinstance(item, str):
            continue
        s = item.strip()
        if not s:
            continue
        if (
            "ANALYZE_FEEDBACK:" in s
            or "reflection_feedback:" in s
            or "REFLECTION_DIRECTIVE:" in s
            or len(s) > 128
        ):
            prefix = s.split(":")[0] if ":" in s else "remediation"
            if len(prefix) <= 64 and prefix not in clean:
                clean.append(prefix)
            continue
        if s not in clean:
            clean.append(s)
    return clean


def _bound_mutation_feedback(
    reflection_feedback: str | None,
    diagnostic_culprits: list[str] | None,
    reflection_directives: list[str] | None,
) -> tuple[str | None, list[str], list[str]]:
    """Build a small, deterministic context for existing mutation logic."""

    feedback = (
        str(reflection_feedback).strip()[:_MUTATION_FEEDBACK_MAX_CHARS]
        if reflection_feedback
        else ""
    )
    culprits = _bound_feedback_items(diagnostic_culprits)
    directives = _bound_feedback_items(reflection_directives)
    sections = []
    if feedback:
        sections.append(f"reflection_feedback: {feedback}")
    if culprits:
        sections.append(f"diagnostic_culprits: {', '.join(culprits)}")
    if directives:
        sections.append(f"reflection_directives: {', '.join(directives)}")
    context = "\n".join(sections)[:_MUTATION_FEEDBACK_MAX_CHARS]
    return (context or None), culprits, directives


