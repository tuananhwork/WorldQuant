from brain_research.application.manager import ResearchManager
from brain_research.domain.manager import FactorTheme, ResearchAction
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    Experiment,
    ResearchGoal,
    ResearchHypothesis,
)


def test_research_manager_adaptive_theme_pivot_on_concentrated_weight():
    manager = ResearchManager()
    goal = ResearchGoal(
        goal_id="goal-test",
        description="Test goal",
        max_hypotheses=5,
        max_experiments_per_hypothesis=5,
    )
    hypotheses = [
        ResearchHypothesis(
            hypothesis_id="hyp-vol-1",
            title="Volatility Skew Hypothesis 1",
            statement="Test statement",
            tags=["VOLATILITY_RISK"],
        ),
        ResearchHypothesis(
            hypothesis_id="hyp-vol-2",
            title="Volatility Skew Hypothesis 2",
            statement="Test statement 2",
            tags=["VOLATILITY_RISK"],
        ),
    ]
    # 3 consecutive concentrated weight experiments
    experiments = [
        Experiment(
            experiment_id=f"exp-{i}",
            candidate=AlphaCandidate(
                candidate_id=f"c-{i}", expression="close", fingerprint=f"fp-{i}"
            ),
            rejection_reasons=["CONCENTRATED_WEIGHT"],
            hypothesis_id="hyp-vol-1",
            decision=EvaluationDecision(
                candidate_id=f"c-{i}", policy_version="v1", passed=False
            ),
        )
        for i in range(3)
    ]

    alloc = manager.allocate(
        goal=goal,
        hypotheses=hypotheses,
        experiments=experiments,
        preferred_theme="VOLATILITY_RISK",
    )

    assert alloc.action == ResearchAction.EXPLORE_NEW_HYPOTHESIS
    # Must pivot AWAY from VOLATILITY_RISK!
    assert alloc.selected_theme != "VOLATILITY_RISK"
    assert alloc.selected_theme in [t.value for t in FactorTheme]
