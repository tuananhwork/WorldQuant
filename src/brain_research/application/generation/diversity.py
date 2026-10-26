"""Diversity selection for validated LLM expressions."""

from __future__ import annotations

import re


def _select_diverse_expressions(expressions: list[str], limit: int) -> list[str]:
    """Select valid expressions using quality-neutral novelty rather than keyword bias."""
    if limit <= 0:
        return []
    remaining = list(dict.fromkeys(expressions))
    selected: list[str] = []
    token_sets = {
        expr: set(re.findall(r"[A-Za-z_][A-Za-z0-9_]*", expr.lower()))
        for expr in remaining
    }
    while remaining and len(selected) < limit:
        if not selected:
            chosen = remaining[0]
        else:
            chosen = max(
                remaining,
                key=lambda expr: min(
                    1.0
                    - (
                        len(token_sets[expr] & token_sets[other])
                        / max(1, len(token_sets[expr] | token_sets[other]))
                    )
                    for other in selected
                ),
            )
        selected.append(chosen)
        remaining.remove(chosen)
    return selected
