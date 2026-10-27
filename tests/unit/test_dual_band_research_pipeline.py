"""Unit tests verifying Dual-Band Research Pipeline (Band 1 Exploration vs Band 2 Exploitation)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.generation import AlphaGenerator, lint_prompt_compliance
from brain_research.application.llm import OpenAICompatibleClient
from brain_research.config import Settings
from brain_research.domain.alpha import default_catalog
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.memory_items import RelevantMemoryItem
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentPlan,
    ExperimentType,
)
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchClaim, ResearchPacket
from brain_research.domain.run_state import initial_state
from brain_research.graph.nodes.expression_nodes import _expression_agent
from brain_research.llm_contracts.generation.schemas import GeneratedCandidate


def test_current_run_metrics_take_precedence_over_persisted_memory() -> None:
    """A stale memory hit must not replace the metrics from the active run."""
    from brain_research.application.generation import _build_prior_feedback

    current = _sample_experiment(
        exp_id="current",
        sharpe=-0.05,
        turnover=0.88,
        fitness=-0.01,
        passed=False,
        reasons=["HIGH_TURNOVER"],
    )
    stale = RelevantMemoryItem(
        item_id="stale-memory",
        expression="rank(old_field)",
        sharpe=9.99,
        turnover=0.01,
        fitness=9.99,
        rejection_reasons=[],
        is_positive=True,
    )

    feedback = _build_prior_feedback(
        prior_experiments=[current],
        relevant_items=[stale],
    )

    assert "-0.05" in feedback
    assert "-0.01" in feedback
    assert "9.99" not in feedback


def _sample_packet(
    packet_id: str = "pkt-test-1", hypothesis: str = "Momentum with liquidity filter"
) -> ResearchPacket:
    return ResearchPacket(
        packet_id=packet_id,
        source_manifest=["source-manifest-1"],
        claims=[
            ResearchClaim(
                claim_id="claim-1",
                text="Order flow imbalance drives short-term price momentum",
                source_ids=["src-1"],
                as_of=datetime.now(timezone.utc),
                leakage_checked=True,
            )
        ],
        hypothesis=hypothesis,
        formula_patterns=["ts_decay_linear(rank(close / open), 10)"],
        created_at=datetime.now(timezone.utc),
    )


def _sample_experiment(
    exp_id: str = "exp-1",
    expression: str = "rank(returns / ts_mean(volume, 5))",
    sharpe: float = 1.35,
    turnover: float = 0.65,
    fitness: float = 1.10,
    passed: bool = True,
    reasons: list[str] | None = None,
) -> CandidateExperiment:
    cand = AlphaCandidate(
        candidate_id=f"cand-{exp_id}",
        expression=expression,
        fingerprint=f"fp-{exp_id}",
    )
    sim = SimulationResult(
        operation_key=f"sim-{exp_id}",
        candidate_id=cand.candidate_id,
        execution_mode=ExecutionMode.SIMULATED,
        expression=expression,
        status=ExternalOperationStatus.SUCCEEDED
        if passed
        else ExternalOperationStatus.FAILED,
        metrics={
            "sharpe": sharpe,
            "turnover": turnover,
            "fitness": fitness,
            "margin": 0.002,
        },
        error_code=None if passed else "HIGH_TURNOVER",
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="policy-v1",
        passed=passed,
        scorecard={
            "sharpe": sharpe,
            "turnover": turnover,
            "fitness": fitness,
            "margin": 0.002,
        },
        rejection_reasons=reasons or ([] if passed else ["HIGH_TURNOVER"]),
    )
    return CandidateExperiment(
        experiment_id=exp_id,
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        rejection_reasons=eval_dec.rejection_reasons,
    )


def test_band1_exploration_mode_includes_compact_metric_feedback() -> None:
    """Exploration must expose prior outcomes so the next alpha can improve."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = _sample_packet("pkt-band1", "Pure factor space exploration")
    failed_exp1 = _sample_experiment(
        exp_id="fail-1",
        expression="rank(returns / ts_mean(volume, 5))",
        sharpe=0.45,
        turnover=0.88,
        fitness=0.30,
        passed=False,
        reasons=["HIGH_TURNOVER", "LOW_SHARPE"],
    )
    failed_exp2 = _sample_experiment(
        exp_id="fail-2",
        expression="ts_delta(pe, 10)",
        sharpe=0.20,
        turnover=0.10,
        fitness=0.15,
        passed=False,
        reasons=["LOW_SHARPE"],
    )

    captured_prompts: dict[str, Any] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        captured_prompts["temperature"] = kwargs.get("temperature")
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Novel orthogonal mechanism",
            candidates=[GeneratedCandidate(expression="rank(close)")],
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]

    # Explicit exploration mode with prior experiments provided
    generator.generate(
        packet,
        mode="exploration",
        prior_experiments=[failed_exp1, failed_exp2],
        policy=EvaluationPolicy(
            version="evaluation-test",
            min_sharpe=0.25,
            min_fitness=0.10,
            max_turnover=0.70,
        ),
    )

    user_prompt = captured_prompts.get("user", "")
    temp = captured_prompts.get("temperature")

    # Prior formulas stay masked, but the metric/rejection signal must reach the
    # next generation call so exploration is still feedback-driven.
    assert "rank(returns / ts_mean(volume, 5))" not in user_prompt
    assert "ts_delta(pe, 10)" not in user_prompt
    assert "Prior Simulation Results & Metric Feedback:" in user_prompt
    assert "Prior Simulation Telemetry" in user_prompt
    assert "HIGH_TURNOVER" in user_prompt
    assert "0.45" in user_prompt
    assert "0.88 > 0.70" in user_prompt
    assert "inf" not in user_prompt
    assert lint_prompt_compliance(user_prompt) == []

    # 2. Verify clean research context is present
    assert "Research hypothesis: Pure factor space exploration" in user_prompt
    assert "Allowed fields by Category:" in user_prompt
    assert "Allowed operators by Category:" in user_prompt

    # 3. Verify exploration temperature defaults to dynamic exploration band (0.70 - 0.80)
    assert temp is not None
    assert 0.70 <= float(temp) <= 0.80


