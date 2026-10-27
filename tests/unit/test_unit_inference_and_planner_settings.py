"""Unit tests for unit inference and planner simulation settings."""

import json
from pathlib import Path

import pytest

from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import ExpressionCompiler, default_catalog
from brain_research.domain.alpha_default_catalog import BrainCatalog, CatalogOperator
from brain_research.domain.evaluation_submission import EvaluationPolicy
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import (
    DEFAULT_SIMULATION_SETTINGS,
    ExecutionMode,
    ExternalOperationStatus,
)
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import ResearchHypothesis
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.common import (
    _rank_candidate_variant,
    _rank_stabilization_is_warranted,
)


def test_default_simulation_settings_contains_neutralization_and_truncation():
    """DEFAULT_SIMULATION_SETTINGS must contain neutralization and truncation."""
    assert "neutralization" in DEFAULT_SIMULATION_SETTINGS
    assert DEFAULT_SIMULATION_SETTINGS["neutralization"] == "SUBINDUSTRY"
    assert "truncation" in DEFAULT_SIMULATION_SETTINGS
    assert DEFAULT_SIMULATION_SETTINGS["truncation"] == "0.08"


def test_planner_produces_non_null_neutralization_and_truncation():
    """ExperimentPlanner should produce plan.settings with neutralization and truncation."""
    catalog = default_catalog()
    planner = ExperimentPlanner(catalog=catalog)
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-test-1",
        goal_id="goal-1",
        title="Test Hyp",
        statement="Test hypothesis statement",
    )
    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[],
    )
    assert plan.settings.get("neutralization") == "SUBINDUSTRY"
    assert plan.settings.get("truncation") == "0.08"
    assert plan.settings.get("universe") is not None
    assert plan.settings.get("delay") is not None


def test_planner_preserves_selected_live_simulation_profile():
    """Planner must not replace live profile controls with local defaults."""
    planner = ExperimentPlanner(catalog=default_catalog())
    hyp = ResearchHypothesis(
        hypothesis_id="hyp-profile-1",
        goal_id="goal-1",
        title="Profile preservation",
        statement="Test hypothesis statement",
    )
    profile = {
        "region": "USA",
        "universe": "TOP500",
        "delay": "1",
        "decay": "10",
        "instrumentType": "EQUITY",
        "neutralization": "SECTOR",
        "truncation": "0.01",
        "maxTrade": "ON",
        "maxPosition": "ON",
    }

    plan = planner.plan_next_experiment(
        hypothesis=hyp,
        prior_experiments=[],
        matrix_profile=profile,
    )

    assert plan.settings.get("region") == "USA"
    assert plan.settings.get("universe") == "TOP500"
    assert plan.settings.get("neutralization") == "SECTOR"
    assert plan.settings.get("truncation") == "0.01"
    assert plan.settings.get("maxTrade") == "ON"
    assert plan.settings.get("maxPosition") == "ON"


def test_concentration_near_pass_requests_rank_stabilization():
    """A strong real signal should get one rank variant before abandonment."""
    candidate = AlphaCandidate(
        candidate_id="candidate-concentration-near-pass",
        expression="group_neutralize(close,industry)",
        fingerprint="candidate-concentration-near-pass-fingerprint",
    )
    simulation = SimulationResult(
        operation_key="run:simulation:concentration-near-pass",
        candidate_id=candidate.candidate_id,
        status=ExternalOperationStatus.SUCCEEDED,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 6.77, "fitness": 4.70},
        checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
    )
    state = GraphStateModel(
        run_id="run-concentration-near-pass",
        candidate=candidate,
        simulation=simulation,
        evaluation=EvaluationDecision(
            candidate_id=candidate.candidate_id,
            policy_version="evaluation-test",
            passed=False,
            rejection_reasons=["WQ_CHECK_FAILED:CONCENTRATED_WEIGHT"],
        ),
        evaluation_policy=EvaluationPolicy(
            version="evaluation-test",
            min_sharpe=1.25,
            min_fitness=0.70,
        ),
    )

    assert _rank_stabilization_is_warranted(state)
    ranked = _rank_candidate_variant(
        state, candidate, ExpressionCompiler(default_catalog())
    )
    assert ranked is not None
    assert ranked.expression == "rank(group_neutralize(close,industry))"


