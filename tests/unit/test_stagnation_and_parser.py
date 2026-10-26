"""Unit tests for Multi-Generation Evolution, AST Crossover Engine, and MCTS Mutation Engine."""

from __future__ import annotations

from brain_research.application.planner import (
    ExperimentPlanner,
    detect_stagnation,
)
from brain_research.domain.alpha import (
    ExpressionCompiler,
    default_catalog,
)
from brain_research.domain.models import (
    CandidateExperiment,
    ExperimentDecision,
    ExperimentType,
)
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.transformations import (
    ASTNode,
    parse_fast_expr,
)


def test_ast_parse_and_unparse() -> None:
    """Test ASTNode tree construction, node properties, and lossless unparsing."""
    expr = "ts_decay_linear(close, 10)"
    node = parse_fast_expr(expr)

    assert node.name == "ts_decay_linear"
    assert node.node_type == "operator"
    assert len(node.args) == 2
    assert node.args[0].name == "close"
    assert node.args[0].node_type == "field"
    assert node.args[1].name == "10"
    assert node.args[1].node_type == "constant"
    assert node.to_expr() == "ts_decay_linear(close, 10)"

    # Direct construction with spec attributes
    custom_node = ASTNode(
        name="ts_zscore",
        args=[
            ASTNode(name="volume", node_type="field"),
            ASTNode(name="20", node_type="constant"),
        ],
        node_type="operator",
    )
    assert custom_node.to_expr() == "ts_zscore(volume, 20)"
    assert custom_node.kind == "function"
    assert len(custom_node.children) == 2


def test_detect_stagnation_and_planner_jump() -> None:
    """Test stagnation detection over 3 generations and planner exploration jump planning."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    cand1 = compiler.compile(candidate_id="c1", expression="ts_rank(close, 10)")
    cand2 = compiler.compile(candidate_id="c2", expression="ts_rank(close, 15)")
    cand3 = compiler.compile(candidate_id="c3", expression="ts_rank(close, 20)")

    stagnant_exps = [
        CandidateExperiment(
            candidate=cand1,
            metrics={"sharpe": 1.10, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand2,
            metrics={"sharpe": 1.12, "fitness": 0.81},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand3,
            metrics={"sharpe": 1.11, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
    ]

    assert (
        detect_stagnation(stagnant_exps, min_generations=3, min_improvement=0.05)
        is True
    )

    improving_exps = [
        CandidateExperiment(
            candidate=cand1,
            metrics={"sharpe": 1.10, "fitness": 0.80},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand2,
            metrics={"sharpe": 1.18, "fitness": 0.85},
            experiment_type=ExperimentType.MUTATION,
        ),
        CandidateExperiment(
            candidate=cand3,
            metrics={"sharpe": 1.25, "fitness": 0.90},
            experiment_type=ExperimentType.MUTATION,
        ),
    ]
    assert (
        detect_stagnation(improving_exps, min_generations=3, min_improvement=0.05)
        is False
    )

    # Test planner planning EXPLORATION_JUMP
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-1",
        goal_id="g-1",
        title="Momentum",
        statement="Price momentum signals",
    )
    jump_plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=stagnant_exps,
        decision=ExperimentDecision.EXPLORATION_JUMP,
        base_expression=cand3.expression,
    )
    assert jump_plan.experiment_type == ExperimentType.EXPLORATION_JUMP
    # The planner issues a directive; the LLM authors the expression.
    assert jump_plan.proposed_expression is None

    # Test planner planning CROSSOVER
    cross_plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=stagnant_exps,
        decision=ExperimentDecision.CROSSOVER,
        base_expression=cand3.expression,
    )
    assert cross_plan.experiment_type == ExperimentType.CROSSOVER
    assert cross_plan.proposed_expression is None
    assert cross_plan.parameters["parent_a"] == cand3.expression
