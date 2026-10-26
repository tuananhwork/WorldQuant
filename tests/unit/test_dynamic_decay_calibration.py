from __future__ import annotations

import json
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.analysis_diagnostics import AlphaDiagnosticEngine
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import ExternalOperationStatus


def test_diagnostic_near_miss_fitness_detection():
    engine = AlphaDiagnosticEngine()

    # Near-miss case: high Sharpe, moderate fitness, elevated turnover
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = (
        engine.attribute_faults(
            expression="group_neutralize(ts_decay_linear(rank(close), 8), industry)",
            metrics={
                "sharpe": 1.38,
                "fitness": 0.92,
                "turnover": 0.0724,
                "drawdown": 0.08,
            },
            failure_modes=["LOW_FITNESS"],
        )
    )

    assert fault_culprit == "NEAR_MISS_FITNESS_TURNOVER_CHURN"
    assert "below" in actionable_rx
    assert "ts_decay_linear" not in actionable_rx


def test_alpha_agent_refinement_prompt_injects_near_miss_fitness_directive():
    mock_llm = MagicMock()
    agent = AlphaAgent(client=mock_llm)

    cand = AlphaCandidate(
        candidate_id="cand-near-1",
        expression="group_neutralize(ts_decay_linear(rank(close), 8), industry)",
        fingerprint="fp-near-1",
        hypothesis_id="hyp-1",
    )
    sim = CandidateSimulation(
        operation_key="op-near-1",
        candidate_id="cand-near-1",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={
            "sharpe": 1.38,
            "fitness": 0.92,
            "turnover": 0.0724,
            "drawdown": 0.08,
            "pnl": 2000000.0,
        },
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-near-1",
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
    assert "1.38" in directive or "Turnover" in directive
    assert "0.92" in directive or "Returns" in directive or "Annualized" in directive
    assert (
        "temporal persistence" in directive
        or "Fitness" in directive
        or "Returns" in directive
    )
