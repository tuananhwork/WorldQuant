"""Unit tests for WorldQuant BRAIN operators catalog fetching, caching, and snapshot management."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr

from brain_research.adapters.catalog_sync import (
    load_operators_snapshot,
    save_operators_snapshot,
    sync_operators,
    sync_rich_catalog,
)
from brain_research.adapters.direct_api import _operator_specs, _parse_signature_arity
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserContractError,
)
from brain_research.config import Settings
from brain_research.domain.alpha import ExpressionCompiler, OperatorsSnapshot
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
        wqb_cookie_string=SecretStr("token=mock_session_secret"),
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )


def _generate_66_raw_operators() -> list[dict[str, Any]]:
    """Generate 66 realistic operators corresponding to the verified probe endpoint."""
    specs = [
        # Time Series (22)
        ("ts_rank", "Time Series", "ts_rank(x, d)", "Rolling time series rank"),
        ("ts_mean", "Time Series", "ts_mean(x, d)", "Rolling average"),
        ("ts_sum", "Time Series", "ts_sum(x, d)", "Rolling sum"),
        ("ts_std_dev", "Time Series", "ts_std_dev(x, d)", "Rolling standard deviation"),
        ("ts_delta", "Time Series", "ts_delta(x, d)", "Lagged difference"),
        ("ts_delay", "Time Series", "ts_delay(x, d)", "Lagged value"),
        ("ts_min", "Time Series", "ts_min(x, d)", "Rolling minimum"),
        ("ts_max", "Time Series", "ts_max(x, d)", "Rolling maximum"),
        ("ts_argmin", "Time Series", "ts_argmin(x, d)", "Day of minimum value"),
        ("ts_argmax", "Time Series", "ts_argmax(x, d)", "Day of maximum value"),
        (
            "ts_decay_linear",
            "Time Series",
            "ts_decay_linear(x, d, dense=false)",
            "Linear decay",
        ),
        (
            "ts_decay_exp_window",
            "Time Series",
            "ts_decay_exp_window(x, d, factor=2)",
            "Exponential decay",
        ),
        ("ts_corr", "Time Series", "ts_corr(x, y, d)", "Correlation over window"),
        (
            "ts_covariance",
            "Time Series",
            "ts_covariance(x, y, d)",
            "Covariance over window",
        ),
        ("ts_product", "Time Series", "ts_product(x, d)", "Rolling product"),
        ("ts_zscore", "Time Series", "ts_zscore(x, d)", "Rolling z-score"),
        ("ts_kurtosis", "Time Series", "ts_kurtosis(x, d)", "Rolling kurtosis"),
        ("ts_skewness", "Time Series", "ts_skewness(x, d)", "Rolling skewness"),
        ("ts_av_diff", "Time Series", "ts_av_diff(x, d)", "Average difference"),
        ("ts_step", "Time Series", "ts_step(d)", "Time step series"),
        ("ts_theilsen", "Time Series", "ts_theilsen(x, y, d)", "Theil-Sen regression"),
        (
            "ts_regression",
            "Time Series",
            "ts_regression(y, x, d, lag=0)",
            "Linear regression",
        ),
        # Cross Sectional (9)
        ("rank", "Cross Sectional", "rank(x)", "Cross-sectional rank"),
        (
            "scale",
            "Cross Sectional",
            "scale(x, scale_factor=1.0)",
            "Cross-sectional scale",
        ),
        ("zscore", "Cross Sectional", "zscore(x)", "Cross-sectional z-score"),
        ("quantile", "Cross Sectional", "quantile(x, buckets=10)", "Quantile bucket"),
        ("normalize", "Cross Sectional", "normalize(x)", "Normalize mean to zero"),
        (
            "winsorize",
            "Cross Sectional",
            "winsorize(x, std_dev_limit=3)",
            "Winsorize outliers",
        ),
        (
            "truncate",
            "Cross Sectional",
            "truncate(x, max_percent=0.05)",
            "Truncate extreme weights",
        ),
        ("top", "Cross Sectional", "top(x, n)", "Top n values"),
        ("bottom", "Cross Sectional", "bottom(x, n)", "Bottom n values"),
        # Group (10)
        ("group_rank", "Group", "group_rank(x, group)", "Rank within group"),
        (
            "group_neutralize",
            "Group",
            "group_neutralize(x, group)",
            "Neutralize by group",
        ),
        ("group_mean", "Group", "group_mean(x, group)", "Mean within group"),
        ("group_median", "Group", "group_median(x, group)", "Median within group"),
        ("group_std_dev", "Group", "group_std_dev(x, group)", "Std dev within group"),
        ("group_zscore", "Group", "group_zscore(x, group)", "Z-score within group"),
        ("group_scale", "Group", "group_scale(x, group)", "Scale within group"),
        ("group_sum", "Group", "group_sum(x, group)", "Sum within group"),
        ("group_max", "Group", "group_max(x, group)", "Max within group"),
        ("group_min", "Group", "group_min(x, group)", "Min within group"),
        # Arithmetic (17)
        ("add", "Arithmetic", "add(x, y)", "Addition"),
        ("subtract", "Arithmetic", "subtract(x, y)", "Subtraction"),
        ("multiply", "Arithmetic", "multiply(x, y)", "Multiplication"),
        ("divide", "Arithmetic", "divide(x, y)", "Division"),
        ("abs", "Arithmetic", "abs(x)", "Absolute value"),
        ("log", "Arithmetic", "log(x)", "Natural log"),
        ("sign", "Arithmetic", "sign(x)", "Sign indicator"),
        ("signed_power", "Arithmetic", "signed_power(x, y)", "Signed power"),
        ("power", "Arithmetic", "power(x, y)", "Power"),
        ("exp", "Arithmetic", "exp(x)", "Exponential"),
        ("sqrt", "Arithmetic", "sqrt(x)", "Square root"),
        ("max", "Arithmetic", "max(x, y)", "Element-wise max"),
        ("min", "Arithmetic", "min(x, y)", "Element-wise min"),
        ("floor", "Arithmetic", "floor(x)", "Floor value"),
        ("ceiling", "Arithmetic", "ceiling(x)", "Ceiling value"),
        ("round", "Arithmetic", "round(x)", "Round value"),
        ("clip", "Arithmetic", "clip(x, low, high)", "Clip bounds"),
        # Logical (5)
        ("if_else", "Logical", "if_else(cond, x, y)", "Conditional selector"),
        ("is_nan", "Logical", "is_nan(x)", "NaN check"),
        ("is_finite", "Logical", "is_finite(x)", "Finite check"),
        ("equal", "Logical", "equal(x, y)", "Equality check"),
        ("greater", "Logical", "greater(x, y)", "Greater than check"),
        # Vector (2)
        ("vector_neut", "Vector", "vector_neut(x, y)", "Vector neutralization"),
        ("purify", "Vector", "purify(x)", "Vector purification"),
        # Transformational (1)
        ("densify", "Transformational", "densify(x)", "Densify sparse vector"),
    ]
    assert len(specs) == 66

    return [
        {
            "name": name,
            "category": category,
            "scope": ["REGULAR"],
            "definition": definition,
            "description": desc,
            "documentation": f"https://api.worldquantbrain.com/doc/{name}",
            "level": "ALL",
        }
        for name, category, definition, desc in specs
    ]


def test_parse_signature_arity_conservative():
    # Strict matching
    assert _parse_signature_arity("ts_rank", "ts_rank(x, d)") == (2, 2)
    assert _parse_signature_arity("rank", "rank(x)") == (1, 1)
    assert _parse_signature_arity(
        "ts_decay_linear", "ts_decay_linear(x, d, dense=false)"
    ) == (2, 3)
    assert _parse_signature_arity("clip", "clip(x, low, high)") == (3, 3)
    assert _parse_signature_arity(
        "ts_regression", "ts_regression(y, x, d, lag=0, rettype=0)"
    ) == (3, 5)

    # Empty args
    assert _parse_signature_arity("op_zero", "op_zero()") == (0, 0)

    # Unknown / non-signature
    assert _parse_signature_arity("abs", "abs value of x") is None
    assert _parse_signature_arity("rank", "") is None
    assert _parse_signature_arity("rank", None) is None
    # Signature name mismatch
    assert _parse_signature_arity("rank", "other(x)") is None


def test_parse_66_operators_preserves_all_records_and_metadata():
    raw_66 = _generate_66_raw_operators()
    parsed = _operator_specs(raw_66)

    assert len(parsed) == 66
    names = {op.name for op in parsed}
    assert len(names) == 66
    assert "ts_rank" in names
    assert "densify" in names
    assert "vector_neut" in names

    categories = {op.category for op in parsed}
    expected_cats = {
        "Arithmetic",
        "Logical",
        "Time Series",
        "Cross Sectional",
        "Vector",
        "Transformational",
        "Group",
    }
    assert categories == expected_cats

    for op in parsed:
        assert op.scope == ["REGULAR"]
        assert op.level == "ALL"
        assert op.definition is not None
        assert op.description is not None
        assert op.documentation is not None
        assert 0 <= op.min_args <= op.max_args <= 16

    # Verify conservative arity
    ts_rank = next(op for op in parsed if op.name == "ts_rank")
    assert ts_rank.min_args == 2
    assert ts_rank.max_args == 2

    ts_decay = next(op for op in parsed if op.name == "ts_decay_linear")
    assert ts_decay.min_args == 2
    assert ts_decay.max_args == 3

    rank = next(op for op in parsed if op.name == "rank")
    assert rank.min_args == 1
    assert rank.max_args == 1


def test_parse_operator_unknown_definition_sets_safe_bounds():
    raw = {
        "name": "experimental_op",
        "category": "Time Series",
        "scope": ["REGULAR"],
        "definition": "Calculates experimental factor without formal signature",
        "description": "Experimental",
        "documentation": None,
        "level": "ALL",
    }
    specs = _operator_specs(raw)
    assert len(specs) == 1
    op = specs[0]
    assert op.name == "experimental_op"
    # Fallback to permissive bounds [0, 16], NOT breaking contract
    assert op.min_args == 0
    assert op.max_args == 16
    assert op.category == "Time Series"


def test_sync_operators_local_first_cache_hit(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    raw_66 = _generate_66_raw_operators()
    operators = _operator_specs(raw_66)

    # Pre-populate snapshot
    save_operators_snapshot(settings, operators)

    api_called = False

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_called
        api_called = True
        return httpx.Response(500)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    loaded = sync_operators(settings, http_client=client)

    assert api_called is False
    assert len(loaded) == 66
    assert loaded[0].name == operators[0].name


def test_sync_operators_expired_cache_triggers_refetch(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot_path = settings.artifact_root / "operators_snapshot.json"
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)

    # Write expired snapshot (10 days old)
    old_time = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    old_snapshot = OperatorsSnapshot(
        source="worldquant_brain_api",
        endpoint="/operators",
        fetched_at=old_time,
        record_count=1,
        sha256="oldhash",
        operators=[CatalogOperator(name="old_op", min_args=1, max_args=1)],
    )
    snapshot_path.write_text(old_snapshot.model_dump_json(), encoding="utf-8")

    raw_66 = _generate_66_raw_operators()
    api_calls = 0

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_calls
        api_calls += 1
        if request.url.path.endswith("/operators"):
            return httpx.Response(200, json=raw_66)
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    loaded = sync_operators(settings, http_client=client, ttl_seconds=7 * 86400)

    assert api_calls == 1
    assert len(loaded) == 66

    # Verify snapshot on disk was updated
    updated = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert updated["record_count"] == 66
    assert updated["sha256"] != "oldhash"


def test_sync_operators_force_refresh_bypasses_cache(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    raw_66 = _generate_66_raw_operators()
    save_operators_snapshot(settings, _operator_specs(raw_66[:5]))

    api_called = False

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal api_called
        api_called = True
        return httpx.Response(200, json=raw_66)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    loaded = sync_operators(settings, http_client=client, force_refresh=True)

    assert api_called is True
    assert len(loaded) == 66


def test_sync_operators_malformed_cache_recovers_gracefully(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    snapshot_path = settings.artifact_root / "operators_snapshot.json"
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    snapshot_path.write_text("{corrupted_json_content...", encoding="utf-8")

    raw_66 = _generate_66_raw_operators()

    def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=raw_66)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    loaded = sync_operators(settings, http_client=client)

    assert len(loaded) == 66
    # Valid snapshot restored
    assert load_operators_snapshot(settings) is not None


def test_sync_operators_auth_and_contract_errors(tmp_path: Path):
    settings = Settings(
        _env_file=None,
        wqb_adapter_mode="direct_api",
        wqb_email=None,
        wqb_password=None,
        emergency_stop_path=tmp_path / "stop",
        pause_path=tmp_path / "pause",
        artifact_root=tmp_path / "artifacts",
    )

    # 401 raises BrowserAuthenticationRequiredError
    client_401 = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(401))
    )
    with pytest.raises(BrowserAuthenticationRequiredError):
        sync_operators(settings, http_client=client_401)

    # 500 raises BrowserContractError
    client_500 = httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(500))
    )
    with pytest.raises(BrowserContractError):
        sync_operators(settings, http_client=client_500)


def test_no_secrets_in_operators_snapshot(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    raw_66 = _generate_66_raw_operators()
    operators = _operator_specs(raw_66)

    snapshot_path = save_operators_snapshot(settings, operators)
    content = snapshot_path.read_text(encoding="utf-8")

    assert "mock_session_secret" not in content
    assert "token" not in content.lower() or "token=" not in content
    assert "password" not in content.lower()
    assert "cookie" not in content.lower()


def test_backward_compatibility_catalog_operator_and_compiler():
    # 1. Legacy instantiation with only name, min_args, max_args
    legacy_op = CatalogOperator(name="rank", min_args=1, max_args=1)
    assert legacy_op.category is None
    assert legacy_op.scope == []
    assert legacy_op.definition is None

    # 2. Modern instantiation with rich metadata
    modern_op = CatalogOperator(
        name="ts_rank",
        min_args=2,
        max_args=2,
        category="Time Series",
        scope=["REGULAR"],
        definition="ts_rank(x, d)",
        description="Time series rank",
        documentation="https://example.com/doc",
        level="ALL",
    )
    assert modern_op.category == "Time Series"
    assert modern_op.scope == ["REGULAR"]

    # 3. Validation inside ExpressionCompiler works seamlessly
    catalog = BrainCatalog(
        catalog_version="test-rich-v1",
        fields=[
            CatalogField(name="close", category="price", description="Closing price"),
        ],
        operators=[legacy_op, modern_op],
    )
    compiler = ExpressionCompiler(catalog)
    res = compiler.validate("ts_rank(close, 10)")
    assert res.valid is True
    assert res.referenced_operators == ["ts_rank"]
    assert res.referenced_fields == ["close"]


def test_sync_rich_catalog_uses_cached_operators_without_api_call(tmp_path: Path):
    settings = _mock_settings(tmp_path)
    raw_66 = _generate_66_raw_operators()
    operators = _operator_specs(raw_66)

    # Pre-cache operators
    save_operators_snapshot(settings, operators)

    operators_api_called = False

    def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal operators_api_called
        if request.url.path.endswith("/operators"):
            operators_api_called = True
            return httpx.Response(500)
        if request.url.path.endswith("/data-fields"):
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "results": [
                        {
                            "id": "close",
                            "description": "Close price",
                            "category": {"id": "price", "name": "Price"},
                            "type": "MATRIX",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    cat = sync_rich_catalog(settings, http_client=client, delay_seconds=0.0)

    # Zero requests to /operators because local snapshot was valid
    assert operators_api_called is False
    assert len(cat.operators) == 66
    assert len(cat.fields) == 1


def test_main_cli_catalog_sync_operators_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    import argparse

    from brain_research.cli import catalog_commands as main

    settings = _mock_settings(tmp_path)
    monkeypatch.setattr(main, "load_settings", lambda: settings)

    raw_66 = _generate_66_raw_operators()

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/operators"):
            return httpx.Response(200, json=raw_66)
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: client)

    args = argparse.Namespace(operators_only=True, delay=0.6, force_operators=False)
    exit_code = main._catalog_sync(args)

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "operators_count" in captured.out
    assert "66" in captured.out

    # Verify snapshot on disk
    snapshot_path = settings.artifact_root / "operators_snapshot.json"
    assert snapshot_path.is_file()


def test_main_cli_catalog_check_with_operators(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    import argparse

    from brain_research.cli import catalog_commands as main

    settings = _mock_settings(tmp_path)
    monkeypatch.setattr(main, "load_settings", lambda: settings)

    raw_66 = _generate_66_raw_operators()
    save_operators_snapshot(settings, _operator_specs(raw_66))

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/data-fields/summary"):
            return httpx.Response(200, json=[])
        if request.url.path.endswith("/operators"):
            return httpx.Response(200, json=raw_66)
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(mock_handler))
    monkeypatch.setattr(httpx, "Client", lambda *args, **kwargs: client)

    args = argparse.Namespace(check_operators=True)
    exit_code = main._catalog_check(args)

    assert exit_code == 0
    captured = capsys.readouterr()
    assert "operators_snapshot" in captured.out
    assert "record_count" in captured.out
