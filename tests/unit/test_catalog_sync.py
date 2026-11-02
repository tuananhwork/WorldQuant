"""Unit tests for rich catalog synchronization, delta checking, and local-first caching."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from pydantic import SecretStr

from brain_research.adapters.catalog_sync import (
    _map_recommended_operators,
    _rate_limit_delay,
    check_catalog_delta,
    sync_rich_catalog,
)
from brain_research.adapters.direct_api import BrainDirectApiAdapter
from brain_research.config import Settings
from brain_research.domain.alpha_default_catalog import (
    BrainCatalog,
    CatalogField,
    CatalogOperator,
)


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
    # Coarse metadata must not create operator preferences.
    assert _map_recommended_operators("matrix", "Analyst") == []
    assert _map_recommended_operators("matrix", "Fundamental") == []
    assert _map_recommended_operators("group", "Classification") == []
    assert _map_recommended_operators("unknown", "unknown") == []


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
        fields=[
            CatalogField(name="close", category="price", description="Closing price")
        ],
        operators=[CatalogOperator(name="rank", min_args=1, max_args=1)],
    )
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(snapshot.model_dump_json(), encoding="utf-8")

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(
                200, json=[{"id": "close"}, {"id": "sales"}, {"id": "assets"}]
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    delta = check_catalog_delta(settings, http_client=client)

    assert delta.status == "NEW_FIELDS_AVAILABLE"
    assert delta.local_count == 1
    assert delta.live_count == 3
    assert set(delta.new_fields) == {"sales", "assets"}
    assert delta.removed_fields == []


def test_sync_rich_catalog_pagination_and_backoff(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(
        "brain_research.adapters.catalog_sync.time.sleep", lambda _: None
    )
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
                                "category": {
                                    "id": "fundamental",
                                    "name": "Fundamental",
                                },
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
    assert analyst_field.recommended_operators == []

    # Verify atomic write
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    assert cache_path.is_file()
    saved = BrainCatalog.model_validate_json(cache_path.read_text(encoding="utf-8"))
    assert len(saved.fields) == 3


def test_sync_rich_catalog_honors_retry_after_header(tmp_path: Path, monkeypatch):
    settings = _mock_settings(tmp_path)
    sleeps: list[float] = []
    monkeypatch.setattr(
        "brain_research.adapters.catalog_sync.time.sleep", sleeps.append
    )
    field_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal field_calls
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200, json=[{"name": "rank", "minArgs": 1, "maxArgs": 1}]
            )
        if request.url.path.endswith("/data-fields"):
            field_calls += 1
            if field_calls == 1:
                return httpx.Response(
                    429, headers={"Retry-After": "7"}, json={"message": "rate limit"}
                )
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "results": [
                        {
                            "id": "close",
                            "description": "Adjusted closing price",
                            "category": {"name": "Price Volume"},
                            "dataset": {"id": "price-volume", "name": "Price Volume"},
                            "type": "MATRIX",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    sync_rich_catalog(settings, http_client=client, delay_seconds=0.0)

    assert sleeps == [7.0]


def test_rate_limit_delay_adds_boundary_margin_for_one_second_limit():
    response = httpx.Response(429, headers={"Retry-After": "1"})

    assert _rate_limit_delay(response, 5.0) == 1.1


def test_rate_limit_delay_uses_the_largest_server_reset():
    response = httpx.Response(
        429,
        headers={"Retry-After": "1", "ratelimit-reset": "30"},
    )

    assert _rate_limit_delay(response, 5.0) == 30.0


def test_sync_rich_catalog_classifies_event_like_news_fields(tmp_path: Path):
    settings = _mock_settings(tmp_path)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200,
                json=[{"name": "rank", "minArgs": 1, "maxArgs": 1}],
            )
        if request.url.path.endswith("/data-fields"):
            return httpx.Response(
                200,
                json={
                    "count": 3,
                    "results": [
                        {
                            "id": "event_sentiment_score",
                            "description": "Sentiment score for a news event",
                            "category": {"name": "News"},
                            "dataset": {
                                "id": "ravenpack",
                                "name": "Ravenpack News Data",
                            },
                            "type": "VECTOR",
                        },
                        {
                            "id": "mean_composite_sentiment_score",
                            "description": "Average composite sentiment for news stories",
                            "category": {"name": "News"},
                            "dataset": {
                                "id": "ravenpack",
                                "name": "Ravenpack News Data",
                            },
                            "type": "MATRIX",
                        },
                        {
                            "id": "systematic_risk_last_360_days",
                            "description": "Systematic risk estimate",
                            "category": {"name": "Model"},
                            "dataset": {
                                "id": "systematic-risk",
                                "name": "Systematic Risk Metrics",
                            },
                            "type": "MATRIX",
                        },
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    catalog = sync_rich_catalog(settings, http_client=client, delay_seconds=0.0)

    event_field = next(f for f in catalog.fields if f.name == "event_sentiment_score")
    news_matrix = next(
        f for f in catalog.fields if f.name == "mean_composite_sentiment_score"
    )
    risk_field = next(
        f for f in catalog.fields if f.name == "systematic_risk_last_360_days"
    )
    assert event_field.is_event is True
    # News MATRIX data is a regular cross-section (simulated live); only VECTOR is event-like.
    assert news_matrix.is_event is False
    assert risk_field.is_event is False
    assert event_field.metadata_status == "authoritative"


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
                metadata_status="authoritative",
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


def test_direct_api_accepts_legacy_rich_catalog_without_metadata_status(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    field = CatalogField(
        name="sales",
        category="Fundamental",
        description="Total company sales revenue",
        data_type="matrix",
    ).model_dump()
    field.pop("metadata_status")
    operator = CatalogOperator(
        name="rank",
        min_args=1,
        max_args=1,
        category="Cross Sectional",
        description="Ranks values cross-sectionally.",
    ).model_dump()
    snapshot = {
        "catalog_version": "live-rich-legacy",
        "fields": [field],
        "operators": [operator],
        "settings": {"language": "FASTEXPR"},
    }
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(snapshot), encoding="utf-8")

    api_called = False

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_called
        api_called = True
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    adapter = BrainDirectApiAdapter(settings, http_client=client)

    catalog = adapter.read_catalog()

    assert api_called is False
    assert catalog.catalog_version == "live-rich-legacy"
    assert catalog.fields[0].metadata_status == "authoritative"


def test_direct_api_refreshes_weak_cache_from_rich_catalog(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    weak_snapshot = BrainCatalog(
        catalog_version="live-api-summary",
        fields=[
            CatalogField(
                name="close",
                category="Price Volume",
                description="Adjusted closing price",
                data_type="matrix",
            ),
        ],
        operators=[
            CatalogOperator(
                name="rank", min_args=1, max_args=1, category="Cross Sectional"
            )
        ],
    )
    cache_path = settings.artifact_root / "catalog_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(weak_snapshot.model_dump_json(), encoding="utf-8")
    requested_paths: list[str] = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        requested_paths.append(request.url.path)
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200, json=[{"name": "rank", "minArgs": 1, "maxArgs": 1}]
            )
        if request.url.path.endswith("/data-fields"):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "results": [
                        {
                            "id": "close",
                            "description": "Adjusted closing price",
                            "category": {"name": "Price Volume"},
                            "dataset": {"id": "price-volume", "name": "Price Volume"},
                            "type": "MATRIX",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    catalog = BrainDirectApiAdapter(settings, http_client=client).read_catalog()

    assert "/data-fields" in requested_paths
    assert catalog.catalog_version.startswith("live-rich-")
    assert catalog.fields[0].metadata_status == "authoritative"


def test_direct_api_enriches_bare_fields_when_no_rich_cache(tmp_path: Path):
    settings = _mock_settings(tmp_path)

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operators"):
            return httpx.Response(
                200, json=[{"name": "rank", "minArgs": 1, "maxArgs": 1}]
            )
        if request.url.path.endswith("/data-fields"):
            return httpx.Response(
                200,
                json={
                    "count": 2,
                    "results": [
                        {
                            "id": "close",
                            "description": "Adjusted closing price",
                            "category": {"name": "Price Volume"},
                            "dataset": {"id": "price-volume", "name": "Price Volume"},
                            "type": "MATRIX",
                        },
                        {
                            "id": "unknown_future_field",
                            "description": "Future field",
                            "category": {"name": "Fundamental"},
                            "dataset": {"id": "future", "name": "Future Dataset"},
                            "type": "MATRIX",
                        },
                    ],
                },
            )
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

    # 'unknown_future_field' not in baseline -> enriched via heuristic inference (zero 'unknown')
    unk_f = next(f for f in cat.fields if f.name == "unknown_future_field")
    assert unk_f.category != "unknown"
    assert bool(unk_f.description)


def test_check_catalog_delta_detects_new_operators(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot = BrainCatalog(
        catalog_version="test-v1",
        fields=[
            CatalogField(name="close", category="price", description="Closing price")
        ],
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
