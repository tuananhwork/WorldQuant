"""Shared helpers for the optimizer split modules."""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)


def calculate_composite_fitness_score(
    metrics: dict[str, float], passed: bool = False
) -> float:
    """Calculate multi-objective composite fitness score for alpha ranking.

    - Higher Sharpe and square root of Fitness scale the score.
    - Trade margin >= 10 bps yields positive scaling bonus.
    - Passing 100% of platform criteria provides a decisive multiplier.
    - Turnover scaling applies gentle penalization for high churn (> 35%).
    """
    sharpe = float(metrics.get("sharpe", 0.0) or 0.0)
    if sharpe <= 0.0:
        return 0.0
    fitness = max(float(metrics.get("fitness", 0.0) or 0.0), 0.0)
    turnover = max(float(metrics.get("turnover", 0.0) or 0.0), 0.01)
    margin_bps = float(metrics.get("margin", 0.0) or 0.0) * 10000.0

    margin_bonus = (
        1.0 + min(max(margin_bps / 10.0, 0.0), 0.5) if margin_bps > 0 else 0.8
    )
    turnover_scaling = 1.0 / (1.0 + 0.25 * max(turnover - 0.125, 0.0))
    base_score = sharpe * (fitness**0.5) * margin_bonus * turnover_scaling
    return float(max(base_score * 1.5 if passed else base_score, 0.0))
