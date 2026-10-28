"""Vector store adapter for WorldQuant catalog datafields embedding and retrieval."""

from __future__ import annotations

import atexit
import logging
import os
import threading
from pathlib import Path
from typing import Any, Sequence

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    MatchValue,
    PointStruct,
    VectorParams,
)
from sentence_transformers import SentenceTransformer

logger = logging.getLogger(__name__)

_MODEL_CACHE: dict[str, SentenceTransformer] = {}
_CLIENT_CACHE: dict[str, QdrantClient] = {}
# Parallel research lanes ask for the same local storage at once; only one may open it.
_CLIENT_LOCK = threading.Lock()


def _close_all_vector_clients() -> None:
    """Close all cached Qdrant clients gracefully before interpreter teardown."""
    for path_str, client in list(_CLIENT_CACHE.items()):
        try:
            client.close()
        except Exception:
            logger.debug(
                "Suppressed exception in _close_all_vector_clients()", exc_info=True
            )
            pass
    _CLIENT_CACHE.clear()


atexit.register(_close_all_vector_clients)


def get_vector_store_client(
    path: str | Path | None = None,
) -> QdrantClient:
    """Get or initialize a local persistent QdrantClient instance (cached by path).

    Args:
        path: Storage directory path, ':memory:', or None (defaults to VECTOR_STORE_PATH env/config).

    Returns:
        Configured QdrantClient instance.
    """
    if path is None:
        path = os.environ.get("VECTOR_STORE_PATH", "data/qdrant_datafield_catalog")
    path_str = str(path)
    with _CLIENT_LOCK:
        if path_str not in _CLIENT_CACHE:
            _CLIENT_CACHE[path_str] = _open_vector_store_client(path_str)
        return _CLIENT_CACHE[path_str]


def _open_vector_store_client(path_str: str) -> QdrantClient:
    """Open the local Qdrant storage, falling back to a snapshot when it is locked."""
    if path_str == ":memory:":
        client = QdrantClient(location=":memory:")
    else:
        try:
            os.makedirs(path_str, exist_ok=True)
            client = QdrantClient(path=path_str)
        except Exception as lock_exc:
            logger.warning(
                "QdrantClient path '%s' is locked or inaccessible (%s). Falling back to read-only snapshot or in-memory instance.",
                path_str,
                lock_exc,
            )
            # [GUARD:FULL_CATALOG] Copy storage snapshot to temp directory for instant lock-free access to 4,367 fields (ADR-213)
            sqlite_file = os.path.join(
                path_str, "collection", "wq_datafields", "storage.sqlite"
            )
            meta_file = os.path.join(path_str, "meta.json")
            if os.path.exists(sqlite_file) and os.path.exists(meta_file):
                import shutil
                import tempfile

                ro_path = os.path.join(
                    tempfile.gettempdir(), f"qdrant_ro_{os.getpid()}"
                )
                os.makedirs(
                    os.path.join(ro_path, "collection", "wq_datafields"), exist_ok=True
                )
                shutil.copy2(
                    sqlite_file,
                    os.path.join(
                        ro_path, "collection", "wq_datafields", "storage.sqlite"
                    ),
                )
                shutil.copy2(meta_file, os.path.join(ro_path, "meta.json"))
                client = QdrantClient(path=ro_path)
            else:
                client = QdrantClient(location=":memory:")
                try:
                    from brain_research.domain.alpha import resolve_active_catalog

                    ensure_catalog_indexed(
                        catalog=resolve_active_catalog(),
                        collection_name="wq_datafields",
                        client=client,
                        min_points=1,
                    )
                except Exception as idx_exc:
                    logger.debug(
                        "In-memory catalog indexing on fallback skipped: %s", idx_exc
                    )
    return client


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
        if "HF_TOKEN" not in os.environ:
            try:
                from brain_research.config import load_settings

                load_settings()
            except Exception as e:
                logger.debug("Could not load settings in get_embedding_model: %s", e)
        logger.info("Loading embedding model: %s", model_name)
        try:
            _MODEL_CACHE[model_name] = SentenceTransformer(
                model_name, local_files_only=True
            )
        except Exception:
            _MODEL_CACHE[model_name] = SentenceTransformer(model_name)
    return _MODEL_CACHE[model_name]


def _load_default_catalog() -> list[Any]:
    """Load full active catalog fields prioritizing 4367-field snapshot."""
    from brain_research.domain.alpha import resolve_active_catalog

    cat = resolve_active_catalog()
    return list(cat.fields)


def _extract_field_info(f: Any) -> dict[str, Any]:
    """Extract standard properties from CatalogField object or dictionary."""
    if isinstance(f, dict):
        name = f.get("name") or f.get("field_name") or ""
        category = f.get("category") or ""
        description = f.get("description") or ""
        field_role = f.get("field_role")
        data_type = f.get("data_type") or ""
        is_event = f.get("is_event")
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
        is_event = getattr(f, "is_event", None)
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

    logger.info(
        "Successfully indexed %d datafields into '%s'.", len(points), collection_name
    )
    return len(points)


