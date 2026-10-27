"""Unit tests for Adaptive Rollback Ceiling (ARC) 7-5-4-3 ratio."""

from __future__ import annotations

from typing import Any

from brain_research.config import Settings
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
from brain_research.domain.models_execution import SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import (
    _inner_research_decision_impl,
    _research_decision,
    compute_adaptive_rollback_ceiling,
)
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


# =========================================================================
# 1. PURE FUNCTION TESTS: compute_adaptive_rollback_ceiling
# =========================================================================


def test_arc_tier_1_high_sharpe() -> None:
    """TC-ARC-01: Sharpe >= 1.20 qualifies for Tier 1 (ceiling = 7)."""
    cand = AlphaCandidate(
        candidate_id="cand-1", expression="rank(close)", fingerprint="fp-1"
    )
    exp = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 1.36, "pnl": 500_000.0}
    )
    assert compute_adaptive_rollback_ceiling(exp) == 7


def test_arc_tier_1_high_pnl() -> None:
    """TC-ARC-02: PnL > $2,000,000 qualifies for Tier 1 even with moderate Sharpe."""
    cand = AlphaCandidate(
        candidate_id="cand-2", expression="rank(close)", fingerprint="fp-2"
    )
    exp = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 0.70, "pnl": 2_500_000.0}
    )
    assert compute_adaptive_rollback_ceiling(exp) == 7


def test_arc_tier_2_moderate_sharpe() -> None:
    """TC-ARC-03: 1.00 <= Sharpe < 1.20 qualifies for Tier 2 (ceiling = 5)."""
    cand = AlphaCandidate(
        candidate_id="cand-3", expression="rank(close)", fingerprint="fp-3"
    )
    exp_lower = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 1.00, "pnl": 500_000.0}
    )
    exp_upper = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 1.19, "pnl": 500_000.0}
    )
    assert compute_adaptive_rollback_ceiling(exp_lower) == 5
    assert compute_adaptive_rollback_ceiling(exp_upper) == 5


def test_arc_tier_2_moderate_pnl() -> None:
    """TC-ARC-04: PnL > $1,000,000 qualifies for Tier 2 even with low Sharpe."""
    cand = AlphaCandidate(
        candidate_id="cand-4", expression="rank(close)", fingerprint="fp-4"
    )
    exp = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 0.70, "pnl": 1_200_000.0}
    )
    assert compute_adaptive_rollback_ceiling(exp) == 5


def test_arc_tier_3_standard_signal() -> None:
    """TC-ARC-05: 0.80 <= Sharpe < 1.00 qualifies for Tier 3 (ceiling = 4)."""
    cand = AlphaCandidate(
        candidate_id="cand-5", expression="rank(close)", fingerprint="fp-5"
    )
    exp_lower = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 0.80, "pnl": 400_000.0}
    )
    exp_upper = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 0.99, "pnl": 400_000.0}
    )
    assert compute_adaptive_rollback_ceiling(exp_lower) == 4
    assert compute_adaptive_rollback_ceiling(exp_upper) == 4


def test_arc_tier_4_degraded_low_signal() -> None:
    """TC-ARC-06: Sharpe < 0.80 qualifies for Tier 4 (ceiling = 3)."""
    cand = AlphaCandidate(
        candidate_id="cand-6", expression="rank(close)", fingerprint="fp-6"
    )
    exp_sub = CandidateExperiment(
        candidate=cand, metrics={"sharpe": 0.50, "pnl": 100_000.0}
    )
    exp_neg = CandidateExperiment(
        candidate=cand, metrics={"sharpe": -0.20, "pnl": -50_000.0}
    )
    assert compute_adaptive_rollback_ceiling(exp_sub) == 3
    assert compute_adaptive_rollback_ceiling(exp_neg) == 3


def test_arc_fallback_when_exp_none_or_empty() -> None:
    """TC-ARC-07: Fallback to Tier 4 default (3) when peak_exp is None or metrics empty."""
    assert compute_adaptive_rollback_ceiling(None) == 3

    cand = AlphaCandidate(
        candidate_id="cand-empty", expression="rank(close)", fingerprint="fp-empty"
    )
    exp_no_metrics = CandidateExperiment(candidate=cand, metrics={})
    assert compute_adaptive_rollback_ceiling(exp_no_metrics) == 3


