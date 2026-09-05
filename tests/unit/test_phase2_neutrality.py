from brain_research.agents.alpha_agent import AlphaAgent
from brain_research.application.planner import ExperimentPlanner
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import ResearchHypothesis


class DummyGenerator:
    pass


def custom_catalog():
    return BrainCatalog(
        catalog_version="custom",
        fields=[
            CatalogField(name="signal_x", category="signal"),
            CatalogField(name="group_x", category="group", data_type="classification"),
        ],
        operators=[
            CatalogOperator(
                name="smooth_custom",
                min_args=2,
                max_args=2,
                category="time series",
                description="moving average",
            ),
            CatalogOperator(
                name="group_custom",
                min_args=2,
                max_args=2,
                category="group",
                description="group normalization",
            ),
        ],
    )


def test_planner_explicit_remediation_candidate_is_used():
    catalog = custom_catalog()
    planner = ExperimentPlanner(catalog)
    hypothesis = ResearchHypothesis(hypothesis_id="h", statement="x")
    candidate = "smooth_custom(signal_x, 7)"
    plan = planner.plan_next_experiment(
        hypothesis=hypothesis,
        prior_experiments=[],
        base_expression="signal_x",
        remediation_candidates=[candidate],
    )
    assert plan.proposed_expression == "smooth_custom(signal_x,7)"


def test_planner_does_not_invent_default_field_when_empty_candidates_are_explicit():
    catalog = custom_catalog()
    planner = ExperimentPlanner(catalog)
    hypothesis = ResearchHypothesis(hypothesis_id="h2", statement="x")
    try:
        planner.plan_next_experiment(
            hypothesis=hypothesis,
            prior_experiments=[],
            base_expression="signal_x",
            remediation_candidates=[],
        )
    except ValueError as exc:
        assert "candidate" in str(exc).lower()
    else:
        raise AssertionError("planner must fail closed")


def test_alpha_explicit_remediation_candidates_are_catalog_validated():
    catalog = custom_catalog()
    agent = AlphaAgent(generator=DummyGenerator(), catalog=catalog)
    result = agent.mutate_expression(
        "signal_x",
        rejection_reasons=["LOW_SHARPE"],
        explicit_candidates=["smooth_custom(signal_x, 7)", "rank(signal_x, 5)"],
    )
    assert result == ["smooth_custom(signal_x,7)"]
