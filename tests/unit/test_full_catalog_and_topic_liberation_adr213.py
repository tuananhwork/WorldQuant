"""TDD Test Suite for ADR-213: Complete Purge of FactorTheme & Full 4,367 Catalog Liberation."""

from __future__ import annotations

from brain_research.domain.alpha import resolve_active_catalog
from brain_research.domain.catalog_data import get_catalog_subset


def test_in_memory_vector_store_indexes_full_4367_catalog() -> None:
    """Verify that in-memory Qdrant fallback indexes full 4367-field catalog, not 101 seed fields."""
    from unittest.mock import MagicMock

    import numpy as np
    from qdrant_client import QdrantClient

    import brain_research.adapters.vector_store as vs

    mem_client = QdrantClient(location=":memory:")
    cat = resolve_active_catalog()
    mock_model = MagicMock()
    mock_model.encode.side_effect = lambda texts, **kwargs: np.zeros(
        (len(texts), 384), dtype=np.float32
    )

    indexed_count = vs.ensure_catalog_indexed(
        catalog=cat,
        collection_name="wq_datafields",
        client=mem_client,
        model=mock_model,
        min_points=1,
    )
    assert indexed_count >= 4000, (
        f"Expected >= 4000 indexed points, got {indexed_count}"
    )


def test_get_catalog_subset_reads_from_full_active_catalog() -> None:
    """Verify get_catalog_subset accesses the full 4,367 fields from resolve_active_catalog."""
    active_cat = resolve_active_catalog()
    full_field_names = set(active_cat.field_names)
    assert len(full_field_names) >= 4000

    # Query for fields with specific prefix or term outside 101 seed fields
    subset = get_catalog_subset(limit=200)
    assert len(subset) == 200
    # Subset must contain valid field names from the full catalog
    assert all(f in full_field_names for f in subset)
