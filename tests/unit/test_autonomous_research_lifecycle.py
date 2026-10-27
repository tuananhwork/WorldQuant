"""Unit tests for the autonomous research lifecycle:
- Hypothesis lifecycle
- Experiment tracking and lineage
- Finding synthesis and evidence analysis
- Research decision routing
- Experiment planning
- Robustness & portfolio hooks
- Backward compatibility
"""

from __future__ import annotations

from brain_research.application.analysis import ExperimentAnalyzer
from brain_research.application.analysis_synthesis import FindingSynthesizer
from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import default_catalog
from brain_research.domain.models import (
    AlphaCandidate,
    Experiment,
    ExperimentDecision,
    ExperimentType,
)
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    HypothesisStatus,
    ResearchGoal,
    ResearchHypothesis,
)
from brain_research.domain.robustness import (
    LocalPortfolioNoveltyHook,
    RobustnessSuite,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision


def test_hypothesis_and_experiment_object_model():
    goal = ResearchGoal(
        goal_id="goal-1",
        description="Discover momentum alpha with Sharpe > 1.25",
    )
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        goal_id=goal.goal_id,
        statement="Short-term price momentum reversal in liquid US equities",
        status=HypothesisStatus.ACTIVE,
    )
    cand = AlphaCandidate(
        candidate_id="cand-1",
        expression="rank(close)",
        fingerprint="fp-1",
        hypothesis_id=hyp.hypothesis_id,
        version=1,
    )
    sim = SimulationResult(
        operation_key="op-1",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.4, "turnover": 0.5, "fitness": 1.2},
    )
    eval_decision = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="policy-v1",
        passed=True,
    )

    exp = Experiment(
        candidate=cand,
        simulation=sim,
        evaluation=eval_decision,
        hypothesis_id=hyp.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
        decision=ExperimentDecision.PROMOTE,
        lineage=["hyp-1", "cand-1"],
    )

    assert exp.experiment_id.startswith("exp-")
    assert exp.alpha.expression == "rank(close)"
    assert exp.metrics["sharpe"] == 1.4
    assert exp.decision == ExperimentDecision.PROMOTE
    assert exp.simulation_result is not None


def test_experiment_analysis_and_finding_synthesis():
    analyzer = ExperimentAnalyzer()
    synthesizer = FindingSynthesizer()

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-rev",
        statement="Short-term reversal generates positive alpha with decay",
        status=HypothesisStatus.ACTIVE,
    )

    # Experiment 1: High turnover
    exp1 = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c1",
            expression="rank(close - open)",
            fingerprint="fp1",
        ),
        simulation=SimulationResult(
            operation_key="op1",
            candidate_id="c1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.6, "turnover": 0.95, "fitness": 0.8},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c1",
            policy_version="p1",
            passed=False,
            rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
        ),
        hypothesis_id=hyp.hypothesis_id,
        experiment_type=ExperimentType.INITIAL_ALPHA,
    )

    analysis1 = analyzer.analyze(exp1, hypothesis=hyp)
    assert "HIGH_TURNOVER" in analysis1.failure_modes
    assert "High portfolio turnover" in " ".join(analysis1.key_observations)

    # Finding after Exp 1
    finding1 = synthesizer.synthesize(hyp, [exp1])
    assert finding1 is not None
    assert "turnover" in finding1.conclusion.lower()
    assert any("HIGH_TURNOVER" in p for p in finding1.failure_patterns)

    # Experiment 2: Smoothed with decay
    exp2 = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c2",
            expression="ts_decay_linear(rank(close - open), 5)",
            fingerprint="fp2",
        ),
        simulation=SimulationResult(
            operation_key="op2",
            candidate_id="c2",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.5, "turnover": 0.40, "fitness": 1.3},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c2",
            policy_version="p1",
            passed=True,
        ),
        parent_experiment_id=exp1.experiment_id,
        hypothesis_id=hyp.hypothesis_id,
        experiment_type=ExperimentType.SMOOTHING,
    )

    analysis2 = analyzer.analyze(exp2, prior_experiments=[exp1], hypothesis=hyp)
    assert analysis2.trend_vs_parent == "improved"
    assert "reduced turnover" in " ".join(analysis2.key_observations)

    # Finding after Exp 2 (Validated)
    finding2 = synthesizer.synthesize(hyp, [exp1, exp2])
    assert finding2 is not None
    assert "validated" in finding2.conclusion.lower()
    assert exp2.experiment_id in finding2.supporting_experiments


