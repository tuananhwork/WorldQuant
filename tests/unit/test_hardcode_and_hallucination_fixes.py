"""Unit tests verifying audit fixes for hardcoded values and hallucination risks."""

from __future__ import annotations

from brain_research.adapters.direct_api import _normalize_settings
from brain_research.application.evaluator import CorrelationFeedbackParser
from brain_research.application.generation import (
    CrossDatasetPairingEngine,
    estimate_turnover_risk,
)
from brain_research.application.planner import ExperimentPlanner
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExternalOperationStatus,
    ResearchHypothesis,
    SimulationResult,
)
from brain_research.domain.transformations import TransformationLibrary


def _make_experiment(
    exp_id: str, expression: str, rejection_reasons: list[str] | None = None
) -> CandidateExperiment:
    cand = AlphaCandidate(
        candidate_id=f"cand-{exp_id}", expression=expression, fingerprint=f"fp-{exp_id}"
    )
    sim = SimulationResult(
        operation_key=f"op-{exp_id}",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.2, "turnover": 0.3, "fitness": 1.0},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=rejection_reasons or ["TEST_REASON"],
    )
    return CandidateExperiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        experiment_id=f"exp-{exp_id}",
        hypothesis_id="hyp-test",
        metrics={"sharpe": 1.2, "turnover": 0.3, "fitness": 1.0},
        rejection_reasons=rejection_reasons or ["TEST_REASON"],
        passed=False,
    )


def test_estimate_turnover_risk_extracts_nested_decay_windows() -> None:
    """estimate_turnover_risk correctly parses decay/mean windows in nested expressions."""
    assert estimate_turnover_risk("ts_decay_linear(rank(close), 10)") == "LOW"
    assert (
        estimate_turnover_risk(
            "ts_decay_linear(group_neutralize(close, subindustry), 15)"
        )
        == "LOW"
    )
    assert estimate_turnover_risk("ts_mean(close, 20)") == "LOW"
    assert estimate_turnover_risk("ts_decay_linear(close, 3)") == "MEDIUM"
    assert estimate_turnover_risk("rank(close)") == "HIGH"


def test_pairing_engine_has_no_cap_denominator() -> None:
    """Paired expressions fail closed by default and do not divide fundamental features by market cap ('cap')."""
    assert CrossDatasetPairingEngine.generate_paired_expressions() == []
    catalog = default_catalog()
    assert CrossDatasetPairingEngine.generate_paired_expressions(catalog) == []

    test_exprs = [
        "divide(fnd_roa, add(ts_std_dev(returns, 20), 0.001))",
        "ts_decay_linear(group_rank(est_eps, subindustry), 10)",
    ]
    exprs = CrossDatasetPairingEngine.generate_paired_expressions(
        catalog, expressions=test_exprs
    )
    assert exprs == test_exprs
    for expr in exprs:
        assert "/ cap" not in expr.lower()
        assert "divide(" not in expr.lower() or ", cap)" not in expr.lower()
        assert ", add(cap," not in expr.lower()


def test_transformation_library_jump_syntax_is_valid_fastexpr() -> None:
    """Transformation jump fallback generates valid FastExpr syntax without infix multiplication."""
    catalog = default_catalog()
    lib = TransformationLibrary(catalog)
    result = lib.apply_volatility_normalization("ts_rank(close, 10)")
    assert result != ""
    assert "*" not in result or "multiply" in result


def test_normalize_settings_respects_matrix_profile() -> None:
    """_normalize_settings respects neutralization and truncation specified in matrix_profile."""
    app_settings = Settings()
    app_settings.wqb_simulation_matrix = [
        {
            "region": "EUR",
            "universe": "TOP1200",
            "delay": "0",
            "decay": "5",
            "instrumentType": "EQUITY",
            "neutralization": "INDUSTRY",
            "truncation": "0.05",
        }
    ]
    norm = _normalize_settings(None, app_settings=app_settings)
    assert norm["region"] == "EUR"
    assert norm["universe"] == "TOP1200"
    assert norm["delay"] == 0
    assert norm["decay"] == 5
    assert norm["neutralization"] == "INDUSTRY"
    assert norm["truncation"] == 0.05


def test_planner_fallback_handles_empty_target_expr() -> None:
    """Planner handles empty target_expr without producing invalid syntax like 'rank()'."""
    planner = ExperimentPlanner(default_catalog())
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        goal_id="goal-1",
        title="Test",
        statement="Test hypothesis",
    )
    plan = planner.plan_next_experiment(
        hypothesis=hyp, prior_experiments=[], base_expression=""
    )
    assert plan.proposed_expression != ""
    assert plan.proposed_expression != "rank()"
    assert plan.proposed_expression != "zscore()"


def test_memory_retrieval_does_not_zero_out_same_domain_cross_theme() -> None:
    """Memory retriever preserves items in same thematic domain (e.g. Fundamental) with soft discount."""
    mem = ResearchMemory()
    exp = _make_experiment(
        "f1", "divide(pe, pb)", rejection_reasons=["VALUATION_REASON"]
    )
    mem.add_experiment(exp)

    feedback = mem.query_relevant_feedback(
        current_hypothesis="Evaluating fundamental financial ratios and valuation metrics",
        target_fields=["pe", "pb"],
        category="FINANCIAL_RATIOS",
        top_k=5,
    )
    assert len(feedback) == 1


def test_evaluator_detects_toxic_cap_in_complex_denominators() -> None:
    """CorrelationFeedbackParser detects toxic 'cap' denominator even when wrapped in expressions."""
    feedback = CorrelationFeedbackParser.parse_submit_response(
        alpha_id="alpha-1",
        status_code=403,
        response_json={"selfCorrelated": {"records": []}},
        expression="ts_decay_linear(group_rank(divide(est_net_income, add(cap, 0.001)), subindustry), 20)",
    )
    assert feedback is not None
    assert "cap" in feedback.detected_toxic_denominators