def test_arc_fallback_to_simulation_metrics() -> None:
    """compute_adaptive_rollback_ceiling falls back to exp.simulation.metrics if exp.metrics is missing."""
    cand = AlphaCandidate(
        candidate_id="cand-sim", expression="rank(close)", fingerprint="fp-sim"
    )
    sim = SimulationResult(
        operation_key="op-sim",
        candidate_id="cand-sim",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 1.30, "pnl": 800_000.0},
    )
    exp = CandidateExperiment(candidate=cand, metrics={}, simulation=sim)
    assert compute_adaptive_rollback_ceiling(exp) == 7


def test_arc_configurable_ceilings_via_settings() -> None:
    """Settings overrides apply properly to dynamic ceilings."""
    custom_settings = Settings(
        circuit_breaker_rollback_ceiling_near_pass=10,
        circuit_breaker_rollback_ceiling_moderate=8,
        circuit_breaker_rollback_ceiling_standard=6,
        circuit_breaker_rollback_ceiling_low=2,
    )
    cand = AlphaCandidate(
        candidate_id="cand-custom", expression="rank(close)", fingerprint="fp-custom"
    )

    exp_t1 = CandidateExperiment(candidate=cand, metrics={"sharpe": 1.25})
    assert compute_adaptive_rollback_ceiling(exp_t1, custom_settings) == 10

    exp_t2 = CandidateExperiment(candidate=cand, metrics={"sharpe": 1.05})
    assert compute_adaptive_rollback_ceiling(exp_t2, custom_settings) == 8

    exp_t3 = CandidateExperiment(candidate=cand, metrics={"sharpe": 0.85})
    assert compute_adaptive_rollback_ceiling(exp_t3, custom_settings) == 6

    exp_t4 = CandidateExperiment(candidate=cand, metrics={"sharpe": 0.40})
    assert compute_adaptive_rollback_ceiling(exp_t4, custom_settings) == 2


# =========================================================================
# 2. CIRCUIT BREAKER INTEGRATION TESTS FOR 4 TIERS
# =========================================================================


def _build_test_agent() -> Any:
    from brain_research.agents.alpha_agent import AlphaAgent

    refine_resp = AlphaRefinementResponse(
        refined_candidates=[
            RefinedAlphaCandidate(
                expression="rank(ts_decay_linear(close, 10))",
                rationale="Refined candidate",
                intended_improvements=["Sharpe"],
            )
        ],
    )
    client = MockModelerClient(refine_resp)
    return AlphaAgent(generator=None, catalog=default_catalog(), client=client)


def test_arc_tier_1_circuit_breaker_at_ceiling_7() -> None:
    """TC-ARC-08 & TC-ARC-09: Tier 1 candidate allows attempt 6, triggers circuit breaker at attempt 7."""
    agent = _build_test_agent()
    peak_cand = AlphaCandidate(
        candidate_id="cand-gold", expression="rank(close)", fingerprint="fp-gold"
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-sub", expression="rank(open)", fingerprint="fp-sub"
    )
    peak_exp = CandidateExperiment(
        candidate=peak_cand, metrics={"sharpe": 1.35, "pnl": 2_100_000.0}
    )
    curr_sim = SimulationResult(
        operation_key="op-sub",
        candidate_id="cand-sub",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.20, "turnover": 0.20},
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1", statement="Momentum", title="Momentum"
    )

    # Attempt 6 (< 7): continues rollback
    state_6 = GraphStateModel(
        run_id="run-t1",
        iteration_id="it-6",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"cand-gold": 6},
    ).to_state()

    out_6 = _inner_research_decision_impl(state_6, alpha_agent=agent)
    assert out_6.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value
    attempts_out = out_6.get("peak_candidate_rollback_attempts", {})
    assert attempts_out.get("cand-gold") == 7

    # Attempt 7 (>= 7): circuit breaker triggers
    state_7 = GraphStateModel(
        run_id="run-t1",
        iteration_id="it-7",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"cand-gold": 7},
    ).to_state()

    out_7 = _inner_research_decision_impl(state_7, alpha_agent=agent)
    assert out_7.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    reason = str(out_7.get("research_decision_reason", ""))
    assert "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED" in reason
    assert "ceiling=7" in reason


