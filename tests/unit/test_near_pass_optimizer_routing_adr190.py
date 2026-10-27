"""TDD Unit Tests for ADR-190:
1. Near-Pass candidate routing to optimize_agent without ID mismatch disruption.
2. Modeler prompt simulation_settings context injection.
3. Modeler prompt Price-Volume turnover tail conviction guidance conforming to LLM_PROMPT_RULES.
"""

import json
from unittest.mock import MagicMock

from brain_research.agents.alpha.modeler import AlphaModeler
from brain_research.domain.models import AlphaCandidate, CandidateEvaluation
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision


def test_near_pass_candidate_viable_for_opt_preserves_parent_candidate_and_routes_to_optimizer() -> (
    None
):
    """Verify that when is_candidate_viable_for_opt triggers NEAR_PASS_CANDIDATE_ROUTE_TO_OPTIMIZER,
    the candidate in state is preserved as parent_cand so optimizer receives the evaluated candidate,
    and routing goes directly to optimize_agent.
    """
    parent_cand = AlphaCandidate(
        candidate_id="candidatepk-near-pass-test",
        expression="multiply(-ts_zscore(close, 8), min(divide(volume, max(adv20, 1)), 3))",
        fingerprint="fp-near-pass-test",
    )

    state = GraphStateModel(
        run_id="run-test-adr190",
        iteration_id="iter-1",
        candidate=parent_cand,
        candidate_id=parent_cand.candidate_id,
        simulation=SimulationResult(
            operation_key="op-near-pass-test",
            candidate_id=parent_cand.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={
                "sharpe": 1.25,
                "fitness": 0.88,
                "turnover": 0.35,
                "returns": 0.12,
                "pnl": 200000.0,
            },
            settings={
                "universe": "TOP3000",
                "delay": "1",
                "decay": "5",
                "neutralization": "SUBINDUSTRY",
                "truncation": "0.08",
            },
        ),
        evaluation=EvaluationDecision(
            candidate_id=parent_cand.candidate_id,
            policy_version="policy-test",
            passed=False,
            scorecard={
                "sharpe": 1.25,
                "fitness": 0.88,
                "turnover": 0.35,
                "returns": 0.12,
                "pnl": 200000.0,
            },
            rejection_reasons=[
                "THRESHOLD_FAILED:fitness",
                "WQ_CHECK_FAILED:LOW_FITNESS",
            ],
        ),
        simulation_settings={
            "universe": "TOP3000",
            "delay": "1",
            "decay": "5",
            "neutralization": "SUBINDUSTRY",
            "truncation": "0.08",
        },
        status=RunStatus.RUNNING,
    )

    mock_variant = AlphaCandidate(
        candidate_id="candidate-new-variant-1",
        expression="multiply(-ts_zscore(close, 8), min(signed_power(divide(volume, max(adv20, 1)), 1.2), 3))",
        fingerprint="fp-new-variant",
    )
    mock_alpha_agent = MagicMock()
    mock_alpha_agent.refine_with_strategic_directive.return_value = [mock_variant]

    output = _research_decision(state.to_state(), alpha_agent=mock_alpha_agent)

    # 1. Near-pass candidates are routed deterministically; the strategist is not consulted
    assert output["research_decision"] is None
    assert output["research_decision_reason"] == "NEAR_PASS_ROUTE_TO_OPTIMIZER"
    mock_alpha_agent.reflect_and_decide_strategy.assert_not_called()

    # 2. Must preserve parent_cand so optimizer receives the evaluated candidate
    assert output["candidate_id"] == parent_cand.candidate_id
    assert output["candidate"]["candidate_id"] == parent_cand.candidate_id

    # 3. Router must route directly to optimize_agent
    merged_state = {**state.to_state(), **output}
    destination = _route_after_research_decision(merged_state)
    assert destination == "optimize_agent", (
        f"Expected 'optimize_agent' but got {destination}"
    )


def test_modeler_prompt_includes_simulation_settings_context() -> None:
    """Verify that Modeler's user prompt includes simulation_settings (universe, delay, decay, truncation)."""
    modeler = AlphaModeler(catalog=None, client=MagicMock())

    candidate = AlphaCandidate(
        candidate_id="cand-test-1",
        expression="multiply(-ts_zscore(close, 8), volume)",
        fingerprint="fp-1",
    )
    simulation = SimulationResult(
        operation_key="op-sim-test",
        candidate_id="cand-test-1",
        execution_mode=ExecutionMode.REAL,
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.45, "fitness": 0.88, "turnover": 0.35, "returns": 0.12},
        settings={
            "universe": "TOP3000",
            "delay": "1",
            "decay": "5",
            "neutralization": "SUBINDUSTRY",
            "truncation": "0.08",
        },
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-test-1",
        policy_version="policy-test",
        passed=False,
        rejection_reasons=["THRESHOLD_FAILED:fitness"],
    )

    sys_p, user_p = modeler._build_refinement_prompt(
        candidate=candidate,
        simulation=simulation,
        evaluation=evaluation,
    )

    payload = json.loads(user_p)
    assert "simulation_settings" in payload
    sim_settings = payload["simulation_settings"]
    assert sim_settings.get("universe") == "TOP3000"
    assert str(sim_settings.get("decay")) == "5"
    assert sim_settings.get("neutralization") == "SUBINDUSTRY"
    assert sim_settings.get("truncation") == "0.08"


def test_modeler_prompt_includes_price_volume_tail_conviction_guidance() -> None:
    """Verify that Modeler's system prompt includes tail conviction guidance for price-volume signals
    without prescriptive formulas or sample alphas (conforming to docs/dev_rules/LLM_PROMPT_RULES.md).
    """
    modeler = AlphaModeler(catalog=None, client=MagicMock())
    sys_prompt = modeler._build_system_prompt()

    # Check key objective principles for short-term price-volume turnover reduction
    assert "turnover" in sys_prompt.lower()
    assert "responsiveness" in sys_prompt.lower()

    # Verify no sample alphas in sys_prompt
    for line in sys_prompt.splitlines():
        if "=" in line and "(" in line:
            assert not line.strip().startswith("alpha =")
