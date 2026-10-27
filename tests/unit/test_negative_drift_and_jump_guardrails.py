"""Unit tests for Plan 50 & Decision 50: Negative Return Drift Diagnostic Feedback,
Dual-Sided Economic Hypothesis, and Exploration Jump Guardrails.
"""

from __future__ import annotations

import inspect
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

from brain_research.application.generation import _format_compact_experiment_feedback
from brain_research.domain.models_research import (
    ExpectedDirection,
    FalsificationCriterion,
    Horizon,
    HorizonUnit,
    ResearchClaim,
    ResearchGoal,
    ResearchPacket,
)
from brain_research.graph.nodes.hypothesis_nodes import (
    _hypothesis_agent,
    _HypothesisStage,
)
from brain_research.llm_contracts.hypothesis import HypothesisFormulation
from tests.unit.llm_doubles import ground_aware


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
        "Diagnostic: The signal generated persistent inverse cross-sectional returns with significant negative drift."
        in feedback_neg
    )
    assert "momentum or contrarian" not in feedback_neg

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
    assert "Signal failed CONCENTRATED_WEIGHT limits." in feedback
    assert "Field sparsity is unverified" in feedback
    assert "controlled ablations" not in feedback


def test_hypothesis_formulation_system_prompt_contains_dual_economic_forces() -> None:
    """AC-3: System prompt for hypothesis formulation includes dual economic forces directive."""
    source = "".join(
        inspect.getsource(c)
        for c in _HypothesisStage.__mro__
        if c.__module__.startswith("brain_research")
    )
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
    mock_client.complete_json.side_effect = ground_aware(
        HypothesisFormulation(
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
    kwargs = mock_client.complete_json.call_args_list[0].kwargs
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
