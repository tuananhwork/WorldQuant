"""Unit tests for research decision node logic: state preservation, near-pass preservation, and circuit breaker."""

from __future__ import annotations

from typing import Any

from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    CandidateSimulation,
    ExperimentDecision,
)
from brain_research.domain.models_core import (
    ExecutionMode,
    ExternalOperationStatus,
    RunStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import (
    _inner_research_decision_impl,
    _research_decision,
)
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision
from brain_research.llm_contracts.refinement import (
    AlphaRefinementResponse,
    RefinedAlphaCandidate,
)
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision


class MockModelerClient:
    def __init__(self, response: AlphaRefinementResponse) -> None:
        self.response = response

    def complete_json(self, **kwargs: Any) -> AlphaRefinementResponse:
        return self.response


def _build_mock_agent(
    refined_expression: str = "rank(ts_decay_linear(close, 10))",
) -> Any:
    from brain_research.agents.alpha_agent import AlphaAgent

    refine_resp = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression=refined_expression,
                rationale="Refined candidate",
                intended_improvements=["Sharpe"],
            )
        ],
    )
    client = MockModelerClient(refine_resp)
    return AlphaAgent(generator=None, catalog=default_catalog(), client=client)


# =========================================================================
# 1. STATE OVERWRITE TESTS: Preserve PAUSED, BLOCKED, FAILED, etc.
# =========================================================================


def test_research_decision_preserves_paused_status() -> None:
    """When state is PAUSED, decision node must not overwrite status to RUNNING."""
    cand = AlphaCandidate(
        candidate_id="cand-paused", expression="rank(close)", fingerprint="fp-paused"
    )
    state = GraphStateModel(
        run_id="run-paused",
        status=RunStatus.PAUSED,
        candidate=cand,
        simulation=SimulationResult(
            operation_key="op-p",
            candidate_id="cand-paused",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": 1.0, "pnl": 500_000.0},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-paused",
            policy_version="pol-1",
            passed=False,
            scorecard={"sharpe": 1.0},
        ),
    ).to_state()

    agent = _build_mock_agent()
    out = _research_decision(state, alpha_agent=agent)
    assert out["status"] == RunStatus.PAUSED.value


def test_research_decision_preserves_blocked_and_failed_statuses() -> None:
    """When state is BLOCKED or FAILED, decision node must preserve terminal status."""
    cand = AlphaCandidate(
        candidate_id="cand-term", expression="rank(close)", fingerprint="fp-term"
    )
    for term_status in (RunStatus.BLOCKED, RunStatus.FAILED, RunStatus.NEEDS_REVIEW):
        state = GraphStateModel(
            run_id=f"run-{term_status.value}",
            status=term_status,
            candidate=cand,
            simulation=SimulationResult(
                operation_key="op-t",
                candidate_id="cand-term",
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.SIMULATED,
                metrics={"sharpe": 0.5, "pnl": 50_000.0},
            ),
            evaluation=EvaluationDecision(
                candidate_id="cand-term",
                policy_version="pol-1",
                passed=False,
                scorecard={"sharpe": 0.5},
            ),
        ).to_state()

        agent = _build_mock_agent()
        out = _research_decision(state, alpha_agent=agent)
        assert out["status"] == term_status.value


# =========================================================================
# 2. NEAR-PASS OPTIMIZATION PRESERVATION TESTS
# =========================================================================


