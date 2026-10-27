"""Tests for bounded service iteration orchestration."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from sqlalchemy import text

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.models_core import RunStatus
from brain_research.domain.run_state import GraphStateModel

pytestmark = pytest.mark.slow


def test_run_loop_stops_at_terminal_state(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop.db'}",
            research_loop_enabled=True,
            research_max_iterations=5,
            wqb_simulation_matrix=[
                {
                    "region": "USA",
                    "universe": "TOP3000",
                    "delay": "1",
                    "instrumentType": "EQUITY",
                },
                {
                    "region": "EUR",
                    "universe": "TOP1000",
                    "delay": "1",
                    "instrumentType": "EQUITY",
                },
            ],
        )
    )
    calls: list[str] = []
    settings_seen: list[dict[str, str]] = []

    def fake_run_once(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        topic=None,
        **kwargs,
    ):
        calls.append(iteration_id)
        settings_seen.append(simulation_settings)
        return GraphStateModel(
            run_id=run_id or "run-loop",
            iteration_id=iteration_id,
            status=(
                RunStatus.COMPLETED
                if iteration_id == "iteration-1"
                else RunStatus.NEEDS_REVIEW
            ),
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-loop", max_iterations=5)
    finally:
        service.close()

    assert [result.iteration_id for result in results] == [
        "iteration-1",
        "iteration-2",
    ]
    assert calls == ["iteration-1", "iteration-2"]
    assert settings_seen == [
        {
            "region": "USA",
            "universe": "TOP3000",
            "delay": "1",
            "instrumentType": "EQUITY",
        },
        {
            "region": "EUR",
            "universe": "TOP1000",
            "delay": "1",
            "instrumentType": "EQUITY",
        },
    ]


def test_run_loop_attempts_os_sync_only_once_and_keeps_all_iterations(
    tmp_path, monkeypatch
):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop-sync.db'}",
            research_loop_enabled=True,
            research_max_iterations=3,
        )
    )
    sync_attempts: list[bool] = []
    iteration_calls: list[str] = []

    def fake_run_once(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        topic=None,
        _sync_os_daily_pnl=True,
        **kwargs,
    ):
        iteration_calls.append(iteration_id)
        sync_attempts.append(_sync_os_daily_pnl)
        return GraphStateModel(
            run_id=run_id or "run-loop-sync",
            iteration_id=iteration_id,
            status=RunStatus.COMPLETED_WITHOUT_SUBMISSION,
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-loop-sync", max_iterations=3)
    finally:
        service.close()

    assert len(results) == 3
    assert iteration_calls == ["iteration-1", "iteration-2", "iteration-3"]
    assert sync_attempts == [True, False, False]


def test_run_once_supports_legacy_impl_signature_without_replaying(
    tmp_path, monkeypatch
):
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'legacy-impl.db'}")
    )
    calls: list[str] = []

    def legacy_impl(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        lease_renewer=None,
        topic=None,
        validation_only=False,
        trace_context=None,
    ):
        calls.append(iteration_id)
        return GraphStateModel(run_id=run_id, iteration_id=iteration_id)

    monkeypatch.setattr(service, "_run_once_impl", legacy_impl)
    try:
        result = service._run_once(
            source_uris=None,
            run_id="legacy-impl-run",
            iteration_id="iteration-1",
            simulation_settings=None,
            started_at=None,
        )
    finally:
        service.close()

    assert result.run_id == "legacy-impl-run"
    assert calls == ["iteration-1"]


def test_run_once_filters_legacy_signature_wrapped_by_mock(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'wrapped-legacy-impl.db'}")
    )
    calls: list[str] = []

    def legacy_impl(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        lease_renewer=None,
        topic=None,
        validation_only=False,
        trace_context=None,
    ):
        calls.append(iteration_id)
        return GraphStateModel(run_id=run_id, iteration_id=iteration_id)

    wrapped_impl = MagicMock(wraps=legacy_impl)
    monkeypatch.setattr(service, "_run_once_impl", wrapped_impl)
    try:
        result = service._run_once(
            source_uris=None,
            run_id="wrapped-legacy-run",
            iteration_id="iteration-1",
            simulation_settings=None,
            started_at=None,
        )
    finally:
        service.close()

    assert result.run_id == "wrapped-legacy-run"
    wrapped_impl.assert_called_once()
    assert calls == ["iteration-1"]


def test_run_once_uses_mock_side_effect_signature_over_wrapped_signature(
    tmp_path, monkeypatch
):
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'side-effect-legacy-impl.db'}")
    )
    calls: list[str] = []

    def legacy_impl(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        lease_renewer=None,
        topic=None,
        validation_only=False,
        trace_context=None,
    ):
        calls.append(iteration_id)
        return GraphStateModel(run_id=run_id, iteration_id=iteration_id)

    wrapped_impl = MagicMock(wraps=lambda **kwargs: None, side_effect=legacy_impl)
    monkeypatch.setattr(service, "_run_once_impl", wrapped_impl)
    try:
        result = service._run_once(
            source_uris=None,
            run_id="side-effect-legacy-run",
            iteration_id="iteration-1",
            simulation_settings=None,
            started_at=None,
        )
    finally:
        service.close()

    assert result.run_id == "side-effect-legacy-run"
    wrapped_impl.assert_called_once()
    assert calls == ["iteration-1"]


def test_run_once_does_not_replay_impl_type_error(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'impl-type-error.db'}")
    )
    calls: list[str] = []

    def failing_impl(**kwargs):
        calls.append(kwargs["iteration_id"])
        raise TypeError("implementation failure")

    monkeypatch.setattr(service, "_run_once_impl", failing_impl)
    try:
        with pytest.raises(TypeError, match="implementation failure"):
            service._run_once(
                source_uris=None,
                run_id="type-error-run",
                iteration_id="iteration-1",
                simulation_settings=None,
                started_at=None,
            )
    finally:
        service.close()

    assert calls == ["iteration-1"]


def test_run_loop_does_not_overwrite_completed_without_submission(
    tmp_path, monkeypatch
):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'terminal-loop.db'}",
            research_loop_enabled=True,
            research_max_iterations=5,
        )
    )
    calls: list[str] = []

    def fake_run_once(
        *,
        source_uris,
        run_id,
        iteration_id,
        simulation_settings,
        started_at,
        topic=None,
        **kwargs,
    ):
        calls.append(iteration_id)
        return GraphStateModel(
            run_id=run_id or "run-terminal-loop",
            iteration_id=iteration_id,
            status=RunStatus.COMPLETED_WITHOUT_SUBMISSION,
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-terminal-loop", max_iterations=5)
    finally:
        service.close()

    assert [result.iteration_id for result in results] == [
        "iteration-1",
        "iteration-2",
        "iteration-3",
        "iteration-4",
        "iteration-5",
    ]
    assert calls == [
        "iteration-1",
        "iteration-2",
        "iteration-3",
        "iteration-4",
        "iteration-5",
    ]


def test_service_default_simulation_settings_includes_decay(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'loop.db'}")
    )
    captured_state = {}

    def fake_build_autonomous_workflow(*args, **kwargs):
        class FakeGraph:
            def invoke(self, state, config):
                captured_state.update(state)
                return {
                    "run_id": state.get("run_id"),
                    "status": RunStatus.COMPLETED,
                    "current_node": "done",
                }

        return FakeGraph()

    monkeypatch.setattr(
        "brain_research.application.service_run_once.build_autonomous_workflow",
        fake_build_autonomous_workflow,
    )
    monkeypatch.setattr(
        AutonomousRunService,
        "_build_research_packet",
        lambda self, uris: None,
    )
    try:
        service.run_once(run_id="test-decay-run")
    finally:
        service.close()

    assert captured_state.get("simulation_settings", {}).get("decay") == "10"


def test_run_loop_requires_explicit_policy(tmp_path):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'loop.db'}",
            research_loop_enabled=False,
        )
    )
    try:
        with pytest.raises(RuntimeError, match="loop is disabled"):
            service.run_loop()
    finally:
        service.close()


def test_default_sources_prioritizes_reliable_hosts_and_excludes_problematic_hosts():
    from brain_research.application.service import _default_sources

    # 1. Default with no allowed_hosts specified
    defaults = _default_sources()
    assert "https://arxiv.org" in defaults
    assert "https://www.sec.gov" in defaults
    assert "https://fred.stlouisfed.org" in defaults
    assert "https://papers.ssrn.com" not in defaults
    assert "https://quantpedia.com" not in defaults

    # 2. Filtering allowed_hosts excluding problematic ones
    allowed = [
        "arxiv.org",
        "sec.gov",
        "www.sec.gov",
        "ssrn.com",
        "papers.ssrn.com",
        "quantpedia.com",
    ]
    sources = _default_sources(allowed)
    assert "https://arxiv.org" in sources
    assert "https://www.sec.gov" in sources
    assert "https://papers.ssrn.com" not in sources


def test_service_run_once_sets_workflow_mode_autonomous(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(database_url=f"sqlite:///{tmp_path / 'loop.db'}")
    )
    captured_state = {}

    def fake_build_autonomous_workflow(*args, **kwargs):
        class FakeGraph:
            def invoke(self, state, config):
                captured_state.update(state)
                return {
                    "run_id": state.get("run_id"),
                    "status": RunStatus.COMPLETED,
                    "current_node": "done",
                }

        return FakeGraph()

    monkeypatch.setattr(
        "brain_research.application.service_run_once.build_autonomous_workflow",
        fake_build_autonomous_workflow,
    )
    monkeypatch.setattr(
        AutonomousRunService,
        "_build_research_packet",
        lambda self, uris: None,
    )
    try:
        service.run_once(run_id="test-mode-run")
    finally:
        service.close()

    assert captured_state.get("workflow_mode") == "autonomous"


def test_service_validation_only_disables_autonomous_submission_in_policy_snapshot(
    tmp_path, monkeypatch
):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'validation-only.db'}",
            wqb_autonomous_submit_enabled=True,
            policy_approval_path=tmp_path / "policy-approved",
        )
    )
    service.policy_approval.approve()
    captured_state = {}

    def fake_build_autonomous_workflow(*args, **kwargs):
        class FakeGraph:
            def invoke(self, state, config):
                captured_state.update(state)
                return {
                    "run_id": state.get("run_id"),
                    "status": RunStatus.COMPLETED,
                    "current_node": "done",
                }

        return FakeGraph()

    monkeypatch.setattr(
        "brain_research.application.service_run_once.build_autonomous_workflow",
        fake_build_autonomous_workflow,
    )
    monkeypatch.setattr(
        AutonomousRunService,
        "_build_research_packet",
        lambda self, uris: None,
    )
    try:
        service.run_once(run_id="validation-only-run", validation_only=True)
    finally:
        service.close()

    assert captured_state["policy"]["autonomous_submit_enabled"] is False
    with service.engine.connect() as connection:
        submission_operation_count = connection.execute(
            text("SELECT COUNT(*) FROM submission_operations")
        ).scalar_one()
    assert submission_operation_count == 0


def test_service_default_run_keeps_approved_submission_enabled(tmp_path, monkeypatch):
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'default-submit-enabled.db'}",
            wqb_autonomous_submit_enabled=True,
            policy_approval_path=tmp_path / "policy-approved",
        )
    )
    service.policy_approval.approve()
    captured_state = {}

    def fake_build_autonomous_workflow(*args, **kwargs):
        class FakeGraph:
            def invoke(self, state, config):
                captured_state.update(state)
                return {
                    "run_id": state.get("run_id"),
                    "status": RunStatus.COMPLETED,
                    "current_node": "done",
                }

        return FakeGraph()

    monkeypatch.setattr(
        "brain_research.application.service_run_once.build_autonomous_workflow",
        fake_build_autonomous_workflow,
    )
    monkeypatch.setattr(
        AutonomousRunService,
        "_build_research_packet",
        lambda self, uris: None,
    )
    try:
        service.run_once(run_id="default-submit-enabled-run")
    finally:
        service.close()

    assert captured_state["policy"]["autonomous_submit_enabled"] is True


def test_tolerant_source_fetching_fallback_synthetic_packet(monkeypatch):
    from brain_research.agents.research_agent import ResearchAgent
    from brain_research.application.research import SourcePolicyError

    settings = Settings()
    agent = ResearchAgent(
        settings=settings, allowed_hosts={"ssrn.com", "papers.ssrn.com"}
    )

    def failing_fetch(spec):
        raise SourcePolicyError(f"Simulated network/SSL error for {spec.uri}")

    monkeypatch.setattr(agent.collector, "fetch", failing_fetch)

    packet = agent.build_packet(
        ["https://papers.ssrn.com/sol3/papers.cfm?abstract_id=12345"],
        hypothesis="Testing tolerant fallback packet",
    )

    assert packet is not None
    assert packet.hypothesis == "Testing tolerant fallback packet"
    assert len(packet.claims) > 0
    assert "Synthetic fallback exploration scaffold" in packet.claims[0].text
    assert packet.claims[0].evidence_quality.value == "synthetic_fallback"


# --- Round 3 Real Catalog Fail-Closed Contract Test ---


def test_real_mode_missing_catalog_snapshot_fails_closed_before_generation(
    tmp_path, monkeypatch
):
    from brain_research.application.contracts import BrowserContractError
    from brain_research.application.service import AutonomousRunService

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'cat_fail.db'}",
            wqb_adapter_mode="direct_api",  # Real execution mode
            emergency_stop_path=tmp_path / "stop",
            pause_path=tmp_path / "pause",
            artifact_root=tmp_path / "artifacts",
        )
    )

    class FailingBrowserAdapter:
        def read_catalog(self):
            raise RuntimeError("Catalog store snapshot missing")

    monkeypatch.setattr(
        service,
        "_create_browser_adapter",
        lambda *args, **kwargs: FailingBrowserAdapter(),
    )

    try:
        with pytest.raises(
            BrowserContractError,
            match="Verified catalog snapshot unavailable for real execution mode",
        ):
            service.run_once(run_id="test-cat-fail")
    finally:
        service.close()


def test_real_mode_no_read_catalog_method_fails_closed_before_generation(
    tmp_path, monkeypatch
):
    from brain_research.application.contracts import BrowserContractError
    from brain_research.application.service import AutonomousRunService

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'cat_nocat.db'}",
            wqb_adapter_mode="direct_api",  # Real execution mode
            emergency_stop_path=tmp_path / "stop",
            pause_path=tmp_path / "pause",
            artifact_root=tmp_path / "artifacts",
        )
    )

    class NoCatalogBrowserAdapter:
        pass

    monkeypatch.setattr(
        service,
        "_create_browser_adapter",
        lambda *args, **kwargs: NoCatalogBrowserAdapter(),
    )

    try:
        with pytest.raises(
            BrowserContractError,
            match="Browser adapter does not expose read_catalog for real execution mode",
        ):
            service.run_once(run_id="test-cat-nocat")
    finally:
        service.close()


def test_run_loop_stops_when_duration_budget_exhausted(tmp_path, monkeypatch):
    import time

    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'dur.db'}",
            research_loop_enabled=True,
            research_max_iterations=5,
            research_max_duration_seconds=1,
        )
    )
    calls: list[str] = []

    def fake_run_once(*, iteration_id, run_id=None, **kwargs):
        calls.append(iteration_id)
        time.sleep(1.1)
        return GraphStateModel(
            run_id=run_id or "run-dur",
            iteration_id=iteration_id,
            status=RunStatus.COMPLETED,
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-dur", max_iterations=5)
    finally:
        service.close()

    assert calls == ["iteration-1"]
    assert len(results) == 1


def test_run_loop_stops_when_daily_simulation_quota_exhausted(tmp_path, monkeypatch):
    """run_loop must check QuotaGuard and stop cleanly before cycle when daily simulations quota is exhausted."""
    from brain_research.persistence.runtime import QuotaGuard
    from brain_research.persistence.runtime_support import initialize_database

    db_path = tmp_path / "quota_loop.db"
    settings = Settings(
        database_url=f"sqlite:///{db_path}",
        research_loop_enabled=True,
        research_max_iterations=5,
        wqb_adapter_mode="direct_api",
        wqb_daily_simulation_limit=10,
    )
    service = AutonomousRunService(settings)
    initialize_database(service.engine)

    guard = QuotaGuard(service.engine)
    # Fill quota to limit
    guard.reserve(counter_key="simulation", limit=10, amount=10)

    calls: list[str] = []

    def fake_run_once(*, iteration_id, run_id=None, **kwargs):
        calls.append(iteration_id)
        return GraphStateModel(
            run_id=run_id or "run-qloop",
            iteration_id=iteration_id,
            status=RunStatus.COMPLETED,
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-qloop", max_iterations=5)
    finally:
        service.close()

    assert calls == []
    assert len(results) == 0
