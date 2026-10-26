from brain_research.application.manager import ResearchManager
from brain_research.domain.manager import ResearchAction
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.models_research import ResearchGoal
from brain_research.domain.robustness_analysis import RobustnessReport, RobustnessStatus


def test_manager_does_not_loop_robustness_when_candidate_already_fragile():
    """Verify ResearchManager does not allocate RUN_ROBUSTNESS if the candidate was already evaluated as FRAGILE (ADR-166)."""
    manager = ResearchManager()
    goal = ResearchGoal(goal_id="goal-1", description="Test goal")

    cand = AlphaCandidate(
        candidate_id="cand-elite-1",
        expression="group_neutralize(ts_decay_linear(returns, 5), industry)",
        fingerprint="fp-1",
        status=CandidateStatus.STATIC_VALID,
    )
    exp = CandidateExperiment(
        experiment_id="exp-1",
        hypothesis_id="hyp-1",
        candidate=cand,
        evaluation=EvaluationDecision(
            candidate_id=cand.candidate_id,
            policy_version="v1",
            passed=True,
            scorecard={"sharpe": 1.6},
            rejection_reasons=[],
        ),
    )

    # 1. First time, without robustness report -> Should allocate RUN_ROBUSTNESS
    alloc1 = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[exp],
        latest_robustness=None,
    )
    assert alloc1.action == ResearchAction.RUN_ROBUSTNESS

    # 2. Second time, candidate tested and status is FRAGILE -> Must NOT allocate RUN_ROBUSTNESS
    fragile_report = RobustnessReport(
        candidate_id=cand.candidate_id,
        test_type="PARAMETER_PERTURBATION",
        base_expression=cand.expression,
        passed=False,
        status=RobustnessStatus.FRAGILE,
        configurations_tested=3,
        passed_count=2,
        failed_count=1,
        pass_rate=0.667,
    )

    alloc2 = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[exp],
        latest_robustness=fragile_report,
    )
    # Must transition to new hypothesis exploration or abandon, never ghost loop!
    assert alloc2.action != ResearchAction.RUN_ROBUSTNESS
    assert alloc2.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
