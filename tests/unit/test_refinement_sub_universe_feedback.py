"""Refinement feedback reports the platform's sub-universe figures, not a placeholder.

Live case (run33, alpha 88RqopJX): Sharpe 1.54, Fitness 1.38, failing only
LOW_SUB_UNIVERSE_SHARPE with value 0.51 against a limit of 0.67. The refinement prompt
said "observed 0.00" because the value only exists in the platform check, and it located
the weakness outside the most liquid stocks when the sub-universe *is* the most liquid
stocks.
"""

from __future__ import annotations

import json
import re
from typing import Any
from unittest.mock import MagicMock

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.llm_contracts.refinement import AlphaRefinementResponse

SUB_UNIVERSE_CHECK = {
    "name": "LOW_SUB_UNIVERSE_SHARPE",
    "result": "FAIL",
    "limit": 0.67,
    "value": 0.51,
}


def _refinement_user_prompt() -> str:
    client = MagicMock()
    client.complete_json.return_value = AlphaRefinementResponse(refined_candidates=[])
    agent = AlphaAgent(catalog=default_catalog(), client=client)
    candidate = AlphaCandidate(
        candidate_id="cand-near-pass",
        expression="group_neutralize(rank(ts_mean(close, 20)), subindustry)",
        fingerprint="fp-near-pass",
    )
    simulation = CandidateSimulation(
        candidate_id=candidate.candidate_id,
        operation_key="op-near-pass",
        status="SUCCEEDED",
        execution_mode="REAL",
        metrics={
            "sharpe": 1.54,
            "fitness": 1.38,
            "turnover": 0.08,
            "returns": 0.10,
            "drawdown": 0.15,
            "margin": 0.0025,
        },
        settings={"universe": "TOP3000", "decay": "10"},
        checks=[SUB_UNIVERSE_CHECK, {"name": "LOW_SHARPE", "result": "PASS"}],
    )
    evaluation = CandidateEvaluation(
        candidate_id=candidate.candidate_id,
        policy_version="p",
        passed=False,
        rejection_reasons=[
            "WQ_CHECK_FAILED:LOW_SUB_UNIVERSE_SHARPE",
            "LOW_SUB_UNIVERSE_SHARPE",
        ],
    )

    agent.refine_candidate_with_llm(
        candidate, simulation=simulation, evaluation=evaluation
    )

    assert client.complete_json.called
    return str(client.complete_json.call_args.kwargs["user"])


def test_sub_universe_directive_reports_the_platform_value_and_limit() -> None:
    prompt = _refinement_user_prompt()

    directive = prompt[prompt.index("SUB_UNIVERSE_BOTTLENECK") :].split("\\n")[0]
    assert "0.51" in directive
    assert "0.67" in directive
    assert "observed 0.00" not in prompt


def test_reported_sub_universe_sharpe_agrees_with_the_failed_check() -> None:
    prompt = _refinement_user_prompt()

    reported: list[Any] = []
    for match in re.finditer(r'"sub_universe_sharpe":\s*(-?\d+(?:\.\d+)?)', prompt):
        reported.append(json.loads(match.group(1)))
    assert reported, "the scorecard must carry the sub-universe Sharpe"
    assert all(value == 0.51 for value in reported)


def test_sub_universe_weakness_is_located_in_the_most_liquid_names() -> None:
    prompt = _refinement_user_prompt()

    directive = prompt[prompt.index("SUB_UNIVERSE_BOTTLENECK") :].split("\\n")[0]
    assert "outside the most liquid" not in directive
    assert "most liquid" in directive


def test_simulation_diagnostic_uses_the_failed_check_figures() -> None:
    from brain_research.application.dynamic_diagnostic import (
        build_simulation_diagnostics,
    )
    from brain_research.domain.models_execution import DiagnosticCategory

    diagnostics = build_simulation_diagnostics(
        checks=[SUB_UNIVERSE_CHECK],
        scorecard={"sharpe": 1.54, "fitness": 1.38, "turnover": 0.08},
    )

    sub = next(
        d
        for d in diagnostics
        if d.category == DiagnosticCategory.LOW_SUB_UNIVERSE_SHARPE
    )
    assert [(c.observed_value, c.threshold_value) for c in sub.cues] == [(0.51, 0.67)]
