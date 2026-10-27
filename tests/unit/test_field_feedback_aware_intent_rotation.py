from __future__ import annotations

import pytest

from brain_research.adapters.browser import FixtureBrowserAdapter
from brain_research.application.pipeline_intent_mapper import FieldIntentMapper
from brain_research.domain.alpha import ExpressionCompiler
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)
from brain_research.domain.models import (
    AlphaCandidate,
    CandidateExperiment,
    ExperimentPlan,
    ExperimentType,
)
from brain_research.domain.models_core import ExecutionMode, ExternalOperationStatus
from brain_research.domain.models_execution import EvaluationDecision, SimulationResult
from brain_research.domain.models_research import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    ResearchHypothesis,
    TransferabilityStatus,
)
from brain_research.domain.run_state import GraphStateModel
from brain_research.graph.nodes.decision_nodes import _research_decision
from brain_research.graph.nodes.simulation_nodes import (
    _browser_simulate as _autonomous_browser_simulate,
)
from brain_research.graph.nodes.simulation_nodes import _screening_simulate
from brain_research.graph.submission_workflow import _browser_simulate


def _catalog() -> BrainCatalog:
    return BrainCatalog(
        catalog_version="field-feedback-rotation-test",
        fields=[
            CatalogField(
                name="capital_efficiency",
                category="Fundamental",
                data_type="matrix",
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
            CatalogField(
                name="roa",
                category="Fundamental",
                data_type="matrix",
                region="USA",
                universe="TOP3000",
                delay=1,
                coverage=1.0,
                metadata_status="authoritative",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank",
                category="Cross Sectional",
                min_args=1,
                max_args=1,
                signature="rank(x)",
            )
        ],
    )


_HINTS = {"capital_efficiency": ["roa"]}


def _card() -> CanonicalHypothesisCard:
    return CanonicalHypothesisCard(
        hypothesis_id="hyp-field-feedback",
        goal_id="goal-field-feedback",
        lineage_id="lineage-field-feedback",
        statement="Capital efficiency predicts returns",
        economic_mechanism="capital efficiency",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=["capital_efficiency"],
        allowed_proxy_intents=["roa"],
        target_region="USA",
        target_universe="TOP3000",
        transferability_status=TransferabilityStatus.DIRECT,
    )


def _candidate(
    catalog: BrainCatalog, expression: str, candidate_id: str
) -> AlphaCandidate:
    return ExpressionCompiler(catalog).compile(
        candidate_id=candidate_id,
        expression=expression,
        hypothesis_id=_card().hypothesis_id,
    )


def test_excluded_exact_match_rotates_to_allowed_authoritative_proxy() -> None:
    result = FieldIntentMapper(_catalog(), mode="enforced", intent_hints=_HINTS).map(
        _card(), excluded_field_names=["capital_efficiency"]
    )

    assert result.status.value == "SUPPORTED"
    assert result.bindings[0].mapping_kind.value == "APPROVED_PROXY"
    assert result.bindings[0].selected_fields == ["roa"]


def test_workflow_simulation_forwards_exclusion_snapshot_and_persists_remapped_map() -> (
    None
):
    catalog = _catalog()
    state = GraphStateModel(
        intent_field_hints=_HINTS,
        run_id="run-workflow-field-feedback",
        adapter_mode="fixture",
        workflow_mode="fixture",
        catalog=catalog,
        candidate=_candidate(catalog, "rank(roa)", "candidate-workflow-field-feedback"),
        hypothesis_card=_card(),
        excluded_field_names=["capital_efficiency"],
    )

    output = _browser_simulate(FixtureBrowserAdapter())(state.to_state())

    assert output["simulation"]["status"] == ExternalOperationStatus.SUCCEEDED.value
    assert output["field_intent_map"]["bindings"][0]["selected_fields"] == ["roa"]
    assert output["field_intent_map"]["bindings"][0]["mapping_kind"] == "APPROVED_PROXY"


def test_empty_authoritative_pool_blocks_workflow_without_external_simulation() -> None:
    catalog = _catalog()
    browser = FixtureBrowserAdapter()
    state = GraphStateModel(
        intent_field_hints=_HINTS,
        run_id="run-empty-field-pool",
        adapter_mode="fixture",
        workflow_mode="fixture",
        catalog=catalog,
        candidate=_candidate(
            catalog, "rank(capital_efficiency)", "candidate-empty-field-pool"
        ),
        hypothesis_card=_card(),
        excluded_field_names=["capital_efficiency", "roa"],
    )

    output = _browser_simulate(browser)(state.to_state())

    assert output["status"] == "BLOCKED"
    assert output["field_intent_map"]["status"] == "UNSUPPORTED"
    assert output["field_intent_map"]["reasons"] == [
        "EXCLUDED_FIELD_POOL_EMPTY:capital_efficiency"
    ]
    assert browser.simulation_calls == 0


def _stale_map_blocked_state(catalog: BrainCatalog) -> GraphStateModel:
    card = _card()
    return GraphStateModel(
        intent_field_hints=_HINTS,
        run_id="run-stale-blocked-field-map",
        adapter_mode="fixture",
        workflow_mode="fixture",
        catalog=catalog,
        candidate=_candidate(
            catalog, "rank(capital_efficiency)", "candidate-stale-blocked-map"
        ),
        hypothesis_card=card,
        field_intent_map=FieldIntentMapper(
            catalog, mode="enforced", intent_hints=_HINTS
        ).map(card),
        excluded_field_names=["capital_efficiency", "roa"],
    )


def test_autonomous_screening_block_persists_exclusion_aware_intent_map() -> None:
    catalog = _catalog()
    browser = FixtureBrowserAdapter()

    output = _screening_simulate(browser)(_stale_map_blocked_state(catalog).to_state())

    assert output["status"] == "RUNNING"
    assert output["field_intent_map"]["status"] == "UNSUPPORTED"
    assert browser.simulation_calls == 0
    assert not any(
        set(binding["selected_fields"]) & {"capital_efficiency", "roa"}
        for binding in output["field_intent_map"]["bindings"]
    )


def test_autonomous_browser_block_persists_exclusion_aware_intent_map() -> None:
    catalog = _catalog()
    browser = FixtureBrowserAdapter()

    output = _autonomous_browser_simulate(browser)(
        _stale_map_blocked_state(catalog).to_state()
    )

    assert output["status"] == "RUNNING"
    assert output["field_intent_map"]["status"] == "UNSUPPORTED"
    assert browser.simulation_calls == 0
    assert not any(
        set(binding["selected_fields"]) & {"capital_efficiency", "roa"}
        for binding in output["field_intent_map"]["bindings"]
    )


@pytest.mark.parametrize(
    ("node_factory", "node_name"),
    [
        (_screening_simulate, "screening_simulate"),
        (_autonomous_browser_simulate, "browser_simulate"),
    ],
)
def test_blocked_autonomous_outputs_round_trip_checkpoint_lineage(
    node_factory: object,
    node_name: str,
) -> None:
    catalog = _catalog()
    card = _card()
    candidate = _candidate(
        catalog,
        "rank(capital_efficiency)",
        f"candidate-checkpoint-{node_name}",
    ).model_copy(
        update={
            "card_hash": card.card_hash,
            "plan_id": "plan-checkpoint-lineage",
            "lineage": ["candidate-root", "experiment-parent"],
        }
    )
    plan = ExperimentPlan(
        plan_id="plan-checkpoint-lineage",
        hypothesis_id=card.hypothesis_id,
        card_hash=card.card_hash,
        objective="preserve blocked checkpoint lineage",
        experiment_type=ExperimentType.MUTATION,
        parent_experiment_id="experiment-parent",
    )
    state = GraphStateModel(
        intent_field_hints=_HINTS,
        run_id=f"run-checkpoint-{node_name}",
        adapter_mode="fixture",
        workflow_mode="fixture",
        catalog=catalog,
        candidate=candidate,
        hypothesis_card=card,
        experiment_plan=plan,
        field_intent_map=FieldIntentMapper(
            catalog, mode="enforced", intent_hints=_HINTS
        ).map(card),
        excluded_field_names=["capital_efficiency", "roa"],
    )
    browser = FixtureBrowserAdapter()

    output = node_factory(browser)(state.to_state())  # type: ignore[operator]
    checkpoint = GraphStateModel.from_state({**state.to_state(), **output})

    assert output["status"] == "RUNNING"
    assert checkpoint.field_intent_map is not None
    assert checkpoint.field_intent_map.status.value == "UNSUPPORTED"
    assert (
        checkpoint.field_intent_map.model_dump(mode="json")
        == output["field_intent_map"]
    )
    assert checkpoint.field_intent_map.hypothesis_id == card.hypothesis_id
    assert checkpoint.field_intent_map.card_hash == card.card_hash
    assert not any(
        set(binding.selected_fields) & set(state.excluded_field_names)
        for binding in checkpoint.field_intent_map.bindings
    )

    assert checkpoint.hypothesis_card is not None
    assert checkpoint.hypothesis_card.hypothesis_id == card.hypothesis_id
    assert checkpoint.hypothesis_card.card_hash == card.card_hash
    assert checkpoint.candidate.hypothesis_id == card.hypothesis_id
    assert checkpoint.candidate.card_hash == card.card_hash
    assert checkpoint.candidate.plan_id == plan.plan_id
    assert checkpoint.candidate.lineage == candidate.lineage
    assert checkpoint.experiment_plan is not None
    assert checkpoint.experiment_plan.plan_id == plan.plan_id
    assert checkpoint.experiment_plan.hypothesis_id == card.hypothesis_id
    assert checkpoint.experiment_plan.card_hash == card.card_hash
    assert checkpoint.experiment_plan.parent_experiment_id == "experiment-parent"
    assert browser.simulation_calls == 0


def test_exploration_jump_persists_remapped_field_intent_map() -> None:
    catalog = _catalog()
    card = _card()
    hypothesis = ResearchHypothesis(
        hypothesis_id=card.hypothesis_id,
        goal_id=card.goal_id,
        lineage_id=card.lineage_id,
        statement=card.statement,
    )
    prior_experiments = [
        CandidateExperiment(
            candidate=_candidate(catalog, "rank(capital_efficiency)", f"prior-{index}"),
            simulation=SimulationResult(
                operation_key=f"op-prior-{index}",
                candidate_id=f"prior-{index}",
                status=ExternalOperationStatus.SUCCEEDED,
                execution_mode=ExecutionMode.SIMULATED,
                metrics={"sharpe": 0.10 + index * 0.01},
            ),
            hypothesis_id=card.hypothesis_id,
        )
        for index in range(3)
    ]
    current_candidate = _candidate(
        catalog, "rank(capital_efficiency)", "candidate-jump"
    )
    initial_map = FieldIntentMapper(catalog, mode="enforced", intent_hints=_HINTS).map(
        card
    )

    class JumpPlanner:
        def plan_next_experiment(self, **_: object) -> ExperimentPlan:
            return ExperimentPlan(
                plan_id="plan-field-feedback-jump",
                hypothesis_id=card.hypothesis_id,
                objective="Test the next catalog-backed field mapping",
                experiment_type=ExperimentType.EXPLORATION_JUMP,
                proposed_expression="rank(roa)",
            )

    state = GraphStateModel(
        intent_field_hints=_HINTS,
        run_id="run-exploration-jump-field-feedback",
        catalog=catalog,
        current_hypothesis=hypothesis,
        hypothesis_card=card,
        field_intent_map=initial_map,
        candidate=current_candidate,
        experiments=prior_experiments,
        excluded_field_names=["capital_efficiency"],
        simulation=prior_experiments[-1].simulation,
        evaluation=EvaluationDecision(
            candidate_id=current_candidate.candidate_id,
            policy_version="test-policy",
            passed=False,
            scorecard={"sharpe": 0.12},
            rejection_reasons=["THRESHOLD_FAILED:sharpe"],
        ),
    )

    output = _research_decision(state.to_state(), planner=JumpPlanner())

    assert output["research_decision"] == "EXPLORATION_JUMP"
    assert output["field_intent_map"]["bindings"][0]["selected_fields"] == ["roa"]
    assert output["field_intent_map"]["bindings"][0]["mapping_kind"] == "APPROVED_PROXY"
