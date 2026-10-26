"""Tests for Ghost Robustness Loop fix in ResearchManager.

Phase 2: Ensure that ResearchManager.allocate() does NOT trigger RUN_ROBUSTNESS
when the latest experiment has a pending/ghost candidate (ghost candidate scenario).

The root bug: when a new iteration starts with a candidate whose expression is
"PENDING_GENERATION", cand_id resolves to None (or candidate_id is a ghost),
causing the robustness gate to fire every iteration.

These tests follow TDD Red-Green-Refactor pattern.
"""

from brain_research.application.manager import ResearchManager
from brain_research.domain.manager import ResearchAction
from brain_research.domain.models import AlphaCandidate, CandidateExperiment
from brain_research.domain.models_core import CandidateStatus
from brain_research.domain.models_execution import EvaluationDecision
from brain_research.domain.models_research import ResearchGoal
from brain_research.domain.robustness_analysis import RobustnessReport, RobustnessStatus


def _make_goal() -> ResearchGoal:
    return ResearchGoal(goal_id="goal-ghost-test", description="Ghost loop test goal")


def _make_passed_eval(candidate_id: str) -> EvaluationDecision:
    return EvaluationDecision(
        candidate_id=candidate_id,
        policy_version="v1",
        passed=True,
        scorecard={"sharpe": 1.5},
        rejection_reasons=[],
    )


def test_ghost_candidate_pending_expression_does_not_trigger_robustness():
    """Candidate with PENDING_GENERATION expression must NOT trigger RUN_ROBUSTNESS.

    When a new iteration starts, the candidate.expression may be "PENDING_GENERATION"
    (i.e., not yet generated). The manager should NOT fire RUN_ROBUSTNESS for such
    ghost candidates — they should fall through to EXPLORE_NEW_HYPOTHESIS.
    """
    manager = ResearchManager()
    goal = _make_goal()

    # Ghost candidate: has a valid candidate_id but expression is PENDING_GENERATION
    ghost_cand = AlphaCandidate(
        candidate_id="cand-ghost-pending",
        expression="PENDING_GENERATION",
        fingerprint="fp-ghost-pending",
        status=CandidateStatus.STATIC_VALID,
    )
    ghost_exp = CandidateExperiment(
        experiment_id="exp-ghost-pending",
        hypothesis_id="hyp-ghost",
        candidate=ghost_cand,
        evaluation=_make_passed_eval("cand-ghost-pending"),
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[ghost_exp],
        latest_robustness=None,
    )
    # Ghost candidate must NOT trigger robustness - it has no real expression
    assert alloc.action != ResearchAction.RUN_ROBUSTNESS, (
        f"Ghost candidate (PENDING_GENERATION expression) incorrectly triggered "
        f"RUN_ROBUSTNESS. Got action: {alloc.action}. "
        f"A PENDING_GENERATION expression means the candidate was never truly generated."
    )


def test_real_candidate_triggers_robustness_when_not_tested():
    """Real candidate that passed evaluation and has NOT been robustness-tested
    MUST trigger RUN_ROBUSTNESS on the next allocation call.
    """
    manager = ResearchManager()
    goal = _make_goal()

    real_cand = AlphaCandidate(
        candidate_id="cand-real-99",
        expression="rank(ts_decay_linear(returns, 5))",
        fingerprint="fp-real-99",
        status=CandidateStatus.STATIC_VALID,
    )
    real_exp = CandidateExperiment(
        experiment_id="exp-real",
        hypothesis_id="hyp-real",
        candidate=real_cand,
        evaluation=_make_passed_eval("cand-real-99"),
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[real_exp],
        latest_robustness=None,
    )
    assert alloc.action == ResearchAction.RUN_ROBUSTNESS, (
        f"Real candidate that passed evaluation and has never been robustness-tested "
        f"should trigger RUN_ROBUSTNESS. Got: {alloc.action}"
    )


def test_fragile_candidate_does_not_retrigger_robustness():
    """When a candidate was already evaluated as FRAGILE, manager must NOT
    re-trigger RUN_ROBUSTNESS. This guards the original ADR-166 scenario.
    """
    manager = ResearchManager()
    goal = _make_goal()

    cand = AlphaCandidate(
        candidate_id="cand-fragile",
        expression="group_neutralize(ts_decay_linear(returns, 5), industry)",
        fingerprint="fp-fragile",
        status=CandidateStatus.STATIC_VALID,
    )
    exp = CandidateExperiment(
        experiment_id="exp-fragile",
        hypothesis_id="hyp-fragile",
        candidate=cand,
        evaluation=_make_passed_eval("cand-fragile"),
    )
    fragile_report = RobustnessReport(
        candidate_id="cand-fragile",
        test_type="PARAMETER_PERTURBATION",
        base_expression=cand.expression,
        passed=False,
        status=RobustnessStatus.FRAGILE,
        configurations_tested=3,
        passed_count=2,
        failed_count=1,
        pass_rate=0.667,
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[exp],
        latest_robustness=fragile_report,
    )
    assert alloc.action != ResearchAction.RUN_ROBUSTNESS, (
        f"FRAGILE candidate should not re-trigger RUN_ROBUSTNESS. Got: {alloc.action}"
    )


def test_pending_prefix_expression_does_not_trigger_robustness():
    """Any expression starting with 'PENDING_' must NOT trigger RUN_ROBUSTNESS.

    This covers the class of ghost candidates: PENDING_GENERATION, PENDING_RETRY, etc.
    """
    manager = ResearchManager()
    goal = _make_goal()

    pending_cand = AlphaCandidate(
        candidate_id="cand-pending-retry",
        expression="PENDING_RETRY_AFTER_FAILURE",
        fingerprint="fp-pending-retry",
        status=CandidateStatus.STATIC_VALID,
    )
    pending_exp = CandidateExperiment(
        experiment_id="exp-pending-retry",
        hypothesis_id="hyp-pending",
        candidate=pending_cand,
        evaluation=_make_passed_eval("cand-pending-retry"),
    )

    alloc = manager.allocate(
        goal=goal,
        hypotheses=[],
        experiments=[pending_exp],
        latest_robustness=None,
    )
    assert alloc.action != ResearchAction.RUN_ROBUSTNESS, (
        f"PENDING_* expression should not trigger RUN_ROBUSTNESS. Got: {alloc.action}"
    )
