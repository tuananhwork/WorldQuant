"""Unit tests for Quantitative Feature Importance & Alpha Sub-component Diagnosis."""

from __future__ import annotations

from brain_research.application.analysis import ExperimentAnalyzer
from brain_research.application.analysis_diagnostics import AlphaDiagnosticEngine
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.domain.evaluation import (
    EvaluationDecision,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentType,
)
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.transformations import (
    classify_component_role,
    decompose_signal_components,
)
from brain_research.graph.autonomous import _analyze
from brain_research.graph.state import initial_state


def test_decompose_signal_components_basic_and_nested() -> None:
    """Test decomposing compound alpha expressions into independent sub-components."""
    # 1. Simple function call combiner
    expr1 = "add(ts_rank(volume, 5), group_rank(close, sector))"
    comps1 = decompose_signal_components(expr1)
    assert comps1 == ["ts_rank(volume, 5)", "group_rank(close, sector)"]

    # 2. Infix binary operator
    expr2 = "ts_rank(volume, 5) + group_rank(close, sector)"
    comps2 = decompose_signal_components(expr2)
    assert comps2 == ["ts_rank(volume, 5)", "group_rank(close, sector)"]

    # 3. 2-3 levels of nested combiners
    expr3 = "add(subtract(ts_rank(volume, 5), ts_rank(close, 10)), group_rank(open, sector))"
    comps3 = decompose_signal_components(expr3)
    assert comps3 == [
        "ts_rank(volume, 5)",
        "ts_rank(close, 10)",
        "group_rank(open, sector)",
    ]

    # 4. Combiner wrapped in outer normalization
    expr4 = (
        "group_neutralize(add(ts_rank(volume, 5), group_rank(close, sector)), sector)"
    )
    comps4 = decompose_signal_components(expr4)
    assert comps4 == ["ts_rank(volume, 5)", "group_rank(close, sector)"]

    # 5. Multiplication combiner
    expr5 = "multiply(ts_rank(volume, 5), ts_decay_linear(close, 10))"
    comps5 = decompose_signal_components(expr5)
    assert comps5 == ["ts_rank(volume, 5)", "ts_decay_linear(close, 10)"]

    # 6. Single atomic expression (no combiner)
    expr6 = "ts_rank(close, 10)"
    comps6 = decompose_signal_components(expr6)
    assert comps6 == ["ts_rank(close, 10)"]


def test_classify_component_role() -> None:
    """Test role classification for alpha sub-components."""
    # Core Alpha Drivers
    assert classify_component_role("ts_rank(volume, 5)") == "Core Alpha Driver"
    assert classify_component_role("ts_delta(close, 3)") == "Core Alpha Driver"

    # Normalizer / Filter
    assert classify_component_role("group_rank(close, sector)") == "Normalizer / Filter"
    assert classify_component_role("ts_decay_linear(open, 10)") == "Normalizer / Filter"
    assert (
        classify_component_role("group_neutralize(close, subindustry)")
        == "Normalizer / Filter"
    )

    # Noise / Toxic Denominator
    assert classify_component_role("cap") == "Noise / Toxic Denominator"
    assert classify_component_role("market_cap") == "Noise / Toxic Denominator"
    assert classify_component_role("divide(open, cap)") == "Noise / Toxic Denominator"
    assert classify_component_role("open / cap") == "Noise / Toxic Denominator"
    assert (
        classify_component_role("x", is_denominator=True) == "Noise / Toxic Denominator"
    )


def test_subperiod_stability_decaying_signal() -> None:
    """Test detecting decaying signals where recent performance deteriorates."""
    engine = AlphaDiagnosticEngine()
    decay_stats = {
        "2018": 1.80,
        "2019": 1.80,
        "2020": 1.80,
        "2021": 1.20,
        "2022": 0.90,
        "2023": 0.45,
        "2024": 0.45,
    }
    perf = engine.analyze_subperiod_stability(yearly_stats=decay_stats)

    assert perf.stability_flag == "DECAYING_SIGNAL"
    assert perf.decay_rate >= 0.35
    assert perf.positive_years_ratio == 1.0
    assert "dropped to" in perf.details


