"""Unit tests for Dynamic Universe Allocation and Routing."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from brain_research.application.planner import select_optimal_universe
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate, ExperimentPlan
from brain_research.domain.models_research import (
    ResearchClaim,
    ResearchGoal,
    ResearchPacket,
)
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.graph.nodes.research_nodes import _research_agent


def _make_sample_packet() -> ResearchPacket:
    return ResearchPacket(
        packet_id="test-packet",
        source_manifest=["test.pdf"],
        claims=[
            ResearchClaim(
                claim_id="cl1",
                text="momentum effect",
                source_ids=["test.pdf"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis="momentum anomaly",
        created_at=datetime.now(timezone.utc),
    )


def test_config_universe_routing_mode_default_and_validation() -> None:
    """Config has wqb_universe_routing_mode defaulting to 'least_crowded'."""
    settings = Settings()
    assert settings.wqb_universe_routing_mode == "least_crowded"

    settings_rr = Settings(wqb_universe_routing_mode="round_robin")
    assert settings_rr.wqb_universe_routing_mode == "round_robin"

    settings_fixed = Settings(wqb_universe_routing_mode="fixed")
    assert settings_fixed.wqb_universe_routing_mode == "fixed"


def test_select_optimal_universe_least_crowded_selection() -> None:
    """Least crowded selection chooses profile with lowest submitted alpha count."""
    matrix = [
        {"region": "USA", "universe": "TOP3000"},
        {"region": "USA", "universe": "TOP500"},
        {"region": "USA", "universe": "TOP1000"},
    ]
    submitted = [
        {"settings": {"universe": "TOP3000"}},
        {"settings": {"universe": "TOP3000"}},
        {"settings": {"universe": "TOP1000"}},
    ]
    # TOP3000: 2, TOP1000: 1, TOP500: 0 -> TOP500 chosen
    chosen = select_optimal_universe(
        matrix, submitted_records=submitted, mode="least_crowded"
    )
    assert chosen["universe"] == "TOP500"


def test_select_optimal_universe_round_robin() -> None:
    """Round robin cycles deterministically via step_index."""
    matrix = [
        {"region": "USA", "universe": "TOP3000"},
        {"region": "USA", "universe": "TOP500"},
    ]
    assert (
        select_optimal_universe(matrix, mode="round_robin", step_index=0)["universe"]
        == "TOP3000"
    )
    assert (
        select_optimal_universe(matrix, mode="round_robin", step_index=1)["universe"]
        == "TOP500"
    )
    assert (
        select_optimal_universe(matrix, mode="round_robin", step_index=2)["universe"]
        == "TOP3000"
    )


def test_research_agent_propagates_simulation_settings_to_goal() -> None:
    """_research_agent uses simulation_settings for target_universe in ResearchGoal."""
    packet = _make_sample_packet()
    state = initial_state(
        run_id="run-test",
        iteration_id="iteration-1",
        simulation_settings={"region": "USA", "universe": "TOP500", "delay": "1"},
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_topic"] = "momentum"

    node_fn = _research_agent(provider=None, seed_packet=packet)
    output = node_fn(state)

    goal_dict = output.get("research_goal")
    assert goal_dict is not None
    assert goal_dict["target_universe"] == "TOP500"
    assert goal_dict["target_region"] == "USA"


def test_research_agent_passes_derived_goal_to_resolve_packet() -> None:
    """_research_agent passes derived goal from simulation_settings to resolve_packet."""
    packet = _make_sample_packet()
    mock_research_agent = MagicMock()
    mock_research_agent.resolve_packet.return_value = packet

    state = initial_state(
        run_id="run-test-resolve",
        iteration_id="iteration-1",
        simulation_settings={"region": "USA", "universe": "TOP200", "delay": "1"},
    )
    state["research_topic"] = "value"

    node_fn = _research_agent(
        provider=None, seed_packet=None, research_agent=mock_research_agent
    )
    _ = node_fn(state)

    assert mock_research_agent.resolve_packet.called
    kwargs = mock_research_agent.resolve_packet.call_args[1]
    passed_goal = kwargs.get("goal")
    assert passed_goal is not None
    assert getattr(passed_goal, "target_universe", None) == "TOP200"
    assert getattr(passed_goal, "target_region", None) == "USA"


def test_expression_agent_uses_experiment_plan_universe() -> None:
    """_expression_agent respects target_universe from experiment_plan over default."""
    packet = _make_sample_packet()
    mock_agent = MagicMock()
    mock_agent.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="c1", expression="rank(close)", fingerprint="fp1"
            )
        ],
        prompt_version="v1",
        model_name="test",
        prompt_hash="hash1",
        rejected_expressions=[],
        usage={},
    )

    state = initial_state(
        run_id="run-test",
        iteration_id="iteration-1",
        simulation_settings={"region": "USA", "universe": "TOP500"},
    )
    state["research_packet"] = packet.model_dump(mode="json")
    state["research_goal"] = ResearchGoal(
        goal_id="g1",
        description="test",
        target_universe="TOP3000",
    ).model_dump(mode="json")
    state["experiment_plan"] = ExperimentPlan(
        plan_id="p1",
        hypothesis_id="h1",
        objective="test",
        target_region="USA",
        target_universe="TOP1000",
    ).model_dump(mode="json")

    expr_fn = _expression_agent(generator=None, alpha_agent=mock_agent)
    _ = expr_fn(state)

    # Verify alpha_agent.generate received target_universe from experiment_plan ("TOP1000")
    mock_agent.generate.assert_called_once()
    _, kwargs = mock_agent.generate.call_args
    assert kwargs.get("universe") == "TOP1000"
