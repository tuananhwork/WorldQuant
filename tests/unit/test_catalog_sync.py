"""Unit tests for rich catalog synchronization, delta checking, and local-first caching."""

from __future__ import annotations

from pathlib import Path

import httpx
from pydantic import SecretStr

from brain_research.adapters.catalog_sync import (
    _map_recommended_operators,
    check_catalog_delta,
    sync_rich_catalog,
)
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.alpha import BrainCatalog, CatalogField, CatalogOperator


def _mock_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        wqb_adapter_mode="direct_api",
        wqb_browser_automation_enabled=True,
        wqb_cookie_string=SecretStr("token=mock_session"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )


def test_map_recommended_operators():
    # Matrix / analyst
    ops_analyst = _map_recommended_operators("matrix", "Analyst")
    assert "group_neutralize" in ops_analyst
    assert "group_rank" in ops_analyst

    # Matrix / fundamental
    ops_fnd = _map_recommended_operators("matrix", "Fundamental")
    assert "divide" in ops_fnd

    # Group
    ops_group = _map_recommended_operators("group", "Classification")
    assert ops_group == ["group_rank", "group_neutralize"]

    # Fallback
    ops_def = _map_recommended_operators("unknown", "unknown")
    assert "group_rank" in ops_def


def test_check_catalog_delta_up_to_date(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot = BrainCatalog(
        catalog_version="test-v1",
        fields=[
            CatalogField(name="close", category="price", description="Closing price"),
            CatalogField(name="volume", category="volume", description="Volume"),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(snapshot.model_dump_json(), encoding="utf-8")

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=[{"id": "close"}, {"id": "volume"}])
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    delta = check_catalog_delta(settings, http_client=client)

    assert delta.status == "UP_TO_DATE"
    assert delta.local_count == 2
    assert delta.live_count == 2
    assert delta.new_fields == []
    assert delta.removed_fields == []


def test_check_catalog_delta_detects_new_fields(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot = BrainCatalog(
        catalog_version="test-v1",
        fields=[CatalogField(name="close", category="price", description="Closing price")],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(snapshot.model_dump_json(), encoding="utf-8")

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=[{"id": "close"}, {"id": "sales"}, {"id": "assets"}])
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    delta = check_catalog_delta(settings, http_client=client)

    assert delta.status == "NEW_FIELDS_AVAILABLE"
    assert delta.local_count == 1
    assert delta.live_count == 3
    assert set(delta.new_fields) == {"sales", "assets"}
    assert delta.removed_fields == []


def test_sync_rich_catalog_pagination_and_backoff(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    call_counts = {"page1": 0}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200,
                json=[
                    {"name": "rank", "minArgs": 1, "maxArgs": 1},
                    {"name": "group_rank", "minArgs": 2, "maxArgs": 2},
                ],
            )
        if request.url.path.endswith("/data-fields"):
            params = dict(request.url.params)
            offset = int(params.get("offset", 0))

            # Simulate 429 on first attempt of offset 0
            if offset == 0 and call_counts["page1"] == 0:
                call_counts["page1"] += 1
                return httpx.Response(429, json={"message": "rate limit"})

            if offset == 0:
                return httpx.Response(
                    200,
                    json={
                        "count": 3,
                        "results": [
                            {
                                "id": "accrued_liabilities",
                                "description": "Accrued liabilities",
                                "category": {"id": "fundamental", "name": "Fundamental"},
                                "type": "MATRIX",
                            },
                            {
                                "id": "analyst_target",
                                "description": "Target price",
                                "category": {"id": "analyst", "name": "Analyst"},
                                "type": "MATRIX",
                            },
                        ],
                    },
                )
            if offset == 2:
                return httpx.Response(
                    200,
                    json={
                        "count": 3,
                        "results": [
                            {
                                "id": "market_cap",
                                "description": "Market capitalization",
                                "category": {"id": "price", "name": "Price Volume"},
                                "type": "MATRIX",
                            }
                        ],
                    },
                )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    progress_calls = []

    def on_progress(loaded: int, total: int, page: int) -> None:
        progress_calls.append((loaded, total, page))

    catalog = sync_rich_catalog(
        settings,
        http_client=client,
        delay_seconds=0.0,
        progress_callback=on_progress,
    )

    assert len(catalog.fields) == 3
    assert len(catalog.operators) == 2
    fnd_field = next(f for f in catalog.fields if f.name == "accrued_liabilities")
    assert fnd_field.category == "Fundamental"
    assert fnd_field.description == "Accrued liabilities"
    assert fnd_field.data_type == "matrix"

    analyst_field = next(f for f in catalog.fields if f.name == "analyst_target")
    assert analyst_field.category == "Analyst"
    assert "group_neutralize" in analyst_field.recommended_operators

    # Verify atomic write
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    assert cache_path.is_file()
    saved = BrainCatalog.model_validate_json(cache_path.read_text(encoding="utf-8"))
    assert len(saved.fields) == 3


def test_direct_api_prefers_local_rich_catalog(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot = BrainCatalog(
        catalog_version="live-rich-cached",
        fields=[
            CatalogField(
                name="sales",
                category="Fundamental",
                description="Total company sales revenue",
                data_type="matrix",
                recommended_operators=["group_rank"],
            ),
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(snapshot.model_dump_json(), encoding="utf-8")

    api_called = False

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_called
        api_called = True
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    # Must load from cache without calling API
    cat = adapter.read_catalog()
    assert api_called is False
    assert cat.catalog_version == "live-rich-cached"
    assert len(cat.fields) == 1
    assert cat.fields[0].category == "Fundamental"
    assert cat.fields[0].description == "Total company sales revenue"


def test_direct_api_enriches_bare_fields_when_no_rich_cache(tmp_path: Path):
    settings = _mock_settings(tmp_path)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operators"):
            return httpx.Response(200, json=[{"name": "rank", "minArgs": 1, "maxArgs": 1}])
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=["close", "unknown_future_field"])
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    cat = adapter.read_catalog()
    assert len(cat.fields) == 2

    # 'close' is in BRAIN_FIELDS_CATALOG -> enriched!
    close_f = next(f for f in cat.fields if f.name == "close")
    assert close_f.category != "unknown"
    assert close_f.description != ""
    assert close_f.data_type == "matrix"

    # 'unknown_future_field' not in baseline -> remains unknown safely
    unk_f = next(f for f in cat.fields if f.name == "unknown_future_field")
    assert unk_f.category == "unknown"
    assert unk_f.description == ""

def test_check_catalog_delta_detects_new_operators(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot = BrainCatalog(
        catalog_version="test-v1",
        fields=[CatalogField(name="close", category="price", description="Closing price")],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(snapshot.model_dump_json(), encoding="utf-8")

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=[{"id": "close"}])
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200,
                json=[
                    {"name": "rank", "definition": "rank(x)"},
                    {"name": "densify", "definition": "densify(x)"},
                ],
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    delta = check_catalog_delta(settings, http_client=client, check_operators=True)

    assert delta.status == "NEW_OPERATORS_AVAILABLE"
    assert delta.local_count == 1
    assert delta.live_count == 1
    assert delta.new_fields == []
    assert delta.new_operators == ["densify"]
