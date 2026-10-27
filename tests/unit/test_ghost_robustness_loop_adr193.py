"""TDD Unit Tests for ADR-193:
Break Infinite Ghost Robustness Loop and enforce clean state transitions.
"""

from brain_research.application.manager import ResearchManager
from brain_research.domain.manager import ResearchAction
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import RunStatus
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.models_research import ResearchGoal
from brain_research.domain.robustness_analysis import (
    RobustnessReport,
    RobustnessStatus,
    RobustnessTestType,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.persistence_routes import _route_after_manager


def test_route_after_manager_rejects_pending_generation_from_robustness() -> None:
    """Verify that _route_after_manager does NOT route to robustness_agent
    when candidate expression is 'PENDING_GENERATION' or starts with 'PENDING_',
    breaking the empty ghost loop.
    """
    ghost_cand = AlphaCandidate(
        candidate_id="candidate-pending-075a2c84fdd8",
        expression="PENDING_GENERATION",
        fingerprint="fp-pending",
    )
    state = GraphStateModel(
        run_id="run-ghost-test",
        iteration_id="iter-1",
        candidate=ghost_cand,
        candidate_id=ghost_cand.candidate_id,
        research_allocation={"action": "RUN_ROBUSTNESS"},
        status=RunStatus.RUNNING,
    )

    dest = _route_after_manager(state.to_state())
    assert dest != "robustness_agent", (
        f"Should NOT route ghost candidate to robustness_agent, got {dest}"
    )
    assert dest == "hypothesis_agent"


def test_manager_does_not_allocate_robustness_when_candidate_already_robust() -> None:
    """Verify ResearchManager does not allocate RUN_ROBUSTNESS when the candidate
    was already evaluated as ROBUST, even if latest_robustness is None in current state
    by inspecting experiments history.
    """
    manager = ResearchManager()
    goal = ResearchGoal(goal_id="goal-1", description="Test goal")

    cand = AlphaCandidate(
        candidate_id="cand-opt-s1v1",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-1",
    )
    exp = CandidateExperiment(
        experiment_id="exp-1",
        hypothesis_id="hyp-1",
        candidate=cand,
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="v1",
            passed=True,
            scorecard={"sharpe": 1.96, "fitness": 1.22},
            rejection_reasons=[],
        ),
    )

    # Candidate tested and ROBUST report exists in history
    robust_report = RobustnessReport(
        candidate_id=cand.candidate_id,
        test_type=RobustnessTestType.PARAMETER_PERTURBATION,
        base_expression=cand.expression,
        passed=True,
        status=RobustnessStatus.ROBUST,
        configurations_tested=6,
        passed_count=6,
        failed_count=0,
        pass_rate=1.0,
        confidence=0.95,
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[exp],
        latest_robustness=robust_report,
    )

    # Must NOT allocate RUN_ROBUSTNESS
    assert alloc.action != ResearchAction.RUN_ROBUSTNESS


def test_manager_does_not_loop_robustness_when_candidate_tested_in_memory_or_experiments() -> (
    None
):
    """Verify ResearchManager does not allocate RUN_ROBUSTNESS if the candidate
    was already tested in experiments history or memory experiments,
    even if latest_robustness is None in the current state.
    """
    manager = ResearchManager()
    goal = ResearchGoal(goal_id="goal-1", description="Test goal")

    cand = AlphaCandidate(
        candidate_id="cand-opt-s1v1",
        expression="group_neutralize(ts_decay_linear(rank(close), 5), subindustry)",
        fingerprint="fp-1",
    )
    # The base candidate passed IS
    exp_base = CandidateExperiment(
        experiment_id="exp-1",
        hypothesis_id="hyp-1",
        candidate=cand,
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="v1",
            passed=True,
            scorecard={"sharpe": 1.96, "fitness": 1.22},
            rejection_reasons=[],
        ),
    )
    # And there is already a robustness experiment in history for this candidate
    exp_rob = CandidateExperiment(
        experiment_id="rob-cand-opt-s1v1-decay-3",
        hypothesis_id="hyp-1",
        candidate=AlphaCandidate(
            candidate_id="cand-opt-s1v1-decay-3",
            expression="ts_decay_linear(rank(close), 3)",
            fingerprint="fp-v1",
        ),
        experiment_config={
            "variant_type": "robustness",
            "parent_candidate_id": cand.candidate_id,
        },
    )

    # Calling allocate with latest_robustness=None (state had reset)
    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[exp_base, exp_rob],
        latest_robustness=None,
    )

    # Must NOT allocate RUN_ROBUSTNESS
    assert alloc.action != ResearchAction.RUN_ROBUSTNESS
