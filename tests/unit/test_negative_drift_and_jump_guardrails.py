"""Unit tests for Plan 50 & Decision 50: Negative Return Drift Diagnostic Feedback,
Dual-Sided Economic Hypothesis, and Exploration Jump Guardrails.
"""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.generation import _format_compact_experiment_feedback
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    CandidateExperiment,
    EvaluationDecision,
    ExecutionMode,
    ExpectedDirection,
    ExperimentDecision,
    ExperimentType,
    ExternalOperationStatus,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    HypothesisFormulation,
    ResearchClaim,
    ResearchGoal,
    ResearchHypothesis,
    ResearchPacket,
    SimulationResult,
)
from brain_research.graph.autonomous import _hypothesis_agent, _research_decision


def test_compact_feedback_severe_negative_drift() -> None:
    """AC-1: Severe negative return drift directive generated when sharpe <= -0.50."""
    feedback_neg = _format_compact_experiment_feedback(
        expr="ts_rank(close, 10)",
        sharpe=-1.50,
        turnover=0.25,
        fitness=-0.60,
        reasons=["LOW_SHARPE"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "[FAILED - Severe Negative Return Drift (Sharpe: -1.50)]" in feedback_neg
    assert (
        "Diagnostic Analysis: The signal generated persistent inverse cross-sectional returns with significant negative drift."
        in feedback_neg
    )
    assert (
        "Consider re-evaluating whether the underlying economic mechanism should be framed as momentum or contrarian."
        in feedback_neg
    )

    # Edge case: exactly -0.50
    feedback_boundary = _format_compact_experiment_feedback(
        expr="ts_rank(close, 10)",
        sharpe=-0.50,
        turnover=0.25,
        fitness=-0.20,
        reasons=["LOW_SHARPE"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert (
        "[FAILED - Severe Negative Return Drift (Sharpe: -0.50)]" in feedback_boundary
    )

    # Non-negative / mild sub-threshold sharpe: must NOT produce Severe Negative Drift
    feedback_regular = _format_compact_experiment_feedback(
        expr="ts_rank(close, 10)",
        sharpe=-0.49,
        turnover=0.25,
        fitness=-0.10,
        reasons=["LOW_SHARPE"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "Severe Negative Return Drift" not in feedback_regular
    assert "[FAILED - Low Sharpe (-0.49)]" in feedback_regular

    # Small positive sharpe
    feedback_positive = _format_compact_experiment_feedback(
        expr="ts_rank(close, 10)",
        sharpe=0.10,
        turnover=0.25,
        fitness=0.10,
        reasons=["LOW_SHARPE"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "Severe Negative Return Drift" not in feedback_positive
    assert "[FAILED - Low Sharpe (0.10)]" in feedback_positive


def test_compact_feedback_concentrated_weight_data_sparsity() -> None:
    """AC-2: Concentrated weight feedback directive includes data sparsity guidance."""
    feedback = _format_compact_experiment_feedback(
        expr="rank(pv13_com_page_rank)",
        sharpe=0.30,
        turnover=0.25,
        fitness=0.20,
        reasons=["CONCENTRATED_WEIGHT"],
        sim_status="SUCCEEDED",
        error_code=None,
        max_turnover=0.70,
        min_turnover=0.01,
        min_sharpe=1.25,
        min_fitness=1.0,
    )
    assert "[FAILED - Concentrated Weight (Sharpe: 0.30, Fitness: 0.20)]" in feedback
    assert (
        "Signal failed CONCENTRATED_WEIGHT limits (low active stock coverage)."
        in feedback
    )
    assert (
        "The utilized dataset fields may have high sparsity across the target universe."
        in feedback
    )
    assert (
        "Consider combining with broad-coverage fundamental or price-volume indicators."
        in feedback
    )


def test_hypothesis_formulation_system_prompt_contains_dual_economic_forces() -> None:
    """AC-3: System prompt for hypothesis formulation includes dual economic forces directive."""
    source = inspect.getsource(_hypothesis_agent)
    assert (
        "When evaluating sentiment, borrow dynamics, or analyst revisions, explicitly assess the dual economic forces:"
        in source
    )
    assert (
        "Informed Directional Pressure (fundamental decay where high metric predicts underperformance) versus"
        in source
    )
    assert (
        "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion)."
        in source
    )
    assert (
        "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon."
        in source
    )

    # Also verify via runtime complete_json capture
    mock_client = MagicMock()
    mock_client.complete_json.return_value = HypothesisFormulation(
        title="Test Anomaly",
        statement="High short interest exhibits informed directional decay over 20-day horizon",
        rationale="Informed short sellers anticipate fundamental deterioration",
        target_proxies=["short_interest"],
        expected_direction="negative",
        holding_horizon_days=20,
        falsification_criteria=["sharpe < 1.25", "turnover > 0.70"],
        target_categories=["PRICE_VOLUME"],
        target_field_keywords=["short_interest"],
    )

    packet = ResearchPacket(
        packet_id="pkt-dual-test",
        source_manifest=["src-1"],
        claims=[
            ResearchClaim(
                claim_id="cl-1",
                text="Short interest reflects informed short selling pressure.",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="Short interest directional pressure",
        mechanism="Fundamental deterioration under short pressure",
        expected_direction=ExpectedDirection.NEGATIVE,
        horizon=Horizon(value=20, unit=HorizonUnit.DAYS),
        falsification_criteria=[
            FalsificationCriterion(
                metric="sharpe",
                operator="<",
                threshold=1.25,
                window="20d",
            )
        ],
        created_at=datetime.now(timezone.utc),
    )

    state: dict[str, Any] = {
        "run_id": "run-test-dual",
        "research_topic": "Short Interest Dynamics",
        "status": "RUNNING",
        "research_packet": packet.model_dump(mode="json"),
        "research_goal": ResearchGoal(
            goal_id="goal-test",
            description="Testing dual forces",
        ).model_dump(mode="json"),
    }

    _hypothesis_agent(state, llm_client=mock_client)

    assert mock_client.complete_json.called
    kwargs = mock_client.complete_json.call_args.kwargs
    system_prompt = kwargs.get("system", "")

    assert (
        "Informed Directional Pressure (fundamental decay where high metric predicts underperformance)"
        in system_prompt
    )
    assert (
        "Behavioral Overreaction / Constraints (where extreme levels induce mean-reversion)"
        in system_prompt
    )
    assert (
        "Formulate the hypothesis with a clear directional thesis and cross-sectional holding horizon"
        in system_prompt
    )


def test_research_decision_prevents_jump_on_severe_negative_sharpe() -> None:
    """AC-4: Guardrail prevents EXPLORATION_JUMP when latest candidate has Sharpe <= -0.50."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    cand1 = compiler.compile(candidate_id="c1", expression="ts_rank(close, 10)")
    cand2 = compiler.compile(candidate_id="c2", expression="ts_rank(close, 15)")
    cand3 = compiler.compile(candidate_id="c3", expression="ts_rank(close, 20)")

    # 3 consecutive negative drift experiments that trigger stagnation
    neg_exps = [
        CandidateExperiment(
            candidate=cand1,
            metrics={"sharpe": -1.50, "fitness": -0.60},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand2,
            metrics={"sharpe": -1.80, "fitness": -0.79},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand3,
            metrics={"sharpe": -1.85, "fitness": -0.84},
            experiment_type=ExperimentType.MUTATION,
        ),
    ]

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-neg-drift",
        goal_id="goal-test",
        title="Negative Drift Hypothesis",
        statement="Test hypothesis suffering from severe negative drift",
    )
    goal = ResearchGoal(
        goal_id="goal-test",
        description="Goal description",
        max_experiments_per_hypothesis=10,
    )

    state: dict[str, Any] = {
        "run_id": "run-test-guardrail",
        "research_topic": "Short Interest",
        "status": "RUNNING",
        "current_hypothesis": hyp.model_dump(mode="json"),
        "hypotheses": [hyp.model_dump(mode="json")],
        "candidate": cand3.model_dump(mode="json"),
        "candidate_id": cand3.candidate_id,
        "candidate_queue": [],
        "experiments": [e.model_dump(mode="json") for e in neg_exps],
        "current_experiment": neg_exps[-1].model_dump(mode="json"),
        "simulation": SimulationResult(
            operation_key="sim-test-guardrail",
            candidate_id=cand3.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": -1.85, "fitness": -0.84, "turnover": 0.30},
        ).model_dump(mode="json"),
        "evaluation": EvaluationDecision(
            candidate_id=cand3.candidate_id,
            policy_version="test-policy-v1",
            passed=False,
            rejection_reasons=["LOW_SHARPE"],
        ).model_dump(mode="json"),
        "research_goal": goal.model_dump(mode="json"),
        "catalog": catalog.model_dump(mode="json"),
        "consecutive_jump_failures": 2,
    }

    out = _research_decision(state)  # type: ignore[arg-type]

    # Guardrail must block EXPLORATION_JUMP and route to NEW_HYPOTHESIS
    assert out["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert out["research_decision"] != ExperimentDecision.EXPLORATION_JUMP.value
    assert out["consecutive_jump_failures"] == 0
    assert out["next_candidate_queued"] is False

    # Verify the event reason in audit_events
    audit_events = out.get("audit_events", [])
    assert any(
        isinstance(e, dict)
        and e.get("payload", {}).get("reason")
        in (
            "SEVERE_NEGATIVE_DRIFT_PIVOT_NEW_HYPOTHESIS",
            "SEVERE_NEGATIVE_SHARPE_EARLY_PRUNING",
        )
        for e in audit_events
    )
