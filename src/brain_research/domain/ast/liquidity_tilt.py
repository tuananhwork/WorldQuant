"""Liquidity tilt of a FASTEXPR signal (ADR-219 amendment, 2026-10-30).

LOW_SUB_UNIVERSE_SHARPE fails when an alpha's edge lives in the less liquid names of its
universe. Multiplying the signal by a positive liquidity rank keeps its sign and ordering
within a liquidity bucket while moving weight toward liquid names, which is what the check
measures. Strong alphas blocked only by this check kept Sharpe under LLM refinement but
never cleared it; a tilt cleared it live. Like polarity inversion, this is a check-targeted
deterministic transform; structural changes stay with the LLM modeler.
"""

from __future__ import annotations

from collections.abc import Collection

__all__ = ["LIQUIDITY_TILT_CHECK", "liquidity_tilt_variants"]

LIQUIDITY_TILT_CHECK = "LOW_SUB_UNIVERSE_SHARPE"

# (field, exponent): the strong tilt that cleared the check live, then a mild one on another
# liquidity measure for signals the strong tilt over-bends. Two, so an optimizer step with a
# budget of about four simulations still tries the LLM modeler's variants.
_TILTS: tuple[tuple[str, int], ...] = (("cap", 2), ("adv20", 1))


def liquidity_tilt_variants(
    expression: str, available_fields: Collection[str]
) -> list[str]:
    """Return ``multiply(expr, rank(f))`` / ``multiply(expr, power(rank(f), 2))`` tilts."""
    base = expression.strip()
    variants: list[str] = []
    for field, exponent in _TILTS:
        if field not in available_fields:
            continue
        weight = (
            f"rank({field})" if exponent == 1 else f"power(rank({field}), {exponent})"
        )
        variants.append(f"multiply({base}, {weight})")
    return variants
