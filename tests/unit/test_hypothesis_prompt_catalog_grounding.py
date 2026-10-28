"""Hypothesis prompts take their scope from the run and the catalog, not static vocabularies."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.domain.models_research import ResearchGoal
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.hypothesis_nodes import _hypothesis_agent
from brain_research.llm_contracts.hypothesis import (
    HypothesisFormulation,
    ResearchHypothesisBatch,
)
from tests.unit.test_pure_llm_research_packet_preservation import (
    _sample_pure_llm_packet,
)

_UNIVERSES = ("TOP200", "TOP500", "TOP1000", "TOP3000")


def _prompts(universe: str, *, pivot: bool) -> tuple[str, str]:
    client = MagicMock()
    client.complete_json.return_value = ResearchHypothesisBatch(
        hypotheses=[
            HypothesisFormulation(
                title="Cash Flow Drift",
                statement="Operating cash flow growth predicts 20-day returns",
                rationale="Institutional underreaction",
                mechanism="Slow capital reallocation to cash generators",
                expected_direction="positive",
                holding_horizon_days=20,
                target_categories=["fundamental"],
            )
        ]
    )
    state = GraphStateModel(
        run_id="run-prompt-grounding",
        research_topic="Fundamental anomalies",
        research_packet=_sample_pure_llm_packet(),
        research_goal=ResearchGoal(
            goal_id="g-1",
            description="Fundamental anomalies",
            target_universe=universe,
            target_region="USA",
        ),
        simulation_settings={"universe": universe, "region": "USA", "delay": "1"},
        research_decision="NEW_HYPOTHESIS" if pivot else None,
    )

    _hypothesis_agent(state, llm_client=client)

    kwargs: dict[str, Any] = client.complete_json.call_args_list[0].kwargs
    return str(kwargs["system"]), str(kwargs["user"])


@pytest.mark.parametrize("pivot", [False, True])
@pytest.mark.parametrize("universe", ["TOP200", "TOP3000"])
def test_system_prompt_names_only_the_active_universe(
    universe: str, pivot: bool
) -> None:
    system, _ = _prompts(universe, pivot=pivot)

    assert universe in system
    assert not [u for u in _UNIVERSES if u != universe and u in system]


def test_pivot_capabilities_are_not_a_static_list() -> None:
    system, _ = _prompts("TOP3000", pivot=True)

    assert "SUPPORTED ALPHA CAPABILITIES" not in system
