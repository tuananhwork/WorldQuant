"""Unit tests verifying debiasing and operator diversity in ExperimentPlanner."""

from __future__ import annotations

from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.manager import FactorCartography, FactorTheme
from brain_research.domain.memory import ResearchMemory
from brain_research.domain.models import (
    AlphaCandidate,
    EvaluationDecision,
    ExecutionMode,
    Experiment,
    ExperimentType,
    ExternalOperationStatus,
    ResearchHypothesis,
    SimulationResult,
)


def _make_exp(
    exp_id: str,
    expression: str,
    *,
    hyp_id: str = "hyp-test",
    sharpe: float = 1.0,
    turnover: float = 0.5,
    fitness: float = 0.8,
    rejection_reasons: list[str] | None = None,
) -> Experiment:
    cand = AlphaCandidate(
        candidate_id=f"cand-{exp_id}",
        expression=expression,
        fingerprint=f"fp-{exp_id}",
    )
    sim = SimulationResult(
        operation_key=f"op-{exp_id}",
        candidate_id=cand.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
    )
    eval_dec = EvaluationDecision(
        candidate_id=cand.candidate_id,
        policy_version="eval-v1",
        passed=False,
        rejection_reasons=rejection_reasons or [],
    )
    return Experiment(
        experiment_id=f"exp-{exp_id}",
        hypothesis_id=hyp_id,
        candidate=cand,
        simulation=sim,
        evaluation=eval_dec,
        rejection_reasons=rejection_reasons or [],
        metrics={"sharpe": sharpe, "turnover": turnover, "fitness": fitness},
    )


def test_planner_proactive_turnover_smoothing_diversity():
    """Verify line 510 proactive learned intervention supports diverse smoothing."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    memory = ResearchMemory()

    # Add historical high turnover failure
    hist = _make_exp(
        "hist-turnover",
        "rank(close - open)",
        turnover=0.85,
        rejection_reasons=["HIGH_TURNOVER"],
    )
    memory.add_experiment(hist)

    planner = ExperimentPlanner(catalog=catalog, memory=memory)

    # Test across multiple hypotheses/expressions to observe smoothing diversity
    observed_ops: set[str] = set()
    for i in range(10):
        hyp = ResearchHypothesis(
            hypothesis_id=f"hyp-turnover-{i}",
            statement=f"Intraday momentum spread variation {i}",
        )
        plan = planner.plan_next_experiment(
            hypothesis=hyp,
            base_expression=f"rank(close - ts_delay(open, {5 + i}))",
            prior_experiments=[],
        )
        assert plan.experiment_type == ExperimentType.SMOOTHING
        assert plan.proposed_expression is not None
        val = compiler.validate(plan.proposed_expression)
        assert val.valid, f"Expression {plan.proposed_expression} invalid: {val.errors}"
        op = plan.parameters.get("operator")
        assert op in planner._get_catalog_smoothing_operators()
        observed_ops.add(op)

    assert len(observed_ops) >= 2, f"Expected operator diversity, got {observed_ops}"


def test_planner_portfolio_saturation_orthogonal_operators():
    """Verify line 615-618 portfolio saturation feedback uses orthogonal operators."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)
    cartography = FactorCartography()

    cartography.record_promoted_alpha(
        FactorTheme.PRICE_MOMENTUM_REVERSAL, "ts_rank(close, 5)"
    )

    observed_ops: set[str] = set()
    for i in range(10):
        hyp = ResearchHypothesis(
            hypothesis_id=f"hyp-sat-{i}",
            statement=f"Theme saturated momentum alpha {i}",
        )
        prior_exp = _make_exp(
            f"exp-sat-{i}",
            f"ts_rank(close, {5 + i})",
            hyp_id=hyp.hypothesis_id,
            rejection_reasons=[
                "PORTFOLIO_CORRELATION_TOO_HIGH:0.75>0.50",
                "FACTOR_THEME_SATURATED:PRICE_MOMENTUM_REVERSAL",
            ],
        )
        plan = planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=[prior_exp],
            cartography=cartography,
        )
        assert plan.experiment_type == ExperimentType.NEUTRALIZATION
        assert plan.parameters.get("portfolio_feedback_applied") is True
        val = compiler.validate(plan.proposed_expression)
        assert val.valid, f"Expression {plan.proposed_expression} invalid: {val.errors}"
        op = plan.parameters.get("operator")
        assert op in planner.catalog.operator_map
        observed_ops.add(op)

    assert len(observed_ops) >= 2, (
        f"Expected diversity in saturation operators, got {observed_ops}"
    )


