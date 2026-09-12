"""Vector store adapter for WorldQuant catalog datafields embedding and retrieval."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Sequence

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

_MODEL_CACHE: dict[str, SentenceTransformer] = {}


def get_vector_store_client(
    path: str | Path = ".local/qdrant_datafield_catalog",
) -> QdrantClient:
    """Get or initialize a local persistent QdrantClient instance.

    Args:
        path: Storage directory path or special value ':memory:'.

    Returns:
        Configured QdrantClient instance.
    """
    path_str = str(path)
    if path_str != ":memory:":
        os.makedirs(path_str, exist_ok=True)
    return QdrantClient(path=path_str)


def get_embedding_model(
    model_name: str = "BAAI/bge-small-en-v1.5",
) -> SentenceTransformer:
    """Get or load a SentenceTransformer model (cached in-memory).

    Args:
        model_name: HuggingFace model identifier.

    Returns:
        SentenceTransformer model instance.
    """
    if model_name not in _MODEL_CACHE:
        logger.info("Loading embedding model: %s", model_name)
        _MODEL_CACHE[model_name] = SentenceTransformer(model_name)
    return _MODEL_CACHE[model_name]


def _load_default_catalog() -> list[Any]:
    """Load default catalog fields from BrainDirectApiAdapter, snapshot, or catalog data."""
    try:
        from brain_research.adapters.direct_api import BrainDirectApiAdapter
        from brain_research.config import Settings

        adapter = BrainDirectApiAdapter(Settings())
        cat = adapter.read_catalog()
        if hasattr(cat, "fields") and cat.fields:
            return list(cat.fields)
    except Exception as e:
        logger.warning("Could not load catalog via BrainDirectApiAdapter: %s", e)

    snapshot_path = Path(".local/artifacts/catalog_snapshot.json")
    if snapshot_path.exists():
        try:
            with open(snapshot_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and "fields" in data:
                    return list(data["fields"])
        except Exception as e:
            logger.warning("Could not load catalog snapshot: %s", e)

    from brain_research.domain.catalog_data import BRAIN_FIELDS_CATALOG

    return list(BRAIN_FIELDS_CATALOG)


def _extract_field_info(f: Any) -> dict[str, Any]:
    """Extract standard properties from CatalogField object or dictionary."""
    if isinstance(f, dict):
        name = f.get("name") or f.get("field_name") or ""
        category = f.get("category") or ""
        description = f.get("description") or ""
        field_role = f.get("field_role")
        data_type = f.get("data_type") or ""
        is_event = f.get("is_event", False)
        coverage = f.get("coverage")
        delay = f.get("delay")
        region = f.get("region")
        universe = f.get("universe")
    else:
        name = getattr(f, "name", None) or getattr(f, "field_name", None) or ""
        category = getattr(f, "category", "") or ""
        description = getattr(f, "description", "") or ""
        field_role = getattr(f, "field_role", None)
        data_type = getattr(f, "data_type", "") or ""
        is_event = getattr(f, "is_event", False)
        coverage = getattr(f, "coverage", None)
        delay = getattr(f, "delay", None)
        region = getattr(f, "region", None)
        universe = getattr(f, "universe", None)

    return {
        "name": name,
        "category": category,
        "description": description,
        "field_role": field_role,
        "data_type": data_type,
        "is_event": is_event,
        "coverage": coverage,
        "delay": delay,
        "region": region,
        "universe": universe,
    }


def index_catalog_datafields(
    catalog: Sequence[Any] | Any | None = None,
    collection_name: str = "wq_datafields",
    client: QdrantClient | None = None,
    model: SentenceTransformer | None = None,
) -> int:
    """Index catalog datafields into local Qdrant vector store.

    Args:
        catalog: List of CatalogField objects/dicts, BrainCatalog object, or None for default.
        collection_name: Qdrant collection name.
        client: QdrantClient instance (if None, initializes default persistent client).
        model: SentenceTransformer model instance (if None, initializes default model).

    Returns:
        Total number of indexed fields.
    """
    if client is None:
        client = get_vector_store_client()
    if model is None:
        model = get_embedding_model()

    if catalog is None:
        raw_fields = _load_default_catalog()
    elif hasattr(catalog, "fields"):
        raw_fields = catalog.fields
    elif isinstance(catalog, dict) and "fields" in catalog:
        raw_fields = catalog["fields"]
    else:
        raw_fields = list(catalog)

    if not raw_fields:
        logger.warning("No fields found to index.")
        return 0

    texts: list[str] = []
    points: list[PointStruct] = []

    extracted_list = [_extract_field_info(f) for f in raw_fields]

    for info in extracted_list:
        text_repr = (
            f"Field: {info['name']} | "
            f"Category: {info['category']} | "
            f"Description: {info['description']} | "
            f"Role: {info['field_role']} | "
            f"Type: {info['data_type']}"
        )
        texts.append(text_repr)

    logger.info("Computing embeddings for %d fields...", len(texts))
    embeddings = model.encode(texts, batch_size=256, show_progress_bar=False)

    for idx, (info, emb) in enumerate(zip(extracted_list, embeddings)):
        payload = {
            "name": info["name"],
            "field_name": info["name"],
            "category": info["category"],
            "description": info["description"],
            "field_role": info["field_role"],
            "data_type": info["data_type"],
            "is_event": info["is_event"],
            "coverage": info["coverage"],
            "delay": info["delay"],
            "region": info["region"],
            "universe": info["universe"],
        }
        points.append(
            PointStruct(
                id=idx,
                vector=emb.tolist(),
                payload=payload,
            )
        )

    # Re-create collection for clean indexing
    if client.collection_exists(collection_name):
        client.delete_collection(collection_name)

    vector_size = len(embeddings[0]) if len(embeddings) > 0 else 384
    client.create_collection(
        collection_name=collection_name,
        vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
    )

    # Upsert points in batches of 500
    batch_size = 500
    for i in range(0, len(points), batch_size):
        batch = points[i : i + batch_size]
        client.upsert(collection_name=collection_name, points=batch)

    logger.info("Successfully indexed %d datafields into '%s'.", len(points), collection_name)
    return len(points)


def search_vector_datafields(
    query: str,
    top_k: int = 50,
    collection_name: str = "wq_datafields",
    client: QdrantClient | None = None,
    model: SentenceTransformer | None = None,
) -> list[dict[str, Any]]:
    """Search vector store for catalog datafields matching semantic query.

    Args:
        query: Natural language semantic query string.
        top_k: Maximum number of results to return.
        collection_name: Target Qdrant collection name.
        client: QdrantClient instance (if None, initializes default persistent client).
        model: SentenceTransformer model instance (if None, initializes default model).

    Returns:
        List of dictionaries containing score, payload metadata, and field properties.
    """
    if client is None:
        client = get_vector_store_client()
    if model is None:
        model = get_embedding_model()

    query_vector = model.encode(query, show_progress_bar=False).tolist()

    if hasattr(client, "query_points"):
        response = client.query_points(
            collection_name=collection_name,
            query=query_vector,
            limit=top_k,
        )
        scored_points = response.points
    else:
        search_fn = getattr(client, "search")
        scored_points = search_fn(
            collection_name=collection_name,
            query_vector=query_vector,
            limit=top_k,
        )

    results: list[dict[str, Any]] = []
    for pt in scored_points:
        p_dict = getattr(pt, "payload", {}) or {}
        name = p_dict.get("name") or p_dict.get("field_name") or ""
        item = {
            "id": pt.id,
            "score": float(pt.score),
            "payload": p_dict,
            "name": name,
            "category": p_dict.get("category", ""),
            "description": p_dict.get("description", ""),
            "field_role": p_dict.get("field_role"),
            "data_type": p_dict.get("data_type", ""),
            "is_event": p_dict.get("is_event"),
            "coverage": p_dict.get("coverage"),
            "delay": p_dict.get("delay"),
            "region": p_dict.get("region"),
            "universe": p_dict.get("universe"),
        }
        results.append(item)

    return results
