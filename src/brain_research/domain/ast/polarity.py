"""Polarity inversion of a FASTEXPR signal (ADR-219 amendment, 2026-10-29).

Negating an alpha's weights is information-preserving: |Sharpe|, turnover and weight
dispersion are unchanged, so a strongly negative signal is a strongly positive one with the
sign the hypothesis guessed wrong. This is the single deterministic transform allowed on
expressions; structural changes stay with the LLM modeler.
"""

from __future__ import annotations

from brain_research.domain.ast.parser import parse_fast_expr

__all__ = ["POLARITY_INVERSION_TAG", "invert_polarity"]

POLARITY_INVERSION_TAG = "polarity_inversion"


def invert_polarity(expression: str) -> str:
    """Return ``subtract(0, expr)``, or ``X`` when ``expr`` is already ``subtract(0, X)``."""
    node = parse_fast_expr(expression)
    children = node.children or node.args or []
    if (
        str(node.value or node.name or "").lower() == "subtract"
        and len(children) == 2
        and children[0].kind == "number"
        and float(children[0].value) == 0.0
    ):
        return children[1].to_expr()
    return f"subtract(0, {expression.strip()})"
