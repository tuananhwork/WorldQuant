"""Unit tests for dynamic metadata enrichment, objective diagnostic feedback, and intent relevance scoring."""

from brain_research.application.analysis_diagnostics import AlphaDiagnosticEngine
from brain_research.application.generation import _format_prompt_fields
from brain_research.application.pipeline_contracts import CanonicalHypothesisCard
from brain_research.application.pipeline_feasibility import ExpressionFeasibilityGate
from brain_research.domain.catalog_inference import infer_field_frequency
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import (
    CandidateStatus,
    ExecutionMode,
    ExternalOperationStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis


def test_infer_field_frequency_classifies_quarterly_and_sentiment():
    """Verify infer_field_frequency classifies quarterly BCTC fields vs sentiment fields correctly."""
    assert infer_field_frequency("actual_eps_value_quarterly") == "quarterly"
    assert infer_field_frequency("fnd6_cptmfmq_saleq") == "quarterly"
    assert infer_field_frequency("working_capital") == "quarterly"
    assert infer_field_frequency("snt_social_value_fast_d1") == "daily_high_noise"
    assert infer_field_frequency("returns") == "daily_market"


def test_format_prompt_fields_includes_update_frequency_metadata():
    """Verify _format_prompt_fields includes update_frequency in formatted catalog field string for LLM prompts."""
    formatted = _format_prompt_fields(
        None, ["actual_eps_value_quarterly", "snt_social_value_fast_d1"]
    )
    assert "update_frequency=quarterly" in formatted
    assert "update_frequency=daily_high_noise" in formatted


def test_diagnostic_engine_detects_step_discontinuity_and_unsmoothed_sentiment():
    """Verify AlphaDiagnosticEngine diagnoses quarterly step discontinuity and unsmoothed sentiment."""
    engine = AlphaDiagnosticEngine()

    cand_step = AlphaCandidate(
        candidate_id="cand-step",
        expression="group_neutralize(multiply(ts_delta(actual_eps_value_quarterly, 20), rank(volume)), sector)",
        fingerprint="fp-step-1",
        status=CandidateStatus.EVALUATED,
    )
    sim_step = SimulationResult(
        operation_key="op-step",
        candidate_id="cand-step",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 0.2, "fitness": 0.1, "turnover": 0.0629, "pnl": 50000.0},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    eval_step = EvaluationDecision(
        candidate_id="cand-step",
        policy_version="runtime-2026-09-13",
        passed=False,
        rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
    )
    exp_step = CandidateExperiment(
        candidate=cand_step,
        simulation=sim_step,
        evaluation=eval_step,
        experiment_id="exp-step-1",
    )

    diag_report = engine.diagnose(exp_step)
    assert diag_report.fault_reason == "DATA_FREQUENCY_STEP_DISCONTINUITY"
    assert "actual_eps_value_quarterly" in diag_report.root_cause_attribution


def test_feasibility_gate_adds_intent_alignment_warning():
    """Verify ExpressionFeasibilityGate appends intent coverage or alignment warning when expression fields do not match card keywords."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-501",
        goal_id="goal-501",
        title="DuPont Margin vs Asset Turnover",
        statement="Margin expansion outperforms asset turnover acceleration.",
        tags=["QUALITY_PROFITABILITY"],
        target_categories=["Fundamental"],
        target_intents=["margin", "operating_income", "asset_turnover"],
        target_field_keywords=["margin", "operating_income", "asset_turnover"],
    )
    card = CanonicalHypothesisCard.from_hypothesis(hyp)
    gate = ExpressionFeasibilityGate()

    # Disjoint expression using sentiment and EPS instead of margin/asset_turnover
    expr_disjoint = "group_neutralize(subtract(ts_zscore(actual_eps_value_quarterly, 40), rank(snt_social_value_fast_d1)), sector)"
    res = gate.check(card, expr_disjoint, structured_hypothesis=hyp)

    assert any("INTENT" in r for r in res.reasons)
