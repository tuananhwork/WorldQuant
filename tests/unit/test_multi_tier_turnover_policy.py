from __future__ import annotations

import json
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.analysis import AlphaDiagnosticEngine
from brain_research.application.dynamic_diagnostic import (
    DiagnosticCategory,
    build_simulation_diagnostics,
)
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation import EvaluationPolicy
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    ExternalOperationStatus,
)


def test_momentum_alpha_with_moderate_turnover_and_healthy_margin_not_flagged_as_churn():
    # Momentum alpha with 18% turnover and 12 bps margin is healthy -> no NEAR_MISS_FITNESS_TURNOVER_CHURN
    engine = AlphaDiagnosticEngine()
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = (
        engine.attribute_faults(
            expression="group_neutralize(ts_delta(close, 10), industry)",
            metrics={
                "sharpe": 1.45,
                "fitness": 0.88,
                "turnover": 0.18,
                "margin": 0.0012,
                "drawdown": 0.06,
            },
            failure_modes=["LOW_FITNESS"],
        )
    )
    # Since margin is 12 bps (>= 6 bps), it should not be falsely flagged as turnover churn
    assert fault_culprit != "NEAR_MISS_FITNESS_TURNOVER_CHURN"


def test_price_volume_alpha_with_high_turnover_and_high_sharpe_healthy_margin_allowed():
    # Price-volume alpha with 32% turnover, Sharpe 1.70, margin 5.5 bps -> acceptable high-frequency signal
    engine = AlphaDiagnosticEngine()
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = (
        engine.attribute_faults(
            expression="group_neutralize(ts_rank(volume, 5), industry)",
            metrics={
                "sharpe": 1.70,
                "fitness": 0.95,
                "turnover": 0.32,
                "margin": 0.00055,
                "drawdown": 0.05,
            },
            failure_modes=["LOW_FITNESS"],
        )
    )
    assert fault_culprit != "NEAR_MISS_FITNESS_TURNOVER_CHURN"


def test_unhealthy_churning_alpha_with_thin_margin_flagged():
    # Alpha with 25% turnover but thin margin (2.5 bps < 6.0 bps) -> flagged as turnover churn
    engine = AlphaDiagnosticEngine()
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = (
        engine.attribute_faults(
            expression="group_neutralize(ts_delta(close, 2), industry)",
            metrics={
                "sharpe": 1.35,
                "fitness": 0.82,
                "turnover": 0.25,
                "margin": 0.00025,
                "drawdown": 0.10,
            },
            failure_modes=["LOW_FITNESS"],
        )
    )
    assert fault_culprit == "NEAR_MISS_FITNESS_TURNOVER_CHURN"
    assert "margin" in actionable_rx.lower()


def test_excessive_turnover_without_high_sharpe_flagged():
    # Alpha with 38% turnover and modest Sharpe (1.35 < 1.60) -> flagged as turnover churn
    engine = AlphaDiagnosticEngine()
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = (
        engine.attribute_faults(
            expression="group_neutralize(ts_zscore(close, 3), industry)",
            metrics={
                "sharpe": 1.35,
                "fitness": 0.78,
                "turnover": 0.38,
                "margin": 0.00045,
                "drawdown": 0.12,
            },
            failure_modes=["LOW_FITNESS"],
        )
    )
    assert fault_culprit == "NEAR_MISS_FITNESS_TURNOVER_CHURN"


def test_dynamic_diagnostic_multi_tier_turnover_cues():
    policy = EvaluationPolicy(
        version="eval-v1",
        min_sharpe=1.25,
        min_fitness=1.00,
        max_turnover=0.70,
    )
    failed_checks = [
        {"name": "LOW_SHARPE", "result": "PASS", "limit": 1.25, "value": 1.40},
        {"name": "LOW_FITNESS", "result": "FAIL", "limit": 1.00, "value": 0.85},
    ]

    # Thin margin case (turnover 22%, margin 3 bps) -> should generate churn feedback
    scorecard_thin = {
        "sharpe": 1.40,
        "fitness": 0.85,
        "turnover": 0.22,
        "margin": 0.0003,
    }
    diagnostics = build_simulation_diagnostics(
        checks=failed_checks,
        scorecard=scorecard_thin,
        policy=policy,
        catalog=default_catalog(),
    )
    churn_diag = next(
        (
            d
            for d in diagnostics
            if d.category == DiagnosticCategory.NEAR_MISS_FITNESS_TURNOVER_CHURN
        ),
        None,
    )
    assert churn_diag is not None
    assert any("margin" in cue.message.lower() for cue in churn_diag.cues)


def test_alpha_agent_refinement_prompt_multi_tier_turnover_guidance():
    mock_llm = MagicMock()
    agent = AlphaAgent(client=mock_llm)

    cand = AlphaCandidate(
        candidate_id="cand-churn-1",
        expression="group_neutralize(ts_delta(close, 2), industry)",
        fingerprint="fp-churn-1",
        hypothesis_id="hyp-1",
    )
    sim = CandidateSimulation(
        operation_key="op-churn-1",
        candidate_id="cand-churn-1",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={
            "sharpe": 1.35,
            "fitness": 0.80,
            "turnover": 0.25,
            "margin": 0.00025,
            "pnl": 1500000.0,
        },
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-churn-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_FITNESS"],
    )

    sys_p, user_p = agent._build_refinement_prompt(
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
    )

    user_payload = json.loads(user_p)
    assert "specific_bottleneck_directive" in user_payload
    directive = user_payload["specific_bottleneck_directive"]
    assert (
        "QUANTITATIVE DIAGNOSTIC" in directive
        or "HIGH_SHARPE_FITNESS_BOTTLENECK" in directive
    )
    assert "25.00%" in directive or "25.0%" in directive or "Turnover" in directive
