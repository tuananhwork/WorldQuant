import json
import os

from brain_research.adapters.vector_store import (
    _load_default_catalog,
)
from brain_research.domain.alpha import default_catalog, resolve_active_catalog


def test_resolve_active_catalog_loads_full_snapshot_fields():
    snapshot_path = "data/catalog_snapshot.json"
    if not os.path.exists(snapshot_path):
        snapshot_path = "data/fields/catalog_snapshot.json"
    assert os.path.exists(snapshot_path), "catalog_snapshot.json must exist"

    with open(snapshot_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        expected_count = (
            len(data.get("fields", [])) if isinstance(data, dict) else len(data)
        )

    cat = resolve_active_catalog()
    assert len(cat.fields) == expected_count
    assert len(cat.fields) == 4367


def test_vector_store_load_default_catalog_returns_full_fields():
    raw_fields = _load_default_catalog()
    assert len(raw_fields) == 4367


def test_default_catalog_preserves_seed_for_unit_tests():
    cat = default_catalog()
    assert len(cat.fields) >= 100
