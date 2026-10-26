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


def test_diagnostic_engine_detects_inverse_predictability():
    engine = AlphaDiagnosticEngine()

    # Deep negative Sharpe case
    attributions, fault_culprit, fault_reason, root_cause, actionable_rx = (
        engine.attribute_faults(
            expression="subtract(rank(implied_volatility_put_30), rank(implied_volatility_call_30))",
            metrics={
                "sharpe": -2.08,
                "fitness": -0.80,
                "turnover": 0.4094,
                "drawdown": 0.33,
            },
            failure_modes=["LOW_SHARPE"],
        )
    )

    assert fault_culprit == "STRONG_INVERSE_PREDICTABILITY"
    assert fault_reason == "STRONG_INVERSE_PREDICTABILITY"
    assert "-2.08" in actionable_rx
    assert "invert" not in actionable_rx.lower()


def test_alpha_agent_refinement_prompt_injects_inverse_predictability_directive():
    mock_llm = MagicMock()
    agent = AlphaAgent(client=mock_llm)

    cand = AlphaCandidate(
        candidate_id="cand-neg-1",
        expression="subtract(rank(implied_volatility_put_30), rank(implied_volatility_call_30))",
        fingerprint="fp-neg-1",
        hypothesis_id="hyp-1",
    )
    sim = CandidateSimulation(
        operation_key="op-neg-1",
        candidate_id="cand-neg-1",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={
            "sharpe": -2.08,
            "fitness": -0.80,
            "turnover": 0.4094,
            "drawdown": 0.33,
            "pnl": -3000000.0,
        },
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-neg-1",
        policy_version="v1",
        passed=False,
        rejection_reasons=["LOW_SHARPE"],
    )

    sys_p, user_p = agent._build_refinement_prompt(
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
    )

    user_payload = json.loads(user_p)
    assert "specific_bottleneck_directive" in user_payload
    directive = user_payload["specific_bottleneck_directive"]
    assert "STRONG_INVERSE_PREDICTABILITY" in directive
    assert "-2.08" in directive
    assert "polarity" in directive