def test_subperiod_stability_stationary_signal() -> None:
    """Test stationary signal with stable, consistent multi-year Sharpe."""
    engine = AlphaDiagnosticEngine()
    stable_stats = {
        "2019": 1.30,
        "2020": 1.40,
        "2021": 1.35,
        "2022": 1.45,
        "2023": 1.40,
    }
    perf = engine.analyze_subperiod_stability(yearly_stats=stable_stats)

    assert perf.stability_flag == "STATIONARY_SIGNAL"
    assert perf.positive_years_ratio == 1.0
    assert perf.decay_rate < 0.20
    assert "Consistent performance" in perf.details


def test_subperiod_stability_lucky_spike() -> None:
    """Test detecting lucky spike where returns are concentrated in one brief period."""
    engine = AlphaDiagnosticEngine()
    # 1 year has high Sharpe while 4 years are near zero or negative
    spike_stats = {
        "2019": 0.05,
        "2020": 2.50,
        "2021": -0.10,
        "2022": 0.00,
        "2023": -0.20,
    }
    perf = engine.analyze_subperiod_stability(yearly_stats=spike_stats)

    assert perf.stability_flag == "LUCKY_SPIKE"
    assert "concentrated" in perf.details.lower() or "spike" in perf.details.lower()


def test_fault_attribution_high_turnover() -> None:
    """Test attributing high turnover failure to specific short-lookback volume sub-term."""
    engine = AlphaDiagnosticEngine()
    expr = "add(ts_rank(volume, 5), group_rank(close, sector))"
    metrics = {"turnover": 0.85, "sharpe": 1.10}
    failure_modes = ["HIGH_TURNOVER"]

    attributions, culprit, reason, root_cause, prescription = engine.attribute_faults(
        expr, metrics=metrics, failure_modes=failure_modes
    )

    assert culprit == "ts_rank(volume, 5)"
    assert reason == "HIGH_TURNOVER_DRIVER"
    assert "High turnover is driven by sub-term 'ts_rank(volume, 5)'" in root_cause
    assert "0.85" in prescription or "turnover" in prescription.lower()

    culprit_attr = next(a for a in attributions if a.component_expression == culprit)
    assert culprit_attr.is_fault_culprit is True
    assert culprit_attr.turnover_contribution >= 0.70


def test_fault_attribution_toxic_denominator() -> None:
    """Test attributing drawdown/stability failure to unconstrained denominator."""
    engine = AlphaDiagnosticEngine()
    expr = "divide(ts_rank(close, 5), cap)"
    metrics = {"drawdown": 0.35, "sharpe": 0.50}
    failure_modes = ["DRAWDOWN_EXCEEDED"]

    attributions, culprit, reason, root_cause, prescription = engine.attribute_faults(
        expr, metrics=metrics, failure_modes=failure_modes
    )

    assert culprit == "cap"
    assert reason == "UNSTABLE_DENOMINATOR"
    assert "unconstrained denominator 'cap'" in root_cause
    assert "cap" in prescription


def test_alpha_diagnostic_engine_end_to_end() -> None:
    """Test full diagnostic engine report output generation."""
    engine = AlphaDiagnosticEngine()
    cand = AlphaCandidate(
        candidate_id="cand-diag-01",
        expression="add(ts_rank(volume, 5), group_rank(close, sector))",
        fingerprint="fp-diag-01",
    )
    sim = SimulationResult(
        operation_key="op-diag-01",
        candidate_id="cand-diag-01",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.82, "sharpe": 0.65},
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-diag-01",
        policy_version="pol-1",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_type=ExperimentType.INITIAL_ALPHA,
        experiment_config={
            "yearly_stats": {
                "2018": 1.80,
                "2019": 1.80,
                "2020": 1.80,
                "2021": 1.20,
                "2022": 0.90,
                "2023": 0.45,
                "2024": 0.45,
            }
        },
    )

    report = engine.diagnose(exp)
    assert report.fault_culprit == "ts_rank(volume, 5)"
    assert report.stability_flag == "DECAYING_SIGNAL"
    assert "QUANTITATIVE DIAGNOSTIC REPORT:" in report.formatted_report
    assert "Root-cause attribution:" in report.formatted_report
    assert "Stability flag: DECAYING_SIGNAL" in report.formatted_report
    assert "Actionable prescription:" in report.formatted_report