def test_arc_tier_2_circuit_breaker_at_ceiling_5() -> None:
    """TC-ARC-10: Tier 2 candidate allows attempt 4, triggers circuit breaker at attempt 5."""
    agent = _build_test_agent()
    peak_cand = AlphaCandidate(
        candidate_id="cand-t2", expression="rank(close)", fingerprint="fp-t2"
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-sub", expression="rank(open)", fingerprint="fp-sub"
    )
    peak_exp = CandidateExperiment(
        candidate=peak_cand, metrics={"sharpe": 1.15, "pnl": 500_000.0}
    )
    curr_sim = SimulationResult(
        operation_key="op-sub",
        candidate_id="cand-sub",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.20, "turnover": 0.20},
    )
    hyp = ResearchHypothesis(hypothesis_id="hyp-2", statement="Tier2", title="Tier2")

    # Attempt 4 (< 5): continues rollback
    state_4 = GraphStateModel(
        run_id="run-t2",
        iteration_id="it-4",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"cand-t2": 4},
    ).to_state()

    out_4 = _inner_research_decision_impl(state_4, alpha_agent=agent)
    assert out_4.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value

    # Attempt 5 (>= 5): circuit breaker triggers
    state_5 = GraphStateModel(
        run_id="run-t2",
        iteration_id="it-5",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"cand-t2": 5},
    ).to_state()

    out_5 = _inner_research_decision_impl(state_5, alpha_agent=agent)
    assert out_5.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    reason = str(out_5.get("research_decision_reason", ""))
    assert "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED" in reason
    assert "ceiling=5" in reason


def test_arc_tier_3_circuit_breaker_at_ceiling_4() -> None:
    """TC-ARC-11: Tier 3 candidate allows attempt 3, triggers circuit breaker at attempt 4."""
    agent = _build_test_agent()
    peak_cand = AlphaCandidate(
        candidate_id="cand-t3", expression="rank(close)", fingerprint="fp-t3"
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-sub", expression="rank(open)", fingerprint="fp-sub"
    )
    peak_exp = CandidateExperiment(
        candidate=peak_cand, metrics={"sharpe": 0.85, "pnl": 300_000.0}
    )
    curr_sim = SimulationResult(
        operation_key="op-sub",
        candidate_id="cand-sub",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.SIMULATED,
        metrics={"sharpe": 0.20, "turnover": 0.20},
    )
    hyp = ResearchHypothesis(hypothesis_id="hyp-3", statement="Tier3", title="Tier3")

    # Attempt 3 (< 4): continues rollback
    state_3 = GraphStateModel(
        run_id="run-t3",
        iteration_id="it-3",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"cand-t3": 3},
    ).to_state()

    out_3 = _inner_research_decision_impl(state_3, alpha_agent=agent)
    assert out_3.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value

    # Attempt 4 (>= 4): circuit breaker triggers
    state_4 = GraphStateModel(
        run_id="run-t3",
        iteration_id="it-4",
        candidate=curr_cand,
        current_hypothesis=hyp,
        experiments=[peak_exp],
        simulation=curr_sim,
        peak_candidate_rollback_attempts={"cand-t3": 4},
    ).to_state()

    out_4 = _inner_research_decision_impl(state_4, alpha_agent=agent)
    assert out_4.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    reason = str(out_4.get("research_decision_reason", ""))
    assert "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED" in reason
    assert "ceiling=4" in reason


