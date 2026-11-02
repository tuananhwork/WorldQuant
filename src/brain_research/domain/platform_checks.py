"""Mechanics of the WorldQuant BRAIN submission checks, as the official documentation states them.

Source: ``data/tutorials/markdown/interpret-results/alpha-submission.md`` and
``how-pass-sub-universe-test.md``. Prompt builders render these values; no prompt carries a
literal copy (LLM_PROMPT_RULES principle 4). Evaluation thresholds stay in ``EvaluationPolicy``.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Final

# Sub-universe test: sub_sharpe >= FACTOR * sqrt(sub_size / alpha_size) * alpha_sharpe.
SUB_UNIVERSE_SHARPE_FACTOR: Final[float] = 0.75
# Weight test: maximum weight of any single instrument.
MAX_SINGLE_INSTRUMENT_WEIGHT: Final[float] = 0.10
# Self-correlation test: PnL correlation limit with the user's submitted alphas, and the
# Sharpe margin over every correlated alpha that still qualifies a correlated alpha.
SELF_CORRELATION_LIMIT: Final[float] = 0.70
SELF_CORRELATION_SHARPE_MARGIN: Final[float] = 0.10


@dataclass(frozen=True)
class SubmissionMinima:
    """Official Sharpe and Fitness minima for one delay (both strict: value must exceed)."""

    sharpe: float
    fitness: float


# Official minima by delay ("Clear these tests before submitting an Alpha").
SUBMISSION_MINIMA_BY_DELAY: Final[dict[int, SubmissionMinima]] = {
    0: SubmissionMinima(sharpe=2.0, fitness=1.3),
    1: SubmissionMinima(sharpe=1.25, fitness=1.0),
}

_UNIVERSE_SIZE = re.compile(r"^TOP(\d+)", re.IGNORECASE)


def submission_minima(delay: int) -> SubmissionMinima | None:
    """Official minima for ``delay``; ``None`` for a delay the documentation does not cover."""
    return SUBMISSION_MINIMA_BY_DELAY.get(int(delay))


def universe_size(universe: str | None) -> int | None:
    """Instrument count of a ``TOP<N>`` universe; ``None`` for other universe names."""
    match = _UNIVERSE_SIZE.match(str(universe or "").strip())
    return int(match.group(1)) if match else None


def sub_universe_sharpe_limit(
    alpha_sharpe: float, alpha_universe_size: int, sub_universe_size: int
) -> float:
    """The sub-universe Sharpe an alpha must reach; it scales with the alpha's own Sharpe."""
    if alpha_universe_size <= 0 or sub_universe_size <= 0:
        raise ValueError("universe sizes must be positive")
    ratio = sub_universe_size / alpha_universe_size
    return float(SUB_UNIVERSE_SHARPE_FACTOR * math.sqrt(ratio) * float(alpha_sharpe))


def thresholds_below_platform_minima(
    min_sharpe: float | None, min_fitness: float | None, delays: list[int]
) -> list[str]:
    """Delays whose official minima are stricter than the configured evaluation thresholds.

    The evaluation policy is one threshold set for every simulation; a Delay-0 preset under
    Delay-1 thresholds would harvest alphas the platform refuses.
    """
    warnings: list[str] = []
    for delay in sorted(set(delays)):
        minima = submission_minima(delay)
        if minima is None:
            continue
        if min_sharpe is not None and min_sharpe < minima.sharpe:
            warnings.append(
                f"delay {delay}: evaluation min Sharpe {min_sharpe:g} < platform {minima.sharpe:g}"
            )
        if min_fitness is not None and min_fitness < minima.fitness:
            warnings.append(
                f"delay {delay}: evaluation min Fitness {min_fitness:g} < platform {minima.fitness:g}"
            )
    return warnings