def test_experiment_analyzer_and_finding_synthesizer_integration() -> None:
    """Test ExperimentAnalyzer and FindingSynthesizer integration with diagnostic reports."""
    cand = AlphaCandidate(
        candidate_id="cand-synth-01",
        expression="add(ts_rank(volume, 5), group_rank(close, sector))",
        fingerprint="fp-synth-01",
    )
    sim = SimulationResult(
        operation_key="op-synth-01",
        candidate_id="cand-synth-01",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.88, "sharpe": 0.72},
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-synth-01",
        policy_version="pol-1",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_type=ExperimentType.INITIAL_ALPHA,
        hypothesis_id="hyp-synth-01",
        experiment_config={
            "yearly_stats": {
                "2018": 1.80,
                "2019": 1.80,
                "2020": 1.80,
                "2021": 1.20,
                "2022": 0.90,
                "2023": 0.45,
                "2024": 0.45,
            }
        },
    )

    analyzer = ExperimentAnalyzer()
    res = analyzer.analyze(exp)

    assert res.diagnostic_report is not None
    assert res.diagnostic_report.fault_culprit == "ts_rank(volume, 5)"
    assert "QUANTITATIVE DIAGNOSTIC REPORT:" in res.analysis_summary

    synthesizer = FindingSynthesizer()
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-synth-01",
        statement="Volume rank and industry rank interaction",
    )
    finding = synthesizer.synthesize(hyp, [exp])
    assert finding is not None
    assert "QUANTITATIVE DIAGNOSTIC REPORT:" not in finding.evidence_summary
    assert "HIGH_TURNOVER" in finding.evidence_summary
    assert "ts_rank(volume, 5)" not in finding.evidence_summary
    assert "decaying_signal" in finding.tags
    assert any("turnover" in act.lower() for act in finding.recommended_next_actions)
    assert all(
        not any(token in act.lower() for token in ("ts_", "rank(", "lookback"))
        for act in finding.recommended_next_actions
    )


def test_autonomous_graph_analyze_node_state() -> None:
    """Test LangGraph analyze node populates diagnostic_report in checkpoint state."""
    cand = AlphaCandidate(
        candidate_id="cand-state-01",
        expression="add(ts_rank(volume, 5), group_rank(close, sector))",
        fingerprint="fp-state-01",
    )
    sim = SimulationResult(
        operation_key="op-state-01",
        candidate_id="cand-state-01",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"turnover": 0.85, "sharpe": 0.70, "fitness": 0.60},
    )
    eval_dec = EvaluationDecision(
        candidate_id="cand-state-01",
        policy_version="pol-1",
        passed=False,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    exp = CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_type=ExperimentType.INITIAL_ALPHA,
        hypothesis_id="hyp-state-01",
        experiment_config={
            "yearly_stats": {
                "2018": 1.80,
                "2019": 1.80,
                "2020": 1.80,
                "2021": 1.20,
                "2022": 0.90,
                "2023": 0.45,
                "2024": 0.45,
            }
        },
    )

    state = initial_state()
    state["experiments"] = [exp.model_dump(mode="json")]
    state["current_experiment"] = exp.model_dump(mode="json")

    output = _analyze(state)
    assert "diagnostic_report" in output
    diag = output["diagnostic_report"]
    assert diag["fault_culprit"] == "ts_rank(volume, 5)"
    assert diag["stability_flag"] == "DECAYING_SIGNAL"
    assert "QUANTITATIVE DIAGNOSTIC REPORT:" in diag["formatted_report"]