def test_concentration_stabilization_does_not_mask_low_core_metrics():
    """Rank must not be used to bypass failed Sharpe or fitness thresholds."""
    candidate = AlphaCandidate(
        candidate_id="candidate-low-core-metrics",
        expression="group_neutralize(close,industry)",
        fingerprint="candidate-low-core-metrics-fingerprint",
    )
    state = GraphStateModel(
        run_id="run-low-core-metrics",
        candidate=candidate,
        simulation=SimulationResult(
            operation_key="run:simulation:low-core-metrics",
            candidate_id=candidate.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            metrics={"sharpe": 0.4, "fitness": 0.2},
            checks=[{"name": "CONCENTRATED_WEIGHT", "result": "FAIL"}],
        ),
        evaluation=EvaluationDecision(
            candidate_id=candidate.candidate_id,
            policy_version="evaluation-test",
            passed=False,
            rejection_reasons=[
                "WQ_CHECK_FAILED:CONCENTRATED_WEIGHT",
                "THRESHOLD_FAILED:SHARPE",
                "THRESHOLD_FAILED:FITNESS",
            ],
        ),
        evaluation_policy=EvaluationPolicy(
            version="evaluation-test",
            min_sharpe=1.25,
            min_fitness=0.70,
        ),
    )

    assert not _rank_stabilization_is_warranted(state)


def test_catalog_operator_normalizes_standard_output_unit():
    """enrich_catalog_operator should populate standard output units when None."""
    from brain_research.domain.operator_enrichment import enrich_catalog_operator

    op_rank = enrich_catalog_operator(
        CatalogOperator(name="rank", min_args=1, max_args=1, output_unit=None)
    )
    assert op_rank.output_unit == "dimensionless"

    op_zscore = enrich_catalog_operator(
        CatalogOperator(name="ts_zscore", min_args=2, max_args=2, output_unit=None)
    )
    assert op_zscore.output_unit == "dimensionless"

    op_group_zscore = enrich_catalog_operator(
        CatalogOperator(name="group_zscore", min_args=2, max_args=2, output_unit=None)
    )
    assert op_group_zscore.output_unit == "dimensionless"

    op_mean = enrich_catalog_operator(
        CatalogOperator(name="ts_mean", min_args=2, max_args=2, output_unit=None)
    )
    assert op_mean.output_unit == "propagate"


@pytest.mark.parametrize(
    "expression",
    [
        "group_neutralize(multiply(ts_zscore(ts_delta(est_eps, 60), 60), subtract(rank(divide(cashflow_op, debt)), rank(divide(interest_expense, assets)))), subindustry)",
        "subtract(group_zscore(ts_delta(est_sales, 60), subindustry), group_zscore(ts_std_dev(returns, 60), subindustry))",
        "group_neutralize(multiply(ts_zscore(ts_delta(est_ebitda, 60), 60), ts_zscore(divide(cashflow_op, cap), 60)), subindustry)",
        "group_neutralize(subtract(ts_zscore(ts_delta(est_eps, 60), 60), multiply(ts_zscore(high, 60), rank(divide(debt, assets)))), subindustry)",
    ],
    ids=[
        "ranked-accounting-ratios",
        "group-standardized-signals",
        "standardized-cashflow-ratio",
        "ranked-leverage-interaction",
    ],
)
def test_standardized_and_ranked_fundamental_expressions_have_compatible_units(
    expression: str,
):
    """Ranked and standardized components compose without unit mismatches."""
    snapshot_path = Path("data/catalog_snapshot.json")
    if not snapshot_path.exists():
        snapshot_path = Path("data/fields/catalog_snapshot.json")
    if not snapshot_path.exists():
        pytest.skip("catalog_snapshot.json not found")

    with open(snapshot_path) as f:
        cat_data = json.load(f)

    catalog = BrainCatalog.model_validate(cat_data)
    compiler = ExpressionCompiler(catalog)

    result = compiler.validate(expression)
    assert result.valid, result.errors
