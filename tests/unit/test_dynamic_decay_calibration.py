from __future__ import annotations

from brain_research.agents.alpha_agent import calibrate_decay_window
from brain_research.application.analysis import AlphaDiagnosticEngine


def test_calibrate_decay_window_scaling():
    # Scaling existing ts_decay_linear
    expr1 = "group_neutralize(ts_decay_linear(rank(close), 8), industry)"
    calibrated1 = calibrate_decay_window(expr1, scale_factor=1.75)
    assert calibrated1 == "group_neutralize(ts_decay_linear(rank(close), 14), industry)"

    # Capped at max_decay
    expr2 = "ts_decay_linear(rank(close), 25)"
    calibrated2 = calibrate_decay_window(expr2, scale_factor=1.75, max_decay=30)
    assert calibrated2 == "ts_decay_linear(rank(close), 30)"

    # Wrapping if missing smoothing
    expr3 = "group_neutralize(rank(close), industry)"
    calibrated3 = calibrate_decay_window(expr3)
    assert calibrated3 == "group_neutralize(ts_decay_linear(rank(close), 15), industry)"

    expr4 = "rank(close)"
    calibrated4 = calibrate_decay_window(expr4)
    assert calibrated4 == "ts_decay_linear(rank(close), 15)"


def test_diagnostic_near_miss_fitness_detection():
    engine = AlphaDiagnosticEngine()

    # Near-miss case: high Sharpe, moderate fitness, elevated turnover
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = engine.attribute_faults(
        expression="group_neutralize(ts_decay_linear(rank(close), 8), industry)",
        metrics={"sharpe": 1.38, "fitness": 0.92, "turnover": 0.0724, "drawdown": 0.08},
        failure_modes=["LOW_FITNESS"],
    )

    assert fault_culprit == "NEAR_MISS_FITNESS_TURNOVER_CHURN"
    assert "ts_decay_linear" in actionable_rx
