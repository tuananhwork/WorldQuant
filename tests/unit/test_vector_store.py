"""Unit tests for local Vector DB and embedding pipeline for WorldQuant catalog datafields."""

import pytest
from qdrant_client import QdrantClient
from sentence_transformers import SentenceTransformer

from brain_research.adapters.vector_store import (
    get_embedding_model,
    get_vector_store_client,
    index_catalog_datafields,
    search_vector_datafields,
)
from brain_research.domain.alpha import CatalogField


@pytest.fixture(scope="module")
def embedding_model():
    """Module-scoped embedding model to prevent re-downloading/re-loading."""
    return get_embedding_model("BAAI/bge-small-en-v1.5")


def test_get_vector_store_client(tmp_path):
    client = get_vector_store_client(path=str(tmp_path / "qdrant_test"))
    assert isinstance(client, QdrantClient)


def test_get_embedding_model(embedding_model):
    assert isinstance(embedding_model, SentenceTransformer)


def test_index_and_search_custom_catalog(tmp_path, embedding_model):
    client = get_vector_store_client(path=str(tmp_path / "qdrant_custom"))

    mock_fields = [
        CatalogField(
            name="capex",
            category="FUNDAMENTAL",
            description="Capital expenditures for property and equipment",
            data_type="matrix",
            field_role="input",
            is_event=False,
            coverage=0.9,
            delay=1,
            region="USA",
            universe="TOP3000",
        ),
        CatalogField(
            name="news_sentiment_score",
            category="NEWS_SENTIMENT",
            description="Aggregated sentiment score from news articles",
            data_type="matrix",
            field_role="input",
            is_event=True,
            coverage=0.8,
            delay=0,
            region="USA",
            universe="TOP3000",
        ),
        CatalogField(
            name="analyst_eps_revision",
            category="ANALYST_ESTIMATES",
            description="Analyst earnings per share revision percentage",
            data_type="matrix",
            field_role="input",
            is_event=False,
            coverage=0.85,
            delay=1,
            region="USA",
            universe="TOP3000",
        ),
        CatalogField(
            name="volume_liquidity_ratio",
            category="PRICE_VOLUME",
            description="Daily trading volume relative to shares outstanding liquidity",
            data_type="matrix",
            field_role="input",
            is_event=False,
            coverage=0.95,
            delay=0,
            region="USA",
            universe="TOP3000",
        ),
    ]

    count = index_catalog_datafields(
        catalog=mock_fields,
        collection_name="wq_test_fields",
        client=client,
        model=embedding_model,
    )
    assert count == 4
    assert client.collection_exists("wq_test_fields")

    # Test query: capital efficiency
    res_capex = search_vector_datafields(
        query="capital efficiency",
        top_k=2,
        collection_name="wq_test_fields",
        client=client,
        model=embedding_model,
    )
    assert len(res_capex) > 0
    assert res_capex[0]["name"] == "capex"
    assert "payload" in res_capex[0]
    assert res_capex[0]["payload"]["category"] == "FUNDAMENTAL"
    assert res_capex[0]["payload"]["data_type"] == "matrix"
    assert res_capex[0]["payload"]["is_event"] is False
    assert res_capex[0]["payload"]["coverage"] == 0.9
    assert res_capex[0]["payload"]["delay"] == 1
    assert res_capex[0]["payload"]["region"] == "USA"
    assert res_capex[0]["payload"]["universe"] == "TOP3000"

    # Test query: news sentiment score
    res_news = search_vector_datafields(
        query="news sentiment score",
        top_k=1,
        collection_name="wq_test_fields",
        client=client,
        model=embedding_model,
    )
    assert len(res_news) == 1
    assert res_news[0]["name"] == "news_sentiment_score"

    # Test query: analyst revision
    res_analyst = search_vector_datafields(
        query="analyst revision",
        top_k=1,
        collection_name="wq_test_fields",
        client=client,
        model=embedding_model,
    )
    assert len(res_analyst) == 1
    assert res_analyst[0]["name"] == "analyst_eps_revision"

    # Test query: volume liquidity
    res_volume = search_vector_datafields(
        query="volume liquidity",
        top_k=1,
        collection_name="wq_test_fields",
        client=client,
        model=embedding_model,
    )
    assert len(res_volume) == 1
    assert res_volume[0]["name"] == "volume_liquidity_ratio"


def test_index_and_search_default_catalog_sample(tmp_path, embedding_model):
    from brain_research.adapters.vector_store import _load_default_catalog

    client = get_vector_store_client(path=str(tmp_path / "qdrant_sample"))

    sample_fields = _load_default_catalog()[:50]
    count = index_catalog_datafields(
        catalog=sample_fields,
        collection_name="wq_datafields",
        client=client,
        model=embedding_model,
    )
    assert count == len(sample_fields)
    assert count > 0

    queries = [
        "capital efficiency",
        "news sentiment score",
        "analyst revision",
        "volume liquidity",
    ]

    for q in queries:
        results = search_vector_datafields(
            query=q,
            top_k=10,
            collection_name="wq_datafields",
            client=client,
            model=embedding_model,
        )
        assert len(results) > 0
        top_item = results[0]
        assert "name" in top_item
        assert "score" in top_item
        assert top_item["score"] > 0
        assert "payload" in top_item
        payload = top_item["payload"]
        for key in [
            "name",
            "category",
            "data_type",
            "is_event",
            "coverage",
            "delay",
            "region",
            "universe",
        ]:
            assert key in payload


@pytest.mark.slow
def test_index_and_search_full_default_catalog(tmp_path, embedding_model):
    client = get_vector_store_client(path=str(tmp_path / "qdrant_default"))

    count = index_catalog_datafields(
        catalog=None,
        collection_name="wq_datafields",
        client=client,
        model=embedding_model,
    )
    assert count > 0

    queries = [
        "capital efficiency",
        "news sentiment score",
        "analyst revision",
        "volume liquidity",
    ]

    for q in queries:
        results = search_vector_datafields(
            query=q,
            top_k=50,
            collection_name="wq_datafields",
            client=client,
            model=embedding_model,
        )
        assert len(results) > 0
        assert len(results) <= 50
        top_item = results[0]
        assert "name" in top_item
        assert "score" in top_item
        assert top_item["score"] > 0
        assert "payload" in top_item
        payload = top_item["payload"]
        for key in [
            "name",
            "category",
            "data_type",
            "is_event",
            "coverage",
            "delay",
            "region",
            "universe",
        ]:
            assert key in payload
