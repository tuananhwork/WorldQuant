from brain_research.application.analysis import AlphaDiagnosticEngine


def test_diagnostics_contain_no_hardcoded_operator_prescriptions():
    engine = AlphaDiagnosticEngine()

    expr = "snt_buzz_bfl"
    attributions, culprit, reason, cause, prescription = engine.attribute_faults(
        expression=expr,
        failure_modes=["HIGH_TURNOVER"],
        metrics={"sharpe": 0.40, "turnover": 0.95, "drawdown": 0.25},
    )

    forbidden_operators = ["ts_mean", "group_neutralize", "ts_decay", "group_rank", "max(abs", "clip", "quantile"]
    for op in forbidden_operators:
        assert op not in (prescription or "").lower(), f"Prescription contains forbidden hardcoded operator '{op}': {prescription}"
        assert op not in (cause or "").lower(), f"Root cause contains forbidden hardcoded operator '{op}': {cause}"