def test_near_pass_high_sharpe_preserves_simulation_and_evaluation() -> None:
    """Candidates with Sharpe >= 1.20 preserve simulation & evaluation for optimizer routing."""
    cand = AlphaCandidate(
        candidate_id="cand-near-pass-sharpe",
        expression="rank(close)",
        fingerprint="fp-nps",
    )
    sim = SimulationResult(
        operation_key="op-np",
        candidate_id="cand-near-pass-sharpe",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.28, "fitness": 0.85, "turnover": 0.12, "pnl": 400_000.0},
    )
    ev = EvaluationDecision(
        candidate_id="cand-near-pass-sharpe",
        policy_version="pol-1",
        passed=False,
        scorecard={"sharpe": 1.28, "fitness": 0.85, "turnover": 0.12},
        rejection_reasons=["LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-near-pass-1",
        candidate=cand,
        simulation=sim,
        evaluation=ev,
        status=RunStatus.RUNNING,
    ).to_state()

    agent = _build_mock_agent()
    out = _research_decision(state, alpha_agent=agent)

    # Near-pass is routed to the optimizer by policy without consulting the strategist.
    assert out["research_decision"] is None
    assert out["research_decision_reason"] == "NEAR_PASS_ROUTE_TO_OPTIMIZER"
    assert out.get("simulation") is None
    assert out.get("evaluation") is None


def test_near_pass_high_pnl_preserves_simulation_and_evaluation() -> None:
    """Candidates with PnL > $1,000,000 preserve simulation & evaluation for optimizer routing."""
    cand = AlphaCandidate(
        candidate_id="cand-near-pass-pnl",
        expression="rank(close)",
        fingerprint="fp-npp",
    )
    sim = SimulationResult(
        operation_key="op-np-pnl",
        candidate_id="cand-near-pass-pnl",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.10, "fitness": 0.70, "turnover": 0.15, "pnl": 1_500_000.0},
    )
    ev = EvaluationDecision(
        candidate_id="cand-near-pass-pnl",
        policy_version="pol-1",
        passed=False,
        scorecard={"sharpe": 1.10, "fitness": 0.70, "turnover": 0.15},
        rejection_reasons=["LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-near-pass-2",
        candidate=cand,
        simulation=sim,
        evaluation=ev,
        status=RunStatus.RUNNING,
    ).to_state()

    agent = _build_mock_agent()
    out = _research_decision(state, alpha_agent=agent)

    # Seed exploitation (runs 31-45): Sharpe 1.10 >= 0.8x the policy minimum now goes to
    # the optimizer (18% pass-grade per simulation) instead of LLM mutation (5.6%).
    assert out["research_decision_reason"] == "NEAR_PASS_ROUTE_TO_OPTIMIZER"
    # The partial update must not clear the simulation/evaluation the optimizer needs.
    assert out.get("simulation", "unchanged") is not None
    assert out.get("evaluation", "unchanged") is not None


def test_non_near_pass_candidate_clears_simulation_and_evaluation() -> None:
    """Candidates failing near-pass criteria (low Sharpe, low PnL) clear simulation & evaluation."""
    cand = AlphaCandidate(
        candidate_id="cand-low", expression="rank(close)", fingerprint="fp-low"
    )
    sim = SimulationResult(
        operation_key="op-low",
        candidate_id="cand-low",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.45, "fitness": 0.30, "turnover": 0.50, "pnl": 30_000.0},
    )
    ev = EvaluationDecision(
        candidate_id="cand-low",
        policy_version="pol-1",
        passed=False,
        scorecard={"sharpe": 0.45, "fitness": 0.30, "turnover": 0.50},
        rejection_reasons=["LOW_SHARPE", "LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-low-1",
        candidate=cand,
        simulation=sim,
        evaluation=ev,
        status=RunStatus.RUNNING,
    ).to_state()

    agent = _build_mock_agent()
    out = _research_decision(state, alpha_agent=agent)

    assert out["research_decision"] == ExperimentDecision.MUTATE_CANDIDATE.value
    assert out.get("simulation") is None
    assert out.get("evaluation") is None

    merged_state = {**state, **out}
    route = _route_after_research_decision(merged_state)
    assert route != "optimize_agent"


# =========================================================================
# 3. CIRCUIT BREAKER ROLLBACK HYGIENE TESTS
# =========================================================================


def test_circuit_breaker_keys_by_hypothesis_id_across_candidates() -> None:
    """Rollback counter accumulates under hypothesis_id even when candidate_id changes."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-momentum-42", statement="Momentum Anomaly", title="Momentum"
    )
    peak_cand = AlphaCandidate(
        candidate_id="cand-gen-1",
        expression="rank(close)",
        fingerprint="fp-gen-1",
        hypothesis_id="hyp-momentum-42",
    )
    peak_exp = CandidateExperiment(
        candidate=peak_cand, metrics={"sharpe": 0.85, "pnl": 200_000.0}
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-gen-2",
        expression="rank(open)",
        fingerprint="fp-gen-2",
        hypothesis_id="hyp-momentum-42",
    )
    curr_sim = SimulationResult(
        operation_key="op-sub",
        candidate_id="cand-gen-2",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.20, "turnover": 0.20},
    )

    # Ceiling for Sharpe 0.85 is Tier 3 (ceiling = 4).
    # attempts already = 3 under hypothesis_id
    state_3 = GraphStateModel(
        run_id="run-hyp-track",
        iteration_id="it-3",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"hyp-momentum-42": 3},
    ).to_state()

    agent = _build_mock_agent()
    out_3 = _inner_research_decision_impl(state_3, alpha_agent=agent)
    # 3 < 4: still allows mutation
    assert out_3.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    attempts_out = out_3.get("peak_candidate_rollback_attempts", {})
    assert attempts_out.get("hyp-momentum-42") == 4

    # Now attempt 4 (>= 4): circuit breaker MUST trigger NEW_HYPOTHESIS
    state_4 = GraphStateModel(
        run_id="run-hyp-track",
        iteration_id="it-4",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"hyp-momentum-42": 4},
    ).to_state()

    out_4 = _inner_research_decision_impl(state_4, alpha_agent=agent)
    assert out_4.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    assert "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED" in out_4.get(
        "research_decision_reason", ""
    )


def test_circuit_breaker_flushes_queue_and_never_falls_back_to_valid_queue() -> None:
    """When rollback ceiling is reached, candidate_queue MUST be emptied with zero fallback."""
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-flush-queue", statement="Flush test", title="Flush"
    )
    peak_cand = AlphaCandidate(
        candidate_id="cand-pk", expression="rank(close)", fingerprint="fp-pk"
    )
    peak_exp = CandidateExperiment(candidate=peak_cand, metrics={"sharpe": 1.25})
    curr_cand = AlphaCandidate(
        candidate_id="cand-cur", expression="rank(open)", fingerprint="fp-cur"
    )
    queued_cand = AlphaCandidate(
        candidate_id="cand-in-queue", expression="rank(volume)", fingerprint="fp-iq"
    )
    curr_sim = CandidateSimulation(
        operation_key="op-cur",
        candidate_id="cand-cur",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 0.40},
    )

    class StrategistTargetingPeak:
        client = object()

        def reflect_and_decide_strategy(
            self, **kwargs: Any
        ) -> SynthesisReflectionDecision:
            return SynthesisReflectionDecision(
                chosen_decision="DEEP_REFINE",
                target_candidate_id="cand-pk",
                economic_diagnosis="Targeting peak candidate at ceiling limit",
            )

    # Ceiling for Sharpe 1.25 is Tier 1 (ceiling = 7). Setting attempts = 7.
    state = GraphStateModel(
        run_id="run-no-fallback",
        iteration_id="it-7",
        status=RunStatus.RUNNING,
        candidate=curr_cand,
        current_hypothesis=hyp,
        simulation=curr_sim,
        candidate_queue=[queued_cand],
        peak_candidate_rollback_attempts={"hyp-flush-queue": 7},
        experiments=[peak_exp],
    ).to_state()

    out = _research_decision(state, alpha_agent=StrategistTargetingPeak())

    # MUST be NEW_HYPOTHESIS, NOT CONTINUE_HYPOTHESIS
    assert out["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert out["candidate_queue"] == []
    assert out["next_candidate_queued"] is False
    assert out["candidate_batch"] == []
    assert out["reflection_directives"] == []
    assert out["diagnostic_culprits"] == []
    assert out["failure_context"] is None


def test_new_hypothesis_clears_prompt_bloat_context() -> None:
    """When NEW_HYPOTHESIS is decided, reflection_directives, diagnostic_culprits, and failure_context are wiped."""
    from brain_research.domain.models_core import FailureContext

    class MockStrategistNewHyp:
        client = object()

        def reflect_and_decide_strategy(
            self, **kwargs: Any
        ) -> SynthesisReflectionDecision:
            return SynthesisReflectionDecision(
                chosen_decision="NEW_HYPOTHESIS",
                economic_diagnosis="Hypothesis exhausted, pivoting to new hypothesis",
            )

    cand = AlphaCandidate(
        candidate_id="cand-bloat", expression="rank(close)", fingerprint="fp-bloat"
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-bloat", statement="Bloat test", title="Bloat"
    )
    state = GraphStateModel(
        run_id="run-bloat",
        iteration_id="it-bloat",
        status=RunStatus.RUNNING,
        candidate=cand,
        current_hypothesis=hyp,
        reflection_directives=["directive-1", "directive-2"],
        diagnostic_culprits=["culprit_field_1"],
        failure_context=FailureContext(
            candidate_id="cand-bloat", failure_code="LOW_SHARPE"
        ),
        simulation=SimulationResult(
            operation_key="op-bloat",
            candidate_id="cand-bloat",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.SIMULATED,
            metrics={"sharpe": 0.20, "turnover": 0.50},
        ),
        evaluation=EvaluationDecision(
            candidate_id="cand-bloat",
            policy_version="pol-1",
            passed=False,
            scorecard={"sharpe": 0.20},
        ),
        experiments=[CandidateExperiment(candidate=cand, metrics={"sharpe": 0.20})],
    ).to_state()

    out = _research_decision(state, alpha_agent=MockStrategistNewHyp())

    assert out["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert out["reflection_directives"] == []
    assert out["diagnostic_culprits"] == []
    assert out["failure_context"] is None
