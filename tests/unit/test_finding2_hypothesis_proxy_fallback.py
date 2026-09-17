"""Unit tests for Finding 2: Fallback to proxy catalog fields in FieldIntentMapper to prevent popping novel LLM hypotheses."""


from brain_research.application.pipeline_contracts import FieldIntentMapper
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator


def create_minimal_catalog() -> BrainCatalog:
    """Create a catalog with standard price/volume and fundamental fields, but NO exact yield_curve or volatility_skew fields."""
    return BrainCatalog(
        catalog_version="1.0.0",
        fields=[
            CatalogField(name="returns", field_name="returns", category="PRICE_VOLUME", data_type="matrix", metadata_status="AUTHORITATIVE"),
            CatalogField(name="volume", field_name="volume", category="PRICE_VOLUME", data_type="matrix", metadata_status="AUTHORITATIVE"),
            CatalogField(name="adv20", field_name="adv20", category="PRICE_VOLUME", data_type="matrix", metadata_status="AUTHORITATIVE"),
            CatalogField(name="assets", field_name="assets", category="FUNDAMENTAL_BASIC", data_type="matrix", metadata_status="AUTHORITATIVE"),
            CatalogField(name="net_income", field_name="net_income", category="FUNDAMENTAL_BASIC", data_type="matrix", metadata_status="AUTHORITATIVE"),
            CatalogField(name="snt_sentiment_score", field_name="snt_sentiment_score", category="NEWS_SENTIMENT", data_type="matrix", metadata_status="AUTHORITATIVE"),
        ],
        operators=[
            CatalogOperator(name="rank", category="CROSS_SECTIONAL"),
        ],
    )


def test_field_intent_mapper_fallback_to_category_proxies_for_novel_intents():
    """Verify that when novel LLM hypothesis intents (e.g. yield_curve_transmission, volatility_skew)
    lack exact catalog fields, FieldIntentMapper falls back to proxy fields in the same category
    instead of returning an empty list.
    """
    catalog = create_minimal_catalog()
    mapper = FieldIntentMapper(catalog=catalog, mode="enforced")

    novel_intents = [
        "yield_curve_transmission",
        "implied_volatility_skew",
        "turnover_shock",
        "asset_tangibility",
    ]

    for intent in novel_intents:
        candidates = mapper._candidates(intent)
        assert len(candidates) > 0, f"Novel intent '{intent}' returned 0 candidates, causing hypothesis pop!"
        field, kind, score, reason = candidates[0]
        assert field is not None
        assert score > 0.0