def test_planner_high_turnover_failure_diverse_smoothing():
    """Verify lines 648-678 HIGH_TURNOVER failure uses varied smoothing operators."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    observed_ops: set[str] = set()
    for i in range(10):
        hyp = ResearchHypothesis(
            hypothesis_id=f"hyp-to-{i}",
            statement=f"Fast short-term trading signal {i}",
        )
        prior_exp = _make_exp(
            f"exp-to-{i}",
            f"rank(close - ts_delay(open, {i + 1}))",
            hyp_id=hyp.hypothesis_id,
            turnover=0.92,
            rejection_reasons=["HIGH_TURNOVER"],
        )
        plan = planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=[prior_exp],
        )
        assert plan.experiment_type == ExperimentType.SMOOTHING
        val = compiler.validate(plan.proposed_expression)
        assert val.valid, f"Expression {plan.proposed_expression} invalid: {val.errors}"
        op = plan.parameters.get("operator")
        assert op in planner._get_catalog_smoothing_operators()
        assert plan.parameters.get("window") in (3, 5, 8, 10, 15, 20)
        observed_ops.add(op)

    assert len(observed_ops) >= 2, (
        f"Expected smoothing diversity on high turnover, got {observed_ops}"
    )


def test_planner_concentrated_weight_diverse_group_operators():
    """Verify lines 680-708 CONCENTRATED_WEIGHT failure uses diverse group/normalizing operators."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    observed_ops: set[str] = set()
    for i in range(10):
        hyp = ResearchHypothesis(
            hypothesis_id=f"hyp-cw-{i}",
            statement=f"Concentrated alpha hypothesis {i}",
        )
        prior_exp = _make_exp(
            f"exp-cw-{i}",
            f"rank(divide(close, ts_delay(open, {i + 1})))",
            hyp_id=hyp.hypothesis_id,
            rejection_reasons=["CONCENTRATED_WEIGHT"],
        )
        plan = planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=[prior_exp],
        )
        assert plan.experiment_type == ExperimentType.NEUTRALIZATION
        val = compiler.validate(plan.proposed_expression)
        assert val.valid, f"Expression {plan.proposed_expression} invalid: {val.errors}"
        op = plan.parameters.get("operator")
        assert op in planner.catalog.operator_map
        observed_ops.add(op)

    assert len(observed_ops) >= 1, (
        f"Expected group operator on concentrated weight, got {observed_ops}"
    )
    assert any(
        op in ("group_neutralize", "group_rank", "group_zscore") for op in observed_ops
    )


