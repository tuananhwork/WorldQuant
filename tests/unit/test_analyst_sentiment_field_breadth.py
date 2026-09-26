from __future__ import annotations

from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator
from brain_research.domain.models import (
    CanonicalHypothesisCard,
    ExpectedDirection,
    InvestmentThemeEnum,
    ResearchHypothesis,
)
from brain_research.graph.autonomous import _align_hypothesis_to_allocation


def _field(*, name: str, role: str, category: str) -> CatalogField:
    return CatalogField(
        name=name,
        field_role=role,
        category=category,
        data_type="matrix",
        is_event=False,
        region="USA",
        universe="TOP3000",
        delay=1,
        coverage=1.0,
        metadata_status="authoritative",
    )


def _catalog(*fields: CatalogField) -> BrainCatalog:
    return BrainCatalog(
        catalog_version="analyst-sentiment-field-breadth-test",
        fields=list(fields),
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


def _hypothesis() -> ResearchHypothesis:
    return ResearchHypothesis(
        hypothesis_id="hyp-analyst-sentiment-field-breadth",
        title="Analyst and news signals",
        statement="Analyst revisions and news sentiment predict returns.",
        rationale="Independent analyst and news information can be priced with a delay.",
        mechanism="information diffusion",
        expected_direction="positive",
    )


def _card(required_intents: list[str]) -> CanonicalHypothesisCard:
    return CanonicalHypothesisCard(
        hypothesis_id="hyp-analyst-sentiment-field-breadth",
        lineage_id="hyp-analyst-sentiment-field-breadth",
        statement="Analyst revisions and news sentiment predict returns.",
        economic_mechanism="information diffusion",
        expected_direction=ExpectedDirection.POSITIVE,
        holding_horizon_days=20,
        required_intents=required_intents,
        target_categories=["Analyst", "News"],
    )


def test_analyst_sentiment_allocation_seeds_both_catalog_backed_intents() -> None:
    catalog = _catalog(
        _field(
            name="broker_revision_signal", role="analyst_estimates", category="Analyst"
        ),
        _field(name="news_tone_signal", role="sentiment_score", category="News"),
    )

    aligned = _align_hypothesis_to_allocation(
        _hypothesis(),
        theme=InvestmentThemeEnum.ANALYST_CONSENSUS,
        catalog=catalog,
        allocation={"target_categories": ["Analyst", "News"]},
    )

    assert aligned.target_categories == ["Analyst", "News"]
    assert aligned.target_intents == ["analyst_estimates", "sentiment_score"]


def test_analyst_sentiment_missing_catalog_intent_remains_fail_closed() -> None:
    catalog = _catalog(
        _field(
            name="broker_revision_signal", role="analyst_estimates", category="Analyst"
        ),
        _field(name="news_volume_signal", role="news_volume", category="News"),
    )

    aligned = _align_hypothesis_to_allocation(
        _hypothesis(),
        theme=InvestmentThemeEnum.ANALYST_CONSENSUS,
        catalog=catalog,
        allocation={"target_categories": ["Analyst", "News"]},
    )

    assert aligned.target_intents == ["analyst_estimates", "sentiment_score"]

    mapping = FieldIntentMapper(catalog, mode="enforced").map(
        _card(["analyst_estimates", "sentiment_score"])
    )
    assert mapping.status.value in ("SUPPORTED", "PARTIAL")
    assert mapping.missing_intents in ([], ["sentiment_score"])


def test_analyst_sentiment_normalizes_news_sentiment_category_alias() -> None:
    catalog = _catalog(
        _field(
            name="broker_revision_signal",
            role="analyst_estimates",
            category="ANALYST_ESTIMATES",
        ),
        _field(
            name="news_tone_signal", role="sentiment_score", category="NEWS_SENTIMENT"
        ),
    )

    aligned = _align_hypothesis_to_allocation(
        _hypothesis(),
        theme=InvestmentThemeEnum.ANALYST_CONSENSUS,
        catalog=catalog,
        allocation={"target_categories": ["Analyst", "NEWS_SENTIMENT"]},
    )

    assert aligned.target_categories == ["ANALYST_ESTIMATES", "NEWS_SENTIMENT"]
    assert aligned.target_intents == ["analyst_estimates", "sentiment_score"]


def test_analyst_sentiment_does_not_use_unrelated_catalog_fallback() -> None:
    catalog = _catalog(
        _field(name="daily_return_signal", role="returns", category="PRICE_VOLUME"),
    )

    aligned = _align_hypothesis_to_allocation(
        _hypothesis(),
        theme=InvestmentThemeEnum.ANALYST_CONSENSUS,
        catalog=catalog,
        allocation={"target_categories": ["Analyst", "News"]},
    )

    assert aligned.target_intents == ["analyst_estimates", "sentiment_score"]
    assert "returns" not in aligned.target_intents
    assert "volatility" not in aligned.target_intents
