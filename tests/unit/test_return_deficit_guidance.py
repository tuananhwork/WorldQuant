"""Opt-in structure guidance for return-bound Fitness failures (A/B switch).

Of 209 strong-Sharpe simulations failing Fitness, 122 had turnover at or below the 0.125 floor,
where only returns can raise Fitness; expressions with an extra time-smoothing layer reached
Fitness >= 1 in 10% of cases versus 25% without. The guidance ships behind a flag so its effect
on refinement children can be measured before it becomes the default.
"""

from __future__ import annotations

from typing import Any

import pytest

from brain_research.agents.alpha.modeler_prompt import RETURN_DEFICIT_STRUCTURE_GUIDANCE
from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import SimulationResult
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
)

PARENT = "group_neutralize(rank(ts_mean(close, 20)), subindustry)"


class _CapturingClient:
    model_name = "fake"

    def __init__(self) -> None:
        self.user = ""

    def complete_json(self, **kwargs: Any) -> Any:
        self.user = str(kwargs.get("user", ""))
        return AlphaRefinementResponse(
            refined_candidates=[
                RefinedAlphaCandidate(
                    expression="group_neutralize(rank(ts_mean(close, 10)), subindustry)"
                )
            ]
        )


def _prompt(monkeypatch: pytest.MonkeyPatch, enabled: bool, turnover: float) -> str:
    monkeypatch.setenv("REFINEMENT_RETURN_DEFICIT_GUIDANCE", str(enabled).lower())
    client = _CapturingClient()
    agent = AlphaAgent(catalog=default_catalog(), client=client)
    parent = AlphaCandidate(
        candidate_id="cand-p", expression=PARENT, fingerprint="fp-p"
    )
    sim = SimulationResult(
        operation_key="op-p",
        candidate_id="cand-p",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.4, "fitness": 0.7, "turnover": turnover, "returns": 0.04},
    )
    agent.refine_candidate_with_llm(parent, simulation=sim)
    return client.user


def test_guidance_is_off_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    assert RETURN_DEFICIT_STRUCTURE_GUIDANCE not in _prompt(monkeypatch, False, 0.06)


def test_enabled_guidance_reaches_a_return_bound_refinement(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert RETURN_DEFICIT_STRUCTURE_GUIDANCE in _prompt(monkeypatch, True, 0.06)