def test_planner_low_sharpe_diverse_interactions():
    """Verify lines 710-753 LOW_SHARPE failure diversifies interactions."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    observed_interactions: set[str] = set()
    for i in range(15):
        hyp = ResearchHypothesis(
            hypothesis_id=f"hyp-ls-{i}",
            statement=f"Weak Sharpe alpha exploration {i}",
        )
        prior_exp = _make_exp(
            f"exp-ls-{i}",
            f"ts_decay_linear(rank(close - open), {5 + i})",
            hyp_id=hyp.hypothesis_id,
            sharpe=0.45,
            rejection_reasons=["LOW_SHARPE"],
        )
        plan = planner.plan_next_experiment(
            hypothesis=hyp,
            prior_experiments=[prior_exp],
        )
        assert plan.experiment_type in (
            ExperimentType.MUTATION,
            ExperimentType.NEUTRALIZATION,
        )
        val = compiler.validate(plan.proposed_expression)
        assert val.valid, f"Expression {plan.proposed_expression} invalid: {val.errors}"
        assert "volume" not in plan.proposed_expression
        interaction = plan.parameters.get("interaction")
        assert interaction in (
            "volatility_normalization",
            "ts_zscore",
            "ts_rank",
            "neutralization_flattening",
            "fallback_group_rank",
            None,
        )
        assert interaction != "volume_weighting"
        observed_interactions.add(interaction)

    assert "volume_weighting" not in observed_interactions
    assert len(observed_interactions) >= 2, (
        f"Expected diverse interactions on low sharpe, got {observed_interactions}"
    )


def test_planner_plain_ranked_expression_gets_no_volume_injection():
    """Regression test asserting plain ranked expression gets no volume injection on low-performance interventions."""
    catalog = default_catalog()
    assert "volume" in catalog.field_names
    assert "multiply" in catalog.operator_map
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    failure_modes = [
        "LOW_SHARPE",
        "LOW_FITNESS",
        "THRESHOLD_FAILED:SHARPE",
        "THRESHOLD_FAILED:FITNESS",
    ]
    test_expressions = ["rank(close)", "rank(returns)", "rank(open - close)"]

    for failure_mode in failure_modes:
        for expr in test_expressions:
            for i in range(10):
                hyp = ResearchHypothesis(
                    hypothesis_id=f"hyp-no-vol-{failure_mode[:4]}-{expr[:6]}-{i}",
                    statement=f"Exploration {expr} under {failure_mode} {i}",
                )
                prior_exp = _make_exp(
                    f"exp-no-vol-{i}",
                    expr,
                    hyp_id=hyp.hypothesis_id,
                    sharpe=0.40,
                    fitness=0.30,
                    rejection_reasons=[failure_mode],
                )
                plan = planner.plan_next_experiment(
                    hypothesis=hyp,
                    prior_experiments=[prior_exp],
                )
                assert plan.proposed_expression is not None
                val = compiler.validate(plan.proposed_expression)
                assert val.valid, (
                    f"Expression {plan.proposed_expression} invalid: {val.errors}"
                )
                assert "volume" not in plan.proposed_expression.lower()
                interaction = plan.parameters.get("interaction")
                assert interaction != "volume_weighting"
                assert interaction in (
                    "volatility_normalization",
                    "ts_zscore",
                    "ts_rank",
                    "fallback_group_rank",
                    None,
                )


def test_planner_fallback_structural_variant_with_catalog_fallbacks():
    """Verify line 758 fallback structural variant works seamlessly with catalog fallbacks."""
    catalog = default_catalog()
    compiler = ExpressionCompiler(catalog)
    planner = ExperimentPlanner(catalog=catalog)

    hyp = ResearchHypothesis(
        hypothesis_id="hyp-fb",
        statement="Fallback test hypothesis",
    )

    # Empty target expression fallback with prior experiment
    prior_exp = _make_exp(
        "exp-fb-1",
        "close",
        hyp_id=hyp.hypothesis_id,
        rejection_reasons=["UNKNOWN_REASON"],
    )
    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[prior_exp],
        base_expression="",
    )
    assert plan.proposed_expression is not None
    assert plan.proposed_expression != ""
    assert plan.proposed_expression != "rank()"
    assert plan.proposed_expression != "zscore()"
    val = compiler.validate(plan.proposed_expression)
    assert val.valid, (
        f"Fallback expression {plan.proposed_expression} invalid: {val.errors}"
    )

    # Non-empty target expression fallback
    plan2 = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[prior_exp],
        base_expression="rank(close)",
    )
    assert plan2.proposed_expression is not None
    val2 = compiler.validate(plan2.proposed_expression)
    assert val2.valid, (
        f"Fallback expression {plan2.proposed_expression} invalid: {val2.errors}"
    )
