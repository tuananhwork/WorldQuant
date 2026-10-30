"""The fitness diagnosis names the term that actually binds.

WQ Fitness = Sharpe * sqrt(|returns| / max(turnover, 0.125)). Of 209 strong-Sharpe
simulations (Sharpe >= 1.0) that failed Fitness, 122 had turnover at or below 0.125, where
lowering turnover cannot raise Fitness; their median returns were 5.6% against ~9.5% needed.
The diagnosis still blamed high turnover, steering refinement toward more smoothing.
"""

from __future__ import annotations

import pytest

from brain_research.application.dynamic_diagnostic import build_simulation_diagnostics
from brain_research.domain.evaluation_submission import EvaluationPolicy

POLICY = EvaluationPolicy(version="p", min_sharpe=1.25, min_fitness=1.0)
FAIL = [{"name": "LOW_FITNESS", "result": "FAIL", "value": 0.8, "limit": 1.0}]


def _fitness_evidence(
    sharpe: float, turnover: float, returns: float, fitness: float
) -> dict:
    diags = build_simulation_diagnostics(
        FAIL,
        {
            "sharpe": sharpe,
            "fitness": fitness,
            "turnover": turnover,
            "returns": returns,
        },
        policy=POLICY,
    )
    fit = [d for d in diags if "fitness" in d.quantitative_evidence]
    assert fit, "a fitness diagnosis is expected"
    return fit[0].quantitative_evidence


def test_low_turnover_shortfall_is_attributed_to_returns() -> None:
    ev = _fitness_evidence(sharpe=1.63, turnover=0.059, returns=0.0418, fitness=0.91)

    assert ev["binding_constraint"] == "RETURNS"
    # Fitness 1.0 at Sharpe 1.63 with the 0.125 turnover floor needs 0.125 / 1.63^2.
    assert ev["required_returns"] == pytest.approx(0.125 / 1.63**2, rel=1e-3)


def test_high_turnover_shortfall_is_attributed_to_turnover() -> None:
    ev = _fitness_evidence(sharpe=1.76, turnover=0.25, returns=0.0649, fitness=0.86)

    assert ev["binding_constraint"] == "TURNOVER"
    # Turnover at which these returns would give Fitness 1.0: returns * Sharpe^2.
    assert ev["max_turnover_for_target"] == pytest.approx(0.0649 * 1.76**2, rel=1e-3)