def test_experiment_planner_proposes_targeted_changes():
    catalog = default_catalog()
    planner = ExperimentPlanner(catalog=catalog)

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test",
        statement="Mean reversion signal",
        status=HypothesisStatus.ACTIVE,
    )

    # If prior experiment failed on high turnover, planner must propose decay smoothing
    exp_high_turnover = Experiment(
        candidate=AlphaCandidate(
            candidate_id="c1",
            expression="rank(close - vwap)",
            fingerprint="fp1",
        ),
        simulation=SimulationResult(
            operation_key="op1",
            candidate_id="c1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.3, "turnover": 0.85},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c1",
            policy_version="p1",
            passed=False,
            rejection_reasons=["WQ_CHECK_FAILED:HIGH_TURNOVER"],
        ),
        hypothesis_id=hyp.hypothesis_id,
    )

    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[exp_high_turnover],
    )

    assert plan.experiment_type == ExperimentType.SMOOTHING
    # The planner issues a directive; the LLM authors the expression.
    assert plan.proposed_expression is None
    assert plan.parent_experiment_id == exp_high_turnover.experiment_id


def test_research_decision_routing_passed_promotes():
    state = GraphStateModel(
        run_id="run-dec-promote",
        candidate=AlphaCandidate(
            candidate_id="c1", expression="rank(close)", fingerprint="fp1"
        ),
        simulation=SimulationResult(
            operation_key="op1",
            candidate_id="c1",
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 1.5},
        ),
        evaluation=EvaluationDecision(
            candidate_id="c1",
            policy_version="p1",
            passed=True,
        ),
    )

    out = _research_decision(state.to_state())
    assert out["research_decision"] == ExperimentDecision.PROMOTE.value
    assert out["next_candidate_queued"] is False


def test_research_decision_routing_failed_queues_next_or_mutates():
    c1 = AlphaCandidate(candidate_id="c1", expression="rank(close)", fingerprint="fp1")
    c2 = AlphaCandidate(candidate_id="c2", expression="rank(open)", fingerprint="fp2")

    state = GraphStateModel(
        run_id="run-dec-queue",
        candidate=c1,
        candidate_queue=[c2],
        evaluation=EvaluationDecision(
            candidate_id="c1",
            policy_version="p1",
            passed=False,
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
    )

    out = _research_decision(state.to_state())
    assert out["research_decision"] == ExperimentDecision.CONTINUE_HYPOTHESIS.value
    assert out["next_candidate_queued"] is True
    assert out["candidate"]["candidate_id"] == "c2"


def test_robustness_suite_and_portfolio_novelty():
    catalog = default_catalog()
    suite = RobustnessSuite(catalog)
    cand = AlphaCandidate(
        candidate_id="c1", expression="rank(close)", fingerprint="fp1"
    )

    # Decay variants
    decay_vars = suite.generate_decay_variants(cand, windows=(5, 10))
    assert len(decay_vars) == 2
    assert all("rank(close)" in v.expression for v in decay_vars)
    assert len({v.expression.split("(", 1)[0] for v in decay_vars}) >= 1

    # Neutralization variants
    neut_vars = suite.generate_neutralization_variants(cand, groups=("subindustry",))
    assert len(neut_vars) == 1
    assert all("rank(close)" in v.expression for v in neut_vars)
    assert all(v.expression.split("(", 1)[0] in catalog.operator_map for v in neut_vars)

    # Portfolio novelty hook
    hook = LocalPortfolioNoveltyHook()
    novel_check = hook.check_novelty(
        cand, ["rank(volume)", "ts_decay_linear(open, 10)"]
    )
    assert novel_check.is_novel is True
    assert "PASSED_LOCAL_TOKEN_NOVELTY_CHECK" in novel_check.reason

    # Exact duplicate check
    dup_check = hook.check_novelty(cand, ["rank(close)"])
    assert dup_check.is_novel is False
    assert "EXACT_EXPRESSION_DUPLICATE" in dup_check.reason