def test_arc_tier_4_circuit_breaker_at_ceiling_3() -> None:
    """TC-ARC-12: Tier 4 candidate triggers circuit breaker at attempt 3 when strategist targets low-signal peak."""
    peak_cand = AlphaCandidate(
        candidate_id="cand-t4", expression="rank(close)", fingerprint="fp-t4"
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-sub", expression="rank(open)", fingerprint="fp-sub"
    )
    peak_exp = CandidateExperiment(
        candidate=peak_cand, metrics={"sharpe": 0.50, "pnl": 50_000.0}
    )
    curr_sim = CandidateSimulation(
        operation_key="op-sub",
        candidate_id="cand-sub",
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode="REAL",
        metrics={"sharpe": 0.10, "turnover": 0.20},
    )

    class CustomStrategistAgent:
        client = object()

        def reflect_and_decide_strategy(
            self, **kwargs: Any
        ) -> SynthesisReflectionDecision:
            return SynthesisReflectionDecision(
                chosen_decision="DEEP_REFINE",
                target_candidate_id="cand-t4",
                economic_diagnosis="Strategist targeting low-signal candidate",
            )

        def refine_with_strategic_directive(
            self, **kwargs: Any
        ) -> list[AlphaCandidate]:
            return [
                AlphaCandidate(
                    candidate_id="cand-t4-mut",
                    expression="rank(ts_decay_linear(close, 10))",
                    fingerprint="fp-mut",
                )
            ]

    # Attempt 2 (< 3): continues
    state_2 = GraphStateModel(
        run_id="run-t4",
        iteration_id="it-2",
        status=RunStatus.RUNNING,
        candidate=curr_cand,
        simulation=curr_sim,
        experiments=[peak_exp],
        peak_candidate_rollback_attempts={"cand-t4": 2},
    )
    out_2 = _research_decision(state_2.to_state(), alpha_agent=CustomStrategistAgent())
    assert out_2.get("research_decision") == ExperimentDecision.MUTATE_CANDIDATE.value

    # Attempt 3 (>= 3): circuit breaker triggers
    state_3 = GraphStateModel(
        run_id="run-t4",
        iteration_id="it-3",
        status=RunStatus.RUNNING,
        candidate=curr_cand,
        simulation=curr_sim,
        experiments=[peak_exp],
        peak_candidate_rollback_attempts={"cand-t4": 3},
    )
    out_3 = _research_decision(state_3.to_state(), alpha_agent=CustomStrategistAgent())
    assert out_3.get("research_decision") == ExperimentDecision.NEW_HYPOTHESIS.value
    reason = str(out_3.get("research_decision_reason", ""))
    assert "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED" in reason
    assert "ceiling=3" in reason


def test_arc_preserves_remaining_queue_on_circuit_breaker() -> None:
    """TC-ARC-13: When ceiling is reached but candidate_queue has valid items, explore remaining queue."""
    peak_cand = AlphaCandidate(
        candidate_id="cand-peak", expression="rank(close)", fingerprint="fp-peak"
    )
    curr_cand = AlphaCandidate(
        candidate_id="cand-curr", expression="rank(open)", fingerprint="fp-curr"
    )
    queued_cand = AlphaCandidate(
        candidate_id="cand-queued", expression="rank(volume)", fingerprint="fp-q"
    )

    peak_exp = CandidateExperiment(candidate=peak_cand, metrics={"sharpe": 1.25})
    curr_sim = CandidateSimulation(
        operation_key="op-curr",
        candidate_id="cand-curr",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 0.50},
    )

    class CustomStrategistAgent:
        client = object()

        def reflect_and_decide_strategy(
            self, **kwargs: Any
        ) -> SynthesisReflectionDecision:
            return SynthesisReflectionDecision(
                chosen_decision="DEEP_REFINE",
                target_candidate_id="cand-peak",
                economic_diagnosis="Testing queue preservation under ARC",
            )

    state = GraphStateModel(
        run_id="run-preserve",
        iteration_id="it-1",
        status=RunStatus.RUNNING,
        candidate=curr_cand,
        simulation=curr_sim,
        candidate_queue=[queued_cand],
        peak_candidate_rollback_attempts={"cand-peak": 7},
        experiments=[peak_exp],
    )

    out = _research_decision(state.to_state(), alpha_agent=CustomStrategistAgent())
    # ADR 106: Triggering peak rollback circuit breaker transitions directly to NEW_HYPOTHESIS
    assert out["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert (
        "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED"
        in out["research_decision_reason"]
    )
