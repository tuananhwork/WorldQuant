"""Unit tests for browser-use boundary behavior without touching a real browser."""

from __future__ import annotations

from pathlib import Path

import pytest

from brain_research.adapters.browser_use import (
    BrowserUseSubprocessAdapter,
    _catalog_script,
    _definition_arity,
    _metric_sets,
    _operator_specs,
    _reconciliation_script,
    _simulation_script,
    _submission_script,
)
from brain_research.application.contracts import (
    BrowserAuthenticationRequiredError,
    BrowserOperationTimeoutError,
)
from brain_research.config import Settings
from brain_research.domain.models import SimulationRequest, SubmissionRequest
from brain_research.persistence.runtime import (
    DomainStateRepository,
    create_runtime_engine,
    initialize_database,
)


def test_browser_scripts_are_python_syntax():
    import ast

    for script in (
        _simulation_script("https://platform.worldquantbrain.com", "rank(close)"),
        _reconciliation_script("alpha-1", "https://api.worldquantbrain.com"),
        _submission_script("https://platform.worldquantbrain.com", "alpha-1"),
        _catalog_script("https://api.worldquantbrain.com"),
    ):
        ast.parse(script)


def test_simulation_script_reaches_simulator_from_other_worldquant_pages():
    script = _simulation_script("https://platform.worldquantbrain.com", "rank(close)")

    assert 'new_tab("https://platform.worldquantbrain.com/simulate")' in script
    assert "HTMLTextAreaElement.prototype" in script
    assert "dispatchEvent(new Event('input'" in script


def test_operator_catalog_preserves_explicit_arity_metadata():
    operators = _operator_specs(
        [
            {"name": "rank", "definition": "rank(x)"},
            {"name": "add", "minArgs": 2, "maxArgs": 2},
        ]
    )

    assert [
        (operator.name, operator.min_args, operator.max_args) for operator in operators
    ] == [
        ("add", 2, 2),
        ("rank", 1, 1),
    ]


def test_definition_arity_handles_optional_and_variadic_arguments():
    assert _definition_arity("rank(x, rate=2)") == (1, 2)
    assert _definition_arity("add(x, y, filter=false)") == (2, 3)
    assert _definition_arity("multiply(x, y, ..., filter=false)") == (2, 16)


def test_metric_sets_normalize_brain_is_os_aliases():
    metric_sets = _metric_sets({"is": {"sharpe": 1.2}, "os": {"sharpe": 0.8}})

    assert metric_sets["train"] == {"sharpe": 1.2}
    assert metric_sets["test"] == {"sharpe": 0.8}


def test_browser_adapter_reconciles_sanitized_results(tmp_path: Path, monkeypatch):
    settings = Settings(
        wqb_browser_automation_enabled=True,
        wqb_daily_simulation_limit=2,
        wqb_daily_submission_limit=1,
        emergency_stop_path=tmp_path / "stop",
    )
    adapter = BrowserUseSubprocessAdapter(settings)
    responses = iter(
        [
            {
                "kind": "simulation",
                "simulation_id": "sim-1",
                "alpha_id": "alpha-1",
                "metrics": {"sharpe": 1.2},
                "metric_sets": {"train": {"sharpe": 1.2}, "test": {"sharpe": 0.8}},
                "metrics_source": "worldquant_api",
                "quality_grade": "SUPERIOR",
                "checks": [{"name": "LOW_SHARPE", "result": "PASS"}],
            },
            {"kind": "submission", "submitted": True, "alpha_id": "alpha-1"},
        ]
    )
    monkeypatch.setattr(adapter, "_run_script", lambda **_: next(responses))

    simulation = adapter.simulate(
        SimulationRequest(
            operation_key="run:iteration:simulation",
            candidate_id="candidate",
            expression="rank(close)",
            settings={"region": "USA"},
        )
    )
    submission = adapter.submit(
        SubmissionRequest(
            operation_key="run:iteration:submit",
            candidate_id="candidate",
            candidate_fingerprint="fingerprint",
            policy_version="policy",
            evidence_refs=simulation.evidence_refs,
            autonomous_submit_enabled=True,
            alpha_id=simulation.alpha_id,
        )
    )

    assert simulation.alpha_id == "alpha-1"
    assert simulation.settings == {"region": "USA"}
    assert simulation.metric_sets["test"]["sharpe"] == 0.8
    assert simulation.metrics_source == "worldquant_api"
    assert simulation.quality_grade == "SUPERIOR"
    assert simulation.checks[0]["result"] == "PASS"
    assert submission.status == "SUCCEEDED"
    assert len(submission.request_hash) == 64


