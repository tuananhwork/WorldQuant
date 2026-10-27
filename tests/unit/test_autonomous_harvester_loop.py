"""Tests for ADR-134: Autonomous Harvester Loop Continuation on Policy-Deferred Submission."""

from datetime import datetime, timezone

from brain_research.application.service import AutonomousRunService
from brain_research.config import Settings
from brain_research.domain.models import AlphaCandidate
from brain_research.domain.models_core import AuditEvent, RunStatus
from brain_research.domain.run_state import GraphStateModel


def test_run_loop_continues_when_submission_blocked_by_policy_disabled(
    tmp_path, monkeypatch
):
    """Verify that when an iteration finds a qualified alpha and blocks submit solely due to POLICY_DISABLED,

    Autonomous Harvester mode does NOT break the loop and continues to the next iteration.
    """
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'harvester-loop.db'}",
            research_loop_enabled=True,
            research_max_iterations=3,
            wqb_autonomous_submit_enabled=False,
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
        # Iteration 1 and 2 find a qualified alpha blocked by POLICY_DISABLED
        # Iteration 3 finishes
        audit_event = AuditEvent(
            event_id=f"evt-{iteration_id}",
            run_id=run_id or "run-test-harvester",
            node="submit_preflight",
            event_type="SUBMISSION_BLOCKED",
            payload={"reason": "POLICY_DISABLED"},
            occurred_at=datetime.now(timezone.utc),
        )
        cand = AlphaCandidate(
            candidate_id=f"cand-{iteration_id}",
            expression="rank(close)",
            fingerprint=f"fp-{iteration_id}",
        )
        return GraphStateModel(
            run_id=run_id or "run-test-harvester",
            iteration_id=iteration_id,
            status=RunStatus.BLOCKED,
            audit_events=[audit_event],
            candidate=cand,
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-test-harvester", max_iterations=3)
    finally:
        service.close()

    # All 3 iterations should be executed without breaking early on iteration 1
    assert calls == ["iteration-1", "iteration-2", "iteration-3"]
    assert len(results) == 3


def test_run_loop_breaks_on_other_blocked_reasons(tmp_path, monkeypatch):
    """Verify that when an iteration is blocked for other critical reasons (e.g. BROWSER_CONTRACT),

    the research loop breaks as expected.
    """
    service = AutonomousRunService(
        Settings(
            database_url=f"sqlite:///{tmp_path / 'harvester-break.db'}",
            research_loop_enabled=True,
            research_max_iterations=3,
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
        audit_event = AuditEvent(
            event_id=f"evt-{iteration_id}",
            run_id=run_id or "run-test-break",
            node="submit_preflight",
            event_type="SUBMISSION_BLOCKED",
            payload={"reason": "BROWSER_CONTRACT"},
            occurred_at=datetime.now(timezone.utc),
        )
        return GraphStateModel(
            run_id=run_id or "run-test-break",
            iteration_id=iteration_id,
            status=RunStatus.BLOCKED,
            audit_events=[audit_event],
        )

    monkeypatch.setattr(service, "run_once", fake_run_once)
    try:
        results = service.run_loop(run_id="run-test-break", max_iterations=3)
    finally:
        service.close()

    # Should break on iteration-1
    assert calls == ["iteration-1"]
    assert len(results) == 1


def test_iteration_simulation_budget_defaults_to_500():
    """Verify that the default simulation/experiment budget per iteration is 500."""
    from brain_research.domain.manager import ResearchBudget
    from brain_research.domain.run_state import initial_state

    budget = ResearchBudget()
    assert budget.max_total_experiments == 500

    state = initial_state(run_id="run-budget-500")
    assert state["research_budget"]["max_total_experiments"] == 500