def test_band2_exploitation_mode_injects_parent_lineage_telemetry() -> None:
    """Band 2 Exploitation mode injects parent candidate single-lineage telemetry and focused temperature."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = _sample_packet("pkt-band2", "Targeted mutation of promising candidate")
    parent_exp = _sample_experiment(
        exp_id="parent-cand-101",
        expression="ts_decay_linear(rank(volume / adv20), 5)",
        sharpe=1.42,
        turnover=0.78,
        fitness=1.15,
        passed=True,
    )

    captured_prompts: dict[str, Any] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["system"] = str(kwargs.get("system", ""))
        captured_prompts["user"] = str(kwargs.get("user", ""))
        captured_prompts["temperature"] = kwargs.get("temperature")
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Mutated decay and group neutralization",
            candidates=[
                GeneratedCandidate(
                    expression="group_neutralize(ts_decay_linear(rank(volume / adv20), 20), subindustry)"
                )
            ],
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]

    generator.generate(
        packet,
        mode="exploitation",
        parent_candidate=parent_exp,
        mutation_targets=["REDUCE_TURNOVER", "OPTIMIZE_DECAY", "DEEPEN_NEUTRALIZATION"],
    )

    user_prompt = captured_prompts.get("user", "")
    temp = captured_prompts.get("temperature")

    # 1. Verify parent lineage telemetry is injected (without raw expression to prevent Pink Elephant bias)
    assert "BAND 2 EXPLOITATION TELEMETRY" in user_prompt
    assert "Parent Lineage Target: Structural Topology" in user_prompt
    assert "1.42" in user_prompt  # Sharpe
    assert "0.78" in user_prompt  # Turnover
    assert "1.15" in user_prompt  # Fitness
    assert "REDUCE_TURNOVER" in user_prompt
    assert "OPTIMIZE_DECAY" in user_prompt

    # 2. Verify focused temperature (0.30 - 0.50)
    assert temp is not None
    assert 0.30 <= float(temp) <= 0.50


def test_autonomous_graph_switches_band1_and_band2() -> None:
    """Autonomous graph _expression_agent switches between Band 1 Exploration and Band 2 Exploitation."""
    mock_generator = MagicMock()
    mock_generator.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="c-out-1",
                expression="rank(close)",
                fingerprint="fp-out-1",
            )
        ],
        prompt_version="v1",
        model_name="mock-model",
        prompt_hash="h" * 64,
        rejected_expressions=[],
        usage={},
    )

    node = _expression_agent(generator=mock_generator, alpha_agent=None)

    # Case A: Initial alpha / No parent experiment -> Band 1 Exploration
    state_exploration = initial_state(run_id="run-band1-test")
    state_exploration["research_packet"] = _sample_packet("pkt-init").model_dump(
        mode="json"
    )
    state_exploration["experiment_plan"] = ExperimentPlan(
        plan_id="plan-init",
        hypothesis_id="hyp-1",
        objective="Initial exploration",
        experiment_type=ExperimentType.INITIAL_ALPHA,
    ).model_dump(mode="json")

    node(state_exploration)

    assert mock_generator.generate.called
    call_kwargs_a = mock_generator.generate.call_args.kwargs
    assert call_kwargs_a.get("mode") == "exploration"

    mock_generator.reset_mock()

    # Case B: Robustness / Mutation search with parent experiment -> Band 2 Exploitation
    parent_exp = _sample_experiment(
        "parent-1", "rank(open / close)", sharpe=1.30, turnover=0.50, fitness=1.0
    )
    state_exploitation = initial_state(run_id="run-band2-test")
    state_exploitation["research_packet"] = _sample_packet("pkt-mutate").model_dump(
        mode="json"
    )
    state_exploitation["current_experiment"] = parent_exp.model_dump(mode="json")
    state_exploitation["experiment_plan"] = ExperimentPlan(
        plan_id="plan-mutate",
        hypothesis_id="hyp-2",
        objective="Robustness testing and parameter mutation",
        experiment_type=ExperimentType.ROBUSTNESS_TEST,
    ).model_dump(mode="json")

    node(state_exploitation)

    assert mock_generator.generate.called
    call_kwargs_b = mock_generator.generate.call_args.kwargs
    assert call_kwargs_b.get("mode") == "exploitation"
    assert call_kwargs_b.get("parent_candidate") is not None


def test_band1_default_mode_and_orthogonal_types() -> None:
    """AlphaGenerator defaults to exploration when mode is omitted, and autonomous router handles jump types."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)
    packet = _sample_packet("pkt-default", "Default exploration mode check")

    captured_prompts: dict[str, Any] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["user"] = str(kwargs.get("user", ""))
        captured_prompts["temperature"] = kwargs.get("temperature")
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Default mode hypothesis",
            candidates=[GeneratedCandidate(expression="rank(close)")],
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]

    # Mode omitted -> default exploration
    generator.generate(packet)
    assert "BAND 2 EXPLOITATION TELEMETRY" not in captured_prompts["user"]
    assert 0.70 <= float(captured_prompts["temperature"]) <= 0.80

    # Router check: ORTHOGONAL_JUMP -> exploration
    mock_gen = MagicMock()
    mock_gen.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="c1", expression="rank(open)", fingerprint="fp1"
            )
        ],
        prompt_version="v1",
        model_name="m",
        prompt_hash="h" * 64,
        rejected_expressions=[],
        usage={},
    )
    node = _expression_agent(generator=mock_gen, alpha_agent=None)
    state = initial_state(run_id="run-jump")
    state["research_packet"] = packet.model_dump(mode="json")
    state["experiment_plan"] = ExperimentPlan(
        plan_id="plan-jump",
        hypothesis_id="hyp-j",
        objective="Orthogonal jump exploration",
        experiment_type=ExperimentType.ORTHOGONAL_JUMP,
    ).model_dump(mode="json")
    node(state)
    assert mock_gen.generate.call_args.kwargs.get("mode") == "exploration"

    # Router check: MUTATION_SEARCH with parent experiment -> exploitation
    mock_gen.reset_mock()
    parent_exp = _sample_experiment(
        "p-mut", "rank(open)", sharpe=1.2, turnover=0.4, fitness=0.9
    )
    state_mut = initial_state(run_id="run-mut")
    state_mut["research_packet"] = packet.model_dump(mode="json")
    state_mut["current_experiment"] = parent_exp.model_dump(mode="json")
    state_mut["experiment_plan"] = ExperimentPlan(
        plan_id="plan-mut",
        hypothesis_id="hyp-m",
        objective="Mutation search",
        experiment_type=ExperimentType.MUTATION_SEARCH,
    ).model_dump(mode="json")
    node(state_mut)
    assert mock_gen.generate.call_args.kwargs.get("mode") == "exploitation"
    assert mock_gen.generate.call_args.kwargs.get("parent_candidate") is not None