def test_browser_adapter_does_not_repeat_reserved_simulation(
    tmp_path: Path, monkeypatch
):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'simulation-store.db'}",
        wqb_browser_automation_enabled=True,
        wqb_daily_simulation_limit=2,
        emergency_stop_path=tmp_path / "stop",
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    store = DomainStateRepository(engine)
    responses = iter(
        [
            {
                "kind": "simulation",
                "simulation_id": "sim-1",
                "alpha_id": "alpha-1",
                "metrics": {"sharpe": 1.2},
                "metric_sets": {
                    "train": {"sharpe": 1.2},
                    "test": {"sharpe": 0.8},
                },
                "metrics_source": "worldquant_api",
            }
        ]
    )
    adapter = BrowserUseSubprocessAdapter(
        settings,
        simulation_store=store,
    )
    monkeypatch.setattr(adapter, "_run_script", lambda **_: next(responses))
    request = SimulationRequest(
        operation_key="run:iteration:simulation",
        candidate_id="candidate",
        expression="rank(close)",
        settings={"region": "USA"},
    )

    first = adapter.simulate(request)
    second = adapter.simulate(request)

    assert first.status == second.status
    assert second.alpha_id == "alpha-1"
    engine.dispose()


def test_browser_adapter_keeps_timeout_unknown(tmp_path: Path, monkeypatch):
    settings = Settings(
        wqb_browser_automation_enabled=True,
        emergency_stop_path=tmp_path / "stop",
    )
    adapter = BrowserUseSubprocessAdapter(settings)
    monkeypatch.setattr(
        adapter,
        "_run_script",
        lambda **_: {"kind": "timeout"},
    )

    with pytest.raises(BrowserOperationTimeoutError):
        adapter.simulate(
            SimulationRequest(
                operation_key="run:iteration:simulation",
                candidate_id="candidate",
                expression="rank(close)",
                settings={"region": "USA"},
            )
        )


def test_browser_adapter_enriches_existing_result_without_new_simulation(
    tmp_path: Path, monkeypatch
):
    from brain_research.domain.models import (
        ExecutionMode,
        ExternalOperationStatus,
        SimulationResult,
    )

    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'reconcile-store.db'}",
        wqb_browser_automation_enabled=True,
        wqb_daily_simulation_limit=1,
        emergency_stop_path=tmp_path / "stop",
    )
    engine = create_runtime_engine(settings)
    initialize_database(engine)
    store = DomainStateRepository(engine)
    request = SimulationRequest(
        operation_key="run:iteration:simulation",
        candidate_id="candidate",
        expression="rank(close)",
        settings={"region": "USA"},
    )
    store.complete_simulation(
        SimulationResult(
            operation_key=request.operation_key,
            candidate_id=request.candidate_id,
            status=ExternalOperationStatus.SUCCEEDED,
            execution_mode=ExecutionMode.REAL,
            alpha_id="alpha-1",
            settings=request.settings,
            metrics={"sharpe": 1.0},
        )
    )
    adapter = BrowserUseSubprocessAdapter(settings, simulation_store=store)
    calls = []
    monkeypatch.setattr(
        adapter,
        "_run_script",
        lambda **kwargs: (
            calls.append(kwargs)
            or {
                "kind": "alpha_reconciled",
                "alpha_id": "alpha-1",
                "metrics": {"sharpe": 1.0, "fitness": 0.9},
                "metric_sets": {
                    "train": {"sharpe": 1.0, "fitness": 0.9},
                    "test": {"sharpe": 0.7, "fitness": 0.6},
                },
                "quality_grade": "SUPERIOR",
                "checks": [],
            }
        ),
    )

    result = adapter.simulate(request)

    assert result.metric_sets["test"]["sharpe"] == 0.7
    assert result.metrics_source == "worldquant_api"
    assert result.settings == {"region": "USA"}
    assert len(calls) == 1
    engine.dispose()


def test_browser_adapter_surfaces_authentication_gate(tmp_path: Path, monkeypatch):
    settings = Settings(
        wqb_browser_automation_enabled=True,
        emergency_stop_path=tmp_path / "stop",
    )
    adapter = BrowserUseSubprocessAdapter(settings)
    monkeypatch.setattr(
        adapter,
        "_run_script",
        lambda **_: {"kind": "auth_required"},
    )

    with pytest.raises(BrowserAuthenticationRequiredError):
        adapter.simulate(
            SimulationRequest(
                operation_key="run:iteration:simulation",
                candidate_id="candidate",
                expression="rank(close)",
                settings={"region": "USA"},
            )
        )