def ensure_catalog_indexed(
    catalog: Sequence[Any] | Any | None = None,
    collection_name: str = "wq_datafields",
    client: QdrantClient | None = None,
    model: SentenceTransformer | None = None,
    min_points: int = 4000,
) -> int:
    """Ensure catalog collection exists and has at least min_points points.

    Args:
        catalog: List of CatalogField objects/dicts, BrainCatalog object, or None for default.
        collection_name: Target collection name.
        client: QdrantClient instance (if None, initializes default persistent client).
        model: SentenceTransformer model instance (if None, initializes default model).
        min_points: Minimum number of indexed points expected before skipping indexing.

    Returns:
        Number of available/indexed points in the collection.
    """
    if client is None:
        client = get_vector_store_client()
    try:
        if client.collection_exists(collection_name):
            info = client.get_collection(collection_name)
            points_count = (
                getattr(info, "points_count", None)
                or getattr(info, "vectors_count", 0)
                or 0
            )
            if points_count >= min_points:
                return points_count
    except Exception as exc:
        logger.debug(
            "Could not verify collection %s points count: %s", collection_name, exc
        )

    return index_catalog_datafields(
        catalog=catalog,
        collection_name=collection_name,
        client=client,
        model=model,
    )


def search_vector_datafields(
    query: str,
    top_k: int = 50,
    filter_regular: bool = False,
    collection_name: str = "wq_datafields",
    client: QdrantClient | None = None,
    model: SentenceTransformer | None = None,
) -> list[dict[str, Any]]:
    """Search vector store for catalog datafields matching semantic query.

    Args:
        query: Natural language semantic query string.
        top_k: Maximum number of results to return.
        filter_regular: Whether to exclude news and event shock datafields (is_event == True).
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
    if collection_name == "wq_datafields":
        _ensure_default_collection(collection_name, client, model)

    query_vector = model.encode(query, show_progress_bar=False).tolist()
    scored_points = _query_points(
        client, collection_name, query_vector, top_k, filter_regular
    )
    return [
        _scored_point_to_result(pt)
        for pt in scored_points
        if not (
            filter_regular
            and (getattr(pt, "payload", {}) or {}).get("is_event") is not False
        )
    ]


def _ensure_default_collection(
    collection_name: str, client: QdrantClient, model: SentenceTransformer
) -> None:
    if os.environ.get("VECTOR_STORE_PATH") == ":memory:":
        from brain_research.domain.alpha import default_catalog

        ensure_catalog_indexed(
            catalog=default_catalog(),
            collection_name=collection_name,
            client=client,
            model=model,
            min_points=1,
        )
    else:
        ensure_catalog_indexed(
            collection_name=collection_name,
            client=client,
            model=model,
            min_points=4000,
        )


def _query_points(
    client: QdrantClient,
    collection_name: str,
    query_vector: list[float],
    top_k: int,
    filter_regular: bool,
) -> Any:
    """Run the nearest-neighbour query, retrying without the payload filter on failure."""
    kwargs: dict[str, Any] = {"limit": top_k}
    if filter_regular:
        kwargs["query_filter"] = Filter(
            must=[FieldCondition(key="is_event", match=MatchValue(value=False))]
        )
    if hasattr(client, "query_points"):
        try:
            return client.query_points(
                collection_name=collection_name, query=query_vector, **kwargs
            ).points
        except Exception:
            return client.query_points(
                collection_name=collection_name, query=query_vector, limit=top_k
            ).points
    search_fn = getattr(client, "search")
    try:
        return search_fn(
            collection_name=collection_name, query_vector=query_vector, **kwargs
        )
    except Exception:
        return search_fn(
            collection_name=collection_name, query_vector=query_vector, limit=top_k
        )


def _scored_point_to_result(pt: Any) -> dict[str, Any]:
    p_dict = getattr(pt, "payload", {}) or {}
    return {
        "id": pt.id,
        "score": float(pt.score),
        "payload": p_dict,
        "name": p_dict.get("name") or p_dict.get("field_name") or "",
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


def batch_search_field_descriptions(
    descriptions: Sequence[str],
    top_k: int = 1,
    filter_regular: bool = True,
    collection_name: str = "wq_datafields",
    client: QdrantClient | None = None,
    model: SentenceTransformer | None = None,
) -> list[str]:
    """Retrieve top-scoring unique catalog datafields matching each description.

    Performs vector similarity search independently for each target description,
    returning a deduplicated list of elite fields with noise events filtered out.

    Args:
        descriptions: List of targeted English variable descriptions.
        top_k: Maximum number of candidate fields to pick per description (default: 1).
        filter_regular: Whether to exclude news and event shock datafields.
        collection_name: Qdrant collection name.
        client: Optional QdrantClient instance.
        model: Optional SentenceTransformer model instance.

    Returns:
        List of distinct field names matching the requested descriptions.
    """
    if not descriptions:
        return []

    clean_descriptions = [d.strip() for d in descriptions if d and d.strip()]
    if not clean_descriptions:
        return []

    if client is None:
        client = get_vector_store_client()
    if model is None:
        model = get_embedding_model()

    selected_fields: list[str] = []
    seen: set[str] = set()

    for desc in clean_descriptions:
        results = search_vector_datafields(
            query=desc,
            top_k=max(top_k * 3, 5),
            filter_regular=filter_regular,
            collection_name=collection_name,
            client=client,
            model=model,
        )
        picked_for_desc = 0
        for item in results:
            fname = item.get("name")
            if not fname:
                continue
            if filter_regular and item.get("is_event") is not False:
                continue
            if fname not in seen:
                seen.add(fname)
                selected_fields.append(fname)
                picked_for_desc += 1
                if picked_for_desc >= top_k:
                    break

    return selected_fields