def test_band2_auto_derives_mutation_goals_when_none_provided() -> None:
    """Band 2 auto-derives targeted mutation goals based on parent metrics when none are passed."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)

    packet = _sample_packet("pkt-auto-goals", "Auto derive mutation targets")
    parent_exp = _sample_experiment(
        exp_id="parent-high-turnover",
        expression="rank(close / ts_mean(close, 3))",
        sharpe=1.50,
        turnover=0.85,  # High turnover > 0.70
        fitness=1.20,
    )

    captured_prompts: dict[str, Any] = {}

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_prompts["user"] = str(kwargs.get("user", ""))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Hyp",
            candidates=[
                GeneratedCandidate(expression="ts_decay_linear(rank(close), 10)")
            ],
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]

    generator.generate(
        packet,
        mode="exploitation",
        parent_candidate=parent_exp,
        mutation_targets=None,
    )

    user_prompt = captured_prompts.get("user", "")
    assert "REDUCE_TURNOVER" in user_prompt
    assert "OPTIMIZE_DECAY" in user_prompt
    assert "DEEPEN_NEUTRALIZATION" in user_prompt


def test_alpha_agent_forwards_mode_and_telemetry() -> None:
    """AlphaAgent correctly forwards mode and parent candidate telemetry to the generator."""
    mock_gen = MagicMock()
    mock_gen.generate.return_value = MagicMock(
        candidates=[
            AlphaCandidate(
                candidate_id="c-ag", expression="rank(volume)", fingerprint="fp-ag"
            )
        ],
        prompt_version="v1",
        model_name="m",
        prompt_hash="h" * 64,
        rejected_expressions=[],
        usage={},
    )
    agent = AlphaAgent(generator=mock_gen, catalog=default_catalog())
    packet = _sample_packet("pkt-ag", "Alpha agent forwarding check")
    parent_exp = _sample_experiment(
        "parent-ag", "rank(volume)", sharpe=1.4, turnover=0.5, fitness=1.1
    )

    agent.generate(
        packet,
        mode="exploitation",
        parent_candidate=parent_exp,
    )

    assert mock_gen.generate.called
    kwargs = mock_gen.generate.call_args.kwargs
    assert kwargs.get("mode") == "exploitation"
    assert kwargs.get("parent_candidate") == parent_exp


def test_explicit_temperature_override_honored_in_both_modes() -> None:
    """Explicit temperature overrides the mode default in both exploration and exploitation."""
    catalog = default_catalog()
    client = OpenAICompatibleClient(Settings())
    generator = AlphaGenerator(client=client, catalog=catalog)
    packet = _sample_packet("pkt-temp", "Temperature override test")

    captured_temps: list[float] = []

    def mock_complete_json(*args: object, **kwargs: object) -> object:
        captured_temps.append(float(kwargs.get("temperature", 0.0)))
        model_cls: type = kwargs.get("response_model")  # type: ignore[assignment]
        return model_cls(
            hypothesis="Temp hyp",
            candidates=[GeneratedCandidate(expression="rank(close)")],
        )

    client.complete_json = mock_complete_json  # type: ignore[assignment]

    generator.generate(packet, mode="exploration", temperature=0.95)
    assert captured_temps[-1] == pytest.approx(0.95)

    generator.generate(packet, mode="exploitation", temperature=0.15)
    assert captured_temps[-1] == pytest.approx(0.15)
