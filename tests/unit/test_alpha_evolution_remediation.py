from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
    ExperimentDecision,
)
from brain_research.domain.models_core import ExternalOperationStatus, RunStatus
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.persistence_routes import _route_after_research_decision
from brain_research.llm_contracts.strategist import SynthesisReflectionDecision


def test_winsorize_normalization_single_argument():
    compiler = ExpressionCompiler(default_catalog())
    res1 = compiler.validate("winsorize(close, 3)")
    assert res1.valid is False
    assert any("ARITY_MISMATCH" in err for err in res1.errors)

    res2 = compiler.validate("winsorize(pe)")
    assert res2.valid is True
    assert res2.normalized_expression == "winsorize(pe)"


def test_near_pass_high_sharpe_routes_to_optimize_agent():
    cand = AlphaCandidate(
        candidate_id="cand-near-1", expression="rank(close)", fingerprint="fp-1"
    )
    sim = CandidateSimulation(
        operation_key="op-1",
        candidate_id="cand-near-1",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.26, "fitness": 0.90, "turnover": 0.10, "pnl": 2500000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-near-1",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.26, "fitness": 0.90},
        rejection_reasons=["WQ_CHECK_FAILED:LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iteration-1",
        status=RunStatus.RUNNING,
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        research_decision=ExperimentDecision.MUTATE_CANDIDATE,
    )

    route = _route_after_research_decision(state.to_state())
    assert route == "optimize_agent"


def test_circuit_breaker_preserves_remaining_valid_queue():

    from brain_research.domain.models import CandidateExperiment

    cand_curr = AlphaCandidate(
        candidate_id="cand-curr", expression="rank(close)", fingerprint="fp-curr"
    )
    cand_peak = AlphaCandidate(
        candidate_id="cand-peak", expression="rank(open)", fingerprint="fp-peak"
    )
    queued_cand = AlphaCandidate(
        candidate_id="cand-queue-2", expression="rank(volume)", fingerprint="fp-q2"
    )

    peak_exp = CandidateExperiment(
        candidate=cand_peak,
        metrics={"sharpe": 1.25},
    )

    from brain_research.domain.models import CandidateSimulation
    from brain_research.domain.models_core import ExternalOperationStatus

    curr_sim = CandidateSimulation(
        operation_key="op-curr",
        candidate_id="cand-curr",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"pnl": 300000.0, "sharpe": 0.50},
    )

    class CustomAlphaAgent:
        client = object()

        def reflect_and_decide_strategy(self, **kwargs):
            return refl

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iteration-1",
        status=RunStatus.RUNNING,
        candidate=cand_curr,
        simulation=curr_sim,
        candidate_queue=[queued_cand],
        peak_candidate_rollback_attempts={"cand-peak": 7},
        experiments=[peak_exp],
    )

    refl = SynthesisReflectionDecision(
        chosen_decision="DEEP_REFINE",
        target_candidate_id="cand-peak",
        economic_diagnosis="testing peak rollback",
    )

    custom_agent = CustomAlphaAgent()

    out = _research_decision(state.to_state(), alpha_agent=custom_agent)

    # ADR 106: Triggering peak rollback circuit breaker transitions directly to NEW_HYPOTHESIS
    assert out["research_decision"] == ExperimentDecision.NEW_HYPOTHESIS.value
    assert (
        "ADAPTIVE_PEAK_ROLLBACK_CIRCUIT_BREAKER_TRIGGERED"
        in out["research_decision_reason"]
    )


def test_near_pass_not_shadowed_by_next_candidate_queued():
    cand = AlphaCandidate(
        candidate_id="cand-near-queued", expression="rank(close)", fingerprint="fp-nq"
    )
    sim = CandidateSimulation(
        operation_key="op-nq",
        candidate_id="cand-near-queued",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.23, "fitness": 0.85, "turnover": 0.12, "pnl": 3010000.0},
    )
    evaluation = CandidateEvaluation(
        candidate_id="cand-near-queued",
        policy_version="v1",
        passed=False,
        scorecard={"sharpe": 1.23, "fitness": 0.85},
        rejection_reasons=["WQ_CHECK_FAILED:LOW_FITNESS"],
    )

    state = GraphStateModel(
        run_id="run-test",
        iteration_id="iteration-5",
        status=RunStatus.RUNNING,
        candidate=cand,
        simulation=sim,
        evaluation=evaluation,
        research_decision=ExperimentDecision.MUTATE_CANDIDATE,
        next_candidate_queued=True,  # Even with next_candidate_queued=True, near-pass candidate must route to optimize_agent
    )

    route = _route_after_research_decision(state.to_state())
    assert route == "optimize_agent"


def test_strategist_momentum_preservation_guard_near_pass():
    from brain_research.agents.alpha_agent import AlphaAgent
    from brain_research.domain.models import AlphaCandidate, CandidateSimulation
    from brain_research.domain.models_core import ExternalOperationStatus
    from brain_research.llm_contracts.strategist import (
        StrategicDirective,
        SynthesisReflectionDecision,
    )

    cand = AlphaCandidate(
        candidate_id="cand-near-pass",
        expression="multiply(group_rank(close, sector), signed_power(adv20, 0.5))",
        fingerprint="fp-np",
    )
    sim = CandidateSimulation(
        operation_key="op-np",
        candidate_id="cand-near-pass",
        execution_mode="REAL",
        status=ExternalOperationStatus.SUCCEEDED,
        metrics={"sharpe": 1.23, "fitness": 0.85, "turnover": 0.12, "pnl": 3010000.0},
    )

    class MockClient:
        def complete_json(self, **kwargs):
            return SynthesisReflectionDecision(
                economic_diagnosis="Testing forbidden motif filtering for near-pass alpha",
                chosen_decision="DEEP_REFINE",
                confidence_score=0.90,
                strategic_directives=[
                    StrategicDirective(action="Refine", intended_improvement="Fitness")
                ],
                forbidden_motifs=["multiply", "signed_power", "random_wrapper"],
            )

    agent = AlphaAgent(generator=None, client=MockClient())
    decision = agent.reflect_and_decide_strategy(
        candidate=cand,
        simulation=sim,
        evaluation=None,
    )

    # Core operators 'multiply' and 'signed_power' must be preserved and stripped from forbidden_motifs
    assert "multiply" not in decision.forbidden_motifs
    assert "signed_power" not in decision.forbidden_motifs
    assert "random_wrapper" in decision.forbidden_motifs
