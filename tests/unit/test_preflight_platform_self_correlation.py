"""submit_preflight must consult the platform's own SELF_CORRELATION verdict before harvesting."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from brain_research.domain.models import (
    AlphaCandidate,
    CandidateEvaluation,
    CandidateSimulation,
)
from brain_research.domain.models_core import (
    ExecutionMode,
    PolicySnapshot,
    RunStatus,
)
from brain_research.domain.models_execution import SubmissionRecord
from brain_research.domain.readiness import (
    CandidateReadiness,
    CandidateReadinessDecision,
)
from brain_research.domain.run_state import GraphStateModel, initial_state
from brain_research.graph.nodes.decision_promotion import _make_submit_preflight_node

ALPHA_ID = "alpha-sc-1"


def _state() -> dict[str, Any]:
    state = GraphStateModel.from_state(
        initial_state(
            run_id="run-sc", iteration_id="iteration-1", workflow_mode="autonomous"
        )
    )
    state.policy = PolicySnapshot(
        version="runtime-test",
        submit_contract_verified=True,
        autonomous_submit_enabled=False,
    )
    state.candidate = AlphaCandidate(
        candidate_id="candidate-sc-1",
        expression="group_neutralize(rank(volume), subindustry)",
        fingerprint="fp-sc-1",
        lineage=["test"],
    )
    state.simulation = CandidateSimulation(
        candidate_id="candidate-sc-1",
        operation_key="op-sc-1",
        status="SUCCEEDED",
        alpha_id=ALPHA_ID,
        execution_mode=ExecutionMode.REAL,
        metrics={"sharpe": 1.8, "fitness": 1.3, "turnover": 0.1, "returns": 0.09},
        checks=[
            {"name": "LOW_SHARPE", "result": "PASS"},
            {"name": "SELF_CORRELATION", "result": "PENDING"},
        ],
    )
    state.evaluation = CandidateEvaluation(
        candidate_id="candidate-sc-1", policy_version="runtime-test", passed=True
    )
    state.candidate_readiness = CandidateReadinessDecision(
        candidate_id="candidate-sc-1",
        readiness=CandidateReadiness.QUALIFIED_FOR_PROMOTION,
        promising_for_exploration=True,
        qualified_for_promotion=True,
        eligible_for_submit=False,
        reasons=["POLICY_DISABLED"],
    )
    return state.model_dump()


def _run(browser: Any) -> tuple[dict[str, Any], MagicMock]:
    store = MagicMock()
    store.create_pending.return_value = (MagicMock(), True)
    node = _make_submit_preflight_node(submission_store=store, browser=browser)
    return node(_state()), store


def _browser(checks: dict[str, dict[str, Any]] | Exception) -> MagicMock:
    browser = MagicMock()
    if isinstance(checks, Exception):
        browser.fetch_alpha_check.side_effect = checks
    else:
        browser.fetch_alpha_check.return_value = checks
    return browser


def test_resolved_self_correlation_is_recorded_on_the_harvested_record() -> None:
    browser = _browser(
        {
            "SELF_CORRELATION": {
                "name": "SELF_CORRELATION",
                "result": "PASS",
                "limit": 0.7,
                "value": 0.4564,
            }
        }
    )

    output, store = _run(browser)

    assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
    record: SubmissionRecord = store.create_pending.call_args[0][0]
    assert record.self_correlation == 0.4564
    by_name = {c["name"]: c for c in record.checks}
    assert by_name["SELF_CORRELATION"]["result"] == "PASS"
    assert by_name["LOW_SHARPE"]["result"] == "PASS"
    browser.fetch_alpha_check.assert_called_once_with(ALPHA_ID)


def test_failed_platform_self_correlation_blocks_harvest() -> None:
    browser = _browser(
        {
            "SELF_CORRELATION": {
                "name": "SELF_CORRELATION",
                "result": "FAIL",
                "limit": 0.7,
                "value": 0.82,
            }
        }
    )

    output, store = _run(browser)

    assert output["status"] == RunStatus.BLOCKED.value
    assert not store.create_pending.called
    event = output["audit_events"][-1]
    assert event["event_type"] == "SUBMISSION_BLOCKED"
    assert event["payload"]["self_correlation"] == 0.82


def test_unavailable_platform_checks_do_not_block_harvest() -> None:
    for browser in (_browser({}), _browser(RuntimeError("platform down")), None):
        output, store = _run(browser)

        assert output["status"] == RunStatus.COMPLETED_WITHOUT_SUBMISSION.value
        record: SubmissionRecord = store.create_pending.call_args[0][0]
        assert record.self_correlation is None
        by_name = {c["name"]: c for c in record.checks}
        assert by_name["SELF_CORRELATION"]["result"] == "PENDING"
